#!/usr/bin/env python3
"""Deferred CyberPanel reload with guarded rollback of only this menu edit."""
import datetime
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

STATE=Path('/var/lib/agfo/domain-manager')
TEMPLATE=Path('/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html')
TAG=Path('/usr/local/CyberCP/baseTemplate/templatetags/agfo_dm_menu.py')
MIRROR=Path('/var/lib/agfo/domain-manager-menu/access.json')
ROOT_UID=0
MAX_FILE=8*1024*1024
UNSET=object()


class GuardError(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _directory(path,private=False):
    if path.resolve()!=path:
        raise GuardError('unsafe-directory')
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=ROOT_UID or info.st_mode & (0o077 if private else 0o022):
        raise GuardError('unsafe-directory')


def _read(path,private=False):
    if path.resolve()!=path:
        raise GuardError('unsafe-file')
    fd=os.open(str(path),os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as handle:
        info=os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=ROOT_UID or info.st_mode & (0o077 if private else 0o022) or info.st_size>MAX_FILE:
            raise GuardError('unsafe-file')
        data=handle.read(MAX_FILE+1)
        if len(data)>MAX_FILE:
            raise GuardError('oversize-file')
        return data,info


def _atomic(path,data,info=None,expected=UNSET):
    _directory(path.parent)
    fd,temp=tempfile.mkstemp(prefix='.agfo-dm-menu-',dir=str(path.parent))
    try:
        with os.fdopen(fd,'wb') as handle:
            handle.write(data);handle.flush();os.fsync(handle.fileno())
            os.fchown(handle.fileno(),info.st_uid if info else ROOT_UID,info.st_gid if info else os.getegid())
            os.fchmod(handle.fileno(),stat.S_IMODE(info.st_mode) if info else 0o600)
        if expected is None:
            if path.exists() or path.is_symlink():raise GuardError('concurrent-change')
        elif expected is not UNSET and digest(_read(path)[0])!=expected:
            raise GuardError('concurrent-change')
        if path.is_symlink():raise GuardError('unsafe-file')
        os.replace(temp,str(path))
    finally:
        if os.path.exists(temp):os.unlink(temp)


def _write_json(path,value):
    if path.exists() or path.is_symlink():_read(path,private=True)
    _atomic(path,(json.dumps(value,indent=2,sort_keys=True)+'\n').encode())


def _load(path):
    if not path.is_absolute() or path.name!='menu-reload.json' or path.parent.parent!=STATE or not re.fullmatch(r'revision-[A-Za-z0-9_-]{1,100}',path.parent.name):
        raise GuardError('invalid-receipt-path')
    _directory(STATE,private=True);_directory(path.parent,private=True)
    raw,_=_read(path,private=True)
    receipt=json.loads(raw)
    if not isinstance(receipt,dict) or receipt.get('template')!=str(TEMPLATE) or receipt.get('tag')!=str(TAG):
        raise GuardError('invalid-targets')
    if receipt.get('status') not in ('pending','verified','rolled-back','conflict','failed'):
        raise GuardError('invalid-receipt-status')
    operation=receipt.get('operation','install')
    if operation not in ('install','remove'):raise GuardError('invalid-operation')
    if 'cleanup_package' in receipt and (operation!='remove' or type(receipt['cleanup_package']) is not bool):
        raise GuardError('invalid-cleanup')
    if receipt.get('cleanup_package'):
        if not isinstance(receipt.get('cleanup_init_sha256'),str) or not re.fullmatch(r'[0-9a-f]{64}',receipt['cleanup_init_sha256']):
            raise GuardError('invalid-cleanup')
    mirror_keys={'cleanup_mirror_sha256','cleanup_mirror_uid'}
    if mirror_keys.intersection(receipt):
        if (operation!='remove' or not mirror_keys.issubset(receipt) or
                not isinstance(receipt['cleanup_mirror_sha256'],str) or
                not re.fullmatch(r'[0-9a-f]{64}',receipt['cleanup_mirror_sha256']) or
                type(receipt['cleanup_mirror_uid']) is not int or receipt['cleanup_mirror_uid']<0):
            raise GuardError('invalid-mirror-cleanup')
    for key in ('template_after_sha256','tag_after_sha256'):
        if key=='tag_after_sha256' and operation=='remove' and receipt.get(key) is None:
            continue
        if not isinstance(receipt.get(key),str) or not re.fullmatch(r'[0-9a-f]{64}',receipt[key]):
            raise GuardError('invalid-digest')
    backups={}
    for name in ('template','tag'):
        before=receipt.get(name+'_before')
        if before is None and name=='tag' and operation=='install':
            backups[name]=None;continue
        if not isinstance(before,str):raise GuardError('invalid-backup')
        source=Path(before)
        if source.parent!=path.parent or source.name in ('menu-reload.json','menu-status.json') or source==path:
            raise GuardError('invalid-backup')
        backups[name]=_read(source)
    return receipt,backups


def _run(*argv):
    result=subprocess.run(argv,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                          timeout=40,check=False)
    return result.returncode==0


def _restart(run):
    try:
        return bool(run('systemctl','restart','lscpd')) and bool(run('systemctl','is-active','--quiet','lscpd'))
    except (OSError,subprocess.SubprocessError):
        return False


def _matches(receipt):
    try:
        for name,path in (('template',TEMPLATE),('tag',TAG)):
            expected=receipt[name+'_after_sha256']
            if expected is None:
                if path.exists() or path.is_symlink():return False
            elif digest(_read(path)[0])!=expected:return False
        return True
    except (OSError,GuardError):
        return False


def _cleanup_removed_package(receipt):
    """Remove only manifest-owned auxiliary files after a verified removal."""
    if receipt.get('operation')!='remove' or not receipt.get('cleanup_package'):
        return 'not-requested'
    package=TAG.parent;init=package/'__init__.py';cache=package/'__pycache__'
    try:
        _directory(package)
        if {p.name for p in package.iterdir()}-{'__init__.py','__pycache__'}:
            return 'retained-other-tags'
        if digest(_read(init)[0])!=receipt['cleanup_init_sha256']:
            return 'retained-changed-init'
        cached=[]
        if cache.exists() or cache.is_symlink():
            _directory(cache)
            for path in cache.iterdir():
                if not re.fullmatch(r'(agfo_dm_menu|__init__)\.[A-Za-z0-9_.-]+\.pyc',path.name):
                    return 'retained-other-cache'
                cached.append((path,digest(_read(path)[0])))
        for path,expected in cached:
            if digest(_read(path)[0])!=expected:return 'retained-concurrent-change'
            path.unlink()
        if cache.exists():cache.rmdir()
        if {p.name for p in package.iterdir()}!={'__init__.py'} or digest(_read(init)[0])!=receipt['cleanup_init_sha256']:
            return 'retained-concurrent-change'
        init.unlink();package.rmdir()
        return 'removed-owned-package'
    except (OSError,GuardError):
        return 'retained-concurrent-change'


def _cleanup_removed_mirror(receipt):
    """Only a recorded credential projection, after successful menu removal."""
    if receipt.get('operation')!='remove' or 'cleanup_mirror_sha256' not in receipt:
        return 'not-requested'

    def fingerprint():
        _directory(MIRROR.parent)
        if stat.S_IMODE(MIRROR.parent.stat().st_mode)!=0o711 or MIRROR.resolve()!=MIRROR:
            raise GuardError('unsafe-mirror-path')
        fd=os.open(str(MIRROR),os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as handle:
            info=os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=receipt['cleanup_mirror_uid'] or
                    stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>65536):
                raise GuardError('unexpected-mirror')
            data=handle.read(65537)
            if len(data)>65536:raise GuardError('unexpected-mirror')
            return digest(data)

    try:
        if fingerprint()!=receipt['cleanup_mirror_sha256']:
            return 'retained-changed-mirror'
        # Recheck after validation; never remove a concurrent credential update.
        if fingerprint()!=receipt['cleanup_mirror_sha256']:
            return 'retained-changed-mirror'
        MIRROR.unlink()
        try:MIRROR.parent.rmdir()
        except OSError:return 'removed-mirror-directory-retained'
        return 'removed-owned-mirror'
    except (OSError,GuardError):
        return 'retained-mirror-validation-conflict'


def _finish(path,receipt,status,reason,**extra):
    result={'ok':status=='verified','status':status,'reason':reason,
            'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'revision':path.parent.name}
    result.update(extra)
    receipt.update(status=status,result=result)
    _write_json(path,receipt)
    _write_json(STATE/'menu-status.json',result)
    return result


def process_receipt(path,run=None):
    """Root-only. run(*argv) returns bool; never logs service stderr or secrets."""
    if os.geteuid()!=0:raise GuardError('root-required')
    path=Path(path)
    receipt,backups=_load(path)
    runner=run or _run
    # Serialize our own deferred jobs without taking over other editors' locks.
    lock_path=STATE/'menu-reload.lock'
    fd=os.open(str(lock_path),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'a') as lock:
        info=os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=ROOT_UID or info.st_mode&0o077:
            raise GuardError('unsafe-lock')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # Another invocation may have finished while this process was opening.
        receipt,backups=_load(path)
        if receipt['status']!='pending':
            result=receipt.get('result')
            if not isinstance(result,dict) or result.get('status')!=receipt['status']:
                raise GuardError('invalid-receipt-result')
            return dict(result,already_handled=True)
        if not _matches(receipt):
            return _finish(path,receipt,'conflict','candidate-changed-before-reload',rollback='skipped')
        if _restart(runner):
            if not _matches(receipt):
                return _finish(path,receipt,'conflict','candidate-changed-during-reload',rollback='skipped')
            cleanup=_cleanup_removed_package(receipt)
            mirror_cleanup=_cleanup_removed_mirror(receipt)
            return _finish(path,receipt,'verified','menu-verified',rollback='not-needed',cleanup=cleanup,mirror_cleanup=mirror_cleanup)
        # The tag and the template are coupled. If either changed, restore
        # neither; deleting a tag still referenced by somebody else's edit
        # would make the recovery itself destructive.
        if not _matches(receipt):
            return _finish(path,receipt,'conflict','candidate-changed-before-rollback',rollback='skipped')
        restored=[]
        try:
            for name,target in (('template',TEMPLATE),('tag',TAG)):
                expected=receipt[name+'_after_sha256']
                backup=backups[name]
                if backup is None:
                    if digest(_read(target)[0])!=expected:raise GuardError('concurrent-change')
                    target.unlink()
                else:
                    data,info=backup
                    _atomic(target,data,info=info,expected=expected)
                restored.append(name)
        except (OSError,GuardError):
            return _finish(path,receipt,'failed','guarded-rollback-incomplete',rollback='partial',restored=restored)
        recovered=_restart(runner)
        return _finish(path,receipt,'rolled-back' if recovered else 'failed',
                       'reload-failed-previous-menu-restored' if recovered else 'previous-menu-restored-service-still-failed',
                       rollback='restored',restored=restored,previous_service_active=recovered)


def main():
    if len(sys.argv)!=2:raise SystemExit('Usage: menu_reload.py RECEIPT')
    try:
        result=process_receipt(Path(sys.argv[1]))
    except (OSError,ValueError,GuardError):
        result={'ok':False,'status':'failed','reason':'receipt-or-filesystem-validation-failed',
                'at':datetime.datetime.now(datetime.timezone.utc).isoformat()}
        try:
            _directory(STATE,private=True);_write_json(STATE/'menu-status.json',result)
        except (OSError,ValueError,GuardError):pass
    if result.get('already_handled'):
        print('Menu reload result already recorded: '+str(result.get('status','failed')))
    elif result['ok']:
        print('menu verified')
    else:
        print('Menu reload failed: '+result['reason'],file=sys.stderr)
    return 0 if result['ok'] else 1


if __name__=='__main__':
    os.umask(0o077)
    sys.exit(main())
