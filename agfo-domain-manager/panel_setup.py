"""Installer helpers: existing TLS, persistent authentication, guarded menu edit."""
import hashlib,html,ipaddress,json,os,re,secrets,shutil,ssl,stat,subprocess,sys,tempfile,time
from pathlib import Path
from panel import password_hash,atomic
from token_auth import ensure_auth, public_url
import menu_integration
import mail_config
ROOT=Path('/var/lib/agfo/domain-manager'); APP=Path('/opt/agfo-domain-manager')
ROOT_UID=0
MENU=Path('/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html')
START='<!-- agfo-menu:agfo-domain-manager:start -->'; END='<!-- agfo-menu:agfo-domain-manager:end -->'

def tls():
    settings=mail_config.settings(ROOT)
    if settings['role']!='netcup':raise RuntimeError('Panel yalnız Netcup sunucusuna kurulur; bu sunucuda değişiklik yapılmadı.')
    candidates=[('/usr/local/lscp/conf/cert.pem','/usr/local/lscp/conf/key.pem'),('/usr/local/lscp/conf/server.crt','/usr/local/lscp/conf/server.key')]
    for p in Path('/etc/letsencrypt/live').glob('*/fullchain.pem'):candidates.append((str(p),str(p.with_name('privkey.pem'))))
    ips={a['local'] for i in json.loads(subprocess.check_output(['ip','-j','-4','addr'])) for a in i.get('addr_info',[])}
    preferred='agfocert.net'
    detected=settings.get('server_ipv4')
    if detected in ips:ip=detected
    else:
        nameserver='ns1.agfocert.net'
        matches=set(subprocess.check_output(['dig','+short','+time=3','+tries=1',nameserver,'A'],text=True).splitlines())&ips
        if len(matches)!=1:raise RuntimeError('Server IPv4 is not uniquely local')
        ip=next(iter(matches))
    chosen=None
    for cert,key in candidates:
        try:
            c=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);c.load_cert_chain(cert,key); d=ssl._ssl._test_decode_cert(cert)
        except (OSError,ssl.SSLError):continue
        names=[n for k,n in d.get('subjectAltName',()) if k=='DNS' and not n.startswith('*.') and re.fullmatch(r'[A-Za-z0-9.-]+',n)]
        names.sort(key=lambda name:(name.lower()!=preferred,name.lower()))
        for n in names:
            try:
                if ip in subprocess.check_output(['dig','+short','+time=2','+tries=1',n,'A'],text=True,timeout=4).splitlines():return cert,key,n,ip
            except (subprocess.SubprocessError,OSError):pass
        if chosen is None:chosen=(cert,key,ip,ip)
    if chosen:return chosen
    raise RuntimeError('No readable existing TLS certificate/key pair')

def configure():
    p=ROOT/'panel-config.json';old=json.loads(p.read_text()) if p.exists() else {}; cert,key,host,ip=tls();port=8825
    new=not old.get('password_hash');pw=os.environ.get('AGFO_DM_PASSWORD') or (secrets.token_urlsafe(24) if new else '')
    if pw:
        if len(pw)<16:raise ValueError('Password must have at least 16 characters')
        salt=secrets.token_hex(16);old.update(salt=salt,password_hash=password_hash(pw,salt))
    allowed=old.get('allow_ips',[])
    if 'AGFO_DM_ALLOW_IPS' in os.environ:allowed=[str(ipaddress.ip_network(i.strip(),strict=False)) for i in os.environ['AGFO_DM_ALLOW_IPS'].split(',') if i.strip()]
    old.update(cert=cert,key=key,bind=ip,port=port,public_url='https://'+host+':'+str(port)+'/',hosts=sorted({host.lower()+':'+str(port),ip+':'+str(port)}),allow_ips=allowed)
    old=ensure_auth(old)
    atomic(p,old)
    if pw:
        # Private recovery file, never embed in public source or menu.
        fd=os.open(str(ROOT/'panel-initial-password'),os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as f:f.write(pw+'\n')
    print(old['public_url'])

def strip_menu(s):
    return menu_integration.strip_menu(s)


def menu_text(text,url):
    # Compatibility API: URL is validated, but never embedded in the template.
    # The actual URL is obtained from the private config by the guarded tag.
    public_url({'public_url':url,'port':8825})
    return menu_integration.prepare_menu(text)


def _snapshot(paths,prefix='revision-menu-',mirror_owners=()):
    backup=Path(tempfile.mkdtemp(dir=str(ROOT),prefix=prefix));os.chmod(backup,0o700)
    old={}
    for number,path in enumerate(paths):
        path=Path(path)
        owners={ROOT_UID}
        if path==menu_integration.MIRROR_PATH:owners.update(mirror_owners)
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_uid not in owners or path.stat().st_mode&0o022)):
            raise ValueError('Unsafe menu transaction target')
        if path.exists():
            st=path.stat();copy=backup/('file-'+str(number));shutil.copy2(path,copy)
            if (copy.stat().st_uid,copy.stat().st_gid)!=(st.st_uid,st.st_gid):os.chown(copy,st.st_uid,st.st_gid)
            old[str(path)]=str(copy)
        else:old[str(path)]=None
    return backup,old


def _restore(result):
    conflicts=[]
    for name,expected in result.get('after',{}).items():
        path=Path(name)
        if menu_integration.file_hash(path)!=expected:
            conflicts.append(name);continue
        copy=result['before'].get(name)
        if copy is None:
            if path.exists():path.unlink()
        else:
            source=Path(copy);st=source.stat()
            menu_integration.atomic_text(path,source.read_text(),stat.S_IMODE(st.st_mode),st.st_uid,st.st_gid)
    for name in reversed(result.get('directories_added',[])):
        try:Path(name).rmdir()
        except OSError:pass
    if conflicts:raise ValueError('Concurrent menu edits retained; rollback needs review')


def rollback_menu():
    result_path=ROOT/'menu-install-result.json'
    if not result_path.exists():return
    result=json.loads(result_path.read_text())
    unit=result.get('reload_unit')
    if unit:
        if not re.fullmatch(r'agfo-dm-menu-reload-[0-9]+',unit):raise ValueError('Invalid menu reload unit')
        subprocess.run(['systemctl','stop',unit+'.timer'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False,timeout=10)
    _restore(result)
    atomic(ROOT/'menu-status.json',{'status':'rolled-back','reason':'installation-failed'})
    result_path.unlink()


def queue_menu():
    path=ROOT/'menu-install-result.json';result=json.loads(path.read_text())
    receipt=Path(result['receipt'])
    if receipt.parent.parent!=ROOT or not receipt.parent.name.startswith('revision-'):
        raise ValueError('Unexpected menu reload receipt path')
    unit='agfo-dm-menu-reload-'+str(time.time_ns())
    helper=Path(result.get('reload_helper',str(APP/'menu_reload.py')))
    subprocess.run(['systemd-run','--quiet','--unit='+unit,'--on-active=20s',
                    '/usr/bin/python3',str(helper),str(receipt)],check=True,timeout=10,
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    result['reload_unit']=unit;atomic(path,result)
    print('CyberPanel menu reload queued; final result is recorded in menu-status.json.')


def _receipt(backup,before,operation='install',cleanup=None):
    tag=menu_integration.TAG_PATH
    receipt={'template':str(MENU),'template_before':before[str(MENU)],
             'template_after_sha256':menu_integration.file_hash(MENU),
             'tag':str(tag),'tag_before':before.get(str(tag)),
             'tag_after_sha256':menu_integration.file_hash(tag),
             'operation':operation,'status':'pending'}
    if cleanup:receipt.update(cleanup)
    path=backup/'menu-reload.json';atomic(path,receipt)
    return path


def menu(remove=False):
    if not MENU.is_file() or MENU.is_symlink():raise ValueError('Menu template unavailable')
    if remove:return remove_menu()
    cfg_path=ROOT/'panel-config.json';cfg=json.loads(cfg_path.read_text())
    plan=menu_integration.prepare_live(MENU,cfg_path,cfg)
    # Receipt needs both originals even for an idempotent install.
    paths=list(dict.fromkeys(list(plan['files'])+[str(MENU),str(menu_integration.TAG_PATH)]))
    mirror=plan['files'].get(str(menu_integration.MIRROR_PATH))
    mirror_owners={uid for uid in ((mirror or {}).get('uid'),(mirror or {}).get('before_uid')) if type(uid) is int and uid>=0}
    backup,before=_snapshot(paths,mirror_owners=mirror_owners)
    result={'backup_directory':str(backup),'before':before,'after':{},
            'directories_added':plan['created_directories'],
            'files_added':[name for name,old in before.items() if old is None],
            'files_patched':[{'path':str(MENU),'marker':'agfo-menu:agfo-domain-manager'}]}
    try:
        menu_integration.apply_plan(plan)
        if mirror and str(menu_integration.MIRROR_PATH) not in result['files_added']:
            result['files_added'].append(str(menu_integration.MIRROR_PATH))
        result['after']={name:menu_integration.file_hash(Path(name)) for name in paths}
        result['receipt']=str(_receipt(backup,before))
        atomic(ROOT/'menu-install-result.json',result)
        atomic(ROOT/'menu-status.json',{'status':'pending','reason':'awaiting-cyberpanel-reload'})
    except Exception:
        # Track only successful writes; never overwrite an external edit.
        for name,entry in plan['files'].items():
            if menu_integration.file_hash(Path(name))==hashlib.sha256(entry['text'].encode()).hexdigest():
                result['after'][name]=menu_integration.file_hash(Path(name))
        _restore(result);raise
    print('Menu structure, worker access and administrator ACL verified; reload has not run yet.')
    return result


def remove_menu():
    manifest_path=ROOT.parent/'installed/agfo-domain-manager.json'
    manifest=json.loads(manifest_path.read_text())
    if manifest.get('slug')!='agfo-domain-manager':raise ValueError('Unrecognized installation manifest')
    raw=MENU.read_text();new=strip_menu(raw)
    if new==raw and menu_integration.preflight_summary(raw)['own_links']:
        raise ValueError('Unmarked Domain Manager link requires review')
    tag=menu_integration.TAG_PATH
    # An interrupted uninstall can safely resume from its already validated
    # removal receipt. Never treat an unexplained missing tag as success.
    prior_path=ROOT/'menu-install-result.json'
    if not tag.exists() and not tag.is_symlink() and new==raw and prior_path.is_file():
        prior=json.loads(prior_path.read_text());receipt_path=Path(prior.get('receipt',''))
        if receipt_path.parent.parent==ROOT and receipt_path.name=='menu-reload.json' and receipt_path.parent.name.startswith('revision-'):
            receipt=json.loads(receipt_path.read_text())
            if (receipt.get('operation')=='remove' and receipt.get('status') in ('pending','verified') and
                    receipt.get('template_after_sha256')==menu_integration.file_hash(MENU) and
                    receipt.get('tag_after_sha256') is None):
                if receipt['status']=='pending':queue_menu()
                print('Own menu removal already recorded; continuing uninstall.')
                return prior
    if not tag.is_file() or tag.is_symlink() or tag.read_text()!=menu_integration.TAG_SOURCE:
        raise ValueError('Menu tag missing or modified; uninstall unchanged')
    registry=ROOT.parent/'menu.d/agfo-domain-manager.json'
    if registry.exists() and (registry.is_symlink() or json.loads(registry.read_text()).get('slug')!='agfo-domain-manager'):
        raise ValueError('Unrecognized menu registry entry; uninstall unchanged')
    # Compile the exact remaining template before touching live files.
    env=dict(os.environ,DJANGO_SETTINGS_MODULE='CyberCP.settings')
    check=subprocess.run(['/usr/local/CyberCP/bin/python3','-c',
        'import django,sys;django.setup();from django.template import engines;engines["django"].from_string(sys.stdin.read())'],
        input=new,text=True,cwd='/usr/local/CyberCP',env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20)
    if check.returncode:raise ValueError('Remaining CyberPanel template did not compile')
    paths=[MENU,tag]+([registry] if registry.exists() else [])
    init=tag.parent/'__init__.py'
    own_init=(str(init) in manifest.get('files_added',[]) and init.is_file() and not init.is_symlink() and
              init.read_text()=='# Created by AGFO Domain Manager; do not remove if other tags use this package.\n')
    other_tags=[p for p in tag.parent.iterdir() if p.name not in ('__init__.py','agfo_dm_menu.py','__pycache__')]
    mirror=menu_integration.MIRROR_PATH
    cleanup_mirror={}
    if str(mirror) in manifest.get('files_added',[]) and (mirror.exists() or mirror.is_symlink()):
        mirror_uid=menu_integration._mirror_state(mirror)
        cleanup_mirror={'cleanup_mirror_sha256':menu_integration.file_hash(mirror),'cleanup_mirror_uid':mirror_uid}
    backup,before=_snapshot(paths,prefix='revision-remove-')
    helper=backup/'menu_reload.py';shutil.copy2(APP/'menu_reload.py',helper);os.chmod(helper,0o600)
    result={'backup_directory':str(backup),'before':before,'after':{},'directories_added':[],
            'files_added':[],'files_patched':[],'reload_helper':str(helper)}
    try:
        # Reject concurrent edits discovered after compilation and backup.
        if MENU.read_text()!=raw:raise ValueError('Menu changed after removal preflight')
        st=MENU.stat();menu_integration.atomic_text(MENU,new,stat.S_IMODE(st.st_mode),st.st_uid,st.st_gid)
        result['after'][str(MENU)]=menu_integration.file_hash(MENU)
        for path in paths:
            if path==MENU:continue
            source=Path(before[str(path)])
            if menu_integration.file_hash(path)!=menu_integration.file_hash(source):
                raise ValueError('Menu helper changed after removal preflight')
            path.unlink();result['after'][str(path)]=None
        cleanup=dict(cleanup_mirror)
        if own_init and not other_tags:cleanup['cleanup_init_sha256']=menu_integration.file_hash(init)
        if str(tag.parent) in manifest.get('directories_added',[]):cleanup['cleanup_package']=True
        result['receipt']=str(_receipt(backup,before,'remove',cleanup))
        atomic(ROOT/'menu-install-result.json',result)
        atomic(ROOT/'menu-status.json',{'status':'pending','reason':'awaiting-menu-removal-reload'})
        queue_menu()
    except Exception:
        _restore(result);raise
    # Initializer and package cleanup is deferred until reload succeeds. Keeping
    # them here allows the helper to restore the old tag if lscpd fails.
    print('Own menu entry removed; CyberPanel reload queued with guarded rollback.')
    return result

if __name__=='__main__':
    if sys.argv[1]=='configure':configure()
    elif sys.argv[1]=='menu':menu()
    elif sys.argv[1]=='remove-menu':menu(True)
    elif sys.argv[1]=='queue-menu':queue_menu()
    elif sys.argv[1]=='rollback-menu':rollback_menu()
