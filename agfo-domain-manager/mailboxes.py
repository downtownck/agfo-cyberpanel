"""Mailbox accounts on one server through the CyberPanel CLI.

list, all, create, password and delete. Netcup runs these locally; Hetzner runs the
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
OPS = ('list', 'all', 'create', 'password', 'delete', 'webmail', 'webmail-purelymail', 'probe')
OWN_NAMES = Path('/var/lib/agfo/webmail-sync.json')
WEBMAIL_CONFIG = Path('/etc/agfo/webmail.json')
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


def listing(name):
    name = domain(name)
    state = mail_template.cyberpanel_domain(name)
    rows = []
    for email in state['accounts']:
        user = email.split('@', 1)[0]
        folder = VMAIL / name / user
        rows.append({'email': email, 'size': _size(folder) if folder.is_dir() and not folder.is_symlink() else 0})
    return {'domain': name, 'registered': bool(state['registered']), 'accounts': rows, 'mail_host': own_host(name)}


def everything():
    """All mailboxes on this server, and the site domains an address can be opened on."""
    rows = []
    for line in dns_sync.db('SELECT email FROM e_users ORDER BY email').splitlines():
        email = line.strip().lower()
        if email.count('@') != 1 or '/' in email:
            continue
        user, name = email.split('@')
        folder = VMAIL / name / user
        rows.append({'email': email, 'size': _size(folder) if folder.is_dir() and not folder.is_symlink() else 0})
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
