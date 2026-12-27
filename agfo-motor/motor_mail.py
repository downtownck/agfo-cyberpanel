"""AGFO Motor, mail: Postfix + Dovecot + Rspamd. Kayit /var/lib/agfo/mail.json; ayar dosyalari buradan uretilir."""
import contextlib
import hashlib
import http.client
import json
import os
import pwd
import re
import secrets
import shutil
import socket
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
SELECTOR = 'default'
GATE = Path('/var/lib/agfo/mail-kapi.sock')
PROVIDERS = ('self', 'm365', 'google', 'purelymail', 'cybermail', 'mxroute', 'migadu', 'none')
RELAYS = ('', 'ses', 'brevo', 'smtp2go', 'mailgun')
LOCAL = re.compile(r'^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$')
HOST = re.compile(r'^(?=.{4,253}$)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}$')
MODES = ('off', 'direct', 'relay')
MASTER = Path('/etc/dovecot/agfo-master')
SNAPPY = ('3.3.3', 'fc94480050e3d8a4dea4911561444a09ca881f17a46e527fa75ff830217ab88d')
PACKAGES = ['postfix', 'dovecot-imapd', 'dovecot-lmtpd', 'dovecot-sieve', 'rspamd', 'nftables', 'bind9-dnsutils']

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
    if d['domains'].get(name, {}).get('provider', 'self') != 'self' or name not in d['domains']:
        raise core.Blocked(name + ' için mail açık değil')
    return d['domains'][name]


# --- Ana makine: kutudaysak DNS, gelen yol ve cikis izni oradan istenir ------------

# Kutunun kendi duvarinda gelen 25 yalniz ana makineden acilir (tablo varsa)
GELEN = '''ExecStart=/bin/sh -c 'nft list chain inet agfo input >/dev/null 2>&1 || exit 0; nft list chain inet agfo input | grep -q agfo-mail-gelen || nft add rule inet agfo input ip saddr %s tcp dport 25 accept comment agfo-mail-gelen'
'''

ISTEMCI = '''ExecStart=/bin/sh -c 'nft list chain inet agfo input >/dev/null 2>&1 || exit 0; nft list chain inet agfo input | grep -q agfo-mail-istemci || nft add rule inet agfo input ip saddr 100.64.0.0/10 tcp dport { 587, 993 } accept comment agfo-mail-istemci'
'''


class Unix(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(90)
        self.sock.connect(str(GATE))


def gate(method, path, data=None):
    c = Unix('kapi')
    try:
        c.request(method, path, json.dumps(data) if data is not None else None, {'Content-Type': 'application/json'})
        r = c.getresponse()
        out = json.loads(r.read())
    except (OSError, ValueError, http.client.HTTPException):
        raise core.Blocked('Ana makinenin mail kapısı yanıt vermedi') from None
    finally:
        c.close()
    if r.status != 200:
        raise core.Blocked(str(out.get('error') or 'Ana makine isteği reddetti'))
    return out


def net():
    """Disaridan gorunen adres ve adlar. Kapi yoksa sunucu dogrudan internettedir."""
    if GATE.exists():
        i = gate('GET', '/info')
        return {'gate': True, 'ip': i['ip'], 'mx': i['mx'], 'helo': i['mx'], 'relay_ip': i['relay_ip'], 'dns': i['domains']}
    m = re.search(r'src (\S+)', core.run(['ip', '-4', 'route', 'get', '1.1.1.1'], 10))
    ip, name = m.group(1) if m else '', host()
    with contextlib.suppress(OSError):  # gonderirken kayitli adimizi soyleriz
        ptr = socket.gethostbyaddr(ip)[0].lower()
        if socket.gethostbyname(ptr) == ip:
            name = ptr
    return {'gate': False, 'ip': ip, 'mx': host(), 'helo': name, 'relay_ip': '', 'dns': []}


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
    if GATE.exists():  # Outlook ve telefon portlari ana makinede acilir
        conf['mail_ports'] = gate('GET', '/info')['client']
        gate('POST', '/client', {'on': True})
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
    n = net()
    core.write('/etc/rspamd/local.d/options.inc', 'local_addrs = ["127.0.0.0/8", "::1"];\n', 0o644)
    core.write('/etc/rspamd/local.d/external_relay.conf', 'rules {\n  AGFO_ANA_MAKINE {\n    strategy = "ip_map";\n    ip_map = ["%s"];\n  }\n}\n' % n['relay_ip'] if n['relay_ip'] else 'enabled = false;\n', 0o644)
    # Disariya 25'ten yalniz mail programi cikar; siteler cikamaz
    core.write('/etc/agfo/mail-cikis.nft', 'table inet agfo_mail\ndelete table inet agfo_mail\ntable inet agfo_mail {\n  chain output {\n    type filter hook output priority 0;\n    oifname "lo" accept\n    tcp dport 25 meta skuid != %d reject\n  }\n}\n' % pwd.getpwnam('postfix').pw_uid)
    core.write('/etc/systemd/system/agfo-mail-cikis.service', '[Unit]\nDescription=AGFO: 25 numarali porttan yalniz mail programi cikar\nAfter=network.target nftables.service\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/usr/sbin/nft -f /etc/agfo/mail-cikis.nft\n%s[Install]\nWantedBy=multi-user.target\n' % ((GELEN % n['relay_ip'] if n['relay_ip'] else '') + (ISTEMCI if core.config().get('mail_ports') else '')), 0o644)
    core.run(['systemctl', 'daemon-reload'], 60)
    core.run(['systemctl', 'enable', '--quiet', 'agfo-mail-cikis'], 60)
    core.run(['systemctl', 'restart', 'agfo-mail-cikis'], 60)
    main = {
        'smtp_helo_name': n['helo'], 'authorized_submit_users': 'root', 'smtp_address_preference': 'ipv4',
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
    if not STATE.is_file():
        d['out'] = {'mode': 'direct'}
    save(d)
    apply(d)
    if n['gate']:
        gate('POST', '/egress', {'on': d['out']['mode'] == 'direct'})
    hook = Path('/etc/letsencrypt/renewal-hooks/deploy/agfo-mail')
    if hook.parent.is_dir():  # yenilenen sertifikayi mail de alsin
        core.write(hook, '#!/bin/sh\npostmap -F hash:%s/sni\nsystemctl reload postfix dovecot\n' % PF, 0o755)
    for s in ('rspamd', 'dovecot', 'postfix'):
        core.run(['systemctl', 'enable', '--quiet', s], 60)
        core.run(['systemctl', 'restart', s], 120)
    sync(d)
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
        if x.get('provider', 'self') != 'self':
            continue
        domains.append(name + ' ok')
        for local, a in sorted(x['accounts'].items()):
            boxes.append('%s@%s %s@%s' % (local, name, local, name))
            users.append('%s@%s:%s' % (local, name, a['hash']))
        for local, to in sorted(x['aliases'].items()):
            aliases.append('%s@%s %s' % (local, name, ', '.join(to)))
    sni = [(x['host'], core.certificate(x['host'])) for x in d['domains'].values() if x.get('host') and x.get('provider', 'self') == 'self']
    sni = sorted((h, c) for h, c in sni if c)
    core.write('/etc/dovecot/conf.d/98-agfo-adlar.conf', ''.join('local_name %s {\n  ssl_cert = <%s/fullchain.pem\n  ssl_key = <%s/privkey.pem\n}\n' % (h, c, c) for h, c in sni), 0o644)
    core.write(PF / 'sni', ''.join('%s %s/privkey.pem %s/fullchain.pem\n' % (h, c, c) for h, c in sni), 0o600)
    core.run(['postmap', '-F', 'hash:%s/sni' % PF])
    for f, rows in (('domains', domains), ('mailboxes', boxes), ('aliases', aliases)):
        core.write(PF / f, ''.join(r + '\n' for r in rows), 0o644)
    core.write(USERS, ''.join(u + '\n' for u in users), 0o640)
    os.chown(str(USERS), 0, pwd.getpwnam('dovecot').pw_gid)
    out = d['out']
    relay = '[%s]:%d' % (out['host'], out['port']) if out['mode'] == 'relay' else ''
    core.write(PF / 'sasl', '%s %s:%s\n' % (relay, out['user'], out['password']) if relay else '', 0o600)
    core.run(['postconf', '-e', 'tls_server_sni_maps=hash:%s/sni' % PF,
              'default_transport=' + ('error:5.7.1 Bu sunucudan disariya mail kapali' if out['mode'] == 'off' else 'smtp'), 'relayhost=' + relay,
              'smtp_sasl_auth_enable=' + ('yes' if relay else 'no'), 'smtp_sasl_password_maps=' + ('texthash:%s/sasl' % PF if relay else ''),
              'smtp_sasl_security_options=noanonymous', 'smtp_tls_security_level=' + ('encrypt' if relay else 'may')])
    if subprocess.run(['systemctl', 'is-active', '--quiet', 'postfix']).returncode == 0:
        core.run(['postfix', 'reload'], 30)
        core.run(['systemctl', 'reload', 'dovecot'], 30)
        sync(d)


def sync(d):
    """Kutudaysak ana makine gelen maili buraya aktarir; yalniz var olan adresleri kabul eder."""
    if not GATE.exists():
        return
    for name in gate('GET', '/info')['domains']:
        x = d['domains'].get(name)
        on = bool(x) and x.get('provider', 'self') == 'self'
        gate('POST', '/route', {'domain': name, 'on': on, 'recipients': sorted({*x['accounts'], *x['aliases']}) if on else []})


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


def needed(name):
    """Kendi sunucumuz icin yazilmasi gereken degerler (DNS'i baskasinda olan alan adina da gosterilir)."""
    n = net()
    return {'mx': n['mx'], 'ip': n['ip'], 'dkim': dkim(name)}


def zone(data):
    """Alan adinin simdiki kayitlari; DNS'i buradan yonetilmiyorsa records bos ve here False."""
    name = core.domain(data.get('domain'))
    here = name in net()['dns']
    return {'domain': name, 'here': here, 'records': gate('GET', '/dns?d=' + name)['records'] if here else [], 'self': needed(name)}


# --- Alan adinin kendi mail sunucusu adi: mail.<alan adi> ---------------------------

def own_host(name):
    """mail.<alan adi> icin DNS kaydi ve sertifika; Outlook ve telefon bu adla baglanir."""
    name = core.domain(name)
    owned(state(), name)
    if name not in net()['dns']:
        raise core.Blocked(name + ' DNS kaydı buradan yönetilmiyor')
    h, ip = 'mail.' + name, gate('GET', '/info')['client_ip']
    now = [r for r in gate('GET', '/dns?d=' + name)['records'] if r['name'] == h and r['type'] in ('A', 'AAAA', 'CNAME')]
    if not now:
        gate('POST', '/dns', {'domain': name, 'add': [{'name': h, 'type': 'A', 'content': ip}]})
    elif [(r['type'], r['content']) for r in now] != [('A', ip)]:
        raise core.Blocked(h + ' zaten başka bir yere yönlendirilmiş')
    if not core.certificate(h):
        mail, me = core.config().get('email') or '', '/usr/bin/python3 -B %s acme-hook ' % Path(core.__file__).resolve()
        core.run(['certbot', 'certonly', '--non-interactive', '--agree-tos', *(['--email', mail] if mail else ['--register-unsafely-without-email']), '--manual', '--preferred-challenges', 'dns',
                  '--manual-auth-hook', me + 'add', '--manual-cleanup-hook', me + 'remove', '--cert-name', h, '-d', h], 600)
    commit(lambda d: d['domains'][name].__setitem__('host', h))
    return {'ok': True, 'domain': name, 'host': h}


def acme_hook(op):
    """certbot cagirir (yenilemede de): dogrulama kaydini yazar ve iki ad sunucusunda gorunmesini bekler, sonra siler."""
    h, word = core.domain(os.environ['CERTBOT_DOMAIN']), os.environ['CERTBOT_VALIDATION']
    name, rec = h.partition('.')[2], {'name': '_acme-challenge.' + h, 'type': 'TXT', 'content': word}
    gate('POST', '/dns', {'domain': name, ('add' if op == 'add' else 'remove'): [rec]})
    if op != 'add':
        return
    servers = core.run(['dig', '+short', 'NS', name], 30).split()
    for _ in range(60):
        seen = [subprocess.run(['dig', '+short', '+time=3', '+tries=1', '@' + s, rec['name'], 'TXT'], stdout=subprocess.PIPE, text=True) for s in servers]
        seen = [word in p.stdout for p in seen if p.returncode == 0]  # kutudan ulasilamayan ad sunucusu (ana makinenin kendisi) sayilmaz
        if seen and all(seen):
            time.sleep(3)
            return
        time.sleep(2)
    raise core.Blocked('Doğrulama kaydı ad sunucularında görünmedi')


def drop_host(name, x):
    h = x.pop('host', None)
    if h and GATE.exists() and name in net()['dns']:
        old = [r for r in gate('GET', '/dns?d=' + name)['records'] if r['name'] == h and r['type'] == 'A']
        if old:
            gate('POST', '/dns', {'domain': name, 'remove': old})


# --- Islemler ---------------------------------------------------------------------

def client():
    """Outlook ve telefonun baglanacagi portlar; kutudaysak ana makinede acilmadikca yoktur (ayar: mail_ports)."""
    p = core.config().get('mail_ports') or ({} if GATE.exists() else {'imap': 993, 'smtp': 587})
    return {'imap': int(p['imap']), 'smtp': int(p['smtp'])} if p else None


def info():
    if not ready():
        suffix = core.config().get('preview_suffix') or ''
        return {'ready': False, 'suggest': {'host': 'posta.' + suffix, 'webmail': 'webmail.' + suffix} if suffix else {'host': '', 'webmail': ''}}
    d, n = state(), net()
    rows = [{'domain': name, 'provider': x.get('provider', 'self'), 'relay': x.get('relay', ''), 'host': x.get('host') or host(), 'own_host': bool(x.get('host')), 'dns_here': name in n['dns'],
             'accounts': [{'email': '%s@%s' % (a, name), 'size': core.size(BOX / name / a)} for a in sorted(x['accounts'])],
             'aliases': [{'email': '%s@%s' % (a, name), 'to': to} for a, to in sorted(x['aliases'].items())]} for name, x in sorted(d['domains'].items())]
    sites = {r['domain'] for r in core.records() if r.get('kind') not in ('Panel', 'Webmail')}
    return {'ready': True, 'client': client(), 'host': host(), 'webmail': bool(core.config().get('webmail')), 'ip': n['ip'], 'helo': n['helo'], 'out': {k: d['out'].get(k) for k in ('mode', 'host', 'port', 'user')}, 'domains': rows,
            'free': sorted((sites | set(n['dns'])) - set(d['domains']))}


def domain_set(data):
    """Alan adinin mail saglayicisini secer; DNS'i bizdeyse kayitlari yazar."""
    name, provider, relay = core.domain(data.get('domain')), data.get('provider'), data.get('relay') or ''
    if provider not in PROVIDERS or relay not in RELAYS:
        raise core.Blocked('Sağlayıcı geçersiz')
    drop, add = data.get('remove') or [], data.get('add') or []
    wrote = False
    if provider == 'self':
        dkim(name)

    def change(d):
        x = d['domains'].setdefault(name, {'accounts': {}, 'aliases': {}})
        x.update(provider=provider, relay=relay)
        if provider != 'self':
            drop_host(name, x)
    old = state()
    commit(change)
    if (drop or add) and name in net()['dns']:
        try:
            gate('POST', '/dns', {'domain': name, 'remove': drop, 'add': add})
            wrote = True
        except core.Blocked:
            save(old)
            apply(old)
            raise
    return {'ok': True, 'domain': name, 'dns': wrote}


def domain_remove(data):
    name = core.domain(data.get('domain'))

    def change(d):
        x = d['domains'].get(name)
        if not x:
            raise core.Blocked(name + ' listede yok')
        if x['accounts'] or x['aliases']:
            raise core.Blocked('Önce adresleri ve yönlendirmeleri silin')
        drop_host(name, x)
        del d['domains'][name]
    commit(change)
    return {'ok': True}


def install(data):
    """Tek dugme: mail sunucusu, cikis izni, dogrudan gonderim ve webmail."""
    name, web = core.domain(data.get('host')), str(data.get('webmail') or '').strip()
    if web and core.domain(web) == name:
        raise core.Blocked('Webmail adı mail sunucusundan farklı olmalı')
    out = setup(name)
    if web:
        webmail_setup(web)
    return dict(out, domain=name)


def remove(confirm):
    """Maili sunucudan kaldirir; kutular ve ayarlar once arsivlenir."""
    if not STATE.is_file() or confirm != host():
        raise core.Blocked('Kaldırmak için mail sunucusunun adını aynen yazın')
    folder = core.ARCHIVE / 'mail' / time.strftime('%Y%m%d-%H%M%S')
    folder.mkdir(parents=True, mode=0o700)
    web = core.record(core.config().get('webmail') or '-')
    src = [p for p in (BOX, STATE, DKIM, *([Path(web['root']).parent / 'snappymail-data'] if web else [])) if p.exists()]
    core.run(['tar', 'czf', str(folder / 'mail.tar.gz'), *map(str, src)], 1800)
    os.chmod(str(folder / 'mail.tar.gz'), 0o600)
    core.run(['tar', 'tzf', str(folder / 'mail.tar.gz')], 1800)
    if GATE.exists():
        for name, x in state()['domains'].items():
            drop_host(name, x)
        for name in gate('GET', '/info')['domains']:
            gate('POST', '/route', {'domain': name, 'on': False})
        gate('POST', '/egress', {'on': False})
        gate('POST', '/client', {'on': False})
    if web and web.get('kind') == 'Webmail':
        (core.STATE / (web['domain'] + '.json')).unlink()
        core.reload_web()
        core.remove_files(web)
    for u in ('postfix', 'dovecot', 'rspamd', 'agfo-mail-cikis'):
        subprocess.run(['systemctl', 'disable', '--now', '--quiet', u], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(['nft', 'delete', 'table', 'inet', 'agfo_mail'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rules = subprocess.run(['nft', '-a', 'list', 'chain', 'inet', 'agfo', 'input'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
    for h in re.findall(r'agfo-mail\"?.*# handle (\d+)', rules):
        subprocess.run(['nft', 'delete', 'rule', 'inet', 'agfo', 'input', 'handle', h])
    env = dict(os.environ, DEBIAN_FRONTEND='noninteractive')
    p = subprocess.run(['apt-get', 'purge', '-y', '-q', 'postfix', 'dovecot-core', 'dovecot-imapd', 'dovecot-lmtpd', 'dovecot-sieve', 'rspamd'], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode:
        raise core.Blocked('Paketler kaldırılamadı: ' + p.stdout.strip().splitlines()[-1][:200])
    for t in (BOX, Path('/etc/dovecot'), Path('/etc/rspamd'), Path('/etc/postfix'), Path('/var/lib/rspamd')):
        if t.is_dir() and not t.is_symlink():
            shutil.rmtree(str(t))
    for f in (STATE, Path('/etc/agfo/mail-cikis.nft'), Path('/etc/systemd/system/agfo-mail-cikis.service'), Path('/etc/letsencrypt/renewal-hooks/deploy/agfo-mail')):
        with contextlib.suppress(FileNotFoundError):
            f.unlink()
    core.run(['systemctl', 'daemon-reload'], 60)
    conf = json.loads(core.CONF.read_text())
    conf.pop('mail_host', None)
    conf.pop('webmail', None)
    conf.pop('mail_ports', None)
    core.write(core.CONF, json.dumps(conf))
    return {'ok': True, 'backup': str(folder)}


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
    return {'email': '%s@%s' % (local, name), 'host': state()['domains'][name].get('host') or host(), 'client': client(), **({'password': word} if made else {})}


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
    if GATE.exists():
        gate('POST', '/egress', {'on': mode == 'direct'})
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


OPS = {'zone': zone, 'domain-set': domain_set, 'domain-remove': domain_remove, 'account-add': lambda d: account(d, True), 'account-password': lambda d: account(d, False), 'account-delete': account_delete,
       'alias-set': alias_set, 'alias-delete': alias_delete, 'out': out_set, 'probe': probe, 'webmail': webmail}


def do(data):
    if not ready():
        raise core.Blocked('Bu sunucuda mail kurulu değil')
    op = OPS.get(data.get('op'))
    if not op:
        raise core.Blocked('Geçersiz işlem')
    return op(data)
