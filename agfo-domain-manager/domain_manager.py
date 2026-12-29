#!/usr/bin/env python3
"""AGFO Domain Manager: safe inventory and batch planning core (Python 3.8+)."""
import argparse
import hashlib
import html
import ipaddress
import json
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

VERSION = '0.8.10'
MODES = ('park', 'site', 'forward', 'default', 'wordpress', 'mail', 'ssl', 'delete')
LABEL = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$')
PROTECTED = {'localhost', 'local', 'example.com', 'example.org', 'example.net'}


def domain(value):
    value = value.strip().rstrip('.').lower().encode('idna').decode('ascii')
    if len(value) > 253 or '.' not in value or value in PROTECTED:
        raise ValueError('Invalid or reserved domain: ' + value)
    if not all(LABEL.fullmatch(p) for p in value.split('.')):
        raise ValueError('Invalid domain: ' + value)
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return value
    raise ValueError('IP addresses are not domains')


def domains(value):
    items = list(dict.fromkeys(domain(x) for x in re.split(r'[\s,;]+', value.strip()) if x))
    if not items or len(items) > 100:
        raise ValueError('Enter 1 to 100 domains')
    return items


def target_url(value):
    value = value.strip()
    if any(ord(c) < 33 or c in '\\<>\"\'' for c in value):
        raise ValueError('Unsafe redirect URL')
    p = urlsplit(value)
    if p.scheme not in ('https', 'http') or not p.hostname or p.username or p.password:
        raise ValueError('Redirect must be an absolute HTTP(S) URL without credentials')
    domain(p.hostname)
    if p.port is not None and not 1 <= p.port <= 65535:
        raise ValueError('Invalid port')
    return value


def run(argv, timeout=15):
    try:
        p = subprocess.run(argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, check=False)
        return {'ok': p.returncode == 0, 'code': p.returncode,
                'output': p.stdout.strip()}
    except (OSError, subprocess.TimeoutExpired):
        return {'ok': False, 'code': -1, 'output': ''}


def dns(name, kind, server=None):
    cmd = ['dig', '+short', '+time=2', '+tries=1']
    if server:
        cmd.append('@' + str(ipaddress.ip_address(server)))
    result = run(cmd + [name, kind], 5)
    return result['output'].splitlines() if result['ok'] else None


def inventory(name, primary=None, secondary=None):
    name = domain(name)
    doc = Path('/home') / name / 'public_html'
    vhost = Path('/usr/local/lsws/conf/vhosts') / name / 'vhost.conf'
    info = {'domain': name, 'docroot': doc.is_dir(), 'vhost': vhost.is_file(),
            'wordpress': (doc / 'wp-config.php').is_file(), 'dns': {}, 'servers': {}}
    for kind in ('NS', 'A', 'AAAA', 'MX', 'TXT', 'DS'):
        info['dns'][kind] = dns(name, kind)
    info['dns']['www'] = dns('www.' + name, 'A')
    for label, server in [('primary', primary), ('secondary', secondary)]:
        if server:
            info['servers'][label] = {kind: dns(name, kind, server) for kind in ('SOA', 'A', 'MX', 'NS')}
    return info


def plan(name, mode, host, forward='', status=301, mail=False, ssl=True, php='8.4', title='', body='', mail_profile='preserve'):
    name = domain(name)
    if mode not in MODES or host not in ('hetzner', 'netcup'):
        raise ValueError('Invalid mode or host')
    if not re.fullmatch(r'8\.[0-9]', php):
        raise ValueError('Invalid PHP version')
    if mail_profile not in ('preserve','no-mail'):
        raise ValueError('Invalid mail profile')
    if mail_profile=='no-mail' and (mode not in ('park','forward','default') or mail):
        raise ValueError('No-mail profile is only for parking, forwarding or static pages without mail')
    if len(title) > 200 or len(body) > 10000:
        raise ValueError('Default page text too long')
    steps = [{'host': host, 'action': 'inventory', 'detail': 'Inspect site, vhost, DNS, mail and backups'}]
    if mode in ('park', 'site', 'forward', 'default', 'wordpress'):
        steps.append({'host': host, 'action': 'create_site', 'detail': 'Only if site and vhost do not exist',
                      'argv': ['cyberpanel', 'createWebsite', '--package', 'Default', '--owner', 'admin',
                               '--domainName', name, '--email', 'admin@'+name, '--php', php]})
    if mode == 'forward':
        forward = target_url(forward)
        if status not in (301, 302, 307, 308):
            raise ValueError('Invalid redirect status')
        if urlsplit(forward).hostname.lower().rstrip('.') in (name, 'www.'+name):
            raise ValueError('Self redirect is not allowed')
        steps.append({'host': host, 'action': 'forward', 'detail': str(status)+' '+forward})
    if mode in ('park', 'default'):
        steps.append({'host': host, 'action': 'default_page', 'detail': 'Static HTML; no database'})
    if mode == 'wordpress':
        steps.append({'host': host, 'action': 'wordpress', 'detail': 'Use native CyberPanel or existing WP-CLI after live capability check'})
    if mode == 'mail' or mail:
        steps.append({'host': host, 'action': 'mail', 'detail': 'Create mailbox; verify DKIM, SPF, DMARC and TLS before changing MX'})
    if mode in ('park', 'site', 'forward', 'default', 'wordpress'):
        steps.extend([
            {'host': 'netcup', 'action': 'primary_dns', 'detail': 'For a newly created Netcup zone only: verify primary mode, configure primary kind and the verified Hetzner Tailscale notification/transfer target, clear cache, then notify. Existing zones and external DNS stay unchanged; public DNS cutover requires separate approval'},
            {'host': 'hetzner', 'action': 'secondary_dns', 'detail': 'Verify AXFR and equal SOA; never overwrite an existing primary/secondary zone'},
            {'host': 'registrar', 'action': 'delegation', 'detail': 'Verify NS and DNSSEC; change nameservers manually if needed'}])
    if mail_profile=='no-mail':
        steps.append({'host':'dns-authority','action':'no_mail_profile',
                      'detail':'Show current MX/SPF/DMARC versus the no-mail records, then approve the DNS action. Applies only to a verified AGFO primary zone; preserves unrelated TXT and all mailboxes. Website application is a separate action.',
                      'records':[{'owner':name,'type':'MX','priority':0,'content':'.'},
                                 {'owner':name,'type':'TXT','content':'v=spf1 -all'},
                                 {'owner':'_dmarc.'+name,'type':'TXT','content':'v=DMARC1; p=reject; sp=reject; adkim=s; aspf=s'}]})
    if mode == 'ssl' or (ssl and mode in ('park', 'site', 'forward', 'default', 'wordpress')):
        steps.append({'host': host, 'action': 'ssl', 'detail': 'After public A/AAAA and both authoritative DNS servers agree',
                      'argv': ['cyberpanel', 'issueSSL', '--domainName', name]})
    if mode == 'delete':
        steps.append({'host': host, 'action': 'delete', 'detail': 'Blocked until website, databases, mail, DNS and vhost backups are verified; separate explicit confirmation',
                      'argv': ['cyberpanel', 'deleteWebsite', '--domainName', name]})
    return {'domain': name, 'host': host, 'mode': mode, 'forward': forward,
            'status': status, 'mail': bool(mail), 'mail_profile':mail_profile, 'ssl': bool(ssl), 'php': php,
            'title': title, 'body': body, 'steps': steps, 'execution': 'plan_only'}


def batch(data):
    if not isinstance(data, dict):
        raise ValueError('Expected object')
    names = domains(str(data.get('domains', '')))
    kwargs = dict(mode=data.get('mode', 'park'), host=data.get('host', 'hetzner'),
                  forward=str(data.get('forward', '')), status=int(data.get('status', 301)),
                  mail=bool(data.get('mail', False)), ssl=bool(data.get('ssl', True)),
                  php=str(data.get('php', '8.4')), title=str(data.get('title', '')), body=str(data.get('body', '')),mail_profile=str(data.get('mail_profile','preserve')))
    return [plan(name, **kwargs) for name in names]


def render_page(item):
    name = html.escape(item['domain'])
    title = html.escape(item['title'] or item['domain'])
    body = html.escape(item['body'] or 'This domain is reserved.').replace('\n', '<br>')
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>'+title+'</title><style>body{margin:0;background:#f5f7fa;color:#1f2933;font:16px system-ui;display:grid;place-items:center;min-height:100vh}'
            'main{background:white;padding:3rem;max-width:650px;border:1px solid #d9e0ea;border-radius:18px;text-align:center}small{color:#52606d}</style>'
            '<main><small>AGFO DOMAIN MANAGEMENT</small><h1>'+title+'</h1><p>'+body+'</p><small>'+name+'</small></main></html>')


def page_digest(page):
    return hashlib.sha256(page.encode('utf-8')).hexdigest()


class Handler(BaseHTTPRequestHandler):
    # Local-only planning UI; it never runs shell commands or mutates a server.
    def log_message(self, *args):
        pass

    def send(self, code, content, mime='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', mime+'; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path != '/':
            self.send(404, b'{}')
            return
        self.send(200, Path(__file__).with_name('ui.html').read_text().replace('__VERSION__', VERSION).encode(), 'text/html')

    def do_POST(self):
        try:
            if self.path != '/plan' or self.headers.get('Content-Type') != 'application/json':
                raise ValueError('Invalid request')
            origin = self.headers.get('Origin')
            if origin != 'http://127.0.0.1:'+str(self.server.server_port):
                self.send(403, b'{"error":"Origin rejected"}')
                return
            n = int(self.headers.get('Content-Length', '0'))
            if not 0 < n < 100000:
                raise ValueError('Invalid request size')
            items = batch(json.loads(self.rfile.read(n)))
            self.send(200, json.dumps(items, ensure_ascii=False).encode())
        except (ValueError, TypeError, UnicodeError) as exc:
            self.send(400, json.dumps({'error': str(exc)}).encode())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('inventory')
    a.add_argument('domains', nargs='+')
    a.add_argument('--primary')
    a.add_argument('--secondary')
    b = sub.add_parser('plan')
    b.add_argument('input', help='JSON request file')
    c = sub.add_parser('render')
    c.add_argument('input', help='JSON request file with one domain')
    c.add_argument('output', help='New HTML file; cannot overwrite existing file')
    d = sub.add_parser('serve')
    d.add_argument('--port', type=int, default=18825)
    args = p.parse_args()
    try:
        if args.cmd == 'inventory':
            result = [inventory(n, args.primary, args.secondary) for n in domains(' '.join(args.domains))]
            print(json.dumps(result, indent=2, ensure_ascii=False))
        elif args.cmd in ('plan', 'render'):
            result = batch(json.loads(Path(args.input).read_text(encoding='utf-8')))
            if args.cmd == 'plan':
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                if len(result) != 1 or result[0]['mode'] not in ('park', 'default'):
                    raise ValueError('Render requires exactly one park/default domain')
                page = render_page(result[0])
                with open(args.output, 'x', encoding='utf-8') as f:
                    f.write(page)
                print('SHA256: '+page_digest(page))
        else:
            httpd = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
            print('Planning UI: http://127.0.0.1:'+str(httpd.server_port), flush=True)
            httpd.serve_forever()
    except (ValueError, OSError, UnicodeError) as exc:
        print('ERROR: '+str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
