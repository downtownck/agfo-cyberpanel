#!/usr/bin/env python3
"""Copies of sent mail for mailboxes on Purelymail, which has no such setting.

The Sent folders are read every minute with an app password made for this; every new message goes
once more, through Purelymail and in the mailbox's own name, to one address. Passwords stay in a
root-only file and are never shown or logged.
"""
import contextlib
import fcntl
import hashlib
import imaplib
import json
import os
import re
import smtplib
import ssl
import time
from email import policy
from email.parser import BytesHeaderParser
from email.utils import getaddresses
from pathlib import Path

from mail_template import MailError

STATE = Path('/var/lib/agfo/domain-manager/sent-copy')
IMAP_HOST = 'imap.purelymail.com'
SMTP_HOST = 'smtp.purelymail.com'
CONFIRM = 'CHANGE-MAIL-ROUTE'
EVERY = 60
PER_ROUND = 30
KEEP_SEEN = 2000
MARK = b'X-AGFO-Kopya'
SENT_NAMES = ('sent', 'sent items', 'sent messages', 'sent mail', 'enviados', 'elementos enviados')
ADDRESS = re.compile(r'^[a-z0-9._+-]{1,64}@(?:[a-z0-9-]{1,63}\.)+[a-z0-9-]{2,63}$')


def _address(value):
    value = str(value or '').strip().lower()
    if not ADDRESS.match(value):
        raise MailError('Adres geçersiz')
    return value


@contextlib.contextmanager
def _locked(name):
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(str(STATE / name), 'a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _load():
    try:
        return json.loads((STATE / 'accounts.json').read_text())
    except FileNotFoundError:
        return {}


def _store(data):
    path = STATE / 'accounts.json'
    new = STATE / 'accounts.json.new'
    fd = os.open(str(new), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as handle:
        json.dump(data, handle, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(str(new), str(path))


def _imap(email, password):
    box = imaplib.IMAP4_SSL(IMAP_HOST, 993, ssl_context=ssl.create_default_context(), timeout=25)
    try:
        box.login(email, password)
    except imaplib.IMAP4.error:
        box.shutdown()
        raise MailError('Kutuya girilemedi')
    return box


def _smtp(email, password):
    mail = smtplib.SMTP_SSL(SMTP_HOST, 465, context=ssl.create_default_context(), timeout=40)
    try:
        mail.login(email, password)
    except smtplib.SMTPAuthenticationError:
        mail.close()
        raise MailError('Gönderme girişi yapılamadı')
    return mail


def _sent_folders(box):
    """Quoted names of every folder that holds sent mail."""
    status, rows = box.list()
    found = []
    for row in rows if status == 'OK' else []:
        match = re.match(rb'^\(([^)]*)\) (?:"[^"]*"|NIL) (.+)$', row) if isinstance(row, bytes) else None
        if not match:
            continue
        name = match.group(2).decode('ascii', 'replace').strip()
        if not name.startswith('"'):
            name = '"' + name + '"'
        plain = re.split(r'[/.]', name.strip('"'))[-1].lower()
        if b'\\sent' in match.group(1).lower() or plain in SENT_NAMES:
            found.append(name)
    return found


def _open(box, folder):
    """(uidvalidity, next uid) of a folder, opened read-only."""
    status, rows = box.status(folder, '(UIDVALIDITY UIDNEXT)')
    text = b' '.join(r for r in rows if isinstance(r, bytes))
    valid, following = re.search(rb'UIDVALIDITY (\d+)', text), re.search(rb'UIDNEXT (\d+)', text)
    if status != 'OK' or not valid or not following or box.select(folder, readonly=True)[0] != 'OK':
        raise MailError('Gönderilmiş klasörü açılamadı')
    return int(valid.group(1)), int(following.group(1))


def _fetch(box, uid):
    status, rows = box.uid('FETCH', str(uid), '(INTERNALDATE BODY.PEEK[])')
    for row in rows if status == 'OK' else []:
        if isinstance(row, tuple):
            when = imaplib.Internaldate2tuple(row[0])
            return (time.mktime(when) if when else time.time()), row[1]
    return None, None


def _prepare(raw):
    """(id, recipients, message to send); the message is None when it is already a copy."""
    cut = re.search(rb'\r?\n\r?\n', raw)
    head, body = (raw[:cut.start()], raw[cut.start():]) if cut else (raw, b'\r\n\r\n')
    fields = BytesHeaderParser(policy=policy.compat32).parsebytes(head + b'\r\n\r\n')
    known = {a.lower() for _, a in getaddresses([str(v) for k in ('To', 'Cc') for v in fields.get_all(k, [])])}
    ident = str(fields.get('Message-ID') or '').strip()
    ident = hashlib.sha256(ident.encode('utf-8', 'replace') if ident else raw).hexdigest()[:32]
    if fields.get(MARK.decode()):
        return ident, known, None
    head = re.sub(rb'(?im)^bcc:[^\r\n]*(?:\r?\n[ \t][^\r\n]*)*(?:\r?\n|\Z)', b'', head)
    return ident, known, MARK + b': 1\r\n' + head.rstrip(b'\r\n') + body


def _round(email, account):
    """Send what is new in one mailbox; account is updated in place."""
    box = _imap(email, account['password'])
    mail = None
    left = PER_ROUND
    try:
        for folder in _sent_folders(box):
            valid, _ = _open(box, folder)
            mark = account['folders'].get(folder)
            if not mark or mark['valid'] != valid:
                mark = account['folders'][folder] = {'valid': valid, 'last': 0}
            status, rows = box.uid('SEARCH', None, 'UID %d:*' % (mark['last'] + 1))
            uids = sorted(int(u) for u in (rows[0] or b'').split()) if status == 'OK' and rows else []
            for uid in [u for u in uids if u > mark['last']]:
                if left < 1:
                    return
                when, raw = _fetch(box, uid)
                if raw and when >= account['since']:
                    ident, known, message = _prepare(raw)
                    if message and ident not in account['seen'] and account['target'] not in known:
                        mail = mail or _smtp(email, account['password'])
                        try:
                            mail.sendmail(email, [account['target']], message)
                            account['sent'] = int(time.time())
                        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError) as error:
                            codes = [c for c, _ in error.recipients.values()] if hasattr(error, 'recipients') else [error.smtp_code]
                            if min(codes) < 500:
                                raise MailError('Kopya şimdilik kabul edilmedi')
                            account['refused'] = int(time.time())
                        left -= 1
                    account['seen'] = (account['seen'] + [ident])[-KEEP_SEEN:]
                mark['last'] = uid
    finally:
        with contextlib.suppress(Exception):
            box.logout()
        if mail:
            with contextlib.suppress(Exception):
                mail.quit()


def tick():
    """One round over all mailboxes; one mailbox's trouble never stops the others."""
    with _locked('round.lock'):
        for email, account in _load().items():
            before = json.dumps(account)
            try:
                _round(email, account)
                account['error'] = ''
            except MailError as error:
                account['error'] = str(error)
            except Exception:
                account['error'] = 'Purelymail bağlantısı kurulamadı'
            if json.dumps(account) != before:
                with _locked('accounts.lock'):
                    now = _load()
                    if email in now and now[email]['since'] == account['since']:
                        account['target'] = now[email]['target']
                        now[email] = account
                        _store(now)


def loop():
    while True:
        try:
            tick()
        except Exception as error:
            print('Sent copy round failed: ' + type(error).__name__, flush=True)
        time.sleep(EVERY)


def items():
    return {'items': [{'email': e, 'targets': [a['target']], 'error': a.get('error', ''), 'sent': a.get('sent', 0)}
                      for e, a in sorted(_load().items())]}


def change(email, target, password):
    """Start, redirect or stop (empty target) the copies of one mailbox."""
    email = _address(email)
    if not str(target or '').strip():
        with _locked('accounts.lock'):
            data = _load()
            old = data.pop(email, None)
            if not old:
                raise MailError('Kayıt bulunamadı')
            _store(data)
        # the caller deletes this app password at Purelymail
        return {'email': email, 'removed': True, 'password': old['password']}
    target = _address(target)
    if target == email:
        raise MailError('Kopya aynı kutuya gönderilemez')
    if not password:
        with _locked('accounts.lock'):
            data = _load()
            if email not in data:
                raise MailError('Uygulama şifresi gerekli')
            data[email]['target'] = target
            _store(data)
        return {'email': email, 'target': target}
    box = _imap(email, str(password))
    try:
        folders = {}
        for folder in _sent_folders(box):
            valid, following = _open(box, folder)
            folders[folder] = {'valid': valid, 'last': following - 1}
    finally:
        with contextlib.suppress(Exception):
            box.logout()
    _smtp(email, str(password)).quit()
    with _locked('accounts.lock'):
        data = _load()
        data[email] = {'target': target, 'password': str(password), 'since': int(time.time()) - 60, 'folders': folders, 'seen': [], 'error': ''}
        _store(data)
    return {'email': email, 'target': target}


def run(data):
    if data.get('op') == 'sent-copies':
        return items()
    if data.get('confirm') != CONFIRM:
        raise MailError('Bu işlem için açık onay gerekir')
    return change(data.get('email'), data.get('target'), data.get('password'))
