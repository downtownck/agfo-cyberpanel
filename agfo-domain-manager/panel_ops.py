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
    if action in ('adopt-secondary','adopt-restore','zone-remove-secondary'):
        import dns_adopt
        if action=='adopt-secondary': return dns_adopt.to_secondary(data['domain'],data['primary'])
        if action=='zone-remove-secondary': return dns_adopt.remove_secondary(data['domain'],data['primary'])
        return dns_adopt.restore_secondary(data['domain'],data['backup'])
    if action in ('del-preview','del-deactivate','del-reactivate','del-delete'):
        import site_delete
        extra=[str(x) for x in (data.get('protected') or [])][:200]
        if action=='del-preview': return site_delete.preview(data['domain'],extra)
        with open(web.STATE/'lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if action=='del-deactivate': return site_delete.deactivate(data['domain'],extra)
            if action=='del-reactivate': return site_delete.reactivate(data['domain'],extra)
            return site_delete.delete(data['domain'],data.get('confirm'),extra)
    if action in ('wp-preview','wp-install'):
        import wordpress
        name=domain(data['domain'])
        if name in PROTECTED: raise web.Blocked('Korumalı alan adı')
        if action=='wp-preview': return wordpress.preview(name)
        with open(web.STATE/'lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return wordpress.install(dict(data,domain=name))
    raise ValueError('Unknown action')

def remote(action,data=None):
    import ssh_transport
    if local_role()!='netcup':raise web.Blocked('Merkez yalnız Netcup sunucusunda çalışır')
    role='hetzner'
    if action not in ('inventory','apply','apply-web-only','wp-preview','wp-install','adopt-secondary','adopt-restore','zone-remove-secondary','del-preview','del-deactivate','del-reactivate','del-delete'):raise web.Blocked('Uzak işlem geçersiz')
    sources=[(n,(Path(__file__).parent/(n+'.py')).read_text()) for n in ('domain_manager','dns_sync','primary_dns','web_executor','wordpress','dns_adopt','site_delete','panel_ops')]
    code='import sys,types,json,os\nos.umask(0o077)\nfor name,source in '+repr(sources)+':\n m=types.ModuleType(name);sys.modules[name]=m;exec(compile(source,name,"exec"),m.__dict__)\ntry:\n print(json.dumps(m.dispatch('+repr(action)+','+repr(role)+','+repr(data)+')))\nexcept Exception as e:\n print(json.dumps({"__error__":(str(e) if isinstance(e,(RuntimeError,ValueError)) or type(e).__name__=="Blocked" else type(e).__name__)[:300]}))\n'
    try:
        output=ssh_transport.run_python(code,7200 if action in ('apply','apply-web-only','wp-install','del-delete') else 120 if action.startswith('adopt') else 40,root=ROOT)
    except ssh_transport.TransportError as exc:
        raise web.Blocked(str(exc)[:300]) from exc
    except (ValueError,OSError) as exc:
        raise web.Blocked('Hetzner SSH işlemi tamamlanamadı') from exc
    value=json.loads(output)
    if isinstance(value,dict) and '__error__' in value:raise web.Blocked('Hetzner: '+str(value['__error__']))
    return value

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


def protected_extra():
    try: return [str(x) for x in config().get('protected',[])]
    except (OSError,ValueError,TypeError): return []


NO_MAIL_ROWS=[{'owner':'@','type':'MX','content':'0 .'},{'owner':'@','type':'TXT','content':'"v=spf1 -all"'},
              {'owner':'_dmarc','type':'TXT','content':'"v=DMARC1; p=reject; sp=reject; adkim=s; aspf=s"'}]


def hetzner_new_zone(name,no_mail=False):
    """Central: AGFO DNS for a site just created on Hetzner (Netcup primary, Hetzner secondary)."""
    import dns_adopt
    name=domain(name)
    ips=[x for x in dns.call(['dig','+short','+time=3','+tries=2','ns2.agfocert.net','A']).splitlines() if re.fullmatch(r'\d+\.\d+\.\d+\.\d+',x)]
    if len(ips)!=1: raise web.Blocked('Hetzner genel IP adresi tekil bulunamadı')
    rows=[{'owner':'@','type':'A','content':ips[0]},{'owner':'www','type':'CNAME','content':name+'.'}]
    if no_mail: rows+=NO_MAIL_ROWS
    cfg=config();peer=dns.ssh(cfg['peer'],cfg['key'],'identity')
    if peer.get('role')!='hetzner': raise web.Blocked('ns2 kimliği doğrulanamadı')
    created=dns_adopt.create_primary(name,rows,peer['tail'])
    try: sec=remote('adopt-secondary',{'domain':name,'primary':dns.tail_ip()})
    except Exception:
        dns.call(['pdnsutil','delete-zone',name],timeout=30);raise
    return {'status':'netcup-primary-hetzner-secondary','serial':created['serial'],'hetzner_backup':sec.get('backup',''),
            'ns':['ns1.agfocert.net','ns2.agfocert.net'],'mail':'Mail yok' if no_mail else 'yok'}
