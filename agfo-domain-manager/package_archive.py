#!/usr/bin/env python3
"""Reproduce a reviewed release ZIP from its checksummed file manifest."""
import datetime,fcntl,hashlib,json,os,re,stat,tempfile,zipfile
from pathlib import Path,PurePosixPath


def payload(source):
    source=Path(source)
    if source.is_symlink() or not source.is_dir() or (source/'release.json').is_symlink() or not (source/'release.json').is_file():
        raise ValueError('Unsafe release manifest')
    manifest=json.loads((source/'release.json').read_text())
    if not isinstance(manifest,dict) or manifest.get('slug')!='agfo-domain-manager' or not isinstance(manifest.get('version'),str) or not re.fullmatch(r'\d+\.\d+\.\d+',manifest['version']):
        raise ValueError('Invalid release identity')
    datetime.date.fromisoformat(manifest.get('date',''))
    files=manifest.get('files',[])
    if not isinstance(files,list) or not files or len(files)>200:raise ValueError('Invalid release inventory')
    seen=set();out=[]
    for row in files:
        if not isinstance(row,dict) or not isinstance(row.get('path'),str):raise ValueError('Invalid release entry')
        name=row['path'];p=PurePosixPath(name)
        if not name or str(p)!=name or p.is_absolute() or '..' in p.parts or '\\' in name or name in seen or name=='release.json':raise ValueError('Invalid release path')
        target=source/name
        if not target.is_file() or target.is_symlink() or any((source/Path(*p.parts[:i])).is_symlink() for i in range(1,len(p.parts))):raise ValueError('Unsafe release source')
        if row.get('mode') not in (0o644,0o755):raise ValueError('Invalid release mode')
        if hashlib.sha256(target.read_bytes()).hexdigest()!=row['sha256']:raise ValueError('Release checksum mismatch: '+name)
        seen.add(name);out.append(row)
    if not {'install.sh','uninstall.sh','VERSION','panel.py','dns_sync.py'}.issubset(seen):raise ValueError('Incomplete release')
    if (source/'VERSION').read_text().strip()!=manifest['version']:raise ValueError('Release version mismatch')
    return manifest,sorted(out,key=lambda x:x['path'])


def _directory(path):
    path=Path(path)
    if path.is_symlink() or path.resolve()!=path.absolute():raise ValueError('Unsafe package archive directory')
    if path.exists():
        info=path.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o022:
            raise ValueError('Unsafe package archive directory')
    else:
        _directory(path.parent)
        path.mkdir(mode=0o755)


def _file(path):
    if path.is_symlink():raise ValueError('Unsafe package archive file')
    if path.exists():
        info=path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o022:
            raise ValueError('Unsafe package archive file')


def build(source,destination):
    source=Path(source);destination=Path(destination)
    manifest,files=payload(source)
    files=sorted(files+[{'path':'release.json','mode':0o644}],key=lambda x:x['path'])
    _directory(destination.parent);_file(destination)
    fd,temp=tempfile.mkstemp(prefix='.agfo-package-',dir=str(destination.parent));os.close(fd)
    try:
        # ZIP_STORED plus fixed metadata is byte-identical across Python/zlib
        # versions, including a server rebuilding its retained installation ZIP.
        with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_STORED) as archive:
            for row in files:
                entry=zipfile.ZipInfo(row['path'],(2026,1,1,0,0,0));entry.create_system=3
                entry.external_attr=(stat.S_IFREG|row['mode'])<<16;entry.compress_type=zipfile.ZIP_STORED
                data=(source/row['path']).read_bytes()
                if row['path']=='release.json':
                    if json.loads(data)!=manifest:raise ValueError('Release changed while packaging')
                elif hashlib.sha256(data).hexdigest()!=row['sha256']:raise ValueError('Release changed while packaging')
                archive.writestr(entry,data,compress_type=zipfile.ZIP_STORED)
        checksum=hashlib.sha256(Path(temp).read_bytes()).hexdigest()
        if destination.exists():
            if destination.is_symlink() or hashlib.sha256(destination.read_bytes()).hexdigest()!=checksum:raise ValueError('Different ZIP already exists for this version')
        else:os.chmod(temp,0o644);os.replace(temp,destination)
        return {'file':destination.name,'version':manifest['version'],'sha256':checksum,'size':destination.stat().st_size}
    finally:
        if os.path.exists(temp):os.unlink(temp)


def _retain_locked(source,root):
    manifest,_=payload(source);slug=manifest['slug'];version=manifest['version']
    metadata=build(source,root/slug/(slug+'-'+version+'.zip'))
    index=root/'index.json';_file(index);data=json.loads(index.read_text()) if index.exists() else {'tools':{}}
    tool=data.setdefault('tools',{}).setdefault(slug,{'versions':{}})
    tool.setdefault('versions',{})[version]=dict(metadata,file=slug+'/'+metadata['file'],date=manifest['date'])
    tool['latest']=max(tool['versions'],key=lambda v:tuple(map(int,v.split('.'))))
    data['generated_at']=manifest['date']
    fd,temp=tempfile.mkstemp(prefix='.index-',dir=str(root))
    try:
        with os.fdopen(fd,'w') as f:json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno());os.fchmod(f.fileno(),0o644)
        os.replace(temp,index)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    return metadata


def retain(source,root=Path('/var/lib/agfo/packages')):
    root=Path(root);_directory(root)
    lock_path=root/'archive.lock';_file(lock_path)
    fd=os.open(str(lock_path),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Package archive is busy; retry after the current operation')
        return _retain_locked(source,root)


if __name__=='__main__':
    import sys
    if sys.argv[1:]==['retain']:print(json.dumps(retain(Path(__file__).parent)))
    else:raise SystemExit('Usage: package_archive.py retain')
