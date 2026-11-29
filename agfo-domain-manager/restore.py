#!/usr/bin/env python3
"""Restore verified Site Pull bundles on a NEW CyberPanel site only.
Explicit CLI, no automatic DNS cutover or existing website overwrite.
"""
import argparse
import fcntl
import json
import os
import pwd
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from domain_manager import domain
from web_executor import command, cp_result, host_check, owned_paths, vhost_owner, Blocked
from transfer import Batch, private_dir, verify_bundle, TransferError, SAFE_CONSTANTS


def run(argv, timeout=900, data=None, env=None):
    p=subprocess.run(argv,input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,env=env)
    if p.returncode: raise TransferError('Command failed: '+Path(argv[0]).name)
    return p.stdout


def php_literal(v):
    if isinstance(v,bool): return 'true' if v else 'false'
    if isinstance(v,int): return str(v)
    if isinstance(v,str) and not any(ord(c)<32 for c in v): return "'"+v.replace('\\','\\\\').replace("'","\\'")+"'"
    raise TransferError('Unsupported WordPress constant')


def config(m, db, user, password):
    lines=['<?php']
    vals={'DB_NAME':db,'DB_USER':user,'DB_PASSWORD':password,'DB_HOST':'localhost','DB_CHARSET':'utf8mb4','DB_COLLATE':''}
    for k in ('AUTH_KEY','SECURE_AUTH_KEY','LOGGED_IN_KEY','NONCE_KEY','AUTH_SALT','SECURE_AUTH_SALT','LOGGED_IN_SALT','NONCE_SALT'): vals[k]=secrets.token_hex(32)
    vals.update({k:v for k,v in m.get('constants',{}).items() if k in SAFE_CONSTANTS and k not in ('WP_CACHE','WP_DEBUG')})
    vals.update({'WP_DEBUG':False,'WP_CACHE':False})
    for k,v in vals.items(): lines.append("define('%s', %s);"%(k,php_literal(v)))
    lines+=['$table_prefix = '+php_literal(m['prefix'])+';',"if (!defined('ABSPATH')) define('ABSPATH', __DIR__ . '/');", "require_once ABSPATH . 'wp-settings.php';"]
    return ('\n'.join(lines)+'\n').encode()


def restore(folder,bundle,server):
    name=domain(bundle['domain']); m=bundle['manifest']
    if name in ('agfocert.net','agfo.app','ns1.agfocert.net','ns2.agfocert.net'): raise TransferError('Protected domain')
    if bundle['server']!=server: raise TransferError('Wrong target server')
    info=verify_bundle(folder,bundle)
    # Capabilities must be verified on each actual server. No binary download as root.
    wp=shutil.which('wp'); mysql=shutil.which('mysql'); runuser=shutil.which('runuser')
    if not wp or not mysql or not runuser: raise TransferError('WP-CLI, mysql and runuser required')
    wp=Path(wp).resolve()
    if wp.stat().st_uid!=0 or wp.stat().st_mode&0o022: raise TransferError('WP-CLI must be root-owned and not writable by others')
    phpver='.'.join(m['php_version'].split('.')[:2]); php=Path('/usr/local/lsws/lsphp'+phpver.replace('.','')+'/bin/php')
    if not php.is_file() or not os.access(php,os.X_OK): raise TransferError('Source PHP version not installed')
    home=Path('/home')/name; vhost=Path('/usr/local/lsws/conf/vhosts')/name
    if any(p.exists() or p.is_symlink() for p in (home,vhost)): raise TransferError('Existing target site: refusing overwrite')
    if name in [x.strip().rstrip('.') for x in command(['pdnsutil','list-all-zones']).splitlines()]: raise TransferError('Existing local DNS zone: review needed')
    # CP may create a placeholder DNS zone. Caller explicitly approves that side effect.
    cp_result(command(['cyberpanel','createWebsite','--package','Default','--owner','admin','--domainName',name,'--email','admin@'+name,'--php',phpver],900))
    root,vconf=owned_paths(name); uid,gid=vhost_owner(vconf); username=pwd.getpwuid(uid).pw_name
    if root.stat().st_uid!=uid: raise TransferError('Unexpected docroot owner; site retained for inspection')
    if any(p.name not in ('index.html','.well-known') or p.is_symlink() for p in root.iterdir()): raise TransferError('Unexpected content in newly created site')
    prefix=[runuser,'-u',username,'--']; wp_cmd=prefix+[str(php),str(wp),'--path='+str(root)]
    env={'PATH':'/usr/local/bin:/usr/bin:/bin','HTTP_HOST':name,'LANG':'C.UTF-8'}
    if (root/'index.html').exists(): run(prefix+['rm','--',str(root/'index.html')])
    run(wp_cmd+['core','download','--version='+m['wp_version']],env=env)
    run(wp_cmd+['core','verify-checksums','--version='+m['wp_version']],env=env)
    # Stream validated regular files to tar running as the unprivileged site user.
    with tempfile.TemporaryFile() as stream:
        with tarfile.open(fileobj=stream,mode='w') as tar:
            for pack in bundle['packs']:
                with zipfile.ZipFile(folder/pack['file']) as z:
                    for item in z.infolist():
                        if item.is_dir(): continue
                        ti=tarfile.TarInfo(item.filename); ti.size=item.file_size; ti.mode=0o644
                        with z.open(item) as src: tar.addfile(ti,src)
        stream.seek(0)
        result=subprocess.run(prefix+['tar','-xf','-','-C',str(root),'--no-same-owner','--no-same-permissions'],stdin=stream,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=3600)
        if result.returncode: raise TransferError('Content extraction failed; site retained')
    db='dm_'+secrets.token_hex(8); password=secrets.token_hex(24)
    cp_result(command(['cyberpanel','createDatabase','--databaseWebsite',name,'--dbName',db,'--dbUsername',db,'--dbPassword',password],300))
    db_env=dict(env); db_env['MYSQL_PWD']=password
    # binary-mode disables mysql client shell commands in noninteractive mode.
    sql_cmd=prefix+[mysql,'--no-defaults','--binary-mode','--local-infile=0','-u'+db,db]
    run(sql_cmd,data=b'SELECT 1;\n',env=db_env)
    grants=run(sql_cmd+['-N','-e','SHOW GRANTS'],env=db_env).decode().splitlines()
    for grant in grants:
        if not (re.match(r'^GRANT USAGE ON \*\.\* TO ',grant,re.I) or re.match(r'^GRANT [A-Z ,]+ ON `?'+re.escape(db)+r'`?\.\* TO ',grant,re.I)):
            raise TransferError('Database account has unexpected privileges')
        if 'WITH GRANT OPTION' in grant.upper(): raise TransferError('Database account has grant option')
    for table,chunks in bundle['tables'].items():
        for chunk in chunks: run(sql_cmd,data=(folder/chunk['file']).read_bytes(),env=db_env)
    tables=run(sql_cmd+['-N','-e','SHOW TABLES'],env=db_env).decode().splitlines()
    if set(tables)!=set(bundle['tables']): raise TransferError('Imported table list mismatch')
    # Do not retain usable source Site Pull tokens in the restored database.
    run(sql_cmd,data=("DELETE FROM `"+m['prefix']+"options` WHERE option_name='agfo_sp_tokens';\n").encode(),env=db_env)
    content=config(m,db,db,password)
    run(prefix+['tee',str(root/'wp-config.php')],data=content)
    run(prefix+['chmod','600',str(root/'wp-config.php')])
    run(wp_cmd+['core','is-installed','--skip-plugins','--skip-themes'],env=env)
    # Public URL still belongs to source until DNS is separately approved.
    return dict(info,site_created=True,db_tables_verified=len(tables),dns='pending separate cutover',source_token='target Site Pull tokens removed; revoke original source token')


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--work',required=True); p.add_argument('--server',choices=['hetzner','netcup'],required=True); p.add_argument('--server-ip',required=True); p.add_argument('--confirm',required=True); p.add_argument('--domains',nargs='+',required=True); a=p.parse_args()
    if a.confirm!='RESTORE-NEW-SITES-ALLOW-LOCAL-DNS': raise TransferError('Explicit approval required for native site creation and possible placeholder DNS')
    host_check(a.server_ip)
    b=Batch(a.work)
    with open(b.folder/'batch.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for d in a.domains:
            d=domain(d); status={r['domain']:r for r in b.status()}.get(d)
            if not status or status['state']!='exported' or status['server']!=a.server:
                print(d+': skipped (not a verified export for this server)'); continue
            folder=b.folder/d; bundle=json.loads((folder/'bundle.json').read_text())
            if bundle['domain']!=d or bundle['source']!=status['source']: raise TransferError('Bundle identity mismatch')
            b.set(status,'restore_running',{})
            try:
                r=restore(folder,bundle,a.server); b.set(status,'restored',r); print(d+': restored; DNS pending')
            except Exception as exc:
                b.set(status,'restore_review',{'error':type(exc).__name__}); print(d+': restore_review; batch stopped; inspect retained site'); return 1
    return 0

if __name__=='__main__':
    os.umask(0o077)
    try: sys.exit(main())
    except (TransferError,Blocked,OSError,ValueError,subprocess.SubprocessError) as exc:
        print('ERROR: '+type(exc).__name__,file=sys.stderr); sys.exit(1)
