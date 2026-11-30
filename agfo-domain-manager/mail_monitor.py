#!/usr/bin/env python3
"""Read-only mail adoption and drift reports; scoped key retirement after 7 days."""
import copy
import datetime
import json
import time
from pathlib import Path

import mail_config
import mail_template
from domain_manager import domain

ROOT = Path('/var/lib/agfo/domain-manager')
KNOWN = {'netcup': ('panlectic.info', 'agfocert.net'),
         'hetzner': ('agfo.dev', 'cemalkara.com')}


def _root(root):
    return ROOT if root is None else Path(root)


def candidates(settings):
    """Read actual signer registrations; names never imply a mail provider."""
    names = set(KNOWN.get(settings.get('role'), ()))
    path = Path(settings.get('keytable', '/etc/opendkim/KeyTable'))
    if settings.get('dkim_supported') and path.is_file():
        text = mail_template._read_text(path, optional=False)
        for line in text.splitlines():
            fields = line.split('#', 1)[0].split()
            if len(fields) != 2 or ':' not in fields[1]:
                continue
            try:
                names.add(domain(fields[1].split(':', 1)[0]))
            except ValueError:
                continue
    if len(names) > 1000:
        raise mail_template.MailError('Mail envanteri sınırı aşıldı; denetim yapılamadı')
    return sorted(names)


def _pending(name):
    return {'domain': name, 'status': 'awaiting-decision', 'ready': False,
            'reason': 'Kullanıcı kararı bekleniyor', 'checks': [],
            'can_reapply': False, 'can_rotate': False}


def _unsupported(name, settings):
    return {'domain': name, 'status': 'signer-review', 'ready': False,
            'reason': 'İmzalayıcı yapısı doğrulanamadı; mevcut mail ayarları korundu',
            'signer': settings.get('signer', 'unknown'), 'checks': [],
            'can_reapply': False, 'can_rotate': False, 'monitor_only': True}


def _checks(row):
    """A fresh drift failure must replace an earlier green DKIM card."""
    row = copy.deepcopy(row)
    if row.get('status') == 'signer-review':
        # A matching cached key cannot prove that Postfix still signs mail.
        row.update(ready=False, can_reapply=False, can_rotate=False)
        return row
    drift = row.get('drift')
    if not isinstance(drift, dict):
        if row.get('health', {}).get('ok') is False:
            row.update(ready=False, status='attention')
        return row
    checks = row.setdefault('checks', [])
    previous = next((check for check in checks if str(check.get('name', '')).lower() == 'dkim'), None)
    if previous is None:
        previous = {'name': 'dkim'}
        checks.append(previous)
    signature = row.get('local_signature', {})
    key_ok = bool(drift.get('ok'))
    reason = drift.get('reason', row.get('reason', ''))
    if (key_ok and row.get('profile') == 'self-hosted' and not row.get('monitor_only')
            and signature.get('ok') is not True):
        key_ok = False
        reason = signature.get('reason', 'Yerel iletinin imzası henüz doğrulanmadı')
    previous.update(ok=key_ok, reason=reason)
    if not drift.get('ok'):
        row.update(status='drift', ready=False)
    # Adoption verifies the existing key, never claims an unsent signature test passed.
    if row.get('monitor_only'):
        row['ready'] = False
        if drift.get('ok'):
            row['status'] = 'monitored'
    elif row.get('ready'):
        row['ready'] = ({str(c.get('name', '')).lower() for c in checks} ==
                        {'spf', 'dkim', 'dmarc', 'mx', 'ptr', 'ns2'}
                        and all(c.get('ok') is True for c in checks))
        if not row['ready'] and row.get('status') == 'ready':
            row['status'] = 'attention'
    if row.get('health', {}).get('ok') is False:
        row.update(ready=False, status='attention')
    row['can_rotate'] = row.get('profile') == 'self-hosted' and row.get('can_reapply') is True
    return row


def audit(root=None, retire=True):
    """Caller holds maintenance, DNS and signer locks. No test email is sent."""
    root = _root(root)
    settings = mail_config.settings(root)
    pending = set(settings.get('pending_domains', []))
    registered = {record['domain']: record for record in mail_template.read_registry(root=root)}
    names = set(registered) | set(candidates(settings))
    if settings.get('role') == 'netcup':
        names.update(pending)
    rows = []
    for name in sorted(names):
        if name in pending:
            rows.append(_pending(name))
            continue
        try:
            if name not in registered:
                if not settings.get('dkim_supported'):
                    rows.append(_unsupported(name, settings))
                    continue
                adopted = mail_template.adopt_existing(name, root=root)
                if not adopted:
                    rows.append({'domain': name, 'status': 'unmanaged', 'ready': False,
                                 'reason': 'Mevcut imza anahtarı doğrulanamadı', 'checks': [],
                                 'can_reapply': False, 'can_rotate': False})
                    continue
            inspected = mail_template.inspect_domain(name, root=root)
            if inspected.get('managed') and not inspected.get('monitor_only'):
                inspected['health'] = mail_template.health_check(inspected, root=root)
            rows.append(_checks(inspected))
        except (mail_template.MailError, mail_config.ConfigError, OSError, ValueError) as exc:
            message = str(exc)[:300] if isinstance(exc, (mail_template.MailError, mail_config.ConfigError)) else type(exc).__name__
            rows.append({'domain': name, 'status': 'drift', 'ready': False,
                         'reason': message, 'checks': [{'name': 'dkim', 'ok': False, 'reason': message}],
                         'can_reapply': name in registered, 'can_rotate': False})
    retirement = []
    if retire:
        try:
            retirement = mail_template.retire_expired(root=root, now=time.time())
        except (mail_template.MailError, OSError, ValueError) as exc:
            retirement = [{'status': 'needs-review', 'reason': str(exc)[:200]
                           if isinstance(exc, mail_template.MailError) else type(exc).__name__}]
    checked_at = time.time()
    for row in rows:
        row['checked_at'] = checked_at
    report = {'updated_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'domains': rows, 'retirement': retirement,
              'drift_count': sum(row.get('status') == 'drift' for row in rows)}
    mail_config.write_json(root / 'mail-status.json', report)
    return report


def status(root=None):
    """The browser reads cached evidence, never starts probes or side effects."""
    root = _root(root)
    path = root / 'mail-status.json'
    cached = mail_config.read_json(path, private=True) if path.exists() else {}
    rows = {row['domain']: row for row in cached.get('domains', [])}
    # A newly completed job is visible immediately, before the next timer tick.
    for record in mail_template.read_registry(root=root):
        old = rows.get(record['domain'])
        if old is None or float(record.get('updated_at', 0)) > float(old.get('checked_at', old.get('updated_at', 0))):
            rows[record['domain']] = record
    settings = mail_config.settings(root)
    for name in settings.get('pending_domains', []):
        if settings.get('role') == 'netcup' or name in rows:
            rows[name] = _pending(name)
    return sorted(rows.values(), key=lambda row: row['domain'])
