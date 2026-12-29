#!/usr/bin/env python3
"""Transactional managed upgrade: complete code, auth, menu and DNS schedule."""
import contextlib,fcntl,hashlib,json,math,os,shutil,stat,subprocess,tempfile,time
from pathlib import Path
from urllib.parse import urlsplit
import dns_timer,menu_integration,package_archive,token_auth,mail_config,ssh_transport

APP=Path('/opt/agfo-domain-manager')
STATE=Path('/var/lib/agfo/domain-manager')
MANIFEST=Path('/var/lib/agfo/installed/agfo-domain-manager.json')
MENU=Path('/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html')
UNIT='agfo-domain-manager-panel.service'
DNS='agfo-domain-manager-dns.service'
TIMER='agfo-domain-manager-dns.timer'
TIMER_PATH=Path('/etc/systemd/system')/TIMER
DNS_PATH=Path('/etc/systemd/system')/DNS
VERSION='0.8.11'
ROOT_UID=0
UNSET=object()


def run(*args,timeout=20):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=timeout,shell=False).stdout.strip()


def render_service():
    return ('[Unit]\nDescription=AGFO Domain Manager DNS and mail checks\n'
            'After=network-online.target pdns.service tailscaled.service\n'
            'Wants=network-online.target\n[Service]\nType=oneshot\nUser=root\nUMask=0077\n'
            'ExecStart=/usr/bin/python3 /opt/agfo-domain-manager/mail_maintenance.py\n'
            'TimeoutStartSec=20min\nNice=10\nIOSchedulingClass=idle\n')


def active(unit):
    return subprocess.run(['systemctl','is-active','--quiet',unit],timeout=5,shell=False).returncode==0


def require_netcup(root=None):
    if mail_config.server_role(STATE if root is None else root)!='netcup':
        raise RuntimeError('Domain Manager yalnız Netcup sunucusuna kurulur; Hetzner üzerinde değişiklik yapılmadı.')


def health(ip,port=8825):
    for _ in range(8):
        try:
            if json.loads(run('curl','-ksS','--noproxy','*','--max-time','2','https://'+ip+':'+str(port)+'/health'))=={'ok':True}:return True
        except (subprocess.SubprocessError,ValueError):pass
        time.sleep(.5)
    return False


def job_running():
    p=STATE/'panel-job.json'
    return p.exists() and json.loads(p.read_text()).get('state')=='running'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


class Changes:
    def __init__(self,backup):self.backup=backup;self.items={};self.before={};self.written={};self.directories=[];self.private_menu_owners=set()
    def current(self,path):
        owners={ROOT_UID}
        if path==getattr(menu_integration,'MIRROR_PATH',None):owners.update(self.private_menu_owners)
        if path.resolve()!=path.absolute() or path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_uid not in owners or path.stat().st_mode&0o022)):
            raise RuntimeError('Unexpected managed file: '+str(path))
        if path==getattr(menu_integration,'MIRROR_PATH',None) and path.exists() and path.stat().st_mode&0o077:raise RuntimeError('Menu credential file is not private')
        return digest(path)
    def remember(self,path):
        path=Path(path)
        if path in self.items:return
        before=self.current(path)
        old=None
        if path.exists():
            old=self.backup/('file-'+str(len(self.items)));shutil.copy2(path,old)
            os.chown(old,path.stat().st_uid,path.stat().st_gid)
            if digest(old)!=before:raise RuntimeError('Managed file changed during backup: '+str(path))
        self.items[path]=old;self.before[path]=before
    def directory(self,path,mode=0o755):
        path=Path(path)
        if path.resolve()!=path.absolute() or path.is_symlink() or (path.exists() and (not path.is_dir() or path.stat().st_uid!=ROOT_UID or path.stat().st_mode&0o022)):
            raise RuntimeError('Unexpected managed directory: '+str(path))
        if not path.exists():
            if not path.parent.exists():self.directory(path.parent)
            path.mkdir(mode=mode);os.chmod(path,mode);self.directories.append(path)
    def write(self,path,data,mode=None,uid=None,gid=None,expected=UNSET):
        path=Path(path);self.remember(path)
        self.directory(path.parent)
        if expected is UNSET:expected=self.written.get(path,self.before[path])
        info=path.stat() if path.exists() else None
        if mode is None:mode=stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
        if uid is None:uid=info.st_uid if info else ROOT_UID
        if gid is None:gid=info.st_gid if info else os.getegid()
        fd,temp=tempfile.mkstemp(prefix='.agfo-dm-',dir=str(path.parent))
        try:
            with os.fdopen(fd,'wb') as f:
                f.write(data);f.flush();os.fsync(f.fileno());os.fchown(f.fileno(),uid,gid);os.fchmod(f.fileno(),mode)
            if self.current(path)!=expected:raise RuntimeError('Concurrent change prevented write: '+str(path))
            os.replace(temp,path);self.written[path]=digest(path)
        finally:
            if os.path.exists(temp):os.unlink(temp)
    def rollback(self):
        conflicts=[]
        for path,expected in reversed(list(self.written.items())):
            try:current=self.current(path)
            except RuntimeError:conflicts.append(str(path));continue
            if current!=expected:conflicts.append(str(path));continue
            old=self.items[path]
            if old is None:path.unlink()
            else:
                st=old.stat();self.write(path,old.read_bytes(),stat.S_IMODE(st.st_mode),st.st_uid,st.st_gid,expected=expected)
        for path in reversed(self.directories):
            try:path.rmdir()
            except OSError:pass
        if conflicts:raise RuntimeError('Concurrent changes prevented rollback: '+', '.join(conflicts))


def _wait_lock(handle,deadline,state,progress):
    reported=False
    while True:
        try:
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if not reported:
                progress(state,'Waiting for the current '+('panel job' if state=='waiting-web' else 'DNS operation')+' to finish; it will not be interrupted.')
                reported=True
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise RuntimeError('Timed out waiting for '+('panel jobs' if state=='waiting-web' else 'DNS operation')+'; no upgrade changes were made')
            time.sleep(min(.25,remaining))


def main(progress=None,wait_seconds=1500):
    """Wait off-request when called by the durable queue, then upgrade once.

    The same two opened descriptors remain locked through preflight, apply
    and rollback. Release DNS before restarting its timer; keep the dashboard
    gate until restoration finishes. Do not stop a scheduler while waiting or
    treat a lock file's existence as evidence of an active operation.
    """
    if os.geteuid()!=ROOT_UID:raise RuntimeError('Root required')
    require_netcup()
    if type(wait_seconds) not in (int,float) or not math.isfinite(wait_seconds) or not 0<=wait_seconds<=3600:
        raise ValueError('Invalid upgrade wait timeout')
    report=progress if progress is not None else lambda state,message:None
    deadline=time.monotonic()+wait_seconds
    if STATE.is_symlink() or not STATE.is_dir() or STATE.stat().st_uid!=ROOT_UID or STATE.stat().st_mode&0o077:
        raise RuntimeError('Private managed state directory required')
    with contextlib.ExitStack() as stack:
        for name,state in (('dashboard-upgrade.lock','waiting-web'),('dns.lock','waiting-dns')):
            fd=os.open(str(STATE/name),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
            handle=stack.enter_context(os.fdopen(fd,'a'))
            info=os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=ROOT_UID or info.st_mode&0o077:
                raise RuntimeError('Unsafe managed upgrade lock')
            _wait_lock(handle,deadline,state,report)
        report('preflight','Checking the current installation and menu before making changes.')
        return _upgrade_locked(report,release_dns=handle.close)


def _upgrade_locked(progress,release_dns):
    if os.geteuid()!=ROOT_UID:raise RuntimeError('Root required')
    require_netcup()
    source=Path(__file__).resolve().parent
    release,files=package_archive.payload(source)
    if release['version']!=VERSION:raise RuntimeError('Upgrade release mismatch')
    for path in (APP,STATE,MANIFEST):
        if path.is_symlink() or not path.exists() or path.stat().st_uid!=ROOT_UID:raise RuntimeError('Unexpected managed path')
    manifest=json.loads(MANIFEST.read_text());cfg_path=STATE/'panel-config.json';old_cfg=json.loads(cfg_path.read_text())
    role=mail_config.server_role(STATE)
    if manifest.get('slug')!='agfo-domain-manager' or role!='netcup' or manifest.get('server')!=role or manifest.get('version') not in ('0.4.0','0.4.1','0.4.2','0.5.0','0.5.1','0.5.2','0.5.3','0.5.4','0.6.0','0.6.1','0.6.2','0.7.0','0.7.1','0.7.2','0.7.3','0.7.4','0.7.5','0.7.6','0.7.7','0.8.0','0.8.1','0.8.2','0.8.3','0.8.4','0.8.5','0.8.6','0.8.7','0.8.8','0.8.9','0.8.10',VERSION) or (APP/'VERSION').read_text().strip()!=manifest['version']:
        raise RuntimeError('Yönetilen Netcup 0.4.x–0.7.x kurulumu gerekli')
    cfg=token_auth.ensure_auth(old_cfg);public=urlsplit(cfg['public_url'])
    if cfg.get('port')!=8825 or public.scheme!='https' or public.port!=8825:raise RuntimeError('Unexpected panel configuration')
    commands={UNIT:('/usr/bin/python3 /opt/agfo-domain-manager/panel.py',),
              DNS:('/usr/bin/python3 /opt/agfo-domain-manager/dns_sync.py sync',
                   '/usr/bin/python3 /opt/agfo-domain-manager/mail_maintenance.py')}
    for unit,expected in commands.items():
        actual=run('systemctl','show','-p','ExecStart','--value',unit)
        if not any(command in actual for command in expected):raise RuntimeError('Unexpected unit: '+unit)
    run('systemctl','is-active','--quiet',UNIT)
    if job_running():raise RuntimeError('Web job running; retry when it finishes')
    menu_plan=menu_integration.prepare_live(MENU,cfg_path,cfg)
    for row in files:
        if row['path'].endswith('.py'):compile((source/row['path']).read_text(),row['path'],'exec')
    # Verify remote access while the previous panel and timer are still running.
    # Only the guarded transaction below may persist the prepared private config.
    progress('checking-ssh','Hetzner SSH bağlantısı ve sunucu kimliği doğrulanıyor; mevcut panel çalışmaya devam ediyor.')
    transport_before=digest(STATE/'config.json')
    transport_plan=ssh_transport.prepare(root=STATE)
    if digest(STATE/'config.json')!=transport_before:
        raise RuntimeError('SSH yapılandırması ön kontrol sırasında değişti; yükseltme uygulanmadı')
    backup=Path(tempfile.mkdtemp(prefix='revision-062-',dir=str(STATE)));os.chmod(backup,0o700)
    change=Changes(backup);timer_active=active(TIMER);timer_stopped=False;panel_stopped=False
    mirror=menu_plan['files'].get(str(getattr(menu_integration,'MIRROR_PATH','')))
    if mirror:
        for uid in (mirror.get('uid'),mirror.get('before_uid')):
            if type(uid) is int and uid>=0:change.private_menu_owners.add(uid)
    progress('installing','Preflight passed; applying the upgrade transaction.')
    try:
        if digest(STATE/'config.json')!=transport_before:
            raise RuntimeError('SSH yapılandırması ön kontrolden sonra değişti; yükseltme uygulanmadı')
        if timer_active:run('systemctl','stop',TIMER);timer_stopped=True
        if job_running():raise RuntimeError('Web job running; no upgrade applied')
        for name,record in menu_plan['files'].items():
            if digest(Path(name))!=record['before_sha256']:raise RuntimeError('Menu changed after preflight; retry')
        for name,expected in menu_plan.get('observed_hashes',{}).items():
            if digest(Path(name))!=expected:raise RuntimeError('Menu changed after preflight; retry')
        for row in files:change.remember(APP/row['path'])
        for path in [APP/'release.json',cfg_path,MANIFEST,TIMER_PATH,DNS_PATH,MENU,menu_integration.TAG_PATH,STATE/'config.json',STATE/'mail-settings.json',mail_config.SERVER]+[Path(n) for n in menu_plan['files']]:change.remember(path)
        try:
            run('systemctl','stop',UNIT);panel_stopped=True
            for row in files:
                parent=(APP/row['path']).parent
                if parent!=APP:change.directory(parent)
                change.write(APP/row['path'],(source/row['path']).read_bytes(),row['mode'])
            change.write(APP/'release.json',(source/'release.json').read_bytes())
            change.write(cfg_path,(json.dumps(cfg,indent=2)+'\n').encode(),0o600)
            def mail_writer(path,data,mode,exclusive=False):
                if exclusive:change.write(path,data,mode,expected=None)
                else:change.write(path,data,mode)
            ssh_transport.apply_prepared(transport_plan,root=STATE,writer=mail_writer)
            mail_config.initialize(root=STATE,app=APP,writer=mail_writer)
            change.write(DNS_PATH,render_service().encode(),0o644)
            change.write(TIMER_PATH,dns_timer.render_timer().encode(),0o644)
            for directory in menu_plan.get('created_directories',[]):change.directory(directory,menu_plan.get('directory_modes',{}).get(str(directory),0o755))
            for name,record in menu_plan['files'].items():
                change.directory(Path(name).parent)
                change.write(Path(name),record['text'].encode(),record['mode'],record['uid'],record['gid'],expected=record['before_sha256'])
            run('systemd-analyze','verify',str(DNS_PATH),str(TIMER_PATH))
            run('systemctl','daemon-reload');dns_timer.verify_schedule(run=run)
            run('systemctl','start',UNIT);panel_stopped=False
            if not health(cfg['bind']):raise RuntimeError('HTTPS health check failed')
            run('systemctl','is-active','--quiet',UNIT)
            manifest['version']=VERSION;manifest['menu']='/var/lib/agfo/menu.d/agfo-domain-manager.json'
            manifest['files_added']=list(dict.fromkeys(manifest.get('files_added',[])+[str(menu_integration.TAG_PATH),manifest['menu']]+[str(p) for p,old in change.items.items() if old is None and str(p).startswith('/usr/local/CyberCP/')]))
            if mirror:manifest['files_added']=list(dict.fromkeys(manifest['files_added']+[str(menu_integration.MIRROR_PATH)]))
            manifest['directories_added']=list(dict.fromkeys(manifest.get('directories_added',[])+[str(p) for p in change.directories]))
            manifest['dns_interval_minutes']=15
            manifest['mail_interval_minutes']=15
            manifest['units']=list(dict.fromkeys(manifest.get('units',[])+[UNIT,DNS,TIMER]))
            change.write(MANIFEST,(json.dumps(manifest,indent=2)+'\n').encode(),0o600)
            archive=package_archive.retain(source)
            menu_expected={path:change.written.get(path,change.before[path]) for path in (MENU,menu_integration.TAG_PATH)}
            for path,expected in menu_expected.items():
                if change.current(path)!=expected:raise RuntimeError('Menu changed before deferred reload; retry')
            template_before=backup/'menu-before.html';shutil.copy2(change.items[MENU],template_before)
            st=change.items[MENU].stat();os.chown(template_before,st.st_uid,st.st_gid)
            tag_old=change.items[menu_integration.TAG_PATH];tag_before=None
            if tag_old:
                tag_before=backup/'tag-before.py';shutil.copy2(tag_old,tag_before)
                st=tag_old.stat();os.chown(tag_before,st.st_uid,st.st_gid)
            receipt={'template':str(MENU),'template_before':str(template_before),'template_after_sha256':menu_expected[MENU],'tag':str(menu_integration.TAG_PATH),'tag_before':str(tag_before) if tag_before else None,'tag_after_sha256':menu_expected[menu_integration.TAG_PATH],'status':'pending'}
            receipt_path=backup/'menu-reload.json';receipt_path.write_text(json.dumps(receipt,indent=2));os.chmod(receipt_path,0o600)
            change.write(STATE/'menu-status.json',json.dumps({'status':'pending','version':VERSION}).encode(),0o600)
            run('systemd-run','--quiet','--unit=agfo-dm-menu-reload-'+str(time.time_ns()),'--on-active=20s','/usr/bin/python3',str(APP/'menu_reload.py'),str(receipt_path))
        except Exception:
            run('systemctl','stop',UNIT);panel_stopped=True
            try:
                change.rollback()
            finally:
                # A guarded conflict must not leave the panel stopped.
                run('systemctl','daemon-reload');run('systemctl','start',UNIT);panel_stopped=False
            if not health(old_cfg['bind']):raise RuntimeError('Rollback restored files but previous panel health needs review')
            raise
    finally:
        try:
            if panel_stopped:run('systemctl','start',UNIT)
        finally:
            # An elapsed OnBootSec may trigger DNS immediately on timer start.
            # The transaction is finished; keep only the dashboard gate held.
            release_dns()
            if timer_stopped:run('systemctl','start',TIMER)
    print('AGFO Domain Manager '+VERSION+' installed on '+role+'; panel HTTPS health and effective 15-minute DNS/mail schedule verified.')
    print('Menu administrator/ACL preflight passed; CyberPanel reload queued for 20 seconds. Check menu-status.json for the result.')
    print('Password, existing token, sites, DNS records and transfer state preserved. No-mail DNS is applied only after its separate record-diff approval.')
    print('Package archive SHA256: '+archive['sha256'])
    print('Rollback files: '+str(backup))


if __name__=='__main__':
    os.umask(0o077)
    try:
        main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        print('Yükseltme tamamlanamadı: '+str(exc)[:250],flush=True)
        raise SystemExit(1)
