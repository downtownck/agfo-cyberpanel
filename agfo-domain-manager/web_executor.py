#!/usr/bin/env python3
"""Explicit CLI execution for fresh or previously managed, static websites.

Never changes DNS records or delegation, overwrites an unmanaged site, or deletes a site.
CyberPanel creates fresh website zones; verified AGFO zones on Netcup receive
primary/notification settings while external-authority zones stay untouched.
"""
import argparse
import base64
import datetime
import fcntl
import hashlib
import ipaddress
import json
import os
import pwd
import grp
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from domain_manager import batch, domain, plan, render_page

STATE = Path('/var/lib/agfo/domain-manager')
HOME = Path('/home')
VHOSTS = Path('/usr/local/lsws/conf/vhosts')
SAFE_FILES = {'index.html', 'index.php', '.htaccess'}


class Blocked(RuntimeError):
    pass


def command(argv, timeout=90):
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, check=False, timeout=timeout)
    if p.returncode:
        raise Blocked('Command failed: '+argv[0]+' (exit '+str(p.returncode)+')')
    return p.stdout


def cp_result(output):
    for line in reversed(output.splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict) and 'success' in value:
            if str(value.get('success')) not in ('1', 'True', 'true') or value.get('errorMessage') not in (None, '', 'None'):
                raise Blocked('CyberPanel reported failure')
            return value
    raise Blocked('CyberPanel did not return its expected success JSON')


LSWS = Path('/usr/local/lsws')


def php_binary(php):
    """CyberPanel writes the vhost even when lsphpXY has no lsphp binary; PHP then
    fails with 403. Refuse before anything is created."""
    if not re.fullmatch(r'8\.[0-9]', str(php)):
        raise Blocked('Invalid PHP version')
    if not LSWS.is_dir():
        return ''  # not a LiteSpeed host (test environments)
    binary = LSWS / ('lsphp' + str(php).replace('.', '')) / 'bin' / 'lsphp'
    if not binary.is_file() or not os.access(str(binary), os.X_OK):
        found = sorted(p.parent.parent.name[5:] for p in LSWS.glob('lsphp*/bin/lsphp') if os.access(str(p), os.X_OK))
        raise Blocked('PHP ' + str(php) + ' bu sunucuda çalışır durumda değil' +
                      ('; kurulu: ' + ', '.join(x[0] + '.' + x[1:] for x in found) if found else ''))
    return str(binary)


def create_website(name, server, php):
    """Use the same fresh-zone contract for static sites and Site Pull restores."""
    name = domain(name)
    php_binary(php)
    args = ['cyberpanel', 'createWebsite', '--package', 'Default', '--owner', 'admin',
            '--domainName', name, '--email', 'admin@' + name, '--php', php]

    def create():
        return cp_result(command(args, 900))

    if server == 'netcup':
        import primary_dns
        try:
            return primary_dns.create_site(name, server, create)
        except (primary_dns.Blocked, primary_dns.dns.Blocked) as exc:
            raise Blocked(str(exc)) from exc
    create()
    return {'status': 'hosting-only', 'records_changed': False}


def host_check(ip):
    ip = str(ipaddress.ip_address(ip))
    if os.geteuid() != 0:
        raise Blocked('Run as root in the intended server terminal')
    addresses = json.loads(command(['ip', '-j', 'address', 'show']))
    if not any(x.get('local') == ip for interface in addresses for x in interface.get('addr_info', [])):
        raise Blocked('Server IP mismatch')
    if not shutil.which('cyberpanel') or not shutil.which('pdnsutil') or not shutil.which('curl'):
        raise Blocked('Required server tools missing')
    return ip


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def state_path(name):
    return STATE / 'sites' / (domain(name)+'.json')


def owned_paths(name):
    name = domain(name)
    home = HOME / name
    root = home / 'public_html'
    vdir = VHOSTS / name
    vhost = vdir / 'vhost.conf'
    if any(p.is_symlink() for p in (home, root, vdir, vhost)) or not root.is_dir() or not vhost.is_file():
        raise Blocked('Unexpected site/vhost layout')
    return root, vhost


def vhost_owner(vhost):
    text = vhost.read_text(encoding='utf-8', errors='replace')
    values = []
    for field in ('extUser', 'extGroup'):
        found = re.findall(r'^\s*'+field+r'\s+(\S+)\s*$', text, re.M)
        if len(set(found)) != 1:
            raise Blocked('Vhost owner not uniquely defined')
        values.append(found[0])
    uid, gid = pwd.getpwnam(values[0]).pw_uid, grp.getgrnam(values[1]).gr_gid
    if not uid or not gid:
        raise Blocked('Unsafe root vhost owner')
    return uid, gid


def regular_files(root):
    result = {}
    for p in root.iterdir():
        if p.name == '.well-known' and p.is_dir() and not p.is_symlink():
            continue
        if p.name not in SAFE_FILES or not p.is_file() or p.is_symlink() or p.stat().st_nlink != 1:
            raise Blocked('Unmanaged content: '+p.name)
        result[p.name] = digest(p)
    return result


def files_for(item):
    mode = item['mode']
    if mode == 'forward':
        encoded = base64.b64encode(item['forward'].encode()).decode('ascii')
        return {'index.php': '<?php\nheader("Location: " . base64_decode("'+encoded+'"), true, '+str(item['status'])+');\nexit;\n',
                '.htaccess': 'RewriteEngine On\nRewriteRule ^\\.well-known/acme-challenge/ - [L]\nRewriteCond %{REQUEST_FILENAME} !-f\nRewriteRule ^ index.php [L]\n'}
    if mode in ('park', 'default', 'site'):
        return {'index.html': render_page(item)}
    raise Blocked('Unsupported web mode')


def atomic_write(path, content, uid, gid, mode=0o644):
    fd, temp = tempfile.mkstemp(prefix='.agfo-dm-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            os.fchown(f.fileno(), uid, gid)
            os.fchmod(f.fileno(), mode)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def same_url(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or '/', parts.query, parts.fragment))


def check_http(item):
    name = item['domain']
    # Check local vhost without trusting public DNS or bypassing TLS verification.
    paths = ('/', '/agfo-domain-manager-check') if item['mode'] == 'forward' else ('/',)
    for path in paths:
        result = command(['curl', '-sS', '--max-time', '20', '--noproxy', '*',
                          '--resolve', name+':80:127.0.0.1', '-o', '/dev/null',
                          '-w', '%{http_code}\n%{redirect_url}', 'http://'+name+path], 25).splitlines()
        if item['mode'] == 'forward':
            # curl reports a bare origin with "/" appended (https://x.com -> https://x.com/).
            if result[:1] != [str(item['status'])] or len(result) < 2 or same_url(result[1]) != same_url(item['forward']):
                raise Blocked('Local forwarding verification failed: '+(result[0] if result else 'no response'))
        elif not result or result[0] != '200':
            raise Blocked('Local site did not return HTTP 200')
        else:
            page = command(['curl', '-sS', '--max-time', '20', '--noproxy', '*',
                            '--resolve', name+':80:127.0.0.1', 'http://'+name+'/'], 25)
            if 'AGFO DOMAIN MANAGEMENT' not in page:
                raise Blocked('Local site does not serve the generated page')


def ensure_state():
    for path in (STATE, STATE/'sites', STATE/'backups'):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink() or path.stat().st_uid != 0 or path.stat().st_mode & 0o077:
            raise Blocked('Unsafe state directory')


def apply_web(item, server, allow_local_zone=False):
    name = domain(item['domain'])
    if item.get('mail_profile','preserve')!='preserve': raise Blocked('No-mail DNS requires its separate reviewed apply action')
    if name in ('agfo.app','agfocert.net','ns1.agfocert.net','ns2.agfocert.net'): raise Blocked('Protected infrastructure domain')
    if item['host'] != server or item['mode'] not in ('park','site','forward','default'):
        raise Blocked('Wrong target host or unsupported operation')
    sp = state_path(name)
    home = HOME / name
    vdir = VHOSTS / name
    fresh = not home.exists() and not vdir.exists() and not home.is_symlink() and not vdir.is_symlink()
    backup = Path(tempfile.mkdtemp(prefix=name+'-', dir=str(STATE/'backups')))
    print(name+': backup '+str(backup), flush=True)
    dns_setup = None
    if fresh:
        if not allow_local_zone:
            raise Blocked('Explicit --allow-local-zone required for CyberPanel site creation')
        zones = command(['pdnsutil','list-all-zones']).splitlines()
        if name in [z.strip().rstrip('.') for z in zones]:
            raise Blocked('Existing local DNS zone: cannot create site without a separate DNS plan')
        if sp.exists():
            raise Blocked('Existing management record: manual review required')
        try:
            dns_setup = create_website(name, server, item['php'])
        except Blocked as exc:
            if str(exc).startswith('CyberPanel website was created') and (HOME/name).is_dir() and not sp.exists():
                # Record it so the same plan can be applied again and finish DNS.
                pending = {'domain':name,'host':server,'mode':'created','files':regular_files(owned_paths(name)[0]),
                           'updated_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                           'backup':str(backup),'forward':'','status':0,'dns_pending':server}
                atomic_write(sp, json.dumps(pending,indent=2).encode(), 0, 0, 0o600)
            raise
        print(name+': CyberPanel site created; DNS setup: '+dns_setup['status'], flush=True)
    else:
        if not sp.is_file() or sp.is_symlink():
            raise Blocked('Existing website is not managed; no changes')
        old_state = json.loads(sp.read_text())
        if old_state.get('domain') != name or old_state.get('host') != server:
            raise Blocked('Management record mismatch')
        if old_state.get('dns_pending') and server == 'hetzner':
            dns_setup = {'status': 'hosting-only', 'records_changed': False, 'resumed': True}
        elif old_state.get('dns_pending') == 'netcup' and server == 'netcup':
            import primary_dns
            try:
                dns_setup = primary_dns.resume_site(name, server)
            except (primary_dns.Blocked, primary_dns.dns.Blocked) as exc:
                raise Blocked('DNS setup did not finish: ' + str(exc)) from exc
    root, vhost = owned_paths(name)
    uid, gid = vhost_owner(vhost)
    before = regular_files(root)
    if not fresh and before != old_state.get('files'):
        raise Blocked('Website files changed outside Domain Manager; no changes')
    # Never replace PHP or a custom rewrite file on newly created sites.
    if fresh and any(x != 'index.html' for x in before):
        raise Blocked('Unexpected CyberPanel initial files; site retained for review')
    for filename in before:
        shutil.copy2(root/filename, backup/filename)
    shutil.copy2(vhost, backup/'vhost.conf')
    if sp.is_file():
        shutil.copy2(sp, backup/'state.json')
    desired = files_for(item)
    try:
        for filename, content in desired.items():
            atomic_write(root/filename, content.encode(), uid, gid)
        for filename in set(before)-set(desired):
            (root/filename).unlink()
        check_http(item)
        after = regular_files(root)
        record = {'domain':name,'host':server,'mode':item['mode'],'files':after,
                  'updated_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  'backup':str(backup),'forward':item['forward'],'status':item['status']}
        atomic_write(sp, json.dumps(record,indent=2).encode(), 0, 0, 0o600)
    except Exception:
        for filename in set(desired)-set(before):
            p = root/filename
            if p.is_file() and not p.is_symlink(): p.unlink()
        for filename in before:
            atomic_write(root/filename,(backup/filename).read_bytes(),uid,gid,
                         (backup/filename).stat().st_mode & 0o777)
        if fresh and not sp.exists():
            # Site was created by this run: record it so the same plan can be applied again.
            pending = {'domain':name,'host':server,'mode':'created','files':before,
                       'updated_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                       'backup':str(backup),'forward':'','status':0,
                       'dns_pending':bool(dns_setup and dns_setup.get('status')=='hosting-only')}
            atomic_write(sp, json.dumps(pending,indent=2).encode(), 0, 0, 0o600)
        print(name+': web file changes rolled back; newly created site retained and recorded for retry', file=sys.stderr)
        raise
    result = {'domain':name,'mode':item['mode'],'ok':True,'backup':str(backup),
              'dns':'DNS records and delegation unchanged by Domain Manager'}
    if dns_setup is not None:
        result['dns_setup'] = dns_setup
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('request',help='Request JSON or exported plan JSON')
    p.add_argument('--server',choices=('hetzner','netcup'),required=True)
    p.add_argument('--server-ip',required=True)
    p.add_argument('--allow-local-zone',action='store_true')
    p.add_argument('--confirm',default='')
    args=p.parse_args()
    try:
        if args.confirm != 'APPLY-WEB':
            raise Blocked('Required explicit confirmation: --confirm APPLY-WEB')
        host_check(args.server_ip)
        data=json.loads(Path(args.request).read_text(encoding='utf-8'))
        if isinstance(data,list):
            # Ignore exported action commands; regenerate all validated plans.
            items=[plan(i['domain'],i['mode'],i['host'],i.get('forward',''),int(i.get('status',301)),
                        bool(i.get('mail',False)),bool(i.get('ssl',True)),i.get('php','8.4'),
                        i.get('title',''),i.get('body',''),i.get('mail_profile','preserve')) for i in data]
        else:
            items=batch(data)
        if not 1 <= len(items) <= 100 or len({i['domain'] for i in items}) != len(items):
            raise Blocked('Invalid or duplicate domain list')
        if any(i['host']!=args.server or i['mode'] not in ('park','site','forward','default') for i in items):
            raise Blocked('Batch contains a different host or unsupported action')
        ensure_state()
        with open(STATE/'lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            results=[]
            for item in items:
                try:
                    results.append(apply_web(item,args.server,args.allow_local_zone))
                except (Blocked, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    results.append({'domain':item['domain'],'ok':False,'error':str(exc)})
            print(json.dumps(results,indent=2))
            return int(not all(i['ok'] for i in results))
    except (Blocked, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print('ERROR: '+str(exc),file=sys.stderr)
        return 1

if __name__=='__main__': sys.exit(main())
