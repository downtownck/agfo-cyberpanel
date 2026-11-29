#!/usr/bin/env python3
"""Site Pull 1.0.1 batch export and controlled restore. Python 3.8+.
Exports are private, source credentials are never persisted in job state.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from domain_manager import domain, target_url

MAX_BYTES = 512 * 1024 * 1024
MAX_FILES = 1000000
MAX_PACKS = 20000
MAX_CHUNKS = 20000
IDENT = re.compile(r'^[A-Za-z0-9_]{1,64}$')
TOKEN = re.compile(r'^[A-Za-z0-9_-]{16,256}$')
SAFE_CONSTANTS = {'WP_DEBUG','WP_MEMORY_LIMIT','WP_MAX_MEMORY_LIMIT','DISABLE_WP_CRON','WP_POST_REVISIONS','AUTOSAVE_INTERVAL','EMPTY_TRASH_DAYS','WPLANG','FORCE_SSL_ADMIN','WP_CACHE','DISALLOW_FILE_EDIT','WP_AUTO_UPDATE_CORE','MEDIA_TRASH','CONCATENATE_SCRIPTS'}

class TransferError(RuntimeError): pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise TransferError('Redirect refused; use canonical HTTPS source URL')

def private_dir(path):
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o077:
        raise TransferError('Work directory must be private (0700) and owned by this user')
    return path

def atomic_json(path, obj):
    fd, name = tempfile.mkstemp(dir=str(path.parent), prefix='.tmp-')
    try:
        with os.fdopen(fd,'w',encoding='utf8') as f:
            json.dump(obj,f,ensure_ascii=False,indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name): os.unlink(name)

def source_url(url, name):
    url = target_url(url).rstrip('/')
    p = urllib.parse.urlsplit(url)
    if p.scheme != 'https' or p.path not in ('','/') or p.query or p.fragment or p.port not in (None,443):
        raise TransferError('Use canonical HTTPS WordPress URL, without query or fragment')
    if p.hostname not in (name,'www.'+name):
        raise TransferError('Source hostname must match domain; URL changes are not supported')
    return url

def parse_csv(content):
    rows = list(csv.DictReader(io.StringIO(content)))
    if not 1 <= len(rows) <= 100: raise TransferError('Batch must have 1–100 rows')
    out=[]; seen=set()
    for row in rows:
        name=domain(row['domain']); server=row['server'].strip().lower()
        if name in seen or server not in ('netcup','hetzner'): raise TransferError('Duplicate domain or invalid target')
        seen.add(name)
        url=source_url(row['source'].strip(),name)
        token=row.get('token','').strip()
        if not TOKEN.fullmatch(token): raise TransferError('Missing or invalid Site Pull token for '+name)
        out.append({'domain':name,'server':server,'source':url,'token':token})
    return out

def read_rows(path):
    # Credentials input is intentionally a private local file; never include in ZIP or repo.
    p=Path(path)
    if p.is_symlink() or not p.is_file() or p.stat().st_uid != os.geteuid() or p.stat().st_mode & 0o077:
        raise TransferError('CSV containing tokens must be owned by you with mode 0600')
    return parse_csv(p.read_text(encoding='utf-8-sig'))

class Client:
    def __init__(self, row):
        self.url=source_url(row['source'],row['domain'])
        self.token=row['token']
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def fetch(self, route, params=None, file=None, checksum=False):
        q={'rest_route':'/agfo-sp/v1/'+route}; q.update(params or {})
        u=self.url+'/index.php?'+urllib.parse.urlencode(q)
        req=urllib.request.Request(u,headers={'X-AGFO-SP-Token':self.token,'Accept-Encoding':'identity','User-Agent':'AGFO-Domain-Manager/0.2'})
        for attempt in range(3):
            try:
                with self.opener.open(req, timeout=120) as resp:
                    sha=hashlib.sha256(); size=0
                    expected=resp.headers.get('X-AGFO-SP-SHA256','').lower()
                    if checksum and not re.fullmatch('[0-9a-f]{64}',expected): raise TransferError('Missing SHA-256 header')
                    if file is None:
                        data=resp.read(4*1024*1024+1)
                        if len(data)>4*1024*1024: raise TransferError('JSON response too large')
                        return json.loads(data)
                    temp=file.with_suffix(file.suffix+'.part')
                    with open(temp,'wb') as f:
                        while True:
                            data=resp.read(1024*1024)
                            if not data: break
                            size+=len(data)
                            if size>MAX_BYTES: raise TransferError('Response exceeds size limit')
                            sha.update(data); f.write(data)
                        f.flush(); os.fsync(f.fileno())
                    if checksum and sha.hexdigest()!=expected: raise TransferError('SHA-256 mismatch')
                    os.replace(temp,file)
                    return {'next':resp.headers.get('X-AGFO-SP-Next'), 'sha256':sha.hexdigest(), 'size':size}
            except (OSError, ValueError, TransferError) as exc:
                if file is not None:
                    tmp=file.with_suffix(file.suffix+'.part')
                    if tmp.exists(): tmp.unlink()
                if attempt==2: raise TransferError('Site Pull '+route+' failed ('+type(exc).__name__+')') from None
                time.sleep(1+attempt)

def validate_manifest(m, name):
    if not isinstance(m,dict) or m.get('plugin')!='1.0.1' or m.get('multisite') is not False or m.get('zip') is not True:
        raise TransferError('Requires single-site Site Pull 1.0.1 with ZipArchive')
    for k in ('home_url','site_url'): source_url(m[k],name)
    if not re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?',m['wp_version']): raise TransferError('Invalid WP version')
    if not re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:[-+][A-Za-z0-9.~-]+)?',m['php_version']): raise TransferError('Invalid PHP version')
    if not IDENT.fullmatch(m['prefix']): raise TransferError('Invalid table prefix')
    names=[t['name'] for t in m['tables']]
    if not names or len(names)>10000 or len(set(names))!=len(names) or any(not IDENT.fullmatch(t) or not t.startswith(m['prefix']) for t in names):
        raise TransferError('Invalid table manifest')
    for suffix in ('options','users','posts'):
        if m['prefix']+suffix not in names: raise TransferError('Required WordPress table missing')
    return names

def inspect_pack(path):
    names=[]; total=0
    with zipfile.ZipFile(path) as z:
        for entry in z.infolist():
            n=entry.filename; p=PurePosixPath(n); mode=(entry.external_attr>>16)&0xffff
            if ('\\' in n or n.startswith('/') or any(x in ('','..','.') for x in n.rstrip('/').split('/')) or not p.parts or p.parts[0]!='wp-content' or stat.S_IFMT(mode) not in (0,stat.S_IFREG,stat.S_IFDIR) or entry.flag_bits&1):
                raise TransferError('Unsafe ZIP entry')
            if entry.is_dir(): continue
            if len(p.parts)<2: raise TransferError('Invalid ZIP entry')
            total+=entry.file_size; names.append(n)
            if total>MAX_BYTES or len(names)>MAX_FILES: raise TransferError('ZIP unpack limit exceeded')
        if len(names)!=len(set(names)): raise TransferError('Duplicate ZIP members')
        if z.testzip() is not None: raise TransferError('ZIP CRC failure')
    return names,total

def file_sha(path):
    with open(path,'rb') as f:
        h=hashlib.sha256()
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
        return h.hexdigest()

def export(row, folder, client=None):
    """Atomic export: incomplete attempts stay private; no source mutation/cleanup."""
    folder=private_dir(folder); manifest_file=folder/'bundle.json'
    if manifest_file.exists():
        old=json.loads(manifest_file.read_text()); verify_bundle(folder,old)
        if old['domain']!=row['domain'] or old['server']!=row['server'] or old['source']!=row['source']: raise TransferError('Bundle identity mismatch')
        return old
    client=client or Client(row)
    m=client.fetch('manifest'); tables=validate_manifest(m,row['domain'])
    p=client.fetch('files/plan'); packs=p['packs']
    if not re.fullmatch(r'[a-f0-9]{12}',p['plan']) or len(packs)>MAX_PACKS or not 0<=p['files']<=MAX_FILES: raise TransferError('Invalid pack plan')
    result={'domain':row['domain'],'server':row['server'],'source':row['source'],'manifest':m,'packs':[],'tables':{},'created':int(time.time())}
    seen=set()
    for n,pack in enumerate(packs):
        if pack['n']!=n: raise TransferError('Non-sequential pack plan')
        fn='pack-%05d.zip'%n; file=folder/fn
        meta=client.fetch('files/pack',{'plan':p['plan'],'n':n},file,True)
        names,size=inspect_pack(file)
        if len(names)!=pack['files'] or size!=pack['bytes'] or seen.intersection(names): raise TransferError('Source files changed or pack incomplete')
        seen.update(names); result['packs'].append({'file':fn,'sha256':meta['sha256'],'files':len(names),'bytes':size})
    if len(seen)!=p['files']: raise TransferError('File count mismatch')
    for t in tables:
        off=0; chunks=[]
        for n in range(MAX_CHUNKS):
            fn='sql-%s-%05d.sql'%(t,n); file=folder/fn
            meta=client.fetch('db',{'table':t,'offset':off,'limit':1000},file,True)
            chunks.append({'file':fn,'sha256':meta['sha256']})
            nxt=meta['next']
            if nxt=='end': break
            if not nxt or not nxt.isdigit() or int(nxt)<=off: raise TransferError('Invalid SQL continuation')
            off=int(nxt)
        else: raise TransferError('SQL chunk limit exceeded')
        result['tables'][t]=chunks
    # No cleanup call: source cleanup is global for the plugin, not per session.
    verify_bundle(folder,result)
    atomic_json(manifest_file,result)
    return result

def verify_bundle(folder, bundle):
    folder=Path(folder); tables=validate_manifest(bundle['manifest'],domain(bundle['domain']))
    if set(tables)!=set(bundle['tables']): raise TransferError('Bundle table list mismatch')
    names=set()
    for i,pack in enumerate(bundle['packs']):
        if pack['file']!='pack-%05d.zip'%i: raise TransferError('Invalid pack filename')
        path=folder/pack['file']
        if path.is_symlink() or file_sha(path)!=pack['sha256']: raise TransferError('Pack integrity failure')
        entries,size=inspect_pack(path)
        if len(entries)!=pack['files'] or size!=pack['bytes'] or names.intersection(entries): raise TransferError('Pack count failure')
        names.update(entries)
    for t,chunks in bundle['tables'].items():
        if not chunks: raise TransferError('Missing SQL chunks')
        for i,ch in enumerate(chunks):
            if ch['file']!='sql-%s-%05d.sql'%(t,i): raise TransferError('Invalid SQL filename')
            path=folder/ch['file']
            if path.is_symlink() or file_sha(path)!=ch['sha256']: raise TransferError('SQL integrity failure')
    return {'files':len(names),'tables':len(tables),'packs':len(bundle['packs'])}

class Batch:
    def __init__(self, folder):
        self.folder=private_dir(folder)
        self.db=sqlite3.connect(str(self.folder/'jobs.sqlite'))
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS jobs (domain TEXT PRIMARY KEY, server TEXT, source TEXT, state TEXT, result TEXT, updated INTEGER)')
        self.db.commit()
    def set(self,row,state,result):
        self.db.execute('INSERT OR REPLACE INTO jobs VALUES (?,?,?,?,?,?)',(row['domain'],row['server'],row['source'],state,json.dumps(result),int(time.time())))
        self.db.commit()
    def run(self, rows, exporter=export):
        import fcntl
        with open(self.folder/'batch.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            for row in rows:
                existing=self.db.execute('SELECT state,server,source FROM jobs WHERE domain=?',(row['domain'],)).fetchone()
                if existing and (existing[0] in ('restored','restore_running','restore_review') or existing[1:]!=(row['server'],row['source'])):
                    print(row['domain']+': skipped (existing target/restore state)',flush=True); continue
                self.set(row,'running',{})
                try:
                    folder=self.folder/row['domain']; b=exporter(row,folder)
                    info=verify_bundle(folder,b); self.set(row,'exported',info)
                except Exception as exc:
                    # Exception text may contain source secrets. Only an error category is persisted.
                    self.set(row,'failed',{'error':str(exc) if isinstance(exc,TransferError) else type(exc).__name__})
                print(row['domain']+': '+self.db.execute('SELECT state FROM jobs WHERE domain=?',(row['domain'],)).fetchone()[0],flush=True)
    def status(self):
        return [dict(zip(('domain','server','source','state','result','updated'),(a,b,c,d,json.loads(e),f))) for a,b,c,d,e,f in self.db.execute('SELECT * FROM jobs ORDER BY domain')]

if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--work',required=True); sub=p.add_subparsers(dest='action',required=True)
    for act in ('plan','export'):
        a=sub.add_parser(act); a.add_argument('csv');
        if act=='export': a.add_argument('--confirm',required=True)
    sub.add_parser('status'); args=p.parse_args()
    try:
        if args.action=='plan':
            rows=[r for r in read_rows(args.csv) if not args.server or r['server']==args.server]; print(json.dumps([{k:v for k,v in r.items() if k!='token'} for r in rows],indent=2)); sys.exit(0)
        b=Batch(args.work)
        if args.action=='export':
            if args.confirm!='EXPORT': raise TransferError('Explicit --confirm EXPORT required')
            rows=[r for r in read_rows(args.csv) if not args.server or r['server']==args.server]
            if not rows: raise TransferError('No selected rows')
            b.run(rows)
        results=b.status(); print(json.dumps(results,indent=2)); sys.exit(int(any(r['state']!='exported' for r in results)))
    except (TransferError,OSError,ValueError,KeyError) as exc:
        print('ERROR: '+type(exc).__name__,file=sys.stderr); sys.exit(1)
