"""AGFO Motor, mail: Postfix + Dovecot + Rspamd. Kayit /var/lib/agfo/mail.json; ayar dosyalari buradan uretilir."""
import contextlib
import hashlib
import json
import os
import pwd
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import urllib.request
from email.message import EmailMessage
from pathlib import Path

core = None  # agfo-motor.py: Blocked, run, write, domain, size, config
STATE = Path('/var/lib/agfo/mail.json')
BOX = Path('/var/vmail')
PF = Path('/etc/postfix/agfo')
USERS = Path('/etc/dovecot/agfo-users')
DKIM = Path('/var/lib/rspamd/dkim')
SELECTOR = 'agfo'
LOCAL = re.compile(r'^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$')
HOST = re.compile(r'^(?=.{4,253}$)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}$')
MODES = ('off', 'direct', 'relay')
MASTER = Path('/etc/dovecot/agfo-master')
SNAPPY = ('3.3.3', 'fc94480050e3d8a4dea4911561444a09ca881f17a46e527fa75ff830217ab88d')
PACKAGES = ['postfix', 'dovecot-imapd', 'dovecot-lmtpd', 'dovecot-sieve', 'rspamd']

DOVECOT = '''# AGFO Motor
protocols = imap lmtp
mail_location = maildir:/var/vmail/%%d/%%n/Maildir
auth_mechanisms = plain login
disable_plaintext_auth = yes
auth_master_user_separator = *
passdb {
  driver = passwd-file
  master = yes
  args = scheme=SHA512-CRYPT /etc/dovecot/agfo-master
  result_success = continue
}
passdb {
  driver = passwd-file
  args = scheme=BLF-CRYPT username_format=%%u /etc/dovecot/agfo-users
}
userdb {
  driver = static
  args = uid=vmail gid=vmail home=/var/vmail/%%d/%%n
}
service imap-login {
  inet_listener imap {
    address = 127.0.0.1
  }
  inet_listener imaps {
    port = 993
    ssl = yes
  }
}
service lmtp {
  unix_listener /var/spool/postfix/private/dovecot-lmtp {
    mode = 0600
    user = postfix
    group = postfix
  }
}
service auth {
  unix_listener /var/spool/postfix/private/auth {
    mode = 0600
    user = postfix
    group = postfix
  }
}
ssl = required
ssl_min_protocol = TLSv1.2
ssl_cert = <%(cert)s/fullchain.pem
ssl_key = <%(cert)s/privkey.pem
namespace inbox {
  mailbox Drafts {
    auto = subscribe
  }
  mailbox Sent {
    auto = subscribe
  }
  mailbox Junk {
    auto = subscribe
  }
  mailbox Trash {
    auto = subscribe
  }
}
protocol lmtp {
  mail_plugins = $mail_plugins sieve
}
plugin {
  sieve_before = /etc/dovecot/agfo-before.sieve
}
'''
RSPAMD = {
    'worker-proxy.inc': 'milter = yes;\ntimeout = 120s;\nupstream "local" {\n  default = yes;\n  self_scan = yes;\n}\n',
    'worker-normal.inc': 'enabled = false;\n',
    'worker-controller.inc': 'enabled = false;\n',
    'dkim_signing.conf': 'enabled = true;\npath = "/var/lib/rspamd/dkim/$domain.$selector.key";\nselector = "%s";\nsign_authenticated = true;\nsign_local = true;\nuse_domain = "header";\nuse_esld = false;\nallow_username_mismatch = true;\n' % SELECTOR,
    'milter_headers.conf': 'use = ["x-spam-status", "authentication-results"];\n',
    'actions.conf': 'reject = 15;\nadd_header = 6;\ngreylist = null;\n',
}


def state():
    d = json.loads(STATE.read_text()) if STATE.is_file() else {}
    d.setdefault('domains', {})
    d.setdefault('out', {'mode': 'off'})
    return d


def ready():
    return STATE.is_file() and Path('/usr/sbin/postfix').is_file()


def host():
    return core.config().get('mail_host') or ''


def split(email):
    local, _, name = str(email or '').strip().lower().rpartition('@')
    name = core.domain(name)
    if not LOCAL.fullmatch(local) or '..' in local:
        raise core.Blocked('Geçersiz mail adresi')
    return local, name


def owned(d, name):
    if name not in d['domains']:
        raise core.Blocked(name + ' için mail açık değil')
    return d['domains'][name]


# --- Kurulum (bir kez; yeniden calistirilabilir) --------------------------------

def setup(name):
    name = str(name).strip().lower()
    if not HOST.fullmatch(name):
        raise core.Blocked('Mail sunucusu adı geçersiz')
    cert = core.certificate(name)
    if not cert:
        raise core.Blocked(name + ' için sertifika yok')
    env = dict(os.environ, DEBIAN_FRONTEND='noninteractive')
    subprocess.run(['debconf-set-selections'], input='postfix postfix/main_mailer_type select Internet Site\npostfix postfix/mailname string %s\n' % name, text=True, check=True)
    p = subprocess.run(['apt-get', 'install', '-y', '-q', '--no-install-recommends', *PACKAGES], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode:
        raise core.Blocked('Paketler kurulamadı: ' + p.stdout.strip().splitlines()[-1][:200])
    try:
        pwd.getpwnam('vmail')
    except KeyError:
        core.run(['useradd', '--system', '--uid', '5000', '--home-dir', str(BOX), '--shell', '/usr/sbin/nologin', '--user-group', 'vmail'])
    v = pwd.getpwnam('vmail')
    BOX.mkdir(mode=0o750, exist_ok=True)
    os.chown(str(BOX), v.pw_uid, v.pw_gid)
    PF.mkdir(mode=0o755, exist_ok=True)
    os.chmod(str(PF), 0o755)

    conf = json.loads(core.CONF.read_text())
    conf['mail_host'] = name
    core.write(core.CONF, json.dumps(conf))

    # Dovecot: sistem kullanicilariyla giris kapali
    auth = Path('/etc/dovecot/conf.d/10-auth.conf')
    core.write(auth, re.sub(r'(?m)^!include auth-system\.conf\.ext', '#!include auth-system.conf.ext', auth.read_text()), 0o644)
    core.write('/etc/dovecot/conf.d/99-agfo.conf', DOVECOT % {'cert': cert}, 0o644)
    if not MASTER.is_file():
        master_write('')
    sieve = Path('/etc/dovecot/agfo-before.sieve')
    core.write(sieve, 'require ["fileinto"];\nif header :is "X-Spam" "Yes" {\n  fileinto "Junk";\n  stop;\n}\n', 0o644)
    core.run(['sievec', str(sieve)])
    os.chmod(str(sieve.with_suffix('.svbin')), 0o644)

    # Rspamd: spam denetimi ve DKIM imzasi
    r = pwd.getpwnam('_rspamd')
    DKIM.mkdir(mode=0o750, exist_ok=True)
    os.chown(str(DKIM), r.pw_uid, r.pw_gid)
    for n, text in RSPAMD.items():
        core.write(Path('/etc/rspamd/local.d') / n, text, 0o644)

    subprocess.run(['systemctl', 'stop', 'postfix'])  # dinleme ayari calisirken degismez
    main = {
        'myhostname': name, 'mydestination': 'localhost', 'mynetworks': '127.0.0.0/8 [::1]/128', 'inet_interfaces': 'all', 'inet_protocols': 'ipv4', 'biff': 'no',
        'smtpd_banner': '$myhostname ESMTP', 'recipient_delimiter': '+', 'mailbox_size_limit': '0', 'virtual_mailbox_limit': '0', 'message_size_limit': '52428800',
        'virtual_mailbox_domains': 'texthash:%s/domains' % PF, 'virtual_mailbox_maps': 'texthash:%s/mailboxes' % PF, 'virtual_alias_maps': 'texthash:%s/aliases' % PF,
        'virtual_transport': 'lmtp:unix:private/dovecot-lmtp', 'smtpd_sender_login_maps': 'texthash:%s/mailboxes' % PF,
        'smtpd_sasl_type': 'dovecot', 'smtpd_sasl_path': 'private/auth', 'smtpd_sasl_auth_enable': 'no', 'smtpd_sasl_security_options': 'noanonymous',
        'smtpd_tls_cert_file': cert + '/fullchain.pem', 'smtpd_tls_key_file': cert + '/privkey.pem', 'smtpd_tls_security_level': 'may', 'smtpd_tls_auth_only': 'yes',
        'smtpd_tls_protocols': '>=TLSv1.2', 'smtpd_tls_mandatory_protocols': '>=TLSv1.2', 'smtp_tls_CApath': '/etc/ssl/certs',
        'smtpd_helo_required': 'yes', 'disable_vrfy_command': 'yes', 'smtpd_relay_restrictions': 'permit_mynetworks, permit_sasl_authenticated, reject_unauth_destination',
        'smtpd_recipient_restrictions': 'reject_unauth_pipelining, permit', 'smtpd_milters': 'inet:127.0.0.1:11332', 'non_smtpd_milters': 'inet:127.0.0.1:11332', 'milter_default_action': 'accept',
    }
    core.run(['postconf', '-e', *['%s=%s' % kv for kv in main.items()]])
    for service, wrap in (('submission', 'no'), ('submissions', 'yes')):
        core.run(['postconf', '-M', '%s/inet=%s inet n - y - - smtpd' % (service, service)])
        for k, val in {'smtpd_tls_wrappermode': wrap, 'smtpd_tls_security_level': 'encrypt', 'smtpd_sasl_auth_enable': 'yes', 'smtpd_client_restrictions': 'permit_sasl_authenticated,reject',
                       'smtpd_sender_restrictions': 'reject_sender_login_mismatch', 'smtpd_relay_restrictions': 'permit_sasl_authenticated,reject'}.items():
            core.run(['postconf', '-P', '%s/inet/%s=%s' % (service, k, val)])
    d = state()
    save(d)
    apply(d)
    hook = Path('/etc/letsencrypt/renewal-hooks/deploy/agfo-mail')
    if hook.parent.is_dir():  # yenilenen sertifikayi mail de alsin
        core.write(hook, '#!/bin/sh\nsystemctl reload postfix dovecot\n', 0o755)
    for s in ('rspamd', 'dovecot', 'postfix'):
        core.run(['systemctl', 'enable', '--quiet', s], 60)
        core.run(['systemctl', 'restart', s], 120)
    return {'ok': True, 'host': name}


# --- Webmail: SnappyMail, panelden tek tikla giris ---------------------------------

INI = '''[webmail]
title = "AGFO Webmail"
loading_description = "AGFO Webmail"
theme = "AGFO@custom"
language = "tr"
attachment_size_limit = 25

[security]
allow_admin_panel = Off
cookie_samesite = "Strict"
secfetch_allow = "mode=navigate,dest=document,site=cross-site;mode=navigate,dest=document,site=same-site"

[plugins]
enable = On
enabled_list = "agfo-sso"

[logs]
enable = Off
'''


def master_write(text):
    core.write(MASTER, text, 0o640)
    os.chown(str(MASTER), 0, pwd.getpwnam('dovecot').pw_gid)


def webmail_setup(name):
    if not ready():
        raise core.Blocked('Önce mail kurulmalı')
    name, (version, digest) = core.domain(name), SNAPPY
    r = core.record(name)
    if r and r.get('kind') != 'Webmail':
        raise core.Blocked(name + ' başka bir site')
    if not r and not core.certificate(name):
        raise core.Blocked(name + ' için sertifika yok')
    with tempfile.TemporaryDirectory() as tmp:
        tgz = Path(tmp) / 's.tgz'
        with urllib.request.urlopen('https://github.com/the-djmaze/snappymail/releases/download/v%s/snappymail-%s.tar.gz' % (version, version), timeout=120) as q:
            tgz.write_bytes(q.read(50000000))
        if hashlib.sha256(tgz.read_bytes()).hexdigest() != digest:
            raise core.Blocked('SnappyMail paketi doğrulanamadı')
        src = Path(tmp) / 'x'
        src.mkdir()
        core.run(['tar', 'xzf', str(tgz), '-C', str(src), '--no-same-owner'])
        if not r:
            core.create(name, 'site', '8.3' if '8.3' in core.php_versions() else core.php_versions()[-1])
            r = core.record(name)
            r.update(kind='Webmail', protected=True)
            core.save(r)
        root, u = Path(r['root']), pwd.getpwnam(r['user'])
        data = root.parent / 'snappymail-data'
        base = data / '_data_/_default_'
        with contextlib.suppress(FileNotFoundError):
            (root / 'index.html').unlink()
        shutil.copytree(str(src / 'snappymail'), str(root / 'snappymail'), dirs_exist_ok=True)
        shutil.copy(str(src / 'index.php'), str(root / 'index.php'))
        core.write(root / 'include.php', "<?php\ndefine('APP_DATA_FOLDER_PATH', dirname(__DIR__) . '/snappymail-data/');\n", 0o644)
        here = Path(__file__).resolve().parent / 'webmail'
        for p in (base / 'configs', base / 'domains', base / 'plugins/agfo-sso', root / 'themes/AGFO'):
            p.mkdir(parents=True, exist_ok=True)
        shutil.copy(str(here / 'agfo-theme.css'), str(root / 'themes/AGFO/styles.css'))
        shutil.copy(str(here / 'agfo-sso-plugin.php'), str(base / 'plugins/agfo-sso/index.php'))
        if not (base / 'configs/application.ini').is_file():
            core.write(base / 'configs/application.ini', INI)
        tls = {'verify_peer': False, 'verify_peer_name': False, 'allow_self_signed': False, 'SNI_enabled': True, 'disable_compression': True, 'security_level': 1}  # ayni makine
        link = lambda port, kind: {'host': '127.0.0.1', 'port': port, 'type': kind, 'timeout': 60, 'shortLogin': False, 'lowerLogin': True, 'sasl': ['PLAIN', 'LOGIN'], 'ssl': tls}
        core.write(base / 'domains/default.json', json.dumps({'IMAP': link(993, 1), 'SMTP': dict(link(587, 2), useAuth=True, setSender=False, usePhpMail=False), 'Sieve': dict(link(4190, 2), enabled=False), 'whiteList': ''}, indent=1))
        if not (data / 'agfo-sso.json').is_file() or not MASTER.read_text().strip():
            word = secrets.token_urlsafe(36)
            h = core.run(['doveadm', 'pw', '-s', 'SHA512-CRYPT'], 30, word + '\n' + word + '\n').splitlines()[-1]
            master_write('agfo_webmail:%s::::::allow_nets=127.0.0.1/32\n' % h)  # yalniz bu makineden
            core.write(data / 'agfo-sso.json', json.dumps({'master_user': 'agfo_webmail', 'master_password': word}))
        for top, folder, file in ((data, 0o700, 0o600), (root, 0o755, 0o644)):
            for p in [top, *top.rglob('*')]:
                os.chown(str(p), u.pw_uid, u.pw_gid)
                os.chmod(str(p), folder if p.is_dir() else file)
        os.chown(str(root), u.pw_uid, pwd.getpwnam('nobody').pw_gid)
        os.chmod(str(root), 0o750)
        sso = root.parent / 'agfo-sso.php'
        shutil.copy(str(here / 'agfo-sso.php'), str(sso))
        os.chown(str(sso), 0, u.pw_gid)
        os.chmod(str(sso), 0o640)
    conf = json.loads(core.CONF.read_text())
    conf['webmail'] = name
    core.write(core.CONF, json.dumps(conf))
    return {'ok': True, 'url': core.url(name), 'version': version}


def webmail(data):
    """Var olan adres icin tek kullanimlik giris adresi (yaklasik 10 sn gecerli)."""
    local, name = split(data.get('email'))
    if local not in owned(state(), name)['accounts']:
        raise core.Blocked('Adres bulunamadı')
    r = core.record(core.config().get('webmail') or '-')
    if not r:
        raise core.Blocked('Webmail kurulu değil')
    h = core.run([str(core.LSWS / ('lsphp%s/bin/php' % r['php'].replace('.', ''))), str(Path(r['root']).parent / 'agfo-sso.php'), '%s@%s' % (local, name)], 30, user=r['user'])
    if not re.fullmatch(r'[0-9a-f]{20,128}', h):
        raise core.Blocked('Webmail girişi hazırlanamadı')
    return {'url': core.url(r['domain']) + '/?sso&hash=' + h}


# --- Kayit ve ayar dosyalari ------------------------------------------------------

def save(d):
    core.write(STATE, json.dumps(d, ensure_ascii=False, indent=1))


def apply(d):
    domains, boxes, users, aliases = [], [], [], []
    for name, x in sorted(d['domains'].items()):
        domains.append(name + ' ok')
        for local, a in sorted(x['accounts'].items()):
            boxes.append('%s@%s %s@%s' % (local, name, local, name))
            users.append('%s@%s:%s' % (local, name, a['hash']))
        for local, to in sorted(x['aliases'].items()):
            aliases.append('%s@%s %s' % (local, name, ', '.join(to)))
    for f, rows in (('domains', domains), ('mailboxes', boxes), ('aliases', aliases)):
        core.write(PF / f, ''.join(r + '\n' for r in rows), 0o644)
    core.write(USERS, ''.join(u + '\n' for u in users), 0o640)
    os.chown(str(USERS), 0, pwd.getpwnam('dovecot').pw_gid)
    out = d['out']
    relay = '[%s]:%d' % (out['host'], out['port']) if out['mode'] == 'relay' else ''
    core.write(PF / 'sasl', '%s %s:%s\n' % (relay, out['user'], out['password']) if relay else '', 0o600)
    core.run(['postconf', '-e',
              'default_transport=' + ('error:5.7.1 Bu sunucudan disariya mail kapali' if out['mode'] == 'off' else 'smtp'), 'relayhost=' + relay,
              'smtp_sasl_auth_enable=' + ('yes' if relay else 'no'), 'smtp_sasl_password_maps=' + ('texthash:%s/sasl' % PF if relay else ''),
              'smtp_sasl_security_options=noanonymous', 'smtp_tls_security_level=' + ('encrypt' if relay else 'may')])
    if subprocess.run(['systemctl', 'is-active', '--quiet', 'postfix']).returncode == 0:
        core.run(['postfix', 'reload'], 30)


def commit(change):
    """Degisikligi yazar; ayar uygulanamazsa eskisine doner."""
    d = state()
    old = json.dumps(d)
    out = change(d)
    save(d)
    try:
        apply(d)
    except core.Blocked:
        save(json.loads(old))
        apply(json.loads(old))
        raise
    return out


def hashed(password):
    if not 12 <= len(password) <= 128 or any(ord(c) < 32 for c in password):
        raise core.Blocked('Şifre 12-128 karakter olmalı')
    out = core.run(['doveadm', 'pw', '-s', 'BLF-CRYPT'], 30, password + '\n' + password + '\n').splitlines()[-1]
    if not out.startswith('{BLF-CRYPT}$2'):
        raise core.Blocked('Şifre hazırlanamadı')
    return out


def dkim(name):
    """Alan adinin DKIM anahtari; yoksa uretilir. DNS'e yazilacak degeri dondurur."""
    key = DKIM / ('%s.%s.key' % (name, SELECTOR))
    if not key.is_file():
        r = pwd.getpwnam('_rspamd')
        text = core.run(['openssl', 'genrsa', '-traditional', '2048'], 60)
        core.write(key, text + '\n', 0o600)
        os.chown(str(key), r.pw_uid, r.pw_gid)
    der = core.run(['openssl', 'rsa', '-in', str(key), '-pubout'], 30)
    return 'v=DKIM1; k=rsa; p=' + ''.join(x for x in der.splitlines() if not x.startswith('-'))


def records(name):
    return [{'type': 'MX', 'name': name, 'value': '10 ' + host()}, {'type': 'TXT', 'name': name, 'value': 'v=spf1 mx ~all'},
            {'type': 'TXT', 'name': '%s._domainkey.%s' % (SELECTOR, name), 'value': dkim(name)}, {'type': 'TXT', 'name': '_dmarc.' + name, 'value': 'v=DMARC1; p=quarantine'}]


# --- Islemler ---------------------------------------------------------------------

def info():
    if not ready():
        return {'ready': False}
    d = state()
    rows = [{'domain': n, 'dns': records(n), 'accounts': [{'email': '%s@%s' % (a, n), 'size': core.size(BOX / n / a)} for a in sorted(x['accounts'])],
             'aliases': [{'email': '%s@%s' % (a, n), 'to': to} for a, to in sorted(x['aliases'].items())]} for n, x in sorted(d['domains'].items())]
    return {'ready': True, 'host': host(), 'webmail': bool(core.config().get('webmail')), 'out': {k: d['out'].get(k) for k in ('mode', 'host', 'port', 'user')}, 'domains': rows,
            'free': [r['domain'] for r in core.records() if r['domain'] not in d['domains'] and r.get('kind') != 'Panel']}


def domain_add(data):
    name = core.domain(data.get('domain'))

    def change(d):
        if name in d['domains']:
            raise core.Blocked(name + ' için mail zaten açık')
        d['domains'][name] = {'accounts': {}, 'aliases': {}}
    dkim(name)
    commit(change)
    return {'ok': True, 'domain': name}


def domain_remove(data):
    name = core.domain(data.get('domain'))

    def change(d):
        x = owned(d, name)
        if x['accounts'] or x['aliases']:
            raise core.Blocked('Önce adresleri ve yönlendirmeleri silin')
        del d['domains'][name]
    commit(change)
    return {'ok': True}


def account(data, new):
    local, name = split(data.get('email'))
    word = str(data.get('password') or '')
    made = word == ''
    if made:
        word = secrets.token_urlsafe(15)
    h = hashed(word)

    def change(d):
        x = owned(d, name)
        if new and (local in x['accounts'] or local in x['aliases']):
            raise core.Blocked('Bu adres zaten var')
        if not new and local not in x['accounts']:
            raise core.Blocked('Adres bulunamadı')
        x['accounts'][local] = {'hash': h}
    commit(change)
    if not new:
        subprocess.run(['doveadm', 'kick', '%s@%s' % (local, name)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {'email': '%s@%s' % (local, name), 'host': host(), **({'password': word} if made else {})}


def account_delete(data):
    local, name = split(data.get('email'))

    def change(d):
        if owned(d, name)['accounts'].pop(local, None) is None:
            raise core.Blocked('Adres bulunamadı')
    commit(change)
    subprocess.run(['doveadm', 'kick', '%s@%s' % (local, name)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {'ok': True}


def alias_set(data):
    local, name = split(data.get('email'))
    to = list(dict.fromkeys('%s@%s' % split(x) for x in re.split(r'[\s,;]+', str(data.get('to') or '').strip()) if x))
    if not 1 <= len(to) <= 20 or '%s@%s' % (local, name) in to:
        raise core.Blocked('1-20 hedef adres yazın; adres kendisine yönlendirilemez')

    def change(d):
        x = owned(d, name)
        if local in x['accounts']:
            raise core.Blocked('Bu adres bir mail kutusu')
        x['aliases'][local] = to
    commit(change)
    return {'ok': True}


def alias_delete(data):
    local, name = split(data.get('email'))

    def change(d):
        if owned(d, name)['aliases'].pop(local, None) is None:
            raise core.Blocked('Yönlendirme bulunamadı')
    commit(change)
    return {'ok': True}


def out_set(data):
    mode = data.get('mode')
    if mode not in MODES:
        raise core.Blocked('Gönderim türü geçersiz')
    new = {'mode': mode}
    if mode == 'relay':
        h, port, user, word = str(data.get('host') or '').strip().lower(), int(data.get('port') or 587), str(data.get('user') or '').strip(), str(data.get('password') or '')
        old = state()['out']
        if not word and old.get('host') == h and old.get('user') == user:
            word = old.get('password', '')
        if not HOST.fullmatch(h) or port not in (587, 2587) or not re.fullmatch(r'[^\s:]{1,200}', user) or not re.fullmatch(r'\S{1,300}', word):
            raise core.Blocked('Sunucu, kullanıcı ya da şifre geçersiz')
        new.update(host=h, port=port, user=user, password=word)
    commit(lambda d: d.__setitem__('out', new))
    return {'ok': True}


def probe(data):
    """Adrese sunucunun icinden mail atar, kutuya dustugunu ve imzalandigini dogrular, sonra siler."""
    local, name = split(data.get('email'))
    if local not in owned(state(), name)['accounts']:
        raise core.Blocked('Adres bulunamadı')
    email, word = '%s@%s' % (local, name), secrets.token_hex(12)
    m = EmailMessage()
    m['From'], m['To'], m['Subject'], m['X-AGFO-Test'] = 'postmaster@' + name, email, 'AGFO deneme', word
    m['Message-ID'], m['Date'] = '<%s@%s>' % (word, name), time.strftime('%a, %d %b %Y %H:%M:%S +0000', time.gmtime())
    m.set_content('Deneme maili.')
    t = time.time()
    core.run(['sendmail', '-f', 'postmaster@' + name, email], 30, m.as_string())
    while time.time() - t < 25:
        time.sleep(0.5)
        for folder in ('INBOX', 'Junk'):
            head = subprocess.run(['doveadm', 'fetch', '-u', email, 'hdr', 'mailbox', folder, 'header', 'X-AGFO-Test', word], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
            if word in head:
                subprocess.run(['doveadm', 'expunge', '-u', email, 'mailbox', folder, 'header', 'X-AGFO-Test', word], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return {'ok': True, 'seconds': round(time.time() - t, 1), 'signed': 'DKIM-Signature:' in head, 'folder': folder}
    raise core.Blocked('Deneme maili 25 saniyede kutuya düşmedi')


OPS = {'domain-add': domain_add, 'domain-remove': domain_remove, 'account-add': lambda d: account(d, True), 'account-password': lambda d: account(d, False), 'account-delete': account_delete,
       'alias-set': alias_set, 'alias-delete': alias_delete, 'out': out_set, 'probe': probe, 'webmail': webmail}


def do(data):
    if not ready():
        raise core.Blocked('Bu sunucuda mail kurulu değil')
    op = OPS.get(data.get('op'))
    if not op:
        raise core.Blocked('Geçersiz işlem')
    return op(data)
