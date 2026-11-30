#!/usr/bin/env python3
"""Authenticated HTTPS panel; no arbitrary shell API."""
import fcntl,hashlib,hmac,html,ipaddress,json,os,secrets,ssl,subprocess,threading,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import urlsplit,parse_qs
import panel_ops as ops
import dns_sync
import dns_jobs
import token_auth
import mail_dns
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
    def __init__(self,addr,handler,cfg,shared=None):
        super().__init__(addr,handler); self.cfg=cfg
        if shared is None:
            self.sessions={};self.attempts={};self.guard=threading.Lock();self.busy=threading.Lock();self.work=private_dir(ROOT/'transfers');self.job=ROOT/'panel-job.json'
        else:
            for name in ('sessions','attempts','guard','busy','work','job'):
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
            except Exception as e: atomic(self.job,{'name':name,'state':'failed','error':type(e).__name__,'at':time.time()})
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
        if path=='/':return self.send(200,(APP/'panel.html').read_text().replace('__CSRF__',s['csrf']) if s else (APP/'login.html').read_text(),'text/html')
        if not s:return self.send(401,{'error':'Login required'})
        try:
            if path=='/inventory':return self.send(200,ops.both())
            if path=='/access':return self.send(200,{'public_url':self.server.cfg.get('public_url'),'tailscale_url':self.server.cfg.get('tailscale_url'),'version':(APP/'VERSION').read_text().strip(),'dns_interval_minutes':15,'token_login':self.server.cfg.get('auth',{}).get('token_login',False)})
            if path=='/dns/status':
                job=dns_jobs.current(ROOT)
                p=ROOT/'dns-status.json';report=json.loads(p.read_text()) if p.exists() else {'rows':[],'message':'No report yet'}
                return self.send(200,dict(report,job=job))
            if path=='/jobs':
                p=self.server.job;d=json.loads(p.read_text()) if p.exists() else {};d['busy']=self.server.busy.locked();d['dns_jobs']=dns_jobs.history(ROOT);return self.send(200,d)
            if path=='/transfer/status':
                b=Batch(self.server.work)
                try:return self.send(200,{'rows':b.status(),'busy':self.server.busy.locked()})
                finally:b.db.close()
            return self.send(404,{'error':'Not found'})
        except dns_jobs.JobError as e:return self.send(500,{'error':str(e)[:300]})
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
                def execute():return {r:(ops.dispatch(action,r,v) if r=='netcup' else ops.remote(action,v)) for r,v in groups.items() if v}
                self.server.submit('Web operations',execute);return self.send(202,{'accepted':True})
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
        except dns_jobs.JobError as e:return self.send(500,{'error':str(e)[:300]})
        except Exception as e:return self.send(500,{'error':type(e).__name__})

def serve(cfg):
    try:
        access=menu_integration.sync_mirror(cfg)
        if not access.get('ok'):print('Menu token refresh unavailable: worker or file validation',flush=True)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        print('Menu token refresh unavailable: '+type(exc).__name__,flush=True)
    # Bind the existing public address and, independently, the verified local
    # Tailscale address. Do not open a wildcard listener or relax IP/Host checks.
    cfg=dict(cfg);cfg['hosts']=list(cfg['hosts']);ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2;ctx.load_cert_chain(cfg['cert'],cfg['key'])
    primary=Server((cfg['bind'],cfg['port']),Handler,cfg);primary.socket=ctx.wrap_socket(primary.socket,server_side=True)
    extra=None;worker=None
    if cfg.get('tailscale_enabled',True):
        try:
            tail=dns_sync.tail_ip()
            local={a['local'] for i in json.loads(dns_sync.call(['ip','-j','-4','addr'])) for a in i.get('addr_info',[])}
            if tail not in local or tail==cfg['bind']:raise ValueError('unexpected local tail address')
            extra=Server((tail,cfg['port']),Handler,cfg,shared=primary);extra.socket=ctx.wrap_socket(extra.socket,server_side=True)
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
    os.umask(0o077);cfg=json.loads((ROOT/'panel-config.json').read_text());serve(cfg)
if __name__=='__main__':main()
