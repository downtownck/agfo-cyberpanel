#!/usr/bin/env python3
"""AGFO Motor: CyberPanel'siz sunucuda site islemleri (OpenLiteSpeed, lsphp, MariaDB, WP-CLI).

Panelin ekranlariyla Domain Manager'in dilinde konusur (127.0.0.1), ayni isleri komut satirindan da yapar:
  agfo-motor serve | list | create <alan adi> [--mode site|park|forward] [--to URL] [--php 8.4] | delete <alan adi> --yes
Kayit: /var/lib/agfo/sites/<alan adi>.json. Kaydi olmayan ya da "protected" isaretli siteye dokunmaz.
"""
import argparse
import calendar
import contextlib
import gzip
import hashlib
import hmac
import html
import json
import os
import pwd
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import motor_mail as mail

VERSION = '0.6.0'
CONF = Path('/etc/agfo/motor.json')
STATE = Path('/var/lib/agfo/sites')
ARCHIVE = Path('/var/lib/agfo/site-archives')
JOB = Path('/var/lib/agfo/motor-job.json')
LSWS = Path('/usr/local/lsws')
HTTPD = LSWS / 'conf/httpd_config.conf'
VHOSTS = LSWS / 'conf/vhosts'
WP = '/usr/local/bin/wp'
ACME = Path('/var/www/agfo-acme')
HOME = Path('/home')
LABEL = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$')
NAME = re.compile(r'^[a-z0-9_]{3,32}$')
MODES = ('park', 'site', 'forward')
LOCALES = ('tr_TR', 'en_US', 'es_ES', 'de_DE', 'fr_FR', 'pt_PT')
LOCK = threading.Lock()


class Blocked(Exception):
    """Kullaniciya oldugu gibi gosterilebilen neden."""


def config():
    return json.loads(CONF.read_text())


def domain(value):
    value = str(value or '').strip().rstrip('.').lower()
    try:
        value = value.encode('idna').decode('ascii')
    except UnicodeError:
        raise Blocked('Geçersiz alan adı') from None
    if not 4 <= len(value) <= 253 or '.' not in value or not all(LABEL.fullmatch(p) for p in value.split('.')) or value.rsplit('.', 1)[1].isdigit():
        raise Blocked('Geçersiz alan adı: ' + value[:80])
    return value


def target(value, name):
    value = str(value or '').strip()
    p = urlsplit(value)
    if any(ord(c) < 33 or c in '\\<>"\'`$%{}' for c in value) or p.scheme not in ('http', 'https') or not p.hostname or p.username:
        raise Blocked('Hedef adres geçersiz')
    if p.hostname.lower().rstrip('.') in (name, 'www.' + name):
        raise Blocked('Site kendisine yönlendirilemez')
    return value


def run(argv, timeout=300, data=None, user=None, cwd=None):
    kw = {}
    if user:
        u = pwd.getpwnam(user)
        kw = {'user': u.pw_uid, 'group': u.pw_gid, 'extra_groups': [], 'env': {'HOME': u.pw_dir, 'PATH': '/usr/bin:/bin', 'LC_ALL': 'C.UTF-8'}}
    try:
        p = subprocess.run(argv, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout, cwd=cwd, **kw)
    except (OSError, subprocess.TimeoutExpired):
        raise Blocked(Path(argv[0]).name + ' çalışmadı ya da zaman aşımına uğradı') from None
    if p.returncode:
        err = (p.stderr or p.stdout).strip().splitlines()
        raise Blocked(Path(argv[0]).name + ': ' + (err[-1][:200] if err else 'hata ' + str(p.returncode)))
    return p.stdout.strip()


def sql(text):
    return run(['mariadb', '-N', '-B'], 120, text)


def write(path, text, mode=0o600):
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(text)
    os.chmod(str(tmp), mode)
    if path.exists():
        st = path.stat()
        os.chown(str(tmp), st.st_uid, st.st_gid)
    os.replace(str(tmp), str(path))


def record(name):
    p = STATE / (name + '.json')
    return json.loads(p.read_text()) if p.is_file() else None


def records():
    return [json.loads(p.read_text()) for p in sorted(STATE.glob('*.json'))]


def php_versions():
    return sorted('%s.%s' % (p.name[5], p.name[6]) for p in LSWS.glob('lsphp[0-9][0-9]') if (p / 'bin/lsphp').is_file())


def url(name):
    c = config()
    suffix = c.get('preview_suffix') or ''
    return 'https://' + name + (':%d' % c['preview_port'] if suffix and name.endswith('.' + suffix) else '')


def certificate(name):
    """Alan adini kapsayan sertifika (tam ad ya da bir ust alanin * sertifikasi)."""
    wanted = {name, '*.' + name.split('.', 1)[1]}
    for d in sorted(Path('/etc/letsencrypt/live').glob('*/fullchain.pem')) if Path('/etc/letsencrypt/live').is_dir() else []:
        try:
            out = run(['openssl', 'x509', '-in', str(d), '-noout', '-ext', 'subjectAltName', '-checkend', '0'], 10)
        except Blocked:
            continue
        if wanted & set(re.findall(r'DNS:([^,\s]+)', out)):
            return str(d.parent)
    return ''


# --- OpenLiteSpeed ----------------------------------------------------------

def vhost_text(r):
    root, user = r['root'], r['user']
    rules = 'RewriteRule ^/?\\.well-known/acme-challenge/ - [L]\n'
    if r['mode'] == 'forward':
        rules += 'RewriteRule .* %s [R=%d,L]\n' % (r['forward'], r['status'])
    deny = 'RewriteRule (^|/)\\.(env|git|ht|user\\.ini) - [F,L]\n'
    ssl = ''
    if r.get('cert'):
        ssl = 'vhssl  {\n  keyFile                 %s/privkey.pem\n  certFile                %s/fullchain.pem\n  certChain               1\n  sslProtocol             24\n  enableQuic              0\n}\n' % (r['cert'], r['cert'])
    return '''docRoot                   $VH_ROOT/public_html
enableGzip                1
index  {
  useServer               0
  indexFiles              index.php, index.html
}
errorlog $VH_ROOT/logs/error.log {
  useServer               0
  logLevel                WARN
  rollingSize             10M
}
accesslog $VH_ROOT/logs/access.log {
  useServer               0
  rollingSize             10M
  keepDays                10
}
scripthandler  {
  add                     lsapi:%(user)s php
}
extprocessor %(user)s {
  type                    lsapi
  address                 UDS://tmp/lshttpd/%(user)s.sock
  maxConns                10
  env                     PHP_LSAPI_CHILDREN=10
  initTimeout             60
  retryTimeout            0
  persistConn             1
  respBuffer              0
  autoStart               1
  path                    /usr/local/lsws/lsphp%(php)s/bin/lsphp
  extUser                 %(user)s
  extGroup                %(user)s
  memSoftLimit            2047M
  memHardLimit            2047M
  procSoftLimit           400
  procHardLimit           500
}
rewrite  {
  enable                  1
  autoLoadHtaccess        1
  rules                   <<<END_rules
%(rules)s  END_rules
}
context /.well-known/acme-challenge/ {
  location                %(acme)s/.well-known/acme-challenge/
  allowBrowse             1
  rewrite  {
    enable                0
  }
}
%(ssl)s''' % {'user': user, 'php': r['php'].replace('.', ''), 'rules': deny + rules, 'ssl': ssl, 'acme': ACME}


def block(text, tag, body, indent=''):
    """Isaretli bolumu degistirir; isaretler yoksa None."""
    a, b = indent + '# agfo-motor:%s:start\n' % tag, indent + '# agfo-motor:%s:end\n' % tag
    if text.count(a) != 1 or text.count(b) != 1:
        return None
    i, j = text.index(a) + len(a), text.index(b)
    return text[:i] + body + text[j:]


def server_config():
    text = HTTPD.read_text()
    mine = [r for r in records() if not r.get('protected')]
    vh = ''.join('''virtualhost %s {
  vhRoot                  %s
  configFile              conf/vhosts/%s/vhconf.conf
  allowSymbolLink         1
  enableScript            1
  restrained              1
  setUIDMode              0
}
''' % (r['user'], Path(r['root']).parent, r['user']) for r in mine)
    maps = ''.join('  map                     %s %s, www.%s\n' % (r['user'], r['domain'], r['domain']) for r in mine)
    new = block(text, 'sites', vh)
    if new is None:
        new = text.rstrip() + '\n\n# agfo-motor:sites:start\n' + vh + '# agfo-motor:sites:end\n'
    for listener in ('AGFO', 'AGFOSSL'):
        got = block(new, 'map-' + listener, maps, '  ')
        if got is None:
            m = re.search(r'(?m)^listener %s \{\n' % listener, new)
            if not m:
                raise Blocked('Web sunucusu ayarında %s kapısı yok' % listener)
            got = new[:m.end()] + '  # agfo-motor:map-%s:start\n' % listener + maps + '  # agfo-motor:map-%s:end\n' % listener + new[m.end():]
        new = got
    return text, new


def web_ok():
    """Korunan (yayindaki) site hala yanit veriyor mu?"""
    for r in records():
        if r.get('protected') and r.get('check'):
            for _ in range(8):
                p = subprocess.run(['curl', '-s', '-m', '5', '-o', '/dev/null', '-w', '%{http_code}', '--resolve', r['domain'] + ':443:127.0.0.1', 'https://' + r['domain'] + '/'],
                                   stdout=subprocess.PIPE, text=True)
                if p.stdout[:1] in ('2', '3'):
                    break
                time.sleep(1)
            else:
                return False
    return True


def acme_dir():
    """Dogrulama klasoru; site yuklenirken yoksa web sunucusu adresi tanimaz."""
    folder = ACME / '.well-known/acme-challenge'
    folder.mkdir(parents=True, exist_ok=True)
    for p in (ACME, ACME / '.well-known', folder):
        os.chmod(str(p), 0o755)
    return folder


def reload_web(force=False, undo=None):
    acme_dir()
    old, new = server_config()
    if new == old and not force:
        return
    write(HTTPD, new, 0o640)
    try:
        run([str(LSWS / 'bin/lswsctrl'), 'restart'], 60)
        time.sleep(2)
        if not web_ok():
            raise Blocked('Yayındaki site yanıt vermedi')
    except Blocked:
        write(HTTPD, old, 0o640)
        if undo:
            undo()
        subprocess.run([str(LSWS / 'bin/lswsctrl'), 'restart'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        raise


# --- Site islemleri -----------------------------------------------------------

def page(name):
    return ('<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>%s</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;font:20px system-ui,sans-serif;background:#f5f7fa;color:#1f2933}</style>'
            '</head><body><p>%s</p></body></html>\n') % (html.escape(name), html.escape(name))


def create(name, mode='site', php='8.4', forward='', status=301):
    name = domain(name)
    if mode not in MODES:
        raise Blocked('Tür geçersiz')
    if php not in php_versions():
        raise Blocked('PHP %s bu sunucuda kurulu değil (kurulu: %s)' % (php, ', '.join(php_versions())))
    status = int(status)
    if mode == 'forward':
        forward = target(forward, name)
        if status not in (301, 302):
            raise Blocked('Yönlendirme kodu geçersiz')
    base = HOME / name
    if record(name) or base.exists() or base.is_symlink():
        raise Blocked('Bu alan adı sunucuda zaten var: ' + name)
    if any(name == 'www.' + r['domain'] or r['domain'] == 'www.' + name for r in records()):
        raise Blocked('www adresi başka bir siteye ait')
    slug = re.sub(r'[^a-z0-9]', '', name.rsplit('.', 1)[0])[:12] or 'site'
    user = ('s' + slug if slug[0].isdigit() else slug) + '_' + secrets.token_hex(2)
    r = {'domain': name, 'user': user, 'root': str(base / 'public_html'), 'php': php, 'mode': mode, 'forward': forward if mode == 'forward' else '',
         'status': status, 'cert': certificate(name), 'databases': [], 'created_at': int(time.time())}
    run(['useradd', '--home-dir', str(base), '--create-home', '--skel', '/dev/null', '--shell', '/usr/sbin/nologin', user])
    try:
        u = pwd.getpwnam(user)
        root, logs = Path(r['root']), base / 'logs'
        root.mkdir()
        logs.mkdir()
        os.chmod(str(base), 0o711)
        os.chown(str(root), u.pw_uid, pwd.getpwnam('nobody').pw_gid)
        os.chmod(str(root), 0o750)
        os.chown(str(logs), pwd.getpwnam('lswrkr').pw_uid, u.pw_gid)
        os.chmod(str(logs), 0o750)
        if mode != 'forward':
            write(root / 'index.html', page(name), 0o644)
            os.chown(str(root / 'index.html'), u.pw_uid, u.pw_gid)
        vh = VHOSTS / user
        vh.mkdir(mode=0o750)
        write(vh / 'vhconf.conf', vhost_text(r), 0o640)
        ls = pwd.getpwnam('lsadm')
        for p in (vh, vh / 'vhconf.conf'):
            os.chown(str(p), ls.pw_uid, ls.pw_gid)
        write(STATE / (name + '.json'), json.dumps(r, ensure_ascii=False, indent=1))
        reload_web()
    except Exception:
        with contextlib.suppress(FileNotFoundError):
            (STATE / (name + '.json')).unlink()
        with contextlib.suppress(Exception):
            reload_web()
        remove_files(r)
        raise
    return {'domain': name, 'ok': True, 'mode': mode, 'url': url(name), 'php': php, 'ssl': bool(r['cert'])}


def remove_files(r):
    """Yalniz kayittaki kullanici ve klasorler."""
    base = HOME / r['domain']
    if not NAME.fullmatch(r['user']) or Path(r['root']) != base / 'public_html' or base.is_symlink():
        raise Blocked('Site kaydı beklenen biçimde değil')
    subprocess.run(['pkill', '-KILL', '-u', r['user']], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for p in (VHOSTS / r['user'], base):
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(str(p))
    for _ in range(5):
        if subprocess.run(['userdel', r['user']], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode in (0, 6):
            return
        time.sleep(1)
    raise Blocked('Site kullanıcısı silinemedi: ' + r['user'])


def owned(name):
    name = domain(name)
    r = record(name)
    if not r:
        raise Blocked('Site bulunamadı: ' + name)
    if r.get('protected'):
        raise Blocked('Korunan site: ' + name)
    return r


def size(path):
    total = 0
    for base, _, names in os.walk(str(path)):
        for n in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(base, n)).st_size
    return total


def delete_plan(name):
    r = owned(name)
    root = Path(r['root'])
    return {'domain': r['domain'], 'active': True, 'file_count': sum(1 for _ in root.iterdir()), 'size': size(root), 'wordpress': (root / 'wp-config.php').is_file(),
            'databases': r['databases'], 'mailboxes': ['%s@%s' % (a, r['domain']) for a in mail.state()['domains'].get(r['domain'], {}).get('accounts', {})]}


def delete(name, confirm):
    r = owned(name)
    if str(confirm or '').strip().lower() != r['domain']:
        raise Blocked('Silmek için alan adını aynen yazın')
    folder = ARCHIVE / r['domain'] / time.strftime('%Y%m%d-%H%M%S')
    folder.mkdir(parents=True, mode=0o700)
    files = folder / 'files.tar.gz'
    with tarfile.open(str(files), 'w:gz') as t:
        t.add(str(HOME / r['domain']), arcname=r['domain'])
    for db in r['databases']:
        if not NAME.fullmatch(db):
            raise Blocked('Veritabanı adı beklenen biçimde değil')
        with open(str(folder / (db + '.sql.gz')), 'wb') as f:
            f.write(dump(db))
    write(folder / 'site.json', json.dumps(r, ensure_ascii=False, indent=1))
    for p in folder.iterdir():
        os.chmod(str(p), 0o600)
    path = STATE / (r['domain'] + '.json')
    kept = path.read_text()
    path.unlink()
    try:
        reload_web()
    except Blocked:
        write(path, kept)
        raise
    write_cron()
    for db in r['databases']:
        sql("DROP DATABASE IF EXISTS `%s`; DROP USER IF EXISTS '%s'@'localhost';" % (db, db))
    remove_files(r)
    if (Path('/etc/letsencrypt/renewal') / (r['domain'] + '.conf')).is_file():  # yenilenecek site kalmadi
        subprocess.run(['certbot', 'delete', '--non-interactive', '--cert-name', r['domain']], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {'domain': r['domain'], 'ok': True, 'mode': 'delete', 'backup': str(folder), 'dumped': r['databases']}


def write_cron():
    rows = [r for r in records() if r['mode'] == 'wordpress' and not r.get('protected')]
    path = Path('/etc/cron.d/agfo-wp-cron')
    if not rows:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        return
    write(path, '# AGFO Motor\n' + ''.join('*/5 * * * * %s cd %s && %s wp-cron.php >/dev/null 2>&1\n' % (
        r['user'], r['root'], LSWS / ('lsphp' + r['php'].replace('.', '')) / 'bin/php') for r in rows), 0o644)


# --- Site yonetimi: PHP, SSL, veritabani ----------------------------------------

def known(name):
    r = record(domain(name))
    if not r:
        raise Blocked('Site bulunamadı: ' + domain(name))
    return r


def save(r):
    write(STATE / (r['domain'] + '.json'), json.dumps(r, ensure_ascii=False, indent=1))


def answers(r):
    """Sitenin bu sunucudaki yaniti (HTTP kodu)."""
    ssl = r.get('cert') or r.get('protected')
    p = subprocess.run(['curl', '-sk', '-m', '20', '-o', '/dev/null', '-w', '%{http_code}', '--resolve', '%s:%d:127.0.0.1' % (r['domain'], 443 if ssl else 80),
                        '%s://%s/' % ('https' if ssl else 'http', r['domain'])], stdout=subprocess.PIPE, text=True)
    return p.stdout


def stop_php(r):
    """Yalniz bu sitenin PHP islemleri; ilk istekte yenisi acilir."""
    if not NAME.fullmatch(r['user']) or r['user'] == 'root':
        raise Blocked('Site kullanıcısı beklenen biçimde değil')
    subprocess.run(['pkill', '-TERM', '-u', r['user'], 'lsphp'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def not_panel(r):
    if r.get('kind') == 'Panel':
        raise Blocked('Panelin kendisi buradan değiştirilmez')


def set_php(name, php):
    r = known(name)
    not_panel(r)
    if php not in php_versions():
        raise Blocked('PHP %s bu sunucuda kurulu değil' % php)
    path = VHOSTS / r['user'] / 'vhconf.conf'
    old, was = path.read_text(), r['php']
    new, n = re.subn(r'/lsws/lsphp[0-9]{2}/bin/lsphp', '/lsws/lsphp%s/bin/lsphp' % php.replace('.', ''), old)
    if n != 1:
        raise Blocked('Sitenin PHP ayarı beklenen biçimde değil')
    before = answers(r)

    def undo():
        write(path, old, 0o640)

    write(path, new, 0o640)
    reload_web(True, undo)
    stop_php(r)
    after = answers(r)
    if before[:1] in ('2', '3') and after[:1] not in ('2', '3'):
        undo()
        reload_web(True)
        stop_php(r)
        raise Blocked('Site PHP %s ile açılmadı (HTTP %s); PHP %s geri kondu' % (php, after, was))
    r['php'] = php
    save(r)
    write_cron()
    return {'domain': r['domain'], 'ok': True, 'php': php}


def restart_php(name):
    r = known(name)
    not_panel(r)
    stop_php(r)
    time.sleep(1)
    code = answers(r)
    if code[:1] not in ('2', '3', '4'):
        raise Blocked('PHP yeniden başladı ama site yanıt vermiyor (HTTP %s)' % code)
    return {'domain': r['domain'], 'ok': True}


def ssl_info(r):
    text = (VHOSTS / r['user'] / 'vhconf.conf').read_text()
    pick = r'(?m)^\s*certFile\s+(/etc/letsencrypt/live/([^/\s]+)/fullchain\.pem)'
    m = re.search(pick, text)
    if not m:  # sitenin kendi sertifikasi yoksa kapinin varsayilani
        door = re.search(r'(?ms)^listener AGFOSSL \{.*?^\}', HTTPD.read_text())
        m = re.search(pick, door.group(0)) if door else None
        if m and certificate(r['domain']) != str(Path(m.group(1)).parent):
            m = None
    if not m or not Path(m.group(1)).is_file():
        return None
    out = run(['openssl', 'x509', '-in', m.group(1), '-noout', '-ext', 'subjectAltName', '-enddate'], 10)
    end = calendar.timegm(time.strptime(re.search(r'notAfter=(.+) GMT', out).group(1), '%b %d %H:%M:%S %Y'))
    conf = Path('/etc/letsencrypt/renewal') / (m.group(2) + '.conf')
    return {'names': re.findall(r'DNS:([^,\s]+)', out), 'expires': int(end), 'days': int((end - time.time()) // 86400),
            'auto': conf.is_file() and 'authenticator = webroot' in conf.read_text()}


def reaches(host):
    """Alan adi disaridan bu sunucuya geliyor mu?"""
    probe, word = acme_dir() / ('agfo-' + secrets.token_hex(8)), secrets.token_hex(16)
    write(probe, word, 0o644)
    try:
        p = subprocess.run(['curl', '-s', '-m', '10', '--max-filesize', '1000', 'http://%s/.well-known/acme-challenge/%s' % (host, probe.name)], stdout=subprocess.PIPE, text=True)
        return p.stdout == word
    finally:
        probe.unlink()


def set_ssl(name):
    r = owned(name)
    cert = certificate(r['domain'])
    if not cert or cert.endswith('/' + r['domain']):
        path = VHOSTS / r['user'] / 'vhconf.conf'
        if str(ACME) not in path.read_text():  # 0.1.x ile acilan site
            write(path, vhost_text(r), 0o640)
            reload_web(True)
        hosts = [h for h in (r['domain'], 'www.' + r['domain']) if reaches(h)]
        if r['domain'] not in hosts:
            raise Blocked(r['domain'] + ' henüz bu sunucuya yönelmiyor; SSL alınamaz')
        mail = config().get('email') or ''
        run(['certbot', 'certonly', '--non-interactive', '--agree-tos', *(['--email', mail] if mail else ['--register-unsafely-without-email']), '--webroot', '-w', str(ACME),
             '--cert-name', r['domain'], '--keep-until-expiring', '--expand', *[x for h in hosts for x in ('-d', h)]], 300)
        cert = '/etc/letsencrypt/live/' + r['domain']
    path, was = VHOSTS / r['user'] / 'vhconf.conf', dict(r)
    old = path.read_text()
    r['cert'] = cert

    def undo():
        write(path, old, 0o640)
        save(was)

    write(path, vhost_text(r), 0o640)
    save(r)
    reload_web(True, undo)
    return {'domain': r['domain'], 'ok': True, 'ssl': True}


def main_db(r, db):
    return r['mode'] == 'wordpress' and db == r['databases'][0]


def databases(r):
    names = [d for d in r['databases'] if NAME.fullmatch(d)]
    rows = {}
    if names:
        for line in sql("SELECT table_schema, COUNT(*), COALESCE(SUM(data_length + index_length), 0) FROM information_schema.tables WHERE table_schema IN (%s) GROUP BY table_schema;"
                        % ','.join("'%s'" % n for n in names)).splitlines():
            n, tables, total = line.split('\t')
            rows[n] = (int(tables), int(total))
    return [{'name': n, 'tables': rows.get(n, (0, 0))[0], 'size': rows.get(n, (0, 0))[1], 'main': main_db(r, n), 'locked': bool(r.get('protected')) or main_db(r, n)} for n in names]


def site_db(name, db, change=True):
    r = known(name)
    if db not in r['databases'] or not NAME.fullmatch(db):
        raise Blocked('Veritabanı bu siteye ait değil')
    if change and (r.get('protected') or main_db(r, db)):
        raise Blocked('Sitenin kullandığı veritabanı buradan değiştirilmez')
    return r


def db_create(name, label):
    r = owned(name)
    label = str(label or '').strip().lower()
    if not re.fullmatch(r'[a-z0-9]{1,10}', label):
        raise Blocked('Ad 1-10 harf ya da rakam olmalı')
    db = r['user'] + '_' + label
    if not NAME.fullmatch(db) or db in r['databases'] or sql("SHOW DATABASES LIKE '%s';" % db.replace('_', '\\_')):
        raise Blocked('Bu veritabanı zaten var: ' + db)
    word = secrets.token_urlsafe(24)
    r['databases'].append(db)
    save(r)
    try:
        sql("CREATE DATABASE `%s` CHARACTER SET utf8mb4; CREATE USER '%s'@'localhost' IDENTIFIED BY '%s'; GRANT ALL ON `%s`.* TO '%s'@'localhost';" % (db, db, word, db, db))
    except Blocked:
        with contextlib.suppress(Blocked):
            sql("DROP DATABASE IF EXISTS `%s`; DROP USER IF EXISTS '%s'@'localhost';" % (db, db))
        r['databases'].remove(db)
        save(r)
        raise
    return {'name': db, 'user': db, 'password': word}


def db_password(name, db):
    site_db(name, db)
    word = secrets.token_urlsafe(24)
    sql("ALTER USER '%s'@'localhost' IDENTIFIED BY '%s';" % (db, word))
    return {'name': db, 'user': db, 'password': word}


def dump(db):
    p = subprocess.run(['mariadb-dump', '--single-transaction', '--routines', '--triggers', db], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
    if p.returncode or b'Dump completed' not in p.stdout[-200:]:
        raise Blocked('Veritabanı yedeği alınamadı')
    return gzip.compress(p.stdout, 6)


def db_delete(name, db, confirm):
    r = site_db(name, db)
    if confirm != db:
        raise Blocked('Silmek için veritabanının adını aynen yazın')
    folder = ARCHIVE / r['domain'] / time.strftime('%Y%m%d-%H%M%S-db')
    folder.mkdir(parents=True, mode=0o700)
    data = dump(db)
    with open(str(folder / (db + '.sql.gz')), 'wb') as f:
        f.write(data)
    sql("DROP DATABASE IF EXISTS `%s`; DROP USER IF EXISTS '%s'@'localhost';" % (db, db))
    r['databases'].remove(db)
    save(r)
    return {'name': db, 'backup': str(folder)}


def site(name):
    r = known(name)
    keep, panel = bool(r.get('protected')), r.get('kind') == 'Panel'
    return {'domain': r['domain'], 'url': r.get('url') or url(r['domain']), 'user': r['user'], 'root': r['root'], 'php': r['php'], 'php_versions': php_versions(),
            'kind': r.get('kind') or {'wordpress': 'WordPress', 'forward': 'Yönlendirme'}.get(r['mode'], 'Site'), 'ssl': ssl_info(r), 'databases': databases(r),
            'can': {'php': not panel, 'ssl': not keep, 'db': not keep}}


# --- WordPress ----------------------------------------------------------------

def wp_files(root):
    return sorted(p.name for p in Path(root).iterdir())


def fingerprint(r):
    rows = [[p.name, p.lstat().st_size, int(p.lstat().st_mtime)] for p in sorted(Path(r['root']).iterdir())]
    return hashlib.sha256(json.dumps([rows, r['php']]).encode()).hexdigest()


def wp_plan(name):
    r = owned(name)
    files = wp_files(r['root'])
    stop = []
    if 'wp-config.php' in files or 'wp-includes' in files:
        stop.append('Bu sitede zaten WordPress var')
    if r['mode'] == 'forward':
        stop.append('Yönlendirme sitesine WordPress kurulmaz')
    if not Path(WP).is_file():
        stop.append('wp-cli kurulu değil')
    return {'domain': r['domain'], 'php': r['php'], 'site_user': r['user'], 'existing_files': files[:50], 'existing_count': len(files),
            'archive': str(HOME / r['domain'] / 'onceki') if files else '', 'blockers': stop, 'fingerprint': fingerprint(r)}


def wp_install(data):
    r = owned(data.get('domain'))
    plan = wp_plan(r['domain'])
    if plan['blockers']:
        raise Blocked(plan['blockers'][0])
    if not hmac.compare_digest(str(data.get('fingerprint') or ''), plan['fingerprint']):
        raise Blocked('Site dosyaları değişti; sayfayı yenileyin')
    title, email = str(data.get('title') or '').strip()[:200], str(data.get('email') or '').strip()
    if not title or title.startswith('-') or not re.fullmatch(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', email):
        raise Blocked('Başlık ya da e-posta geçersiz')
    locale = data.get('locale') if data.get('locale') in LOCALES else 'tr_TR'
    root, user, base = Path(r['root']), r['user'], HOME / r['domain']
    u = pwd.getpwnam(user)
    php = str(LSWS / ('lsphp' + r['php'].replace('.', '')) / 'bin/php')
    old = base / 'onceki' / time.strftime('%Y%m%d-%H%M%S')
    db = user
    dbpass, password, admin = secrets.token_urlsafe(24), secrets.token_urlsafe(18), 'yonetici_' + secrets.token_hex(3)

    def cli(*argv, data=None):
        return run([php, '-d', 'memory_limit=512M', WP, '--path=' + str(root), *argv], 600, data, user, str(root))

    old.mkdir(parents=True, mode=0o700)
    moved = []
    try:
        for n in plan['existing_files']:
            shutil.move(str(root / n), str(old / n))
            moved.append(n)
        sql("CREATE DATABASE `%s` CHARACTER SET utf8mb4; CREATE USER '%s'@'localhost' IDENTIFIED BY '%s'; GRANT ALL ON `%s`.* TO '%s'@'localhost';" % (db, db, dbpass, db, db))
        r['databases'] = [db]
        cli('core', 'download', '--locale=' + locale)
        cli('config', 'create', '--dbname=' + db, '--dbuser=' + db, '--prompt=dbpass', '--skip-check', data=dbpass + '\n')
        cli('config', 'set', 'DISALLOW_FILE_EDIT', 'true', '--raw')
        cli('config', 'set', 'DISABLE_WP_CRON', 'true', '--raw')
        os.chmod(str(root / 'wp-config.php'), 0o640)
        cli('core', 'install', '--url=' + url(r['domain']), '--title=' + title, '--admin_user=' + admin, '--admin_email=' + email, '--skip-email', '--prompt=admin_password', data=password + '\n')
        cli('core', 'is-installed')
        cli('rewrite', 'structure', '/%postname%/')
        cli('option', 'update', 'blog_public', '0' if ':' in url(r['domain'])[8:] else '1')
    except Exception:
        with contextlib.suppress(Exception):
            sql("DROP DATABASE IF EXISTS `%s`; DROP USER IF EXISTS '%s'@'localhost';" % (db, db))
        for p in list(root.iterdir()):
            shutil.rmtree(str(p)) if p.is_dir() and not p.is_symlink() else p.unlink()
        for n in moved:
            shutil.move(str(old / n), str(root / n))
        raise
    r['mode'] = 'wordpress'
    write(STATE / (r['domain'] + '.json'), json.dumps(r, ensure_ascii=False, indent=1))
    write_cron()
    return {'domain': r['domain'], 'ok': True, 'mode': 'wordpress', 'url': url(r['domain']), 'version': cli('core', 'version'), 'credentials': {'user': admin, 'password': password}}


# --- Panelin dili -------------------------------------------------------------

def inventory():
    rows = []
    for r in records():
        wp = (Path(r['root']) / 'wp-config.php').is_file()
        rows.append({'domain': r['domain'], 'website': True, 'wordpress': wp, 'web_mode': 'forward' if r['mode'] == 'forward' else None, 'url': url(r['domain']) if not r.get('url') else r['url'],
                     'php': r['php'], 'dns_authority': 'external', 'dns_provider': r.get('dns', 'Dış'), 'deletable': not r.get('protected'), 'manage': True, 'kind': r.get('kind', '')})
    return {'netcup': {'rows': rows}}


def plan(data):
    names = list(dict.fromkeys(domain(x) for x in re.split(r'[\s,;]+', str(data.get('domains') or '').strip()) if x))
    if not 1 <= len(names) <= 20:
        raise Blocked('1 ile 20 arasında alan adı yazın')
    mode, php = data.get('mode'), str(data.get('php') or '')
    out = []
    for n in names:
        if mode not in MODES:
            raise Blocked('Tür geçersiz')
        if php not in php_versions():
            raise Blocked('PHP %s bu sunucuda kurulu değil (kurulu: %s)' % (php, ', '.join(php_versions())))
        if record(n) or (HOME / n).exists():
            raise Blocked('Bu alan adı sunucuda zaten var: ' + n)
        steps = [{'action': 'Site', 'detail': 'Kullanıcı, klasör ve web ayarı · PHP ' + php}]
        item = {'domain': n, 'host': 'netcup', 'mode': mode, 'php': php, 'forward': '', 'status': int(data.get('status') or 301)}
        if mode == 'forward':
            item['forward'] = target(data.get('forward'), n)
            steps.append({'action': 'Yönlendirme', 'detail': '%d → %s' % (item['status'], item['forward'])})
        steps.append({'action': 'SSL', 'detail': 'Hazır sertifika kullanılır' if certificate(n) else 'Sertifika yok; alan adı bu sunucuya yöneltilince alınır'})
        out.append(dict(item, steps=steps))
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = 'AGFO'
    sys_version = ''
    sessions, secrets_wp, guard = {}, {}, threading.Lock()

    def log_message(self, *a):
        pass

    def send(self, code, obj, headers=()):
        body = obj if isinstance(obj, bytes) else obj.encode() if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/gzip' if isinstance(obj, bytes) else 'text/html; charset=utf-8' if isinstance(obj, str) else 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def panel(self):
        """Panelin dogrudan istegi: cerez yok, her istekte anahtar."""
        t = self.headers.get('X-AGFO-Token', '')
        return bool(t) and hmac.compare_digest(t.encode(), config()['token'].encode())

    def session(self):
        m = re.search(r'agfodm=([A-Za-z0-9_-]{20,})', self.headers.get('Cookie', ''))
        with self.guard:
            s = self.sessions.get(m.group(1)) if m else None
            return s if s and s['exp'] > time.time() else None

    def do_GET(self):
        u = urlsplit(self.path)
        try:
            if u.path == '/health':
                return self.send(200, {'ok': True, 'version': VERSION})
            t = parse_qs(u.query).get('t', [''])[0]
            if u.path == '/' and t:
                if not hmac.compare_digest(t.encode(), config()['token'].encode()):
                    time.sleep(1)
                    return self.send(403, {'error': 'Giriş reddedildi'})
                key = secrets.token_urlsafe(32)
                with self.guard:
                    now = time.time()
                    for k in [k for k, v in self.sessions.items() if v['exp'] < now]:
                        del self.sessions[k]
                    self.sessions[key] = {'csrf': secrets.token_urlsafe(24), 'exp': now + 8 * 3600}
                return self.send(302, '', [('Location', '/'), ('Set-Cookie', 'agfodm=%s; HttpOnly; SameSite=Strict; Path=/' % key)])
            s = {'csrf': ''} if self.panel() else self.session()
            if not s:
                return self.send(401, {'error': 'Giriş gerekli'})
            if u.path == '/site':
                d = json.loads(JOB.read_text()) if JOB.is_file() else {}
                return self.send(200, dict(site(parse_qs(u.query).get('d', [''])[0]), job=dict(d, busy=LOCK.locked(), result=None)))
            if u.path == '/mail':
                d = json.loads(JOB.read_text()) if JOB.is_file() else {}
                return self.send(200, dict(mail.info() if not LOCK.locked() else {'ready': False, 'suggest': {'host': '', 'webmail': ''}}, job=dict(d, busy=LOCK.locked(), result=None)))
            if u.path == '/':
                return self.send(200, '<meta name="csrf" content="%s">' % s['csrf'])
            if u.path == '/inventory':
                return self.send(200, inventory())
            if u.path == '/jobs':
                d = json.loads(JOB.read_text()) if JOB.is_file() else {}
                return self.send(200, dict(d, busy=LOCK.locked(), dns_jobs=[], mail_jobs=[]))
            if u.path == '/mail/status':
                return self.send(200, {'servers': {}})
            if u.path == '/dns/status':
                return self.send(200, {'rows': [], 'job': None})
            return self.send(404, {'error': 'Bu özellik henüz bağlanmadı'})
        except Blocked as e:
            return self.send(409, {'error': str(e)})
        except Exception as e:
            return self.send(500, {'error': type(e).__name__})

    def job(self, name, work):
        if not LOCK.acquire(blocking=False):
            raise Blocked('Başka bir iş sürüyor')

        def go():
            d = {'name': name, 'state': 'running', 'at': time.time()}
            try:
                write(JOB, json.dumps(d))
                rows = work()
                d.update(state='completed', result={'rows': rows})
            except Blocked as e:
                d.update(state='failed', error=str(e))
            except Exception as e:
                d.update(state='failed', error=type(e).__name__)
            finally:
                write(JOB, json.dumps(d, ensure_ascii=False))
                LOCK.release()
        threading.Thread(target=go, daemon=False).start()
        return self.send(202, {'accepted': True})

    def do_POST(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if not 0 < n <= 200000 or self.headers.get('Content-Type') != 'application/json':
                return self.send(400, {'error': 'Geçersiz istek'})
            data = json.loads(self.rfile.read(n))
            trusted = self.panel()
            s = {'csrf': ''} if trusted else self.session()
            if not s:
                return self.send(401, {'error': 'Giriş gerekli'})
            if not isinstance(data, dict) or not (trusted or hmac.compare_digest(self.headers.get('X-CSRF-Token', ''), s['csrf'])):
                return self.send(403, {'error': 'İstek reddedildi'})
            path = urlsplit(self.path).path
            if path == '/plan':
                return self.send(200, plan(data))
            if path == '/apply':
                items = data.get('items')
                if data.get('confirm') != 'APPLY-WEB' or not isinstance(items, list) or not 1 <= len(items) <= 20:
                    raise Blocked('Onay gerekli')
                args = [{k: i.get(k) for k in ('mode', 'php', 'forward', 'status')} | {'name': domain(i.get('domain'))} for i in items]
                return self.job('Site açma', lambda: [create(**a) for a in args])
            if path == '/mail/install':
                return self.job('Mail kurulumu', lambda: [mail.install(data)])
            if path == '/mail/host':
                return self.job('Mail adı ve sertifikası', lambda: [mail.own_host(data.get('domain'))])
            if path == '/mail/remove':
                return self.job('Mail kaldırma', lambda: [mail.remove(data.get('confirm'))])
            if path == '/mail/do':
                if not LOCK.acquire(blocking=False):
                    raise Blocked('Başka bir iş sürüyor')
                try:
                    return self.send(200, mail.do(data))
                finally:
                    LOCK.release()
            if path.startswith('/site/'):
                name = domain(data.get('domain'))
                if path == '/site/php':
                    return self.job('PHP sürümü', lambda: [set_php(name, str(data.get('php') or ''))])
                if path == '/site/php-restart':
                    return self.job('PHP yeniden başlatma', lambda: [restart_php(name)])
                if path == '/site/ssl':
                    return self.job('SSL', lambda: [set_ssl(name)])
                db = str(data.get('db') or '')
                if path == '/site/db/dump':
                    site_db(name, db, False)
                    return self.send(200, dump(db))
                quick = {'/site/db/create': lambda: db_create(name, data.get('label')), '/site/db/password': lambda: db_password(name, db),
                         '/site/db/delete': lambda: db_delete(name, db, data.get('confirm'))}.get(path)
                if quick:
                    if not LOCK.acquire(blocking=False):
                        raise Blocked('Başka bir iş sürüyor')
                    try:
                        return self.send(200, quick())
                    finally:
                        LOCK.release()
            if path == '/wp/plan':
                return self.send(200, wp_plan(data.get('domain')))
            if path == '/wp/apply':
                if data.get('confirm') != 'WP-INSTALL':
                    raise Blocked('Onay gerekli')

                def install():
                    r = wp_install(data)
                    with self.guard:
                        self.secrets_wp[r['domain']] = dict(r.pop('credentials'), exp=time.time() + 1800)
                    return [r]
                return self.job('WordPress kurulumu', install)
            if path == '/wp/credentials':
                with self.guard:
                    c = self.secrets_wp.pop(str(data.get('domain') or ''), None)
                return self.send(200, {'user': c['user'], 'password': c['password']} if c and c['exp'] > time.time() else {})
            if path == '/delete/plan':
                return self.send(200, delete_plan(data.get('domain')))
            if path == '/delete/apply':
                if data.get('action') != 'delete' or data.get('confirm_word') != 'SİL':
                    raise Blocked('Onay gerekli')
                name, confirm = owned(data.get('domain'))['domain'], data.get('confirm')
                if str(confirm or '').strip().lower() != name:
                    raise Blocked('Silmek için alan adını aynen yazın')
                return self.job('Site silme', lambda: [delete(name, confirm)])
            return self.send(404, {'error': 'Bu özellik henüz bağlanmadı'})
        except Blocked as e:
            return self.send(409, {'error': str(e)})
        except (ValueError, KeyError, TypeError):
            return self.send(400, {'error': 'Geçersiz istek'})
        except Exception as e:
            return self.send(500, {'error': type(e).__name__})


mail.core = sys.modules[__name__]


def main():
    ap = argparse.ArgumentParser(prog='agfo-motor')
    ap.add_argument('--version', action='version', version=VERSION)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('serve')
    sub.add_parser('list')
    c = sub.add_parser('create')
    c.add_argument('domain')
    c.add_argument('--mode', choices=MODES, default='site')
    c.add_argument('--to', default='')
    c.add_argument('--php', default='8.4')
    for n in ('php', 'ssl', 'show'):
        x = sub.add_parser(n)
        x.add_argument('domain')
        if n == 'php':
            x.add_argument('version')
    x = sub.add_parser('mail-setup')
    x.add_argument('host')
    x = sub.add_parser('mail-host')
    x.add_argument('host')
    x = sub.add_parser('acme-hook')
    x.add_argument('op', choices=['add', 'remove'])
    x = sub.add_parser('mail-remove')
    x.add_argument('host')
    x = sub.add_parser('webmail-setup')
    x.add_argument('host')
    d = sub.add_parser('delete')
    d.add_argument('domain')
    d.add_argument('--yes', action='store_true')
    a = ap.parse_args()
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    ARCHIVE.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        if a.cmd == 'serve':
            ThreadingHTTPServer(('127.0.0.1', int(config().get('port', 18825))), Handler).serve_forever()
        elif a.cmd == 'list':
            for r in inventory()['netcup']['rows']:
                print('%-32s %-10s PHP %s%s' % (r['domain'], 'WordPress' if r['wordpress'] else r['kind'] or r['web_mode'] or 'site', r['php'], '' if r['deletable'] else '  korunan'))
        elif a.cmd == 'acme-hook':
            mail.acme_hook(a.op)
        elif a.cmd in ('mail-setup', 'webmail-setup', 'mail-remove', 'mail-host'):
            print(json.dumps({'mail-setup': mail.setup, 'webmail-setup': mail.webmail_setup, 'mail-remove': mail.remove, 'mail-host': mail.own_host}[a.cmd](a.host), ensure_ascii=False))
        elif a.cmd in ('php', 'ssl', 'show'):
            print(json.dumps({'php': lambda: set_php(a.domain, a.version), 'ssl': lambda: set_ssl(a.domain), 'show': lambda: site(a.domain)}[a.cmd](), ensure_ascii=False))
        elif a.cmd == 'create':
            print(json.dumps(create(a.domain, a.mode, a.php, a.to), ensure_ascii=False))
        else:
            if not a.yes:
                raise Blocked('Silmek için --yes ekleyin')
            print(json.dumps(delete(a.domain, a.domain), ensure_ascii=False))
    except Blocked as e:
        raise SystemExit('Durdu: ' + str(e))


if __name__ == '__main__':
    main()
