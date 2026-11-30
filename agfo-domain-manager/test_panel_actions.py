import fcntl,http.client,json,os,ssl,subprocess,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
import dns_jobs,dns_sync,panel,token_auth


class PanelActions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.certdir=tempfile.TemporaryDirectory();root=Path(cls.certdir.name)
        cls.cert,cls.key=root/'cert.pem',root/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-keyout',str(cls.key),'-out',str(cls.cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    @classmethod
    def tearDownClass(cls):cls.certdir.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.patch=patch.object(panel,'ROOT',self.root);self.patch.start()
        salt='ab'*16;self.cfg=token_auth.ensure_auth({'salt':salt,'password_hash':panel.password_hash('fixture-password',salt),'hosts':[],'allow_ips':[]})
        self.server=panel.Server(('127.0.0.1',0),panel.Handler,self.cfg)
        self.base='https://127.0.0.1:'+str(self.server.server_port);self.cfg['hosts']=[self.base.split('//')[1]]
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(self.cert,self.key)
        self.server.socket=ctx.wrap_socket(self.server.socket,server_side=True)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.cookie='';self.csrf=''
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.patch.stop();self.tmp.cleanup()
    def req(self,path,data=None,headers=None):
        conn=http.client.HTTPSConnection('127.0.0.1',self.server.server_port,context=ssl._create_unverified_context(),timeout=4)
        head={'Cookie':self.cookie,'Origin':self.base,'X-CSRF-Token':self.csrf}
        body=None
        if data is not None:head['Content-Type']='application/json';body=json.dumps(data)
        head.update(headers or {})
        conn.request('GET' if data is None else 'POST',path,body,head);res=conn.getresponse()
        result=(res.status,dict(res.getheaders()),res.read());conn.close();return result
    def login(self):
        result=self.req('/?token='+self.cfg['auth']['login_token'])
        self.assertEqual(result[0],303);self.cookie=result[1]['Set-Cookie'].split(';')[0]
        self.csrf=self.server.sessions[self.cookie.split('=',1)[1]]['csrf']
        return result
    def wait_job(self):
        for _ in range(100):
            result=self.req('/jobs');job=json.loads(result[2])
            if not job['busy']:return job
            time.sleep(.01)
        self.fail('job did not finish')
    def dns_fixture(self):
        for filename,value in (('config.json',{'role':'netcup'}),('dns-status.json',{'at':'2000-01-01T00:00:00+00:00','rows':[]})):
            path=self.root/filename;path.write_text(json.dumps(value));path.chmod(0o600)
        uid=patch.object(dns_jobs,'ROOT_UID',os.geteuid());uid.start();self.addCleanup(uid.stop)
    def test_token_login_cleans_url_and_preserves_password(self):
        before=self.cfg['password_hash'];code,headers,body=self.login()
        self.assertEqual(headers['Location'],'/');self.assertEqual(headers['Referrer-Policy'],'no-referrer')
        self.assertIn('Secure; HttpOnly; SameSite=Lax',headers['Set-Cookie']);self.assertNotIn(self.cfg['auth']['login_token'].encode(),body)
        with patch.object(panel.ops,'both',return_value={'netcup':{'rows':[]}}):self.assertEqual(self.req('/inventory')[0],200)
        self.assertEqual(self.cfg['password_hash'],before)
        self.assertEqual(self.req('/?token='+self.cfg['auth']['login_token']+'&token='+self.cfg['auth']['login_token'])[0],401)
        self.assertEqual(self.req('/?t='+self.cfg['auth']['login_token'])[0],303)
    def test_token_obeys_host_ip_disabled_and_rate_limit(self):
        token=self.cfg['auth']['login_token']
        self.assertEqual(self.req('/?token='+token,headers={'Host':'attacker.invalid'})[0],403)
        self.cfg['allow_ips']=['192.0.2.0/24'];self.assertEqual(self.req('/?token='+token)[0],403);self.cfg['allow_ips']=[]
        self.cfg['auth']['token_login']=False;self.assertEqual(self.req('/?token='+token)[0],401)
        self.cfg['auth']['token_login']=True
        for _ in range(4):self.assertEqual(self.req('/?token=incorrect')[0],401)
        self.assertEqual(self.req('/?token='+token)[0],429)
    def test_no_mail_review_is_session_bound_and_consumed(self):
        self.login();preview={'domain':'park.example.test','fingerprint':'a'*64,'changes':[],'executable':True}
        with patch.object(panel.mail_dns,'preview',return_value=preview) as read,patch.object(panel.mail_dns,'apply',return_value={'domain':preview['domain'],'ok':True,'status':'applied-pending-replication'}) as write:
            self.assertEqual(self.req('/dns/no-mail/plan',{'domain':preview['domain']},headers={'X-CSRF-Token':'bad'})[0],403)
            code,_,body=self.req('/dns/no-mail/plan',{'domain':preview['domain']});self.assertEqual(code,200);review=json.loads(body);write.assert_not_called()
            body={'reviews':[review['review_id']],'domains':['wrong.example.test'],'confirm':'APPLY-NO-MAIL'}
            self.assertEqual(self.req('/dns/no-mail/apply',body)[0],400)
            body['domains']=[preview['domain']]
            self.assertEqual(self.req('/dns/no-mail/apply',dict(body,confirm='APPLY-WEB'))[0],400)
            self.assertEqual(self.req('/dns/no-mail/apply',dict(body,reviews=['forged-review']))[0],400)
            self.assertEqual(self.req('/dns/no-mail/apply',body)[0],202)
            self.assertEqual(self.wait_job()['state'],'completed-with-warnings')
            write.assert_called_once_with(preview['domain'],preview['fingerprint'],'APPLY-NO-MAIL')
            self.assertEqual(self.req('/dns/no-mail/apply',body)[0],400)
    def test_expired_review_and_upgrade_lock_block_apply(self):
        self.login();session=next(iter(self.server.sessions.values()))
        session['dns_reviews']={'expired':{'domain':'park.example.test','fingerprint':'a'*64,'expiry':time.time()-1}}
        with patch.object(panel.mail_dns,'apply') as write:
            self.assertEqual(self.req('/dns/no-mail/apply',{'reviews':['expired'],'domains':['park.example.test'],'confirm':'APPLY-NO-MAIL'})[0],400);write.assert_not_called()
        with (self.root/'dashboard-upgrade.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError,'upgrade'):self.server.submit('test',lambda:None)
        self.assertFalse(self.server.busy.locked())
    def test_manual_dns_sync_queues_while_exclusive_maintenance_lock_is_held(self):
        self.login();self.dns_fixture()
        with (self.root/'dashboard-upgrade.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(dns_jobs.subprocess,'run',return_value=subprocess.CompletedProcess([],0)) as start:
                code,_,body=self.req('/dns/sync',{'confirm':'SYNC'})
                self.assertEqual(code,202)
                result=json.loads(body);self.assertTrue(result['accepted'])
                self.assertEqual(result['job']['state'],'queued')
                self.assertEqual(result['job']['queue_count'],1)
                self.assertEqual(result['job']['message'],'Kuyrukta, sırada 1 iş')
                self.assertEqual(start.call_args.args[0][0],'systemd-run')
        self.assertFalse(self.server.busy.locked())
    def test_authenticated_manual_dns_api_runs_worker_and_advances_report(self):
        self.dns_fixture()
        with patch.object(dns_jobs.subprocess,'run',return_value=subprocess.CompletedProcess([],0)) as service:
            self.assertEqual(self.req('/dns/sync',{'confirm':'SYNC'})[0],403)
            self.login()
            self.assertEqual(self.req('/dns/sync',{'confirm':'wrong'})[0],400)
            self.assertEqual(self.req('/dns/sync',{'confirm':'SYNC'},headers={'X-CSRF-Token':'wrong'})[0],403)
            service.assert_not_called()
            code,_,body=self.req('/dns/sync',{'confirm':'SYNC'})
            self.assertEqual(code,202);request=json.loads(body);self.assertTrue(request['accepted'])
            self.assertEqual(service.call_count,1)
        previous=json.loads((self.root/'dns-status.json').read_text())['at']
        def sync(cfg,apply=False,progress=None,force=False):
            self.assertTrue(apply);self.assertTrue(force)
            for step in ('purge','notify','retrieve','soa_compare'):
                progress({'domain':'park.example.invalid','step':step,'state':'completed','message':step+' tamamlandı'})
            return {'rows':[{'domain':'park.example.invalid','status':'in-sync'}],'errors':0,'warnings':0,'health':'ok'}
        with patch.object(dns_sync,'run_sync',side_effect=sync):
            dns_jobs.run_job(request['job']['job_id'],self.root,wait_seconds=0)
        code,_,body=self.req('/dns/status');status=json.loads(body)
        self.assertEqual(code,200);self.assertEqual(status['job']['state'],'completed')
        self.assertEqual(status['job']['message'],'1 bölge eşleşik')
        self.assertEqual(status['at'],status['job']['report_at'])
        self.assertGreater(dns_jobs._instant(status['at']),dns_jobs._instant(previous))
        self.assertEqual(status['rows'][0]['status'],'in-sync')
        self.server.job.write_text(json.dumps({'state':'completed','name':'Existing web task','rows':[{'ok':True}]}))
        code,_,body=self.req('/jobs');history=json.loads(body)
        self.assertEqual(code,200);self.assertEqual(history['name'],'Existing web task')
        self.assertEqual(history['rows'],[{'ok':True}]);self.assertFalse(history['busy'])
        self.assertEqual([event['step'] for event in history['dns_jobs'][0]['events']],['purge','notify','retrieve','soa_compare'])
    def test_authenticated_manual_dns_api_exposes_engine_error_and_fresh_timestamp(self):
        self.login();self.dns_fixture()
        with patch.object(dns_jobs.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            code,_,body=self.req('/dns/sync',{'confirm':'SYNC'});self.assertEqual(code,202)
        job=json.loads(body)['job']
        with patch.object(dns_sync,'run_sync',side_effect=dns_sync.Blocked('DNS kaydı doğrulanamadı')):
            dns_jobs.run_job(job['job_id'],self.root,wait_seconds=0)
        code,_,body=self.req('/dns/status');status=json.loads(body)
        self.assertEqual(code,200);self.assertEqual(status['job']['state'],'failed')
        self.assertEqual(status['job']['message'],'DNS kaydı doğrulanamadı')
        self.assertEqual(status['error'],'DNS kaydı doğrulanamadı')
        self.assertGreater(dns_jobs._instant(status['at']),dns_jobs._instant(job['requested_at']))
    def test_failed_manual_dns_launch_returns_message_and_durable_failed_report(self):
        self.login();self.dns_fixture()
        with patch.object(dns_jobs.subprocess,'run',side_effect=FileNotFoundError('systemd-run')):
            code,_,body=self.req('/dns/sync',{'confirm':'SYNC'})
        self.assertEqual(code,500);self.assertIn('başlatılamadı',json.loads(body)['error'])
        code,_,body=self.req('/dns/status');status=json.loads(body)
        self.assertEqual(code,200);self.assertEqual(status['job']['state'],'failed')
        self.assertIn('başlatılamadı',status['message'])
    def test_web_only_confirmation_does_not_silently_apply_dns(self):
        self.login()
        item=panel.batch({'domains':'park.example.test','host':'netcup','mode':'park','mail_profile':'no-mail','ssl':False})
        with patch.object(panel.ops,'local_role',return_value='netcup'),patch.object(panel.ops,'dispatch',return_value=[{'domain':'park.example.test','ok':True}]) as web,patch.object(panel.mail_dns,'apply') as dns:
            self.assertEqual(self.req('/apply',{'items':item,'confirm':'APPLY-WEB'})[0],400)
            self.assertEqual(self.req('/apply',{'items':item,'confirm':'APPLY-WEB-ONLY'})[0],202)
            self.assertEqual(self.wait_job()['state'],'completed');dns.assert_not_called()
            self.assertEqual(web.call_args.args[0],'apply-web-only')
    def test_cross_session_review_cannot_be_reused(self):
        self.login();preview={'domain':'park.example.test','fingerprint':'a'*64,'changes':[],'executable':True}
        with patch.object(panel.mail_dns,'preview',return_value=preview):review=json.loads(self.req('/dns/no-mail/plan',{'domain':preview['domain']})[2])
        self.login()
        with patch.object(panel.mail_dns,'apply') as write:
            self.assertEqual(self.req('/dns/no-mail/apply',{'reviews':[review['review_id']],'domains':[preview['domain']],'confirm':'APPLY-NO-MAIL'})[0],400);write.assert_not_called()
