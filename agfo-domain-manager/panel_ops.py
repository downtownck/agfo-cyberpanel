"""Fixed, validated operations for the authenticated Domain Manager panel."""
import contextlib, fcntl, io, ipaddress, json, os, pwd, re, shlex, shutil, subprocess, sys
from pathlib import Path
import dns_sync as dns
import web_executor as web
from domain_manager import domain, plan

ROOT=Path('/var/lib/agfo/domain-manager')
PROTECTED={'agfo.app','agfocert.net','ns1.agfocert.net','ns2.agfocert.net'}

def config(): return json.loads((ROOT/'config.json').read_text())

def local_role():
    role=config().get('role','netcup')
    if role not in ('netcup','hetzner'):raise web.Blocked('Sunucu rolü doğrulanamadı')
    return role

def managed_mode(name):
    # Only report a park/forward/default label for a verified Domain Manager page.
    # Never guess a mode from a name, a DNS record or a redirect from an unrelated site.
    try:
        sp=web.state_path(name)
        if not sp.is_file() or sp.is_symlink() or sp.stat().st_size>65536:return None
        record=json.loads(sp.read_text())
        if not isinstance(record,dict) or record.get('domain')!=name or record.get('mode') not in ('park','forward','default','site'):return None
        root,_=web.owned_paths(name)
        if any(f.is_file() and f.stat().st_size>262144 for f in root.iterdir() if not f.is_symlink()):return None
        if web.regular_files(root)!=record.get('files'):return None
        return record['mode']
    except (OSError,ValueError,TypeError,web.Blocked):return None


def inventory():
    names={}
    for p in Path('/home').glob('*/public_html'):
        try: n=domain(p.parent.name)
        except ValueError: continue
        if p.is_dir() and not p.is_symlink():
            wp=(p/'wp-config.php').is_file();names[n]={'domain':n,'website':True,'wordpress':wp,'web_mode':None if wp else managed_mode(n)}
    try:local_zones=dns.zones()
    except (dns.Blocked,OSError,ValueError):local_zones={}
    for n,z in local_zones.items():
        names.setdefault(n,{'domain':n,'website':False,'wordpress':False})['dns_type']=z['kind']
    return sorted(names.values(),key=lambda x:x['domain'])

def check_role(role):
    host='ns1.agfocert.net' if role=='netcup' else 'ns2.agfocert.net'
    ips={a['local'] for i in json.loads(dns.call(['ip','-j','-4','addr'])) for a in i.get('addr_info',[])}
    resolved=set(dns.call(['dig','+short','+time=3','+tries=1',host,'A']).splitlines())
    if not ips.intersection(resolved): raise web.Blocked('Server role not verified')

def apply(items,role):
    check_role(role); web.ensure_state(); result=[]
    with open(web.STATE/'lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for i in items:
            try:
                if i['mode']=='ssl':
                    if not (Path('/home')/i['domain']/'public_html').is_dir(): raise web.Blocked('Site not found')
                    name=i['domain']; local={a['local'] for j in json.loads(dns.call(['ip','-j','-4','addr'])) for a in j.get('addr_info',[])}
                    public=set(dns.call(['dig','+short','+time=3','+tries=1',name,'A']).splitlines())
                    if not public or not public.issubset(local): raise web.Blocked('Public A records do not point to target server')
                    web.cp_result(web.command(['cyberpanel','issueSSL','--domainName',name],180))
                    subprocess.run(['curl','-sS','--max-time','15','--noproxy','*','-o','/dev/null','https://'+name+'/'],check=True,timeout=20)
                    result.append({'domain':name,'ok':True,'mode':'ssl'})
                else:
                    web_item=dict(i)
                    if i.get('mail_profile')=='no-mail':
                        if not i.get('_web_only_approved'):raise ValueError('Separate DNS review required')
                        web_item['mail_profile']='preserve'
                        web_item['steps']=[s for s in i['steps'] if s['action']!='no_mail_profile']
                    with contextlib.redirect_stdout(io.StringIO()): r=web.apply_web(web_item,role,True)
                    if i.get('mail_profile')=='no-mail':r['mail_dns']='not-executed-use-dns-review'
                    result.append(r)
            except Exception as e: result.append({'domain':i['domain'],'ok':False,'error':str(e)[:300] if isinstance(e,web.Blocked) else type(e).__name__})
    return result

def validated(items,role,web_only=False):
    if not isinstance(items,list) or not 1<=len(items)<=100: raise ValueError('1-100 domains required')
    out=[]; seen=set()
    for i in items:
        x=plan(i['domain'],i['mode'],i['host'],i.get('forward',''),int(i.get('status',301)),bool(i.get('mail',False)),bool(i.get('ssl',False)),i.get('php','8.4'),i.get('title',''),i.get('body',''),i.get('mail_profile','preserve'))
        if x['mail_profile']=='no-mail':
            if not web_only:raise ValueError('No-mail DNS requires its reviewed DNS apply action; use explicit web-only approval for website files')
            x['_web_only_approved']=True
        if x['host']!=role or x['mode'] not in ('park','site','default','forward','ssl') or x['domain'] in seen or x['domain'] in PROTECTED: raise ValueError('Unsupported action, duplicate, protected domain or wrong host')
        seen.add(x['domain']);out.append(x)
    return out

def dispatch(action,role,data):
    check_role(role)
    if action=='inventory': return inventory()
    if action=='apply': return apply(validated(data,role),role)
    if action=='apply-web-only': return apply(validated(data,role,web_only=True),role)
    raise ValueError('Unknown action')

def remote(action,data=None):
    c=config(); role='netcup' if c.get('role')=='hetzner' else 'hetzner'
    if not c.get('peer') or not c.get('key'):raise web.Blocked('Eş sunucu bağlantısı henüz yapılandırılmadı')
    peer=str(ipaddress.IPv4Address(c['peer'])); key=Path(c['key'])
    if not key.is_file() or key.stat().st_uid!=0 or key.stat().st_mode&0o077: raise web.Blocked('Unsafe SSH key')
    sources=[(n,(Path(__file__).parent/(n+'.py')).read_text()) for n in ('domain_manager','dns_sync','primary_dns','web_executor','panel_ops')]
    code='import sys,types,json,os\nos.umask(0o077)\nfor name,source in '+repr(sources)+':\n m=types.ModuleType(name);sys.modules[name]=m;exec(compile(source,name,"exec"),m.__dict__)\nprint(json.dumps(m.dispatch('+repr(action)+','+repr(role)+','+repr(data)+')))\n'
    argv=['ssh','-i',str(key),'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=7','root@'+peer,'/usr/bin/python3 -B -']
    p=subprocess.run(argv,input=code,text=True,capture_output=True,timeout=7200 if action in ('apply','apply-web-only') else 25)
    if p.returncode: raise web.Blocked(role+' operation failed (SSH exit '+str(p.returncode)+')')
    return json.loads(p.stdout)

def both():
    result={}
    local=local_role()
    for role in ('netcup','hetzner'):
        fn=(lambda role=role:dispatch('inventory',role,None)) if role==local else lambda:remote('inventory')
        try: result[role]={'rows':fn()}
        except Exception as e: result[role]={'rows':[],'error':str(e)[:200] if isinstance(e,web.Blocked) else type(e).__name__}
    external=dict(dns.EXTERNAL_DNS)
    try: external.update(config().get('external_dns',{}))
    except (OSError,ValueError,TypeError): pass
    for server in result.values():
        for row in server['rows']:
            if row['domain'] in external:
                row['dns_authority']='external';row['dns_provider']=external[row['domain']]
    return result

def restore_local(work,names):
    import restore, transfer
    c=config(); check_role('netcup'); b=transfer.Batch(work); results=[]
    try:
        with open(b.folder/'batch.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            for name in names:
                name=domain(name); row={r['domain']:r for r in b.status()}.get(name)
                if not row or row['state']!='exported' or row['server']!='netcup': results.append({'domain':name,'ok':False,'error':'Verified Netcup export required'});continue
                folder=b.folder/name; bundle=json.loads((folder/'bundle.json').read_text())
                if bundle['domain']!=name or bundle['source']!=row['source']: raise ValueError('Bundle identity mismatch')
                b.set(row,'restore_running',{})
                try:
                    r=restore.restore(folder,bundle,'netcup'); b.set(row,'restored',r); results.append({'domain':name,'ok':True})
                except Exception as e:
                    b.set(row,'restore_review',{'error':type(e).__name__}); results.append({'domain':name,'ok':False,'error':type(e).__name__});break
    finally: b.db.close()
    return results
