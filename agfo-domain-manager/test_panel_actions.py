import fcntl,http.client,json,ssl,subprocess,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
import panel,token_auth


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
    def test_manual_dns_sync_rejects_exclusive_maintenance_lock(self):
        self.login()
        with (self.root/'dashboard-upgrade.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(panel.subprocess,'run') as start:
                code,_,body=self.req('/dns/sync',{'confirm':'SYNC'})
                self.assertEqual(code,409)
                self.assertIn('upgrade is waiting or running',json.loads(body)['error'])
                start.assert_not_called()
        self.assertFalse(self.server.busy.locked())
    def test_manual_dns_sync_holds_gate_through_service_start_then_releases(self):
        self.login()
        def start(*args,**kwargs):
            with (self.root/'dashboard-upgrade.lock').open('a') as lock:
                with self.assertRaises(BlockingIOError):fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return subprocess.CompletedProcess(args[0],0)
        with patch.object(panel.subprocess,'run',side_effect=start) as service:
            self.assertEqual(self.req('/dns/sync',{'confirm':'wrong'})[0],400)
            self.assertEqual(self.req('/dns/sync',{'confirm':'SYNC'},headers={'X-CSRF-Token':'wrong'})[0],403)
            service.assert_not_called()
            code,_,body=self.req('/dns/sync',{'confirm':'SYNC'})
            self.assertEqual(code,202);self.assertEqual(json.loads(body),{'accepted':True})
            service.assert_called_once_with(['systemctl','start','--no-block','agfo-domain-manager-dns.service'],check=True,timeout=5)
        with (self.root/'dashboard-upgrade.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    def test_failed_manual_dns_sync_releases_maintenance_gate(self):
        self.login()
        with patch.object(panel.subprocess,'run',side_effect=subprocess.CalledProcessError(1,'systemctl')):
            self.assertEqual(self.req('/dns/sync',{'confirm':'SYNC'})[0],500)
        with (self.root/'dashboard-upgrade.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    def test_web_only_confirmation_does_not_silently_apply_dns(self):
        self.login()
        item=panel.batch({'domains':'park.example.test','host':'netcup','mode':'park','mail_profile':'no-mail','ssl':False})
        with patch.object(panel.ops,'dispatch',return_value=[{'domain':'park.example.test','ok':True}]) as web,patch.object(panel.mail_dns,'apply') as dns:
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
