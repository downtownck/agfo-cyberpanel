#!/usr/bin/env python3
"""One Netcup queue, local DNS ownership, stateless Hetzner mail execution."""
import copy
import datetime
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import mail_config
import mail_monitor
import mail_remote
import mail_template as engine
import ssh_transport
from domain_manager import domain

ROOT = Path('/var/lib/agfo/domain-manager')
ROUTED = True
STEPS = engine.STEPS
MailError = engine.MailError


def _root(root):
    return ROOT if root is None else Path(root)


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode('utf-8')).hexdigest()


def _central(root):
    if mail_config.server_role(root=root) != 'netcup':
        raise MailError('Mail kuyruğu yalnız Netcup merkezinde çalışır')


def _checkpoint(state, checkpoint):
    if checkpoint:
        checkpoint(state)


def _private_read(path, default=None):
    return mail_config.read_json(path, private=True) if path.exists() or path.is_symlink() else copy.deepcopy(default)


def _store(path, value):
    # Includes file and parent-directory fsync before credential ACK is allowed.
    engine._write_json(path, value)
    if mail_config.read_json(path, private=True) != value:
        raise MailError('Merkez işlem kaydı yazıldıktan sonra doğrulanamadı')


def _server(value):
    value = str(value or 'auto')
    if value not in ('auto', 'netcup', 'hetzner'):
        raise MailError('Mail sunucusu seçimi geçersiz')
    return value


def _local_inventory(name, root):
    settings = mail_config.settings(root=root)
    registration = engine.cyberpanel_domain(name)
    accounts = engine.mailbox_list(name) if registration.get('registered') else []
    signer = engine.signer_info(name, settings) if settings.get('dkim_supported') else {}
    return {'domain': name, 'registered': registration.get('registered') is True,
            'mailbox_count': len(accounts), 'signer_present': bool(signer.get('selector'))}


def resolve_server(data, root=None):
    root = _root(root)
    name = domain(data.get('domain', ''))
    requested = _server(data.get('server'))
    if requested != 'auto':
        # The selected engine independently proves domain/mail ownership.
        return requested
    if data.get('profile') == 'none':
        # Null MX is an authoritative DNS action and does not create a mailbox.
        return 'netcup'
    local = _local_inventory(name, root)
    other = mail_remote.call('inventory', {'domains': [name]}, root=root)
    rows = other.get('domains', []) if isinstance(other, dict) else []
    if len(rows) != 1 or rows[0].get('domain') != name or other.get('server') != 'hetzner':
        raise MailError('Hetzner mail envanteri doğrulanamadı')
    remote = rows[0]
    existing = [server for server, row in (('netcup', local), ('hetzner', remote))
                if row.get('mailbox_count', 0) > 0 or row.get('signer_present')]
    if len(existing) == 1:
        return existing[0]
    registered = [server for server, row in (('netcup', local), ('hetzner', remote))
                  if row.get('registered')]
    if not existing and len(registered) == 1:
        return registered[0]
    if not existing and not registered:
        raise MailError('Alan adı iki sunucunun CyberPanel kayıtlarında da bulunamadı')
    raise MailError('Mail sunucusu belirsiz; ilgili sunucunun envanter satırından Mail işlemini açın')


def _capability_hash(value):
    return _hash({key: item for key, item in value.items() if key != 'checked_at'})


def inspect_hetzner(root=None, require_supported=False):
    root = _root(root)
    _central(root)
    evidence = mail_remote.call('capabilities', root=root)
    if not isinstance(evidence, dict) or evidence.get('server') != 'hetzner':
        raise MailError('Hetzner imzalayıcı kanıtı doğrulanamadı')
    _store(root / 'mail-hetzner-capabilities.json', evidence)
    if require_supported and evidence.get('supported') is not True:
        raise MailError(str(evidence.get('reason') or 'Hetzner imzalayıcı yapısı incelenmeli; mail yazılmadı'))
    return evidence


def _cache_settings(root, settings):
    _store(root / 'mail-hetzner-settings.json',
           {'settings': settings, 'updated_at': time.time(), 'server': 'hetzner'})


def preview(data, root=None):
    root = _root(root)
    _central(root)
    if not isinstance(data, dict):
        raise MailError('Mail isteği nesne olmalı')
    name = domain(data.get('domain', ''))
    if name in mail_config.settings(root=root).get('pending_domains', []):
        raise MailError('Bu alan adı kullanıcı kararını bekliyor; değişiklik yapılmadı')
    target = resolve_server(data, root=root)
    request = {key: copy.deepcopy(value) for key, value in data.items() if key != 'server'}
    if target == 'netcup':
        plan = engine.preview(request, root=root)
        plan['server'] = 'netcup'
        return plan
    transport = ssh_transport.transport_fingerprint(root=root)
    capability = inspect_hetzner(root, require_supported=request.get('profile', 'self-hosted') == 'self-hosted')
    remote_plan = mail_remote.call('preview', {'request': request}, root=root)
    if remote_plan.get('domain') != name or remote_plan.get('dns_mode') != 'external':
        raise MailError('Hetzner planı alan adı veya DNS sınırıyla uyuşmuyor')
    dns_plan = engine.preview_primary_dns(remote_plan, root=root)
    public = mail_remote.call('config', root=root)
    _cache_settings(root, public)
    plan = {key: copy.deepcopy(value) for key, value in remote_plan.items()
            if key not in ('snapshot', 'settings', 'fingerprint')}
    plan.update(server='hetzner', remote_plan=remote_plan, dns_plan=dns_plan,
                transport_fingerprint=transport, capability_fingerprint=_capability_hash(capability),
                dns_mode=dns_plan['dns_mode'], dns_zone=dns_plan['dns_zone'],
                verification_servers=dns_plan['verification_servers'], records=dns_plan['records'],
                external_records=dns_plan['external_records'])
    plan['warnings'] = list(dict.fromkeys(remote_plan.get('warnings', []) + dns_plan.get('warnings', [])))
    # The remote engine's forced-external notice is superseded by actual central authority.
    plan['fingerprint'] = _hash({'remote': remote_plan['fingerprint'], 'dns': dns_plan['fingerprint'],
                                'transport': transport, 'capability': plan['capability_fingerprint'],
                                'server': 'hetzner'})
    return plan


def _remote_guard(plan, root):
    if ssh_transport.transport_fingerprint(root=root) != plan.get('transport_fingerprint'):
        raise MailError('Hetzner bağlantı kimliği plandan sonra değişti; yeniden planlayın')
    evidence = inspect_hetzner(root, require_supported=plan.get('profile') == 'self-hosted')
    if _capability_hash(evidence) != plan.get('capability_fingerprint'):
        raise MailError('Hetzner imzalayıcı yapısı plandan sonra değişti; yeniden planlayın')


def _remote_step(plan, step_id, state, root, checkpoint, central=None, rollback=False):
    data = {'job_id': state['job_id'], 'plan': plan['remote_plan'], 'step_id': step_id,
            'epoch': state.get('verification_epoch', 0)}
    if central:
        data['central'] = central
    try:
        reply = mail_remote.call('rollback' if rollback else 'step', data, root=root)
    except mail_remote.RemoteError as exc:
        if isinstance(exc.state, dict):
            if exc.state.get('job_id') != state['job_id']:
                raise MailError('Hetzner hata kaydı başka bir işe ait; yerel iş durumu korundu') from exc
            state['remote_state'] = copy.deepcopy(exc.state)
            _checkpoint(state, checkpoint)
        raise
    if (not isinstance(reply, dict) or not isinstance(reply.get('state'), dict)
            or reply['state'].get('job_id') != state['job_id'] or not isinstance(reply.get('result'), dict)):
        raise MailError('Hetzner adım yanıtı bu işin kaydıyla uyuşmuyor')
    state['remote_state'] = reply['state']
    _checkpoint(state, checkpoint)
    return reply['result']


def _credentials(plan, state, root):
    if not state.get('remote_state', {}).get('account_created'):
        return
    folder = root / 'mail-secrets'
    path = folder / (state['job_id'] + '.json')
    delivered = folder / (state['job_id'] + '.delivered.json')
    def validated(value):
        if (not isinstance(value, dict) or value.get('account') != plan['account']
                or not isinstance(value.get('password'), str) or not 16 <= len(value['password']) <= 256
                or not re.fullmatch(r'[0-9a-f]{64}', str(value.get('receipt', '')))):
            raise MailError('Merkez hesap teslim kaydı bu işle uyuşmuyor')
        receipt = _hash({'job_id': state['job_id'], 'account': value['account'], 'password': value['password']})
        if receipt != value['receipt']:
            raise MailError('Hesap teslim kaydının bütünlüğü doğrulanamadı; uzak şifre korundu')
        return receipt
    already_delivered = _private_read(delivered, {})
    cached = already_delivered or _private_read(path, {})
    if cached:
        receipt = validated(cached)
    else:
        value = mail_remote.call('credential', {'job_id': state['job_id'], 'operation': 'read'}, root=root)
        receipt = validated(value)
        _store(path, value)
    # ACK happens only after the private local secret has been durably read back.
    mail_remote.call('credential', {'job_id': state['job_id'], 'operation': 'ack', 'receipt': receipt}, root=root)


def _dns_checkpoint(state, checkpoint):
    def save(value):
        state['central_dns_state'] = copy.deepcopy(value)
        _checkpoint(state, checkpoint)
    return save


def _mirror(plan, state, root):
    remote = mail_remote.call('inspect', {'domain': plan['domain']}, root=root)
    expected = state.get('remote_state', {}).get('result', {})
    if (remote.get('selector') != plan['selector'] or remote.get('account') != plan['account']
            or remote.get('updated_at') != expected.get('updated_at')):
        raise MailError('Hetzner sonuç kaydı başka işlemde değişti; merkez kartı güncellenmedi')
    previous = read_registry(plan['domain'], root=root, server='hetzner')
    dns_state = state.get('central_dns_state', {})
    remote.update(server='hetzner', dns_server='netcup', dns_mode=plan['dns_mode'],
                  dns_zone=plan['dns_zone'], verification_servers=plan['verification_servers'],
                  records=dns_state.get('records', []), dns_plan=copy.deepcopy(plan['dns_plan']))
    old_entries = {item['selector']: item for item in previous.get('retired_keys', [])}
    for entry in remote.get('retired_keys', []):
        saved = old_entries.get(entry['selector'])
        if saved:
            entry.update(copy.deepcopy(saved))
        elif not entry.get('records'):
            entry.update(records=engine._rrset(plan['dns_plan']['snapshot']['zone']['records'],
                                               entry['selector'] + '._domainkey.' + plan['domain'], 'TXT'),
                         dns_mode=plan['dns_mode'])
    result = copy.deepcopy(expected)
    result['server'] = 'hetzner'
    remote['ready'] = bool(expected.get('ready'))
    remote['checks'] = copy.deepcopy(expected.get('checks', []))
    remote['status'] = 'ready' if remote['ready'] else 'attention'
    write_registry(remote, root=root)
    state['result'] = result
    return result


def execute_step(plan, step_id, state, root=None, checkpoint=None):
    root = _root(root)
    _central(root)
    if plan.get('server', 'netcup') == 'netcup':
        return engine.execute_step(plan, step_id, state, root=root, checkpoint=checkpoint)
    if plan.get('server') != 'hetzner' or step_id not in STEPS:
        raise MailError('Mail adımı veya sunucusu geçersiz')
    _remote_guard(plan, root)
    dns_state = state.setdefault('central_dns_state', {'job_id': state['job_id']})
    dns_checkpoint = _dns_checkpoint(state, checkpoint)
    if step_id == 'preflight':
        engine.validate_primary_dns(plan['dns_plan'], root=root)
        return _remote_step(plan, step_id, state, root, checkpoint)
    if step_id == 'dns_records':
        # Remote external step builds records only; it cannot write the secondary.
        _remote_step(plan, step_id, state, root, checkpoint)
        key = state.get('remote_state', {}).get('public_key', '')
        return engine.execute_primary_dns(plan['dns_plan'], key, dns_state, root=root, checkpoint=dns_checkpoint)
    if step_id == 'propagation':
        key = state.get('remote_state', {}).get('public_key', '')
        return engine.verify_primary_dns(plan['dns_plan'], key, dns_state, root=root, checkpoint=dns_checkpoint)
    if step_id == 'result':
        central = {key: copy.deepcopy(dns_state[key]) for key in
                   ('propagation', 'ns2', 'records', 'external_records', 'warnings') if key in dns_state}
        result = _remote_step(plan, step_id, state, root, checkpoint, central=central)
        state['result'] = _mirror(plan, state, root)
        _checkpoint(state, checkpoint)
        return dict(result, **state['result'])
    result = _remote_step(plan, step_id, state, root, checkpoint)
    if step_id == 'mail_account':
        _credentials(plan, state, root)
    return result


def rollback(plan, state, root=None, checkpoint=None):
    root = _root(root)
    _central(root)
    if plan.get('server', 'netcup') == 'netcup':
        return engine.rollback(plan, state, root=root, checkpoint=checkpoint)
    # A changed signer layout may need this rollback; transport identity may not change.
    if ssh_transport.transport_fingerprint(root=root) != plan.get('transport_fingerprint'):
        raise MailError('Hetzner bağlantı kimliği değişti; geri alma durduruldu')
    central_state = state.setdefault('central_dns_state', {'job_id': state['job_id']})
    central = engine.rollback_primary_dns(plan['dns_plan'], central_state, root=root,
                                          checkpoint=_dns_checkpoint(state, checkpoint))
    remote = _remote_step(plan, 'rollback', state, root, checkpoint, rollback=True)
    good = central.get('ok') is not False and remote.get('ok') is not False
    pending = bool(central.get('pending') or remote.get('pending'))
    state['rollback'] = {'central': central, 'remote': remote}
    _checkpoint(state, checkpoint)
    record = read_registry(plan['domain'], root=root, server='hetzner')
    expected = state.get('result', {}).get('updated_at')
    if record and (record.get('updated_at') == expected or record.get('health_job_id') == state['job_id']):
        record.update(ready=False, status='attention', reason='Geri alma sonrası doğrulama gerekli', updated_at=time.time())
        write_registry(record, root=root)
    return {'ok': good, 'state': 'rollback-blocked' if not good else 'warning' if pending else 'completed',
            'message': 'Geri alma doğrulandı' if good and not pending else 'Geri alma inceleme bekliyor',
            'pending': pending, 'central': central, 'remote': remote}


def health_check(plan, root=None):
    root = _root(root)
    if plan.get('server', 'netcup') == 'netcup':
        return engine.health_check(plan, root=root)
    remote = mail_remote.call('health', {'plan': plan['remote_plan']}, root=root)
    # No local signer/account requirement for a Hetzner-hosted mailbox.
    central_plan = dict(plan['dns_plan'], profile='none')
    central = engine.health_check(central_plan, root=root)
    return {'ok': remote.get('ok') is True and central.get('ok') is True,
            'message': 'İki sunucunun sağlığı doğrulandı' if remote.get('ok') and central.get('ok') else 'Sunucu sağlık denetimi başarısız',
            'checks': [dict(check, name=server + ' · ' + str(check.get('name', 'servis')))
                       for server, health in (('Netcup', central), ('Hetzner', remote))
                       for check in health.get('checks', [])],
            'netcup': central, 'hetzner': remote}


def read_registry(name=None, root=None, server='netcup'):
    root = _root(root)
    if server == 'netcup':
        return engine.read_registry(name, root=root)
    if server != 'hetzner':
        raise MailError('Mail kayıt sunucusu geçersiz')
    folder = root / 'mail-remote-registry' / 'hetzner'
    if name is not None:
        return _private_read(folder / (domain(name) + '.json'), {})
    if not folder.exists():
        return []
    mail_config._safe_path(folder, directory=True, private=True)
    return [_private_read(path) for path in sorted(folder.glob('*.json'))]


def write_registry(record, root=None):
    root = _root(root)
    if record.get('server', 'netcup') == 'netcup':
        return engine.write_registry(record, root=root)
    if record.get('server') != 'hetzner':
        raise MailError('Mail kayıt sunucusu geçersiz')
    _store(root / 'mail-remote-registry' / 'hetzner' / (domain(record['domain']) + '.json'), record)


def save_settings(data, root=None, server='netcup'):
    root = _root(root)
    _central(root)
    if server == 'netcup':
        return mail_config.save_settings(data, root=root)
    if server != 'hetzner':
        raise MailError('Mail ayarı sunucusu geçersiz')
    result = mail_remote.call('config', {'settings': data}, root=root)
    _cache_settings(root, result)
    return result


def _public_card(record, server):
    record = mail_monitor._checks(record)
    private = {'settings', 'snapshot', 'dns_plan', 'remote_plan', 'key_path', 'keytable', 'signingtable', 'key_root'}
    return dict({key: value for key, value in record.items() if key not in private}, server=server)


def status(root=None):
    root = _root(root)
    local_settings = mail_config.public_settings(root=root)
    local = mail_monitor.status(root=root)
    cached = _private_read(root / 'mail-hetzner-status.json', {})
    rows = {row['domain']: row for row in cached.get('domains', [])}
    for record in read_registry(root=root, server='hetzner'):
        old = rows.get(record['domain'], {})
        if float(record.get('updated_at', 0)) > float(old.get('checked_at', old.get('updated_at', 0))):
            rows[record['domain']] = record
    old_settings = _private_read(root / 'mail-hetzner-settings.json', {})
    error = cached.get('error')
    latest_contact = max([float(old_settings.get('updated_at', 0))] +
                         [float(row.get('updated_at', 0)) for row in rows.values()])
    server_error = error if float(cached.get('checked_at', 0)) >= latest_contact else ''
    pending = set(local_settings.get('pending_domains', []))
    remote = []
    for record in rows.values():
        record = copy.deepcopy(record)
        if record['domain'] in pending:
            remote.append(_public_card(mail_monitor._pending(record['domain']), 'hetzner'))
            continue
        fresh = max(float(cached.get('checked_at', 0)), float(record.get('updated_at', 0)))
        current_error = error if float(cached.get('checked_at', 0)) >= float(record.get('updated_at', 0)) else ''
        if current_error or time.time() - fresh > 1800:
            record.update(ready=False, status='attention', reason=current_error or 'Hetzner denetimi güncel değil')
            record['health'] = {'ok': False, 'message': record['reason']}
            record['warnings'] = list(dict.fromkeys(list(record.get('warnings', [])) + [record['reason']]))
        remote.append(_public_card(record, 'hetzner'))
    return {'settings': local_settings,
            'servers': {'netcup': {'settings': local_settings, 'available': True},
                        'hetzner': {'settings': old_settings.get('settings'), 'available': bool(old_settings.get('settings')) and not bool(server_error),
                                    'error': server_error or '', 'checked_at': cached.get('checked_at')}},
            'domains': sorted([_public_card(row, 'netcup') for row in local] + remote,
                              key=lambda row: (row['domain'], row['server']))}


def audit(root=None):
    root = _root(root)
    _central(root)
    local = mail_monitor.audit(root=root)
    previous = _private_read(root / 'mail-hetzner-status.json', {})
    try:
        capability = inspect_hetzner(root)
        report = mail_remote.call('audit', root=root)
        _cache_settings(root, mail_remote.call('config', root=root))
        mirrored = {record['domain']: record for record in read_registry(root=root, server='hetzner')}
        retirement = []
        supported = capability.get('supported') is True
        def signer_capability_gate(record, saved=None):
            profile = record.get('profile', (saved or {}).get('profile', 'self-hosted'))
            if supported or profile == 'none':
                return
            reason = str(capability.get('reason') or 'Hetzner imzalayıcı yapısı doğrulanamadı; inceleme gerekli')[:400]
            record.update(ready=False, status='signer-review', reason=reason,
                          can_reapply=False, can_rotate=False)
            record['warnings'] = list(dict.fromkeys(list(record.get('warnings', [])) + [reason]))
            checks = record.setdefault('checks', [])
            dkim = next((check for check in checks if check.get('name') == 'dkim'), None)
            if dkim is None:
                dkim = {'name': 'dkim'}
                checks.append(dkim)
            dkim.update(ok=False, reason=reason)
        for row in report.get('domains', []):
            saved = mirrored.get(row['domain'])
            if not saved:
                signer_capability_gate(row)
                continue
            evidence = copy.deepcopy(row)
            # A sparse error row is observation, not permission to discard the
            # owned DNS snapshot, saved account or outstanding key retirement.
            merged = copy.deepcopy(saved)
            merged.update(evidence)
            for key in ('dns_plan', 'dns_mode', 'dns_zone', 'verification_servers', 'records', 'retired_keys'):
                if key in saved:
                    merged[key] = copy.deepcopy(saved[key])
            merged.update(server='hetzner', dns_server='netcup')
            proven = (bool(evidence.get('selector')) and bool(evidence.get('public_key')) and
                      evidence.get('selector') == saved.get('selector') and
                      evidence.get('public_key') == saved.get('public_key'))
            none_checked = (saved.get('profile') == 'none' and evidence.get('profile') == 'none'
                            and evidence.get('domain') == saved.get('domain')
                            and 'account' in evidence and evidence['account'] == saved.get('account')
                            and evidence.get('managed') is True and bool(saved.get('dns_plan'))
                            and isinstance(evidence.get('checks'), list)
                            and {check.get('name') for check in evidence['checks'] if isinstance(check, dict)} ==
                            {'spf', 'dkim', 'dmarc', 'mx', 'ptr', 'ns2'})
            if none_checked:
                values, secondary_ok = [], False
                try:
                    values = engine.verify_records(saved['dns_plan'],
                                                   {'records': saved.get('records', []), 'public_key': ''})
                    if len(values) == 4:
                        secondary_ok = engine._secondary_matches(saved['dns_plan'], {}, values)
                except (MailError, ValueError, TypeError, KeyError, StopIteration):
                    values = []
                checks = [{'name': name,
                           'ok': len(values) == 4 and all(value.get(name) is True for value in values),
                           'reason': 'Güncel DNS kayıtları karşılaştırıldı'} for name in ('spf', 'dmarc', 'mx')]
                checks.extend([{'name': 'dkim', 'ok': True, 'reason': 'Mail yok; DKIM gerekmiyor'},
                               {'name': 'ptr', 'ok': True, 'reason': 'Mail yok; PTR gerekmiyor'},
                               {'name': 'ns2', 'ok': secondary_ok,
                                'reason': 'Güncel SOA ve kayıtlar eşleşiyor' if secondary_ok else 'İkincil DNS doğrulanamadı'}])
                proven = all(check['ok'] for check in checks)
                merged.update(checks=checks, verification=values, ready=proven,
                              status='ready' if proven else 'attention',
                              reason='Mail yok kayıtları güncel' if proven else 'Mail yok DNS kayıtları henüz eşleşmiyor')
                merged.pop('drift', None)
                prior_warning = merged.pop('dns_audit_warning', None)
                if prior_warning:
                    merged['warnings'] = [warning for warning in merged.get('warnings', []) if warning != prior_warning]
                if not proven:
                    merged['dns_audit_warning'] = merged['reason']
            if not proven:
                reason = merged['reason'] if none_checked else evidence.get('reason') or 'Hetzner mail kaydı merkezdeki onayla doğrulanamadı'
                merged.update(ready=False, reason=reason,
                              status='attention' if none_checked else
                              evidence.get('status') if evidence.get('status') not in (None, 'ready') else 'attention')
                merged['warnings'] = list(dict.fromkeys(list(merged.get('warnings', [])) + [reason]))
                if not none_checked:
                    merged['drift'] = {'ok': False, 'reason': reason}
            row.clear()
            row.update(merged)
            signer_capability_gate(row, saved)
            if supported and saved.get('dns_plan') and proven and saved.get('profile') != 'none':
                result = engine.retire_primary_dns(row, lambda name: mail_remote.call('inspect', {'domain': name}, root=root), root=root)
                row.update(result['record'])
                retirement.extend(result['results'])
            write_registry(row, root=root)
        report.update(server='hetzner', checked_at=time.time(), retirement=retirement,
                      supported=supported)
    except (MailError, mail_config.ConfigError, ssh_transport.TransportError, OSError, ValueError) as exc:
        message = str(exc)[:400] if isinstance(exc, (MailError, mail_config.ConfigError, ssh_transport.TransportError)) else type(exc).__name__
        report = dict(previous, server='hetzner', checked_at=time.time(), error=message)
        for row in report.get('domains', []):
            row.update(ready=False, status='attention', reason=message)
            row['health'] = {'ok': False, 'message': message}
    _store(root / 'mail-hetzner-status.json', report)
    rows = status(root=root)['domains']
    return {'updated_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'domains': rows, 'drift_count': sum(row.get('status') in ('drift', 'attention') for row in rows),
            'retirement': local.get('retirement', []) + report.get('retirement', [])}


if __name__ == '__main__':
    os.umask(0o077)
    try:
        if sys.argv[1:] != ['inspect-hetzner']:
            raise MailError('Geçerli işlem: inspect-hetzner')
        print(json.dumps(inspect_hetzner(), ensure_ascii=False, indent=2), flush=True)
    except (MailError, mail_config.ConfigError, ssh_transport.TransportError, OSError, ValueError) as exc:
        print('Hetzner imzalayıcı incelemesi tamamlanamadı: ' + type(exc).__name__, flush=True)
        raise SystemExit(1)
