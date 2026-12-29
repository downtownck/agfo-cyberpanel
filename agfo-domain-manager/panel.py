#!/usr/bin/env python3
"""Authenticated HTTPS panel; no arbitrary shell API."""
import contextlib,fcntl,hashlib,hmac,html,ipaddress,json,os,secrets,ssl,subprocess,threading,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import urlsplit,parse_qs
import panel_ops as ops
import web_executor
import dns_adopt
import re
import dns_sync
import mail_template
import dns_jobs
import token_auth
import mail_dns
import mail_jobs
import menu_integration
from domain_manager import batch,domains
from bulk import parse as bulk_parse
from transfer import Batch,parse_csv,private_dir
ROOT=ops.ROOT; APP=Path(__file__).parent

def password_hash(pw,salt): return hashlib.pbkdf2_hmac('sha256',pw.encode(),bytes.fromhex(salt),310000).hex()

def atomic(p,obj): dns_sync.write_json(p,obj)

class UpgradeBusy(ValueError):
    pass

def maintenance_gate():
    """Hold a shared gate against an upgrade waiting for or holding DNS access."""
    fd=os.open(str(ROOT/'dashboard-upgrade.lock'),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    gate=os.fdopen(fd,'a')
    try:fcntl.flock(gate,fcntl.LOCK_SH|fcntl.LOCK_NB)
    except BlockingIOError:
        gate.close();raise UpgradeBusy('An upgrade is waiting or running; retry when it completes')
    except Exception:
        gate.close();raise
    return gate

class Server(ThreadingHTTPServer):
    daemon_threads=True

    def finish_request(self, request, client_address):
        # TLS handshake in the connection's own thread, 10 s limit: a silent client must not block accept().
        if isinstance(request, ssl.SSLSocket):
            try:
                request.settimeout(10)
                request.do_handshake()
                request.settimeout(None)
            except (OSError, ValueError):
                return
        super().finish_request(request, client_address)

    def __init__(self,addr,handler,cfg,shared=None):
        super().__init__(addr,handler); self.cfg=cfg
        if shared is None:
            self.sessions={};self.attempts={};self.wp_secrets={};self.guard=threading.Lock();self.busy=threading.Lock();self.work=private_dir(ROOT/'transfers');self.job=ROOT/'panel-job.json'
        else:
            for name in ('sessions','attempts','wp_secrets','guard','busy','work','job'):
                setattr(self,name,getattr(shared,name))
    def submit(self,name,fn):
        upgrade_lock=maintenance_gate()
        if not self.busy.acquire(False):upgrade_lock.close();raise ValueError('Another job is running')
        try: atomic(self.job,{'name':name,'state':'running','at':time.time()})
        except Exception: self.busy.release();upgrade_lock.close();raise
        def run():
            try:
                result=fn(); rows=[x for v in result.values() if isinstance(v,list) for x in v] if isinstance(result,dict) else result if isinstance(result,list) else []
                failed=any(isinstance(x,dict) and (x.get('ok') is False or x.get('state') in ('failed','restore_review')) for x in rows)
                pending=any(isinstance(x,dict) and 'pending' in str(x.get('state',x.get('status',''))) for x in rows)
                atomic(self.job,{'name':name,'state':'completed-with-errors' if failed else 'completed-with-warnings' if pending else 'completed','result':result,'at':time.time()})
            except Exception as e: atomic(self.job,{'name':name,'state':'failed','error':(type(e).__name__+': '+str(e))[:400] if type(e).__name__ in ('Blocked','JobError','ValueError') else type(e).__name__,'at':time.time()})
            finally:self.busy.release();upgrade_lock.close()
        threading.Thread(target=run,daemon=True).start()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send(self,code,obj,mime='application/json',cookie=None,location=None):
        content=json.dumps(obj,ensure_ascii=False).encode() if mime=='application/json' else obj.encode() if isinstance(obj,str) else obj
        self.send_response(code);self.send_header('Content-Type',mime+'; charset=utf-8');self.send_header('Content-Length',str(len(content)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        if cookie:self.send_header('Set-Cookie',cookie)
        if location:self.send_header('Location',location)
        self.end_headers();self.wfile.write(content)
    def host_ok(self):
        host=self.headers.get('Host','').lower();return host in self.server.cfg['hosts']
    def origin_ok(self): return self.headers.get('Origin')=='https://'+self.headers.get('Host','')
    def session(self):
        try:
            c=SimpleCookie();c.load(self.headers.get('Cookie',''));token=c['agfodm'].value
        except (KeyError,ValueError):return None
        with self.server.guard:
            s=self.server.sessions.get(token)
            if s and s['expiry']>time.time() and s['ip']==self.client_address[0]:return s
        return None
    def login(self,data):
        ip=self.client_address[0]; now=time.time();cfg=self.server.cfg
        with self.server.guard:
            failures=[t for t in self.server.attempts.get(ip,[]) if now-t<900]
            if len(failures)>=5: return self.send(429,{'error':'Too many attempts; retry in 15 minutes'})
            if not hmac.compare_digest(password_hash(str(data.get('password',''))[:512],cfg['salt']),cfg['password_hash']):
                self.server.attempts[ip]=failures+[now];return self.send(401,{'error':'Invalid password'})
            self.server.attempts.pop(ip,None);expired=[k for k,v in self.server.sessions.items() if v['expiry']<=now]
            for k in expired: self.server.sessions.pop(k,None)
            token=secrets.token_urlsafe(32);self.server.sessions[token]={'expiry':now+28800,'ip':ip,'csrf':secrets.token_urlsafe(32)}
        self.send(200,{'ok':True},cookie='agfodm='+token+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=28800')
    def token_login(self,values):
        ip=self.client_address[0];now=time.time()
        with self.server.guard:
            failures=[t for t in self.server.attempts.get(ip,[]) if now-t<900]
            if len(failures)>=5:return self.send(429,{'error':'Too many attempts; retry in 15 minutes'})
            if len(values)!=1 or not token_auth.valid_token(self.server.cfg,values[0]):
                self.server.attempts[ip]=failures+[now]
                return self.send(401,{'error':'Invalid or disabled login token'})
            self.server.attempts.pop(ip,None)
            for key in [k for k,v in self.server.sessions.items() if v['expiry']<=now]:self.server.sessions.pop(key,None)
            key=secrets.token_urlsafe(32)
            self.server.sessions[key]={'expiry':now+28800,'ip':ip,'csrf':secrets.token_urlsafe(32)}
        # The bearer never appears in the response body, logs or redirect target.
        # Lax permits the top-level clean redirect when CyberPanel was opened
        # through another hostname/IP. All writes still require Origin + CSRF.
        return self.send(303,'','text/plain',cookie='agfodm='+key+'; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=28800',location='/')
    def permitted(self):
        if not self.host_ok():return False
        allowed=self.server.cfg.get('allow_ips',[])
        return not allowed or any(ipaddress.ip_address(self.client_address[0]) in ipaddress.ip_network(x,strict=False) for x in allowed)
    def do_GET(self):
        if urlsplit(self.path).path=='/health' and self.host_ok() and self.client_address[0] in (self.server.cfg.get('bind'),self.server.cfg.get('tail_bind'),'127.0.0.1'):return self.send(200,{'ok':True})
        if not self.permitted():return self.send(403,{'error':'Host/IP rejected'})
        s=self.session(); path=urlsplit(self.path).path
        if path=='/':
            params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
            if 'token' in params or 't' in params:return self.token_login(params.get('token',[])+params.get('t',[]))
        if path=='/health':return self.send(200,{'ok':True})
        if path=='/':return self.send(200,(APP/'panel.html').read_text().replace('__CSRF__',s['csrf']).replace('__VERSION__',(APP/'VERSION').read_text().strip()) if s else (APP/'login.html').read_text(),'text/html')
        if not s:return self.send(401,{'error':'Login required'})
        try:
            if path=='/inventory':return self.send(200,ops.both())
            if path=='/access':return self.send(200,{'public_url':self.server.cfg.get('public_url'),'tailscale_url':self.server.cfg.get('tailscale_url'),'version':(APP/'VERSION').read_text().strip(),'dns_interval_minutes':15,'token_login':self.server.cfg.get('auth',{}).get('token_login',False)})
            if path=='/dns/status':
                job=dns_jobs.current(ROOT)
                p=ROOT/'dns-status.json';report=json.loads(p.read_text()) if p.exists() else {'rows':[],'message':'No report yet'}
                return self.send(200,dict(report,job=job))
            if path=='/mail/status':return self.send(200,mail_jobs.status(ROOT))
            if path=='/jobs':
                p=self.server.job;d=json.loads(p.read_text()) if p.exists() else {};d['busy']=self.server.busy.locked();d['dns_jobs']=dns_jobs.history(ROOT);d['mail_jobs']=mail_jobs.history(ROOT);return self.send(200,d)
            if path=='/transfer/status':
                b=Batch(self.server.work)
                try:return self.send(200,{'rows':b.status(),'busy':self.server.busy.locked()})
                finally:b.db.close()
            return self.send(404,{'error':'Not found'})
        except (dns_jobs.JobError,mail_jobs.JobError) as e:return self.send(500,{'error':str(e)[:400]})
        except Exception as e:return self.send(500,{'error':type(e).__name__})
    def do_POST(self):
        if not self.permitted() or not self.origin_ok() or self.headers.get('Content-Type')!='application/json':return self.send(403,{'error':'Request rejected'})
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=200000:raise ValueError('Invalid request size')
            self.connection.settimeout(15);data=json.loads(self.rfile.read(n));path=urlsplit(self.path).path
            if not isinstance(data,dict):raise ValueError('Object required')
            if path=='/login':return self.login(data)
            s=self.session()
            if not s or not hmac.compare_digest(self.headers.get('X-CSRF-Token',''),s['csrf']):return self.send(403,{'error':'Login or CSRF required'})
            if path=='/plan':return self.send(200,batch(data))
            if path=='/bulk/plan':return self.send(200,bulk_parse(data['csv']))
            if path=='/mail/plan':
                with maintenance_gate():plans=mail_jobs.preview(data,ROOT)
                expiry=time.time()+900;response=[]
                with self.server.guard:
                    saved={key:value for key,value in s.get('mail_reviews',{}).items() if value['expiry']>time.time()}
                    if len(saved)+len(plans)>100:raise ValueError('Çok fazla bekleyen mail planı var')
                    for plan in plans:
                        review_id=secrets.token_urlsafe(24)
                        saved[review_id]={'plan':plan,'expiry':expiry}
                        visible={key:value for key,value in plan.items() if not key.startswith('_') and key not in ('snapshot','state','config','settings','remote_plan','dns_plan','local_plan')}
                        response.append(dict(visible,review_id=review_id,expires_at=expiry))
                    s['mail_reviews']=saved
                return self.send(200,{'plans':response})
            if path=='/mail/apply':
                if data.get('confirm')!='APPLY-MAIL-TEMPLATE':raise ValueError('Gösterilen mail planı için açık onay gerekir')
                request_id=data.get('request_id') or secrets.token_urlsafe(24)
                if not isinstance(request_id,str) or not mail_jobs.REQUEST_ID.fullmatch(request_id):raise ValueError('Mail istek kimliği geçersiz')
                ids=data.get('reviews')
                if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(not isinstance(key,str) for key in ids) or len(set(ids))!=len(ids):raise ValueError('Mail planı seçimleri geçersiz')
                with self.server.guard:
                    requests={key:value for key,value in s.get('mail_requests',{}).items() if value['expiry']>time.time()}
                    s['mail_requests']=requests
                    replay=requests.get(request_id)
                    if replay:
                        if replay['reviews']!=ids:raise ValueError('İstek kimliği başka bir mail planına ait')
                        if not replay.get('jobs'):raise ValueError('Mail isteği işleniyor; durumu yenileyin')
                        return self.send(202,{'accepted':True,'jobs':[mail_jobs.get(job_id,ROOT) for job_id in replay['jobs']]})
                    saved=s.get('mail_reviews',{});reviews=[saved.get(key) for key in ids]
                    if any(not review or review['expiry']<=time.time() for review in reviews):raise ValueError('Mail planının süresi doldu; yeniden planlayın')
                    if any(review.get('pending') for review in reviews):raise ValueError('Mail planı zaten kuyruğa gönderiliyor; durumu yenileyin')
                    for review in reviews:review['pending']=request_id
                    requests[request_id]={'reviews':ids,'jobs':[],'expiry':time.time()+28800}
                    plans=[review['plan'] for review in reviews]
                try:
                    with maintenance_gate():jobs=mail_jobs.submit(plans,ROOT,request_id=request_id)
                except Exception:
                    with self.server.guard:
                        s.get('mail_requests',{}).pop(request_id,None)
                        for review in reviews:review.pop('pending',None)
                    raise
                with self.server.guard:
                    s['mail_requests'][request_id]['jobs']=[job['job_id'] for job in jobs]
                    for key in ids:s.get('mail_reviews',{}).pop(key,None)
                return self.send(202,{'accepted':True,'jobs':jobs})
            if path in ('/mail/resume','/mail/rollback','/mail/abandon'):
                action=path.rsplit('/',1)[1]
                expected={'resume':'RESUME-MAIL-TEMPLATE','rollback':'ROLLBACK-MAIL-TEMPLATE','abandon':'ABANDON-MAIL-TEMPLATE'}[action]
                if data.get('confirm')!=expected:raise ValueError('Mail kurtarma işlemi için açık onay gerekir')
                with maintenance_gate():job=getattr(mail_jobs,action)(data.get('job_id'),ROOT)
                return self.send(202 if action!='abandon' else 200,{'accepted':True,'job':job})
            if path=='/mail/accounts':
                server=data.get('server','netcup')
                if server not in ('netcup','hetzner'):raise ValueError('Sunucu seçimi geçersiz')
                request={k:data.get(k) for k in ('op','domain','email','password','confirm','target','keep') if data.get(k) is not None}
                with maintenance_gate():
                    if request.get('op') in ('sent-copies','sent-copy'):
                        import sent_copy
                        return self.send(200,sent_copy.run(request))
                    if server=='hetzner':
                        import mail_remote
                        return self.send(200,mail_remote.call('mailbox',request,root=ROOT))
                    import mailboxes
                    if request.get('op') in ('list','all','routes','webmail','webmail-purelymail'):return self.send(200,mailboxes.run(request))
                    try:
                        with mail_jobs._lock(ROOT/'mail-signer.lock',fcntl.LOCK_EX|fcntl.LOCK_NB):
                            return self.send(200,mailboxes.run(request))
                    except BlockingIOError:raise ValueError('Bir mail işi sürüyor; biraz sonra yeniden deneyin')
            if path=='/mail/credentials':
                if data.get('confirm')!='SHOW-MAIL-CREDENTIAL':raise ValueError('Hesap şifresini göstermek için açık istek gerekir')
                return self.send(200,mail_jobs.credentials(data.get('job_id'),ROOT))
            if path=='/mail/settings':
                server=data.get('server','netcup')
                if server not in ('netcup','hetzner'):raise ValueError('Mail ayarları için sunucu seçimi geçersiz')
                try:
                    with contextlib.ExitStack() as locks:
                        locks.enter_context(maintenance_gate())
                        for name in ('mail-worker.lock','dns.lock','mail-signer.lock'):
                            locks.enter_context(mail_jobs._lock(ROOT/name,fcntl.LOCK_EX|fcntl.LOCK_NB))
                        result=mail_jobs._engine().save_settings(data.get('settings'),root=ROOT,server=server)
                except BlockingIOError:raise mail_jobs.JobError('Çalışan iş bitmeden mail ayarları değiştirilemez')
                except Exception as exc:
                    if isinstance(exc,getattr(mail_jobs._engine(),'MailError',())):raise mail_jobs.JobError(mail_jobs._safe_error(exc)) from exc
                    raise
                return self.send(200,{'server':server,'settings':result})
            if path=='/dns/no-mail/plan':
                review=mail_dns.preview(data['domain']);review_id=secrets.token_urlsafe(24);expiry=time.time()+900
                with self.server.guard:
                    saved={k:v for k,v in s.get('dns_reviews',{}).items() if v['expiry']>time.time()}
                    if len(saved)>=100:raise ValueError('Too many pending DNS reviews')
                    saved[review_id]={'domain':review['domain'],'fingerprint':review['fingerprint'],'expiry':expiry}
                    s['dns_reviews']=saved
                return self.send(200,dict(review,review_id=review_id,expires_at=expiry))
            if path=='/dns/no-mail/apply':
                if data.get('confirm')!='APPLY-NO-MAIL':raise ValueError('Explicit no-mail DNS approval required')
                ids=data.get('reviews');names=data.get('domains')
                if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(not isinstance(k,str) for k in ids) or len(set(ids))!=len(ids):raise ValueError('Invalid DNS reviews')
                with self.server.guard:
                    saved=s.get('dns_reviews',{});reviews=[saved.get(k) for k in ids]
                    if any(not r or r['expiry']<=time.time() for r in reviews):raise ValueError('DNS review expired; show the DNS difference again')
                    if names!=[r['domain'] for r in reviews] or len(set(names))!=len(names):raise ValueError('DNS review domains do not match')
                def execute_mail():
                    with self.server.guard:
                        for key in ids:s.get('dns_reviews',{}).pop(key,None)
                    results=[]
                    for index,review in enumerate(reviews):
                        try:result=mail_dns.apply(review['domain'],review['fingerprint'],'APPLY-NO-MAIL')
                        except (ValueError,dns_sync.Blocked) as exc:result={'domain':review['domain'],'ok':False,'error':str(exc)[:300]}
                        results.append(result)
                        if result.get('ok') is False:
                            results.extend({'domain':r['domain'],'ok':False,'state':'not-run','error':'Previous DNS operation needs review'} for r in reviews[index+1:]);break
                    return results
                self.server.submit('Mail yok DNS',execute_mail);return self.send(202,{'accepted':True})
            if path=='/apply':
                if data.get('confirm') not in ('APPLY-WEB','APPLY-WEB-ONLY'):raise ValueError('Explicit approval required')
                web_only=data['confirm']=='APPLY-WEB-ONLY'
                items=data['items'];groups={r:[i for i in items if i.get('host')==r] for r in ('netcup','hetzner')}
                if not items or len(items)>100 or sum(map(len,groups.values()))!=len(items):raise ValueError('Invalid batch')
                for r,v in groups.items():
                    if v:groups[r]=ops.validated(v,r,web_only=web_only)
                action='apply-web-only' if web_only else 'apply'
                def execute():
                    local=ops.local_role()
                    out={r:(ops.dispatch(action,r,v) if r==local else ops.remote(action,v)) for r,v in groups.items() if v}
                    nomail={i['domain'] for i in groups.get('hetzner',[]) if i.get('mail_profile')=='no-mail'}
                    for row in out.get('hetzner',[]):
                        if isinstance(row,dict) and row.get('ok') and (row.get('dns_setup') or {}).get('status')=='hosting-only':
                            try:row['dns_setup']=ops.hetzner_new_zone(row['domain'],row['domain'] in nomail)
                            except Exception as e:row['dns_setup']={'status':'dns-failed','error':str(e)[:300] if isinstance(e,(web_executor.Blocked,dns_sync.Blocked)) else type(e).__name__}
                    if any((r.get('dns_setup') or {}).get('status')=='netcup-primary-hetzner-secondary' for r in out.get('hetzner',[]) if isinstance(r,dict)):
                        try:dns_jobs.submit(ROOT)
                        except dns_jobs.JobError:pass
                    return out
                self.server.submit('Web operations',execute);return self.send(202,{'accepted':True})
            if path=='/adopt/plan':
                if ops.local_role()!='netcup':raise ValueError('Netcup panelinden çalışır')
                return self.send(200,dns_adopt.preview(str(data.get('domain','')),str(data.get('bind',''))[:150000]))
            if path=='/adopt/apply':
                if data.get('confirm')!='ADOPT':raise ValueError('Explicit approval required')
                name=str(data.get('domain',''));rows=data.get('rows')
                if not isinstance(rows,list) or not 1<=len(rows)<=500:raise ValueError('Kayıt listesi geçersiz')
                def execute():
                    cfg=ops.config();primary=dns_sync.tail_ip()
                    peer=dns_sync.ssh(cfg['peer'],cfg['key'],'identity')
                    if peer.get('role')!='hetzner':raise dns_sync.Blocked('ns2 kimliği doğrulanamadı')
                    created=dns_adopt.create_primary(name,rows,peer['tail'])
                    try:sec=ops.remote('adopt-secondary',{'domain':created['domain'],'primary':primary})
                    except Exception:
                        dns_sync.call(['pdnsutil','delete-zone',created['domain']],timeout=30);raise
                    record=dict(created,secondary_backup=sec.get('backup',''),at=time.time())
                    folder=ROOT/'adopt';folder.mkdir(mode=0o700,exist_ok=True);atomic(folder/(created['domain']+'.json'),record)
                    try:job=dns_jobs.submit(ROOT)
                    except dns_jobs.JobError:job={}
                    return {'rows':[dict(record,ok=True,sync_job=job.get('job_id'))]}
                self.server.submit('AGFO DNS\'e al',execute);return self.send(202,{'accepted':True})
            if path=='/adopt/verify':
                rows=data.get('rows');old=str(data.get('old_ns',''))
                if not isinstance(rows,list) or not re.fullmatch(r'[a-z0-9.-]{3,253}',old):raise ValueError('Geçersiz istek')
                return self.send(200,dns_adopt.compare(str(data.get('domain','')),rows,old,{'ns1':'ns1.agfocert.net','ns2':'ns2.agfocert.net'}))
            if path=='/delete/plan':
                host=data.get('host')
                if host not in ('netcup','hetzner'):raise ValueError('Sunucu seçin')
                payload={'domain':str(data.get('domain','')),'protected':ops.protected_extra()}
                local=ops.local_role()
                r=ops.dispatch('del-preview',host,payload) if host==local else ops.remote('del-preview',payload)
                try:z=dns_sync.zones().get(r['domain'])
                except Exception:z=None
                r['netcup_zone']=z['kind'] if z else None
                return self.send(200,r)
            if path=='/delete/apply':
                host=data.get('host');kind=data.get('action')
                if host not in ('netcup','hetzner') or kind not in ('deactivate','reactivate','delete'):raise ValueError('Geçersiz istek')
                if kind=='delete' and data.get('confirm_word')!='SİL':raise ValueError('Kalıcı silme için SİL yazın')
                payload={'domain':str(data.get('domain','')),'confirm':str(data.get('confirm','')),'protected':ops.protected_extra()}
                zones=bool(data.get('zones')) and kind=='delete'
                def execute():
                    local=ops.local_role();action='del-'+kind
                    try:r=ops.dispatch(action,host,payload) if host==local else ops.remote(action,payload)
                    except web_executor.Blocked as e:return {'rows':[{'domain':payload['domain'],'ok':False,'error':str(e)[:300]}]}
                    if zones and r.get('ok'):
                        try:
                            if host=='hetzner':r['ns2']=ops.remote('zone-remove-secondary',{'domain':r['domain'],'primary':dns_sync.tail_ip()})
                            r['ns1']=dns_adopt.remove_primary(r['domain'])
                        except Exception as e:r['zone_error']=str(e)[:300] if isinstance(e,(dns_sync.Blocked,web_executor.Blocked)) else type(e).__name__
                    return {'rows':[r]}
                self.server.submit('Site '+{'deactivate':'pasifleştirme','reactivate':'geri açma','delete':'silme'}[kind],execute);return self.send(202,{'accepted':True})
            if path=='/wp/plan':
                host=data.get('host')
                if host not in ('netcup','hetzner'):raise ValueError('Sunucu seçin')
                local=ops.local_role()
                payload={'domain':str(data.get('domain',''))}
                return self.send(200,ops.dispatch('wp-preview',host,payload) if host==local else ops.remote('wp-preview',payload))
            if path=='/wp/apply':
                if data.get('confirm')!='WP-INSTALL':raise ValueError('Explicit approval required')
                host=data.get('host')
                if host not in ('netcup','hetzner'):raise ValueError('Sunucu seçin')
                payload={k:data.get(k) for k in ('domain','title','email','locale','fingerprint','archive')}
                server=self.server
                def execute():
                    local=ops.local_role()
                    try:r=ops.dispatch('wp-install',host,payload) if host==local else ops.remote('wp-install',payload)
                    except web_executor.Blocked as e:return {'rows':[{'domain':payload.get('domain'),'ok':False,'error':str(e)[:300]}]}
                    cred=r.pop('credentials',None)
                    if cred:
                        with server.guard:server.wp_secrets[r['domain']]=dict(cred,expiry=time.time()+1800)
                    return {'rows':[r]}
                self.server.submit('WordPress kurulumu',execute);return self.send(202,{'accepted':True})
            if path=='/wp/credentials':
                with self.server.guard:
                    c=self.server.wp_secrets.pop(str(data.get('domain','')),None)
                if not c or c['expiry']<time.time():return self.send(200,{})
                return self.send(200,{'user':c['user'],'password':c['password']})
            if path=='/dns/sync':
                if data.get('confirm')!='SYNC':raise ValueError('Explicit approval required')
                return self.send(202,{'accepted':True,'job':dns_jobs.submit(ROOT)})
            if path=='/transfer/plan':return self.send(200,[{k:v for k,v in r.items() if k!='token'} for r in parse_csv(data['csv'])])
            if path=='/transfer/export':
                if data.get('confirm')!='EXPORT':raise ValueError('Explicit approval required')
                rows=parse_csv(data['csv'])
                def execute():
                    b=Batch(self.server.work)
                    try:b.run(rows);return b.status()
                    finally:b.db.close()
                self.server.submit('Bulk export',execute);return self.send(202,{'accepted':True})
            if path=='/transfer/restore':
                if data.get('confirm')!='RESTORE-NEW-SITES-ALLOW-LOCAL-DNS':raise ValueError('Explicit approval required')
                names=domains(data['domains']);self.server.submit('Restore new Netcup sites',lambda:ops.restore_local(self.server.work,names));return self.send(202,{'accepted':True})
            return self.send(404,{'error':'Not found'})
        except UpgradeBusy as e:return self.send(409,{'error':str(e)})
        except (ValueError,KeyError,TypeError) as e:return self.send(400,{'error':str(e)[:250] if isinstance(e,ValueError) else type(e).__name__})
        except dns_sync.Blocked as e:return self.send(409,{'error':str(e)[:300]})
        except web_executor.Blocked as e:return self.send(409,{'error':str(e)[:300]})
        except dns_jobs.JobError as e:return self.send(500,{'error':str(e)[:300]})
        except mail_jobs.JobError as e:return self.send(409,{'error':str(e)[:400]})
        except mail_template.MailError as e:return self.send(409,{'error':str(e)[:400]})
        except Exception as e:return self.send(500,{'error':type(e).__name__})

def serve(cfg):
    mail_jobs.require_central(ROOT)
    def recover_mail():
        try:mail_jobs.recover(ROOT)
        except (mail_jobs.JobError,OSError,ValueError) as exc:print('Mail kuyruğu denetlenemedi: '+mail_jobs._safe_error(exc),flush=True)
    threading.Thread(target=recover_mail,daemon=True).start()
    import sent_copy
    threading.Thread(target=sent_copy.loop,daemon=True).start()
    try:
        access=menu_integration.sync_mirror(cfg)
        if not access.get('ok'):print('Menu token refresh unavailable: worker or file validation',flush=True)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        print('Menu token refresh unavailable: '+type(exc).__name__,flush=True)
    # Bind the existing public address and, independently, the verified local
    # Tailscale address. Do not open a wildcard listener or relax IP/Host checks.
    cfg=dict(cfg);cfg['hosts']=list(cfg['hosts']);ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2;ctx.load_cert_chain(cfg['cert'],cfg['key'])
    primary=Server((cfg['bind'],cfg['port']),Handler,cfg);primary.socket=ctx.wrap_socket(primary.socket,server_side=True, do_handshake_on_connect=False)
    extra=None;worker=None
    if cfg.get('tailscale_enabled',True):
        try:
            tail=dns_sync.tail_ip()
            local={a['local'] for i in json.loads(dns_sync.call(['ip','-j','-4','addr'])) for a in i.get('addr_info',[])}
            if tail not in local or tail==cfg['bind']:raise ValueError('unexpected local tail address')
            extra=Server((tail,cfg['port']),Handler,cfg,shared=primary);extra.socket=ctx.wrap_socket(extra.socket,server_side=True, do_handshake_on_connect=False)
            cfg['hosts']=sorted(set(cfg['hosts']+[tail+':'+str(cfg['port'])]));cfg['tailscale_url']='https://'+tail+':'+str(cfg['port'])+'/';cfg['tail_bind']=tail
            worker=threading.Thread(target=extra.serve_forever,daemon=True);worker.start()
            print('Tailscale HTTPS listener active (existing certificate and access policy retained)',flush=True)
        except (dns_sync.Blocked,OSError,ValueError,KeyError) as e:
            if extra:extra.server_close();extra=None
            print('Tailscale listener unavailable: '+type(e).__name__,flush=True)
    try:primary.serve_forever()
    finally:
        if extra:
            extra.shutdown();extra.server_close()
        primary.server_close()

def main():
    os.umask(0o077);mail_jobs.require_central(ROOT);cfg=json.loads((ROOT/'panel-config.json').read_text());serve(cfg)
if __name__=='__main__':
    try:main()
    except mail_jobs.JobError as exc:
        print(str(exc),flush=True)
        raise SystemExit(1)
