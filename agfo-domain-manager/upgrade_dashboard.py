#!/usr/bin/env python3
"""Transactional managed upgrade: complete code, auth, menu and DNS schedule."""
import fcntl,hashlib,json,os,shutil,stat,subprocess,tempfile,time
from pathlib import Path
from urllib.parse import urlsplit
import dns_timer,menu_integration,package_archive,token_auth

APP=Path('/opt/agfo-domain-manager')
STATE=Path('/var/lib/agfo/domain-manager')
MANIFEST=Path('/var/lib/agfo/installed/agfo-domain-manager.json')
MENU=Path('/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html')
UNIT='agfo-domain-manager-panel.service'
DNS='agfo-domain-manager-dns.service'
TIMER='agfo-domain-manager-dns.timer'
TIMER_PATH=Path('/etc/systemd/system')/TIMER
VERSION='0.5.0'
ROOT_UID=0
UNSET=object()


def run(*args,timeout=20):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=timeout).stdout.strip()


def active(unit):
    return subprocess.run(['systemctl','is-active','--quiet',unit],timeout=5).returncode==0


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
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_uid not in owners or path.stat().st_mode&0o022)):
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
        if path.is_symlink() or (path.exists() and (not path.is_dir() or path.stat().st_uid!=ROOT_UID or path.stat().st_mode&0o022)):
            raise RuntimeError('Unexpected managed directory: '+str(path))
        if not path.exists():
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


def main():
    if os.geteuid()!=ROOT_UID:raise RuntimeError('Root required')
    source=Path(__file__).resolve().parent
    release,files=package_archive.payload(source)
    if release['version']!=VERSION:raise RuntimeError('Upgrade release mismatch')
    for path in (APP,STATE,MANIFEST):
        if path.is_symlink() or not path.exists() or path.stat().st_uid!=ROOT_UID:raise RuntimeError('Unexpected managed path')
    manifest=json.loads(MANIFEST.read_text());cfg_path=STATE/'panel-config.json';old_cfg=json.loads(cfg_path.read_text())
    role=json.loads((STATE/'config.json').read_text())['role']
    if manifest.get('slug')!='agfo-domain-manager' or manifest.get('server')!='netcup' or role!='netcup' or manifest.get('version') not in ('0.4.0','0.4.1','0.4.2',VERSION) or (APP/'VERSION').read_text().strip()!=manifest['version']:
        raise RuntimeError('Managed Netcup 0.4.x or 0.5.0 required')
    cfg=token_auth.ensure_auth(old_cfg);public=urlsplit(cfg['public_url'])
    if cfg.get('port')!=8825 or public.scheme!='https' or public.port!=8825:raise RuntimeError('Unexpected panel configuration')
    for unit,command in ((UNIT,'/usr/bin/python3 /opt/agfo-domain-manager/panel.py'),(DNS,'/usr/bin/python3 /opt/agfo-domain-manager/dns_sync.py sync')):
        if command not in run('systemctl','show','-p','ExecStart','--value',unit):raise RuntimeError('Unexpected unit: '+unit)
    run('systemctl','is-active','--quiet',UNIT)
    if job_running():raise RuntimeError('Web job running; retry when it finishes')
    menu_plan=menu_integration.prepare_live(MENU,cfg_path,cfg)
    for row in files:
        if row['path'].endswith('.py'):compile((source/row['path']).read_text(),row['path'],'exec')
    backup=Path(tempfile.mkdtemp(prefix='revision-050-',dir=str(STATE)));os.chmod(backup,0o700)
    change=Changes(backup);timer_active=active(TIMER);timer_stopped=False;panel_stopped=False
    mirror=menu_plan['files'].get(str(getattr(menu_integration,'MIRROR_PATH','')))
    if mirror:
        for uid in (mirror.get('uid'),mirror.get('before_uid')):
            if type(uid) is int and uid>=0:change.private_menu_owners.add(uid)
    try:
        if timer_active:run('systemctl','stop',TIMER);timer_stopped=True
        fd=os.open(str(STATE/'dns.lock'),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'a') as lock:
            for _ in range(15):
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:time.sleep(.5)
            else:raise RuntimeError('DNS operation still running; retry after completion')
            if job_running():raise RuntimeError('Web job running; no upgrade applied')
            for name,record in menu_plan['files'].items():
                if digest(Path(name))!=record['before_sha256']:raise RuntimeError('Menu changed after preflight; retry')
            for name,expected in menu_plan.get('observed_hashes',{}).items():
                if digest(Path(name))!=expected:raise RuntimeError('Menu changed after preflight; retry')
            for row in files:change.remember(APP/row['path'])
            for path in [APP/'release.json',cfg_path,MANIFEST,TIMER_PATH,MENU,menu_integration.TAG_PATH]+[Path(n) for n in menu_plan['files']]:change.remember(path)
            try:
                run('systemctl','stop',UNIT);panel_stopped=True
                for row in files:
                    parent=(APP/row['path']).parent
                    if parent!=APP:change.directory(parent)
                    change.write(APP/row['path'],(source/row['path']).read_bytes(),row['mode'])
                change.write(APP/'release.json',(source/'release.json').read_bytes())
                change.write(cfg_path,(json.dumps(cfg,indent=2)+'\n').encode(),0o600)
                change.write(TIMER_PATH,dns_timer.render_timer().encode(),0o644)
                for directory in menu_plan.get('created_directories',[]):change.directory(directory,menu_plan.get('directory_modes',{}).get(str(directory),0o755))
                for name,record in menu_plan['files'].items():
                    change.directory(Path(name).parent)
                    change.write(Path(name),record['text'].encode(),record['mode'],record['uid'],record['gid'],expected=record['before_sha256'])
                run('systemd-analyze','verify',str(TIMER_PATH))
                run('systemctl','daemon-reload');dns_timer.verify_schedule(run=run)
                run('systemctl','start',UNIT);panel_stopped=False
                if not health(cfg['bind']):raise RuntimeError('HTTPS health check failed')
                run('systemctl','is-active','--quiet',UNIT)
                manifest['version']=VERSION;manifest['menu']='/var/lib/agfo/menu.d/agfo-domain-manager.json'
                manifest['files_added']=list(dict.fromkeys(manifest.get('files_added',[])+[str(menu_integration.TAG_PATH),manifest['menu']]+[str(p) for p,old in change.items.items() if old is None and str(p).startswith('/usr/local/CyberCP/')]))
                if mirror:manifest['files_added']=list(dict.fromkeys(manifest['files_added']+[str(menu_integration.MIRROR_PATH)]))
                manifest['directories_added']=list(dict.fromkeys(manifest.get('directories_added',[])+[str(p) for p in change.directories]))
                manifest['dns_interval_minutes']=15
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
            if timer_stopped:run('systemctl','start',TIMER)
    print('AGFO Domain Manager '+VERSION+' installed; panel HTTPS health and effective 15-minute DNS schedule verified.')
    print('Menu administrator/ACL preflight passed; CyberPanel reload queued for 20 seconds. Check menu-status.json for the result.')
    print('Password, existing token, sites, DNS records and transfer state preserved. No-mail DNS is applied only after its separate record-diff approval.')
    print('Package archive SHA256: '+archive['sha256'])
    print('Rollback files: '+str(backup))


if __name__=='__main__':
    os.umask(0o077)
    with open(STATE/'dashboard-upgrade.lock','a') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB);main()
