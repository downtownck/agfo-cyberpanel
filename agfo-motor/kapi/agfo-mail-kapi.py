#!/usr/bin/env python3
"""AGFO Mail Kapisi: ana makinede calisir, kutudaki motorun mail icin istedigi dort isi yapar.
Yalniz ayarda yazili alan adlari; yalniz mail kayitlari (MX, SPF, DKIM, DMARC, dogrulama).
Ayar /etc/agfo/mail-kapi.json: {"domains": [], "ip": "", "mx": "", "box": "", "relay_ip": "", "policy": "",
 "instance": "", "ts_ip": "", "client": {"imap": 0, "smtp": 0}}"""
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

VERSION = '1.2.0'
CONF = Path(os.environ.get('AGFO_KAPI_CONF', '/etc/agfo/mail-kapi.json'))
SOCK = Path('/run/agfo-mail-kapi/api.sock')
STATE = Path(os.environ.get('AGFO_KAPI_STATE', '/var/lib/agfo/mail-kapi'))
PF = Path('/etc/postfix')
LOCK = threading.Lock()
SUB = re.compile(r'^(_dmarc|_acme-challenge\.mail|autoconfig|autodiscover|link|em[a-z0-9-]{1,30}|[a-z0-9][a-z0-9-]{0,62}\._domainkey)$')
HOST = re.compile(r'^(?=.{1,253}$)([a-z0-9_]([a-z0-9_-]*[a-z0-9])?\.)+[a-z]{2,63}$')
MAILBOX = re.compile(r'^[a-z0-9][a-z0-9._-]{0,63}$')


class No(Exception):
    pass


def run(*argv, data=None):
    p = subprocess.run(argv, input='' if data is None else data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
    if p.returncode:
        raise No(Path(argv[0]).name + ': ' + ((p.stderr or p.stdout).strip().splitlines() or ['hata'])[-1][:200])
    return p.stdout


def conf():
    return json.loads(CONF.read_text())


def allowed(d):
    d = str(d or '').strip().lower()
    if d not in conf()['domains']:
        raise No(d[:80] + ' DNS kaydı buradan yönetilmiyor')
    return d


def plain(v):
    v = v.strip()
    parts = re.findall(r'"((?:[^"\\]|\\.)*)"', v)
    return ''.join(re.sub(r'\\(.)', r'\1', p) for p in parts) if v.startswith('"') else v


def zone(d):
    rows = []
    for line in run('pdnsutil', 'list-zone', d).splitlines():
        c = line.split('\t')
        if len(c) != 5 or c[3] not in ('MX', 'TXT', 'CNAME', 'A', 'AAAA'):
            continue
        name, content, prio = c[0].rstrip('.').lower(), c[4].strip(), 0
        if c[3] == 'MX':
            p, _, content = content.partition(' ')
            prio = int(p)
        content = plain(content) if c[3] == 'TXT' else (content.lower().rstrip('.') or '.' if c[3] in ('MX', 'CNAME') else content)
        rows.append({'name': name, 'type': c[3], 'content': content, 'prio': prio, 'ttl': int(c[1])})
    return rows


def check(d, r):
    name, kind, v, prio = str(r.get('name') or '').lower(), r.get('type'), str(r.get('content') or ''), int(r.get('prio') or 0)
    if kind == 'A' and name == 'mail.' + d and v == conf()['ts_ip']:  # mail programlarinin baglandigi ad
        return {'name': name, 'type': kind, 'content': v, 'prio': 0}
    if not (name == d and kind in ('MX', 'TXT')) and not (name.endswith('.' + d) and SUB.fullmatch(name[:-len(d) - 1]) and kind in ('TXT', 'CNAME')):
        raise No('Bu kayıt mail kaydı değil: %s %s' % (name[:80], str(kind)[:8]))
    if kind == 'TXT' and not (0 < len(v) <= 2000 and all(32 <= ord(c) < 127 for c in v)):
        raise No('TXT değeri geçersiz')
    if kind != 'TXT' and not (HOST.fullmatch(v) or (kind == 'MX' and v == '.')) or not 0 <= prio <= 65535:
        raise No('Kayıt değeri geçersiz: ' + v[:80])
    return {'name': name, 'type': kind, 'content': v, 'prio': prio}


def stored(r):
    if r['type'] == 'TXT':
        v = r['content'].replace('\\', '\\\\').replace('"', '\\"')
        return ' '.join('"%s"' % v[i:i + 250] for i in range(0, len(v), 250))
    if r['type'] == 'A':
        return r['content']
    v = r['content'] if r['content'] == '.' else r['content'].rstrip('.') + '.'
    return '%d %s' % (r['prio'], v) if r['type'] == 'MX' else v


def put(d, name, kind, rows):
    at = '@' if name == d else name[:-len(d) - 1]
    if rows:
        run('pdnsutil', 'replace-rrset', d, at, kind, '3600', *[stored(r) for r in rows])
    else:
        run('pdnsutil', 'delete-rrset', d, at, kind)


def dns(data):
    d = allowed(data.get('domain'))
    drop, new = [check(d, r) for r in data.get('remove') or []], [check(d, r) for r in data.get('add') or []]
    if not 1 <= len(drop) + len(new) <= 60:
        raise No('Değişiklik yok')
    now = zone(d)
    key = lambda r: (r['name'], r['type'], r['content'].lower(), r['prio'])
    have = {key(r) for r in now}
    if any(key(r) not in have for r in drop):
        raise No('DNS kayıtları bu arada değişmiş; ekranı yenileyin')
    gone = {key(r) for r in drop}
    sets = {}
    for r in drop + new:
        sets.setdefault((r['name'], r['type']), None)
    for n, t in sets:
        keep = [r for r in now if (r['name'], r['type']) == (n, t) and key(r) not in gone]
        seen = {key(r) for r in keep}
        for r in new:
            if (r['name'], r['type']) == (n, t) and key(r) not in seen:
                seen.add(key(r))
                keep.append(r)
        sets[(n, t)] = keep
    after = {(r['name'], r['type']) for r in now if (r['name'], r['type']) not in sets} | {k for k, v in sets.items() if v}
    for n, t in after:
        if t == 'CNAME' and any(m == n and u != 'CNAME' for m, u in after):
            raise No(n + ' adında başka kayıt var; CNAME yazılamaz')
        if t == 'CNAME' and len(sets.get((n, t)) or [0]) > 1:
            raise No(n + ' için tek CNAME olabilir')
    folder = STATE / 'yedek'
    folder.mkdir(parents=True, exist_ok=True)
    saved = folder / ('%s-%s.zone' % (d, time.strftime('%Y%m%d-%H%M%S')))
    saved.write_text(run('pdnsutil', 'list-zone', d))
    order = sorted(sets.items(), key=lambda x: bool(x[1]))  # once silinenler
    done = []
    try:
        for (n, t), rows in order:
            done.append((n, t))
            put(d, n, t, rows)
    except No:
        for n, t in done:
            old = [r for r in now if (r['name'], r['type']) == (n, t)]
            try:
                put(d, n, t, old)
            except No:
                pass
        raise
    finally:
        run('pdnsutil', 'increase-serial', d)
        for a in (('purge', d + '$'), ('notify', d)):
            subprocess.run(['pdns_control', *a], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    return {'ok': True, 'backup': saved.name}


def route(data):
    """Alan adina gelen maili kutuya aktarir; yalniz var olan adresler kabul edilir."""
    d = allowed(data.get('domain'))
    STATE.mkdir(parents=True, exist_ok=True)
    f = STATE / 'route.json'
    all_ = json.loads(f.read_text()) if f.is_file() else {}
    if data.get('on'):
        local = data.get('recipients') or []
        if len(local) > 2000 or not all(isinstance(x, str) and MAILBOX.fullmatch(x) for x in local):
            raise No('Adres listesi geçersiz')
        all_[d] = sorted(set(local))
    else:
        all_.pop(d, None)
    f.write_text(json.dumps(all_))
    box = conf()['box']
    maps = {'agfo_kutu_domains': ['%s OK' % x for x in all_], 'agfo_kutu_transport': ['%s smtp:[%s]:25' % (x, box) for x in all_],
            'agfo_kutu_rcpt': ['%s@%s OK' % (a, x) for x, local in all_.items() for a in local]}
    for name, rows in maps.items():
        (PF / name).write_text(''.join(r + '\n' for r in rows))
        run('postmap', 'hash:%s' % (PF / name))
    want = {'relay_domains': 'agfo_kutu_domains', 'transport_maps': 'agfo_kutu_transport', 'relay_recipient_maps': 'agfo_kutu_rcpt'}
    want = {k: 'hash:%s' % (PF / v) for k, v in want.items()}
    now = {k: run('postconf', '-hn', k).strip() for k in want}
    if any(v and v != want[k] for k, v in now.items()):
        raise No('Netcup mail ayarında başka bir yönlendirme var; dokunulmadı')
    if now != want:
        run('postconf', '-e', *['%s=%s' % kv for kv in want.items()])
        run('postfix', 'reload')
    return {'ok': True}


def egress(data):
    """Kutuya disari 25 izni (dakikada en cok 30 yeni baglanti)."""
    c = conf()
    rule = 'rule priority="-10" family="ipv4" source address="%s" port port="25" protocol="tcp" accept limit value="30/m"' % c['box']
    for extra in ([], ['--permanent']):
        base = ['firewall-cmd', *extra, '--policy=' + c['policy']]
        on = subprocess.run([*base, '--query-rich-rule=' + rule], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        if bool(data.get('on')) != on:
            run(*base, ('--add-rich-rule=' if data.get('on') else '--remove-rich-rule=') + rule)
    return {'ok': True}


def client(data):
    """Outlook ve telefon icin portlar: yalniz ana makinenin Tailscale adresinde."""
    c = conf()
    now = run('incus', 'config', 'device', 'list', c['instance']).split()
    for name, inside in (('imap', 993), ('smtp', 587)):
        dev = 'mail' + name
        if data.get('on') and dev not in now:
            run('incus', 'config', 'device', 'add', c['instance'], dev, 'proxy', 'nat=true', 'listen=tcp:%s:%d' % (c['ts_ip'], int(c['client'][name])), 'connect=tcp:%s:%d' % (c['box'], inside))
        elif not data.get('on') and dev in now:
            run('incus', 'config', 'device', 'remove', c['instance'], dev)
    return {'ok': True}


def info():
    c = conf()
    return {'version': VERSION, 'client_ip': c['ts_ip'], **{k: c[k] for k in ('domains', 'ip', 'mx', 'relay_ip', 'client')}}


class Handler(BaseHTTPRequestHandler):
    def address_string(self):
        return 'kutu'

    def log_message(self, fmt, *args):
        sys.stderr.write('%s\n' % (fmt % args))

    def reply(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_op(self, ops):
        try:
            n = int(self.headers.get('Content-Length') or 0)
            data = json.loads(self.rfile.read(n)) if 0 < n <= 200000 else {}
            path, _, q = self.path.partition('?')
            if path not in ops:
                return self.reply(404, {'error': 'Yok'})
            with LOCK:
                self.reply(200, ops[path](data, q))
        except No as e:
            self.reply(409, {'error': str(e)})
        except Exception as e:
            self.reply(500, {'error': type(e).__name__})

    def do_GET(self):
        self.handle_op({'/info': lambda d, q: info(), '/dns': lambda d, q: {'records': zone(allowed(q.partition('d=')[2]))}})

    def do_POST(self):
        self.handle_op({'/dns': lambda d, q: dns(d), '/route': lambda d, q: route(d), '/egress': lambda d, q: egress(d), '/client': lambda d, q: client(d)})


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        s, _ = super().get_request()
        return s, ('kutu', 0)


if __name__ == '__main__':
    if SOCK.exists():
        SOCK.unlink()
    os.umask(0o177)
    srv = Server(str(SOCK), Handler)
    os.umask(0o022)
    srv.serve_forever()
