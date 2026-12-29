"""Mailbox accounts on one server through the CyberPanel CLI.

list, all, create, password, delete, and mail routes (incoming forwards, copies of sent mail). Netcup runs these locally; Hetzner runs the
same module through mail_remote. Passwords are never stored or logged: a
generated or typed password is returned once to the caller and forgotten.
CyberPanel's delete keeps the Maildir on disk, so a deleted address can be
recreated with its mail intact.
"""

import json
import os
import re
import secrets
import smtplib
import stat
import subprocess
import time
from pathlib import Path

import dns_sync
import mail_config
import mail_template
from mail_template import MailError, domain

LOCAL_PART = re.compile(r'^[a-z0-9](?:[a-z0-9._+-]{0,62}[a-z0-9])?$')
VMAIL = Path('/home/vmail')
MIN_PASSWORD = 12
OPS = ('list', 'all', 'create', 'password', 'delete', 'webmail', 'webmail-purelymail', 'probe', 'routes', 'route-in', 'route-out')
OWN_NAMES = Path('/var/lib/agfo/webmail-sync.json')
WEBMAIL_CONFIG = Path('/etc/agfo/webmail.json')
POSTFIX = Path('/etc/postfix')
SENT_MAP = POSTFIX / 'agfo_gizli_kopya'
INCOMING = 'agfo-gelen'
PROTECTED = Path('/etc/agfo/korunan-kutular.json')
MAX_TARGETS = 20
ROUTE_CONFIRM = 'CHANGE-MAIL-ROUTE'
CONFIRM = {'create': 'CREATE-MAILBOX', 'password': 'CHANGE-MAILBOX-PASSWORD', 'delete': 'DELETE-MAILBOX'}


def address(value):
    value = str(value or '').strip().lower()
    if value.count('@') != 1:
        raise MailError('Mail adresi geçersiz')
    user, name = value.split('@')
    name = domain(name)
    if not LOCAL_PART.fullmatch(user) or '..' in user:
        raise MailError('Kullanıcı adı geçersiz: küçük harf, rakam, nokta, tire ve alt çizgi kullanılır')
    return user + '@' + name, user, name


def password(value):
    if value in (None, ''):
        return secrets.token_urlsafe(18), True
    if (not isinstance(value, str) or not MIN_PASSWORD <= len(value) <= 128
            or any(ord(char) < 33 or ord(char) > 126 for char in value)):
        raise MailError('Şifre en az 12 karakter olmalı; boşluk ve Türkçe karakter kullanılmaz')
    return value, False


def _size(path):
    total, seen = 0, 0
    for folder, unused, files in os.walk(str(path)):
        for item in files:
            seen += 1
            if seen > 200000:
                return None
            try:
                total += os.lstat(os.path.join(folder, item)).st_size
            except OSError:
                pass
    return total


def _signer_snapshot():
    settings = mail_config.signer_settings()
    snapshot = {}
    for key in ('keytable', 'signingtable'):
        path = Path(settings[key])
        if path.is_file() and not path.is_symlink():
            info = path.stat()
            snapshot[str(path)] = (path.read_text(encoding='utf-8'), stat.S_IMODE(info.st_mode), (info.st_uid, info.st_gid))
    return snapshot


def _signer_restore(snapshot):
    """CyberPanel mail calls may rewrite OpenDKIM tables; put ours back."""
    changed = []
    for name, (text, mode, owner) in snapshot.items():
        path = Path(name)
        if not path.is_file() or path.read_text(encoding='utf-8') != text:
            mail_template._atomic_text(path, text, mode, owner)
            changed.append(path.name)
    if changed:
        subprocess.run(['systemctl', 'reload-or-restart', 'opendkim'], timeout=60, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return changed


def _cli(arguments):
    snapshot = _signer_snapshot()
    try:
        output = mail_template.command(['cyberpanel'] + arguments, 120)
        mail_template.cyberpanel_result(output)
    finally:
        restored = _signer_restore(snapshot)
    return restored


def own_host(name):
    """mail.<domain> when AGFO Webmail has set it up with a certificate on this server, else None."""
    try:
        own = json.loads(OWN_NAMES.read_text(encoding='utf-8')).get('own') or []
    except (OSError, ValueError, AttributeError):
        own = []
    return 'mail.' + name if name in own else None


def probe(value):
    """Send one message to an existing mailbox inside this server, see it arrive, then remove it."""
    email, user, name = address(value)
    if email not in mail_template.mailbox_list(name):
        raise MailError('Adres bu sunucuda yok')
    mark = secrets.token_hex(12)
    text = ('From: postmaster@%s\nTo: %s\nSubject: AGFO deneme\nMessage-ID: <%s@%s>\nDate: %s\nX-AGFO-Test: %s\n\nDeneme maili.\n'
            % (name, email, mark, name, time.strftime('%a, %d %b %Y %H:%M:%S +0000', time.gmtime()), mark))
    start = time.time()
    # Through the SMTP door, as outside mail comes in; local sendmail may be limited to allowed recipients.
    try:
        with smtplib.SMTP('127.0.0.1', 25, timeout=20) as door:
            door.sendmail('postmaster@' + name, [email], text.replace('\n', '\r\n'))
    except (OSError, smtplib.SMTPException):
        raise MailError('Deneme maili sunucuya verilemedi') from None
    while time.time() - start < 25:
        time.sleep(0.5)
        for folder in ('INBOX', 'INBOX.Junk E-mail', 'INBOX.Junk', 'INBOX.Spam', 'Junk', 'Spam'):
            query = ['-u', email, 'mailbox', folder, 'header', 'X-AGFO-Test', mark]
            seen = subprocess.run(['doveadm', 'fetch', '-u', email, 'hdr'] + query[2:], text=True, timeout=15,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
            if mark in seen:
                subprocess.run(['doveadm', 'expunge'] + query, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return {'op': 'probe', 'email': email, 'seconds': round(time.time() - start, 1), 'signed': 'DKIM-Signature:' in seen}
    raise MailError('Deneme maili 25 saniyede kutuya düşmedi')


def protected():
    """Mailboxes that must not be deleted; an unreadable list stops deletion instead of allowing it."""
    try:
        rows = json.loads(PROTECTED.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return set()
    except (OSError, ValueError):
        raise MailError('Korunan kutu listesi okunamadı')
    return {str(row).strip().lower() for row in rows}


def listing(name):
    name = domain(name)
    state = mail_template.cyberpanel_domain(name)
    rows, kept = [], protected()
    for email in state['accounts']:
        user = email.split('@', 1)[0]
        folder = VMAIL / name / user
        rows.append({'email': email, 'size': _size(folder) if folder.is_dir() and not folder.is_symlink() else 0,
                     'protected': email in kept})
    return {'domain': name, 'registered': bool(state['registered']), 'accounts': rows, 'mail_host': own_host(name)}


def everything():
    """All mailboxes on this server, and the site domains an address can be opened on."""
    rows, kept = [], protected()
    for line in dns_sync.db('SELECT email FROM e_users ORDER BY email').splitlines():
        email = line.strip().lower()
        if email.count('@') != 1 or '/' in email:
            continue
        user, name = email.split('@')
        folder = VMAIL / name / user
        rows.append({'email': email, 'size': _size(folder) if folder.is_dir() and not folder.is_symlink() else 0,
                     'protected': email in kept})
    names = {line.strip().lower() for line in dns_sync.db('SELECT domain FROM websiteFunctions_websites').splitlines() if line.strip()}
    return {'accounts': rows, 'domains': sorted(names)}


def run(data):
    if not isinstance(data, dict) or data.get('op') not in OPS:
        raise MailError('Mail adresi işlemi geçersiz')
    op = data['op']
    if op == 'list':
        return listing(data.get('domain', ''))
    if op == 'all':
        return everything()
    if op == 'webmail':
        return webmail_link(data.get('email'))
    if op == 'webmail-purelymail':
        return webmail_link(data.get('email'), str(data.get('password') or ''), bool(data.get('domain')))
    if op == 'probe':
        return probe(data.get('email'))
    if op == 'routes':
        return routes()
    if op in ('route-in', 'route-out'):
        if data.get('confirm') != ROUTE_CONFIRM:
            raise MailError('Bu işlem için açık onay gerekir')
        if op == 'route-in':
            return route_in(data.get('email'), data.get('target'), bool(data.get('keep')))
        return route_out(data.get('email'), data.get('target'))
    if data.get('confirm') != CONFIRM[op]:
        raise MailError('Bu işlem için açık onay gerekir')
    email, user, name = address(data.get('email'))
    current = mail_template.cyberpanel_domain(name)
    if not current['registered']:
        raise MailError('Alan adı bu sunucuda CyberPanel sitesi olarak kayıtlı değil')
    result = {'email': email, 'op': op}
    if op == 'create':
        if email in current['accounts']:
            raise MailError('Bu adres zaten var')
        secret, generated = password(data.get('password'))
        result['signer_restored'] = _cli(['createEmail', '--domainName', name, '--userName', user, '--password=' + secret])
        if email not in mail_template.mailbox_list(name):
            raise MailError('CyberPanel adresi oluşturdu dediği halde adres listede yok')
        result.update(password=secret, generated=generated)
    elif op == 'password':
        if email not in current['accounts']:
            raise MailError('Adres bulunamadı')
        secret, generated = password(data.get('password'))
        result['signer_restored'] = _cli(['changeEmailPassword', '--email', email, '--password=' + secret])
        result.update(password=secret, generated=generated)
    else:
        if email not in current['accounts']:
            raise MailError('Adres bulunamadı')
        if email in protected():
            raise MailError('Bu kutu korumalı; silinemez')
        result['signer_restored'] = _cli(['deleteEmail', '--email', email])
        if email in mail_template.mailbox_list(name):
            raise MailError('CyberPanel adresi silmedi')
        result['maildir_kept'] = str(VMAIL / name / user)
    return result


def webmail_link(value, secret=None, whole=False):
    """One-time SnappyMail sign-in link (valid about 10 s) for an existing mailbox on this server.

    With a secret: a mailbox kept at Purelymail, opened with that password (passed on stdin, never stored here);
    whole says that the domain's mail lives there, so its users may also sign in on the webmail page.
    """
    email, user, name = address(value)
    if secret is not None and not 1 <= len(secret) <= 200:
        raise MailError('Kutu şifresi gerekli')
    if secret is None and email not in mail_template.mailbox_list(name):
        raise MailError('Adres bu sunucuda yok')
    if not WEBMAIL_CONFIG.is_file() or WEBMAIL_CONFIG.is_symlink():
        raise MailError('Bu sunucuda webmail kurulu değil')
    cfg = json.loads(WEBMAIL_CONFIG.read_text(encoding='utf-8'))
    url, script, run_as, php = (str(cfg.get(key) or '') for key in ('url', 'sso_script', 'user', 'php'))
    if not url.startswith('https://') or not script or not run_as or not php:
        raise MailError('Webmail ayarı eksik')
    result = subprocess.run(['runuser', '-u', run_as, '--', php, script, email] + ([] if secret is None else ['--dis']),
                            input='' if secret is None else json.dumps({'password': secret, 'domain': whole}),
                            capture_output=True, text=True, timeout=30)
    link = result.stdout.strip()
    if result.returncode or not re.fullmatch(r'[0-9a-f]{20,128}', link):
        raise MailError('Webmail giriş bağlantısı üretilemedi')
    return {'email': email, 'url': url.rstrip('/') + '/?sso&hash=' + link}


# ---- mail routes: incoming forwards and blind copies of sent mail

def _postconf(name):
    return mail_template.command(['postconf', '-h', name], 15).strip()


def _reload():
    mail_template.command(['systemctl', 'reload', 'postfix'], 60)


def _copy_only_when_sent():
    """Port 25 receives other servers' mail: a forwarder may put our own address in the sender, and
    that must not count as sent. Real sending comes through 587/465 and keeps the normal cleanup."""
    listed = mail_template.command(['postconf', '-M'], 15).split('\n')
    if not any(line.split()[:2] == [INCOMING, 'unix'] for line in listed):
        mail_template.command(['postconf', '-M', INCOMING + '/unix=' + INCOMING + ' unix n - n - 0 cleanup'], 15)
    mail_template.command(['postconf', '-P', INCOMING + '/unix/sender_bcc_maps='], 15)
    services = mail_template.command(['postconf', '-P'], 15)
    if 'smtp/inet/cleanup_service_name' not in services:
        mail_template.command(['postconf', '-P', 'smtp/inet/cleanup_service_name=' + INCOMING], 15)


def _targets(value):
    """Comma or space separated addresses; empty means: remove the route."""
    out = []
    for item in re.split(r'[\s,;]+', str(value or '').strip().lower()):
        if item:
            email = address(item)[0]
            if email not in out:
                out.append(email)
    if len(out) > MAX_TARGETS:
        raise MailError('En çok %d hedef adres girilebilir' % MAX_TARGETS)
    return out


def _source(value):
    """'user@domain', or '*@domain' for every address that has no mailbox of its own."""
    value = str(value or '').strip().lower()
    if value.startswith('*@'):
        name = domain(value[2:])
        return '@' + name, '', name
    return address(value)


def _forward_store():
    """('db', None) when Postfix reads CyberPanel's forwarding table, ('file', path) when it reads a plain map."""
    maps = _postconf('virtual_alias_maps')
    if 'mysql-virtual_forwardings' in maps:
        return 'db', None
    found = re.search(r'(?:hash|lmdb|btree):(/etc/postfix/[A-Za-z0-9._-]+)', maps)
    if not found:
        raise MailError('Bu sunucuda yönlendirme tablosu bulunamadı')
    return 'file', POSTFIX / Path(found.group(1)).name


def _file_rows(path):
    rows = {}
    for line in (path.read_text(encoding='utf-8').splitlines() if path.is_file() else []):
        parts = line.split(None, 1)
        if len(parts) == 2 and not line.startswith(('#', ' ', '\t')):
            rows.setdefault(parts[0].lower(), [item for item in re.split(r'[\s,]+', parts[1].strip().lower()) if item])
    return rows


def _file_set(path, source, targets):
    """Replace one entry of a Postfix map and keep every other line as it is."""
    lines, skipping = [], False
    for line in (path.read_text(encoding='utf-8').splitlines() if path.is_file() else []):
        if line[:1] in (' ', '\t') and skipping:
            continue  # continuation of the replaced entry
        skipping = not line.startswith('#') and line.split(None, 1)[:1] != [] and line.split(None, 1)[0].lower() == source
        if not skipping:
            lines.append(line)
    if targets:
        lines.append(source + ' ' + ','.join(targets))
    mode, owner = 0o644, None
    if path.is_file():
        info = path.stat()
        mode, owner = stat.S_IMODE(info.st_mode), (info.st_uid, info.st_gid)
    mail_template._atomic_text(path, '\n'.join(lines) + '\n', mode, owner)
    mail_template.command(['postmap', 'hash:' + str(path)], 30)


def _forwards():
    kind, path = _forward_store()
    if kind == 'file':
        return _file_rows(path)
    rows = {}
    for line in dns_sync.db('SELECT source, destination FROM e_forwardings ORDER BY id').splitlines():
        parts = line.split('\t', 1)
        if len(parts) == 2:
            rows.setdefault(parts[0].strip().lower(), []).extend(
                item for item in re.split(r'[\s,]+', parts[1].strip().lower()) if item)
    return rows


def routes():
    incoming, sent = [], []
    for source, targets in sorted(_forwards().items()):
        others = [item for item in targets if item != source and '@' in item]
        if '@' not in source or not others:
            continue  # local aliases and identity entries
        incoming.append({'email': ('*' if source.startswith('@') else '') + source, 'targets': others, 'keep': source in targets})
    if _postconf('sender_bcc_maps') == 'hash:' + str(SENT_MAP):
        sent = [{'email': source, 'targets': targets[:1]} for source, targets in sorted(_file_rows(SENT_MAP).items()) if '@' in source and targets]
    return {'incoming': incoming, 'sent': sent}


def _mail_is_here(name):
    """True when the domain's MX (or, without one, its A record) is this server."""
    own = str(mail_config.public_settings().get('server_ipv4') or '')
    answer = mail_template.command(['dig', '+short', '+time=3', '+tries=2', name, 'MX'], 20)
    hosts = [line.split()[-1].rstrip('.') for line in answer.splitlines() if len(line.split()) == 2] or [name]
    for host in hosts:
        if own and own in mail_template.command(['dig', '+short', '+time=3', '+tries=2', host, 'A'], 20).split():
            return True
    return False


def _accept_domain(name):
    """Postfix must take mail for the domain. A domain whose mail lives elsewhere is never claimed here."""
    if dns_sync.db("SELECT COUNT(*) FROM e_domains WHERE domain='" + name + "'").strip() != '0':
        return False
    owner = dns_sync.db("SELECT id FROM websiteFunctions_websites WHERE domain='" + name + "'").strip()
    if not owner.isdigit():
        raise MailError('Alan adı bu sunucuda CyberPanel sitesi olarak kayıtlı değil')
    if not _mail_is_here(name):
        raise MailError('Bu alan adının maili bu sunucuya gelmiyor')
    dns_sync.db("INSERT INTO e_domains (domain, domainOwner_id) VALUES ('" + name + "', " + owner + ")")
    return True


def route_in(value, target, keep):
    """Set, change or (without a target) remove the forward of one address."""
    source, user, name = _source(value)
    targets = [item for item in _targets(target) if item != source]
    if str(target or '').strip() and not targets:
        raise MailError('Hedef, adresin kendisi olamaz')
    kind, path = _forward_store()
    accounts = mail_template.mailbox_list(name) if user else []
    result = {'op': 'route-in', 'email': ('*' if not user else '') + source, 'targets': targets}
    if targets:
        if not user and kind == 'file':
            raise MailError('Bu sunucuda alan adının tümü yönlendirilemez; adresleri tek tek ekleyin')
        result['domain_added'] = _accept_domain(name)
        if keep and source in accounts:
            targets = [source] + targets
    result['keep'] = source in targets
    if kind == 'file':
        _file_set(path, source, targets)
    else:
        # every part was validated by address() / domain(): no quotes or backslashes can occur
        sql = "START TRANSACTION; DELETE FROM e_forwardings WHERE source='" + source + "'; "
        for item in targets:
            sql += "INSERT INTO e_forwardings (source, destination) VALUES ('" + source + "', '" + item + "'); "
        dns_sync.db(sql + 'COMMIT;')
    _reload()
    if sorted(_forwards().get(source, [])) != sorted(targets):
        raise MailError('Yönlendirme yazılamadı')
    return result


def route_out(value, target):
    """Blind copy of everything one mailbox sends; Postfix allows a single copy address."""
    email, user, name = address(value)
    targets = [item for item in _targets(target) if item != email]
    if len(targets) > 1:
        raise MailError('Giden kopya için tek adres girilir')
    if str(target or '').strip() and not targets:
        raise MailError('Hedef, adresin kendisi olamaz')
    if targets and email not in mail_template.mailbox_list(name):
        raise MailError('Adres bu sunucuda yok')
    want = 'hash:' + str(SENT_MAP)
    current = _postconf('sender_bcc_maps')
    if current not in ('', want):
        raise MailError('Sunucuda başka bir giden kopya ayarı var')
    _file_set(SENT_MAP, email, targets)
    if current != want:
        mail_template.command(['postconf', '-e', 'sender_bcc_maps = ' + want], 15)
    if targets:
        _copy_only_when_sent()
    _reload()
    if _file_rows(SENT_MAP).get(email, []) != targets:
        raise MailError('Giden kopya yazılamadı')
    return {'op': 'route-out', 'email': email, 'targets': targets}
