#!/usr/bin/env python3
"""Private, resumable mail-template jobs in the central Netcup queue."""
import contextlib
import csv
import datetime
import fcntl
import hashlib
import importlib
import io
import json
import math
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path('/var/lib/agfo/domain-manager')
ROOT_UID = 0
WAIT_SECONDS = 25 * 60
LAUNCH_GRACE_SECONDS = 30
MAX_RECOVERIES = 3
JOB_ID = re.compile(r'[0-9a-f]{16}')
REQUEST_ID = re.compile(r'[A-Za-z0-9_-]{16,128}')
ACTIVE = {'queued', 'running'}
RECOVERABLE = {'failed', 'interrupted', 'completed-with-warnings'}
UNIT_ACTIVE = {'active', 'activating', 'reloading', 'deactivating'}
STEP_LABELS = {
    'preflight': 'Ön kontrol', 'dkim_key': 'DKIM anahtarı',
    'signer_tables': 'İmzalayıcı tabloları', 'dns_records': 'DNS kayıtları',
    'mail_account': 'Mail hesabı', 'signer_recheck': 'Yeniden imza kontrolü',
    'propagation': 'Yayılım kontrolü', 'local_signature': 'Yerel imza denemesi',
    'result': 'Sonuç kartı', 'rollback': 'Geri alma',
}
SECRET_FIELDS = {'password', 'passwd', 'secret', 'token', 'private_key', 'private_pem'}


class JobError(RuntimeError):
    pass


def _root(root):
    return ROOT if root is None else Path(root)


def _engine():
    return importlib.import_module('mail_routing')


def require_central(root=None):
    """Reject a peer invocation before creating locks, state or worker units."""
    config = importlib.import_module('mail_config')
    try:
        role = config.server_role(root=_root(root))
    except (config.ConfigError, OSError, ValueError) as exc:
        raise JobError('Sunucu kimliği doğrulanamadı; merkez işlemi başlatılmadı') from exc
    if role != 'netcup':
        raise JobError('Panel ve mail kuyruğu yalnız Netcup merkezinde çalışır')


def _private(path, directory=False):
    info = Path(path).lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or info.st_uid != ROOT_UID or info.st_mode & 0o077:
        raise JobError('Mail iş dosyalarının özel erişim izinleri doğrulanamadı')
    if not directory and info.st_nlink != 1:
        raise JobError('Mail iş dosyasının kimliği doğrulanamadı')


def _prepare(root):
    _private(root, True)
    directory = root / 'mail-jobs'
    directory.mkdir(mode=0o700, exist_ok=True)
    _private(directory, True)
    return directory


def _read(path):
    _private(path)
    if path.stat().st_size > 4194304:
        raise JobError('Mail iş kaydı boyutu geçersiz')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise JobError('Mail iş kaydı biçimi geçersiz')
    return value


def _write(path, value):
    _private(path.parent, True)
    if path.exists() or path.is_symlink():
        _private(path)
    fd, temporary = tempfile.mkstemp(prefix='.mail-job-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(str(path.parent), os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        if _read(path) != value:
            raise JobError('Yazılan mail işlem kaydı yeniden okunarak doğrulanamadı')
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextlib.contextmanager
def _lock(path, operation=fcntl.LOCK_EX):
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as handle:
        _private(path)
        fcntl.flock(handle, operation)
        yield handle


def _instant(value):
    try:
        date = datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))
        return date if date.tzinfo else date.replace(tzinfo=datetime.timezone.utc)
    except (AttributeError, TypeError, ValueError):
        return None


def _timestamp(*previous):
    now = datetime.datetime.now(datetime.timezone.utc)
    for value in previous:
        before = _instant(value)
        if before is not None and now <= before:
            now = before + datetime.timedelta(microseconds=1)
    return now.isoformat(timespec='microseconds')


def _no_secrets(value):
    """Never persist mailbox credentials in a plan, checkpoint or job result."""
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in SECRET_FIELDS:
                raise JobError('Gizli hesap bilgisi iş kaydına yazılamaz')
            _no_secrets(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _no_secrets(child)
    elif isinstance(value, str) and 'PRIVATE KEY-----' in value:
        raise JobError('Özel anahtar iş kaydına yazılamaz')


def _source_fingerprint():
    digest = hashlib.sha256()
    app = Path(__file__).resolve().parent
    for name in ('mail_jobs.py', 'mail_template.py', 'mail_config.py', 'mail_routing.py',
                 'mail_remote.py', 'ssh_transport.py', 'dns_sync.py', 'domain_manager.py'):
        path = app / name
        if not path.is_file() or path.is_symlink():
            raise JobError('Mail yazılımı dosyaları doğrulanamadı')
        digest.update(name.encode('ascii') + b'\0' + path.read_bytes())
    template_dir = app / 'templates' / 'mail'
    for name in ('self-hosted.json', 'none.json', 'self-hosted.source.json', 'none.source.json'):
        path = template_dir / name
        if not path.is_file() or path.is_symlink():
            raise JobError('Mail şablonu dosyaları doğrulanamadı')
        digest.update(name.encode('ascii') + b'\0' + path.read_bytes())
    return digest.hexdigest()


def _job(root, job_id):
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise JobError('Mail iş kimliği geçersiz')
    path = root / 'mail-jobs' / (job_id + '.json')
    value = _read(path)
    if value.get('job_id') != job_id or value.get('unit') != 'agfo-domain-manager-mail-' + job_id + '.service':
        raise JobError('Mail iş kimliği dosyayla eşleşmiyor')
    return path, value


def _all(root):
    directory = root / 'mail-jobs'
    if not directory.exists():
        return []
    _private(directory, True)
    values = [_job(root, path.stem)[1] for path in directory.glob('*.json')]
    return sorted(values, key=lambda job: (job['requested_at'], job['job_id']))


def _unit_state(unit):
    if not re.fullmatch(r'agfo-domain-manager-mail-[0-9a-f]{16}\.service', unit):
        raise JobError('Mail servis kimliği geçersiz')
    try:
        result = subprocess.run(['systemctl', 'show', unit, '-p', 'LoadState', '-p', 'ActiveState'],
                                shell=False, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        raise JobError('Mail işçisinin servis durumu okunamadı') from exc
    values = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if values.get('LoadState') == 'not-found':
        return 'missing'
    if result.returncode or 'ActiveState' not in values:
        raise JobError('Mail işçisinin servis durumu doğrulanamadı')
    return values['ActiveState']


def _safe_error(exc):
    if isinstance(exc, JobError):
        return str(exc)[:400]
    try:
        if isinstance(exc, _engine().MailError):
            return str(exc)[:400]
    except (ImportError, AttributeError):
        pass
    for module, name in (('mail_config', 'ConfigError'), ('ssh_transport', 'TransportError')):
        try:
            if isinstance(exc, getattr(importlib.import_module(module), name)):
                return str(exc)[:400]
        except (ImportError, AttributeError):
            pass
    return 'Mail işlemi tamamlanamadı (' + type(exc).__name__ + ')'


def _update(root, job_id, active_only=False, **changes):
    with _lock(root / 'mail-job-records.lock'):
        path, job = _job(root, job_id)
        if active_only and job['state'] not in ACTIVE:
            return job
        job.update(changes, updated_at=_timestamp(job.get('updated_at')))
        _no_secrets(job)
        _write(path, job)
        return job


def _credential_available(root, job):
    if not any(step['id'] == 'mail_account' and step['state'] == 'completed' for step in job.get('steps', [])):
        return False
    path = root / 'mail-secrets' / (job['job_id'] + '.json')
    if not path.exists() and not path.is_symlink():
        return False
    _private(path.parent, True)
    _private(path)
    value = _read(path)
    return (value.get('account') == job.get('account') and value.get('job_id', job['job_id']) == job['job_id']
            and isinstance(value.get('password'), str) and 1 <= len(value['password']) <= 512)


def _public(root, job, active=None):
    allowed = ('job_id', 'request_id', 'domain', 'server', 'account', 'profile', 'operation', 'action',
               'name', 'state', 'queue_count', 'message', 'requested_at', 'updated_at', 'started_at',
               'finished_at', 'steps', 'events', 'result', 'error', 'recoveries', 'reused')
    value = {key: job[key] for key in allowed if key in job}
    value.setdefault('server', job.get('plan', {}).get('server', 'netcup'))
    if active is None:
        active = [row for row in _all(root) if row.get('state') in ACTIVE] if job['state'] == 'queued' else []
    value['queue_count'] = next((index + 1 for index, row in enumerate(active)
                                 if row['job_id'] == job['job_id']), 0) if job['state'] == 'queued' else 0
    if job['state'] == 'queued':
        value['message'] = 'Kuyrukta, sırada ' + str(value['queue_count']) + ' iş'
    value['credential_available'] = _credential_available(root, job)
    value['can_resume'] = job['state'] in RECOVERABLE
    value['can_abandon'] = job['state'] in RECOVERABLE
    value['can_rollback'] = (job['state'] in RECOVERABLE and job.get('action') != 'rollback'
                             and any(step['id'] not in ('preflight', 'result') and step['state'] in ('running', 'completed', 'failed', 'warning')
                                     for step in job.get('steps', [])) and hasattr(_engine(), 'rollback'))
    return value


def get(job_id, root=None):
    root = _root(root)
    return _public(root, _job(root, job_id)[1])


def history(root=None, limit=50):
    root = _root(root)
    rows = _all(root)
    active = [row for row in rows if row['state'] in ACTIVE]
    return [_public(root, row, active=active) for row in list(reversed(rows))[:max(1, min(int(limit), 200))]]


def _launch(root, job):
    try:
        subprocess.run(['systemd-run', '--quiet', '--collect', '--unit=' + job['unit'],
                        '--property=Type=exec', '--property=User=root', '--property=UMask=0077',
                        '--property=RuntimeMaxSec=60min', '--property=StandardOutput=journal',
                        '/usr/bin/python3', '-B', '-u', str(Path(__file__).resolve()), 'run', job['job_id']],
                       shell=False, check=True, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        try:
            alive = False if isinstance(exc, OSError) else _unit_state(job['unit']) in UNIT_ACTIVE
        except JobError:
            return _update(root, job['job_id'], active_only=True,
                           message='Başlatma yanıtı doğrulanamadı; işçi durumu denetlenecek')
        if not alive:
            return _update(root, job['job_id'], active_only=True, state='interrupted', launch_pending=False,
                           error='Mail işi başlatılamadı (' + type(exc).__name__ + ')',
                           message='Mail işi başlatılamadı; Devam et ile yeniden deneyin')
    with _lock(root / 'mail-job-records.lock'):
        path, current = _job(root, job['job_id'])
        if current['state'] in ACTIVE:
            current.update(launch_pending=False, updated_at=_timestamp(current.get('updated_at')))
            _write(path, current)
        return current


def _dispatch_next(root):
    """Keep one detached worker, not one sleeping process per queued domain."""
    with _lock(root / 'mail-job-submit.lock'):
        active = [job for job in _all(root) if job['state'] in ACTIVE]
        # A resumed older job may sort before a newer one already executing.
        # The current worker retains ownership until it has written its result.
        if not active or any(job.get('dispatched') for job in active):
            return None
        head = active[0]
        head = _update(root, head['job_id'], dispatched=True, launch_pending=True,
                       launch_at=_timestamp(), message='Mail işçisi başlatılıyor')
        launched = _launch(root, head)
        if launched['state'] in ('failed', 'interrupted'):
            _pause_batch(root, launched, 'önceki mail işçisi başlatılamadı')
        return _public(root, launched)


def submit(plans, root=None, request_id=None):
    root = _root(root)
    if os.geteuid() != ROOT_UID:
        raise JobError('Mail işi yetkili panel işlemiyle başlatılmalıdır')
    require_central(root)
    _prepare(root)
    if not isinstance(plans, list) or not 1 <= len(plans) <= 100:
        raise JobError('Bir işlemde 1–100 mail alan adı gerekir')
    request_id = request_id or secrets.token_urlsafe(24)
    if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
        raise JobError('Mail istek kimliği geçersiz')
    _no_secrets(plans)
    steps = tuple(_engine().STEPS)
    if len(steps) != 9 or set(steps) != set(STEP_LABELS) - {'rollback'}:
        raise JobError('Mail işlem adımları doğrulanamadı')
    identities = [(plan.get('server', 'netcup'), plan.get('domain')) for plan in plans]
    if (any(server not in ('netcup', 'hetzner') or not isinstance(name, str) for server, name in identities)
            or len(set(identities)) != len(identities)):
        raise JobError('Bir kuyruğa aynı alan adı iki kez eklenemez')
    signature = _source_fingerprint()
    with _lock(root / 'mail-job-submit.lock'):
        previous = _all(root)
        replay = [job for job in previous if job.get('request_id') == request_id]
        if replay:
            if [(job.get('server', 'netcup'), job['plan']['fingerprint']) for job in replay] != [
                    (plan.get('server', 'netcup'), plan.get('fingerprint')) for plan in plans]:
                raise JobError('İstek kimliği başka bir mail planına ait')
            return [_public(root, dict(job, reused=True)) for job in replay]
        for plan in plans:
            if not isinstance(plan.get('fingerprint'), str) or not re.fullmatch(r'[0-9a-f]{64}', plan['fingerprint']):
                raise JobError('Mail plan parmak izi geçersiz')
            if plan.get('executable') is False or plan.get('can_apply') is False:
                raise JobError('Bu mail planı kullanıcı kararı veya ön kontrol bekliyor')
            if any(job['domain'] == plan['domain'] and job.get('server', 'netcup') == plan.get('server', 'netcup')
                   and job['state'] in ACTIVE for job in previous):
                raise JobError(plan['domain'] + ': bu alan adının mail işlemi zaten kuyrukta')
        if sum(job['state'] in ACTIVE for job in previous) + len(plans) > 200:
            raise JobError('Mail kuyruğu dolu; çalışan işlerin bitmesini bekleyin')
        last = previous[-1]['requested_at'] if previous else None
        created = []
        for plan in plans:
            job_id = secrets.token_hex(8)
            now = _timestamp(last)
            last = now
            job = {'job_id': job_id, 'request_id': request_id,
                   'unit': 'agfo-domain-manager-mail-' + job_id + '.service',
                   'name': 'Mail şablonu', 'domain': plan['domain'], 'server': plan.get('server', 'netcup'),
                   'account': plan.get('account', ''),
                   'profile': plan['profile'], 'operation': plan.get('operation', 'apply'), 'action': 'apply',
                   'state': 'queued', 'message': 'Kuyrukta', 'queue_count': 1,
                   'requested_at': now, 'updated_at': now, 'launch_pending': False, 'dispatched': False, 'recoveries': 0,
                   'source_fingerprint': signature, 'plan': plan, 'execution': {'job_id': job_id},
                   'steps': [{'id': step, 'label': STEP_LABELS[step], 'state': 'pending', 'message': ''} for step in steps],
                   'events': []}
            _write(root / 'mail-jobs' / (job_id + '.json'), job)
            created.append(job)
    _dispatch_next(root)
    rows = _all(root)
    by_id = {job['job_id']: job for job in rows}
    active = [job for job in rows if job['state'] in ACTIVE]
    return [_public(root, by_id[job['job_id']], active=active) for job in created]


def _checkpoint(root, job_id, state):
    _no_secrets(state)
    _update(root, job_id, execution=json.loads(json.dumps(state)))


def _step(root, job_id, step_id, status, message='', result=None):
    if step_id not in STEP_LABELS or status not in ('running', 'completed', 'failed', 'skipped', 'warning'):
        raise JobError('Mail işlem adımı biçimi geçersiz')
    with _lock(root / 'mail-job-records.lock'):
        path, job = _job(root, job_id)
        now = _timestamp(job.get('updated_at'))
        step = next((item for item in job['steps'] if item['id'] == step_id), None)
        if step is None:
            step = {'id': step_id, 'label': STEP_LABELS[step_id]}
            job['steps'].append(step)
        step.update(state=status, message=str(message)[:400])
        step['started_at' if status == 'running' else 'finished_at'] = now
        if result is not None:
            _no_secrets(result)
            step['result'] = result
        job['events'] = (job.get('events', []) + [{'step': step_id, 'state': status,
                                                 'message': str(message)[:400], 'at': now}])[-300:]
        job.update(updated_at=now, message=STEP_LABELS[step_id] + ': ' + str(message)[:400])
        _no_secrets(job)
        _write(path, job)
    print(job['domain'] + ': ' + STEP_LABELS[step_id] + ' — ' + status + ' — ' + str(message)[:400], flush=True)


def _wait(handle, operation, deadline, root, job_id, reason):
    reported = False
    while True:
        if _job(root, job_id)[1]['state'] not in ACTIVE:
            return False
        try:
            fcntl.flock(handle, operation | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if not reported:
                _update(root, job_id, state='queued', message='Kuyrukta; ' + reason)
                reported = True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise JobError('Mail işi bekleme süresini aştı; çalışan işlem durdurulmadı')
            time.sleep(min(.25, remaining))


def _fifo(root, job_id, deadline):
    while True:
        if _job(root, job_id)[1]['state'] not in ACTIVE:
            return False
        active = [job for job in _all(root) if job['state'] in ACTIVE]
        if not active or active[0]['job_id'] == job_id:
            return True
        if time.monotonic() >= deadline:
            raise JobError('Mail kuyruğu bekleme süresini aştı; önceki iş durdurulmadı')
        time.sleep(min(.25, max(0, deadline - time.monotonic())))


def _pause_batch(root, failed, reason):
    """A failed domain never silently advances the remainder of its bulk request."""
    with _lock(root / 'mail-job-records.lock'):
        for job in _all(root):
            if (job['state'] != 'queued' or job['request_id'] != failed['request_id']
                    or job['requested_at'] <= failed['requested_at']):
                continue
            job.update(state='interrupted', launch_pending=False, queue_count=0,
                       blocked_by=failed['job_id'], updated_at=_timestamp(job.get('updated_at')),
                       message=failed['domain'] + ': ' + reason + '; bu alan adında işleme başlanmadı')
            _write(root / 'mail-jobs' / (job['job_id'] + '.json'), job)


def _record_health(engine, plan, state, health, root, checkpoint):
    """Keep the immediate domain card consistent with this exact job's result."""
    if getattr(engine, 'ROUTED', False) and hasattr(engine, 'record_health'):
        return engine.record_health(plan, state, health, root=root, checkpoint=checkpoint)
    if not hasattr(engine, 'read_registry') or not hasattr(engine, 'write_registry'):
        return
    expected = state.get('result', {}).get('updated_at')
    arguments = {'root': root}
    if getattr(engine, 'ROUTED', False):
        arguments['server'] = plan.get('server', 'netcup')
    record = engine.read_registry(plan['domain'], **arguments)
    owned = (record and expected is not None and record.get('selector') == plan.get('selector', '')
             and record.get('account') == plan.get('account', '')
             and (record.get('updated_at') == expected or
                  (record.get('health_job_id') == state['job_id'] and record.get('health_result_at') == expected
                   and record.get('health_written_at') == record.get('updated_at'))))
    if not owned:
        raise JobError('Mail sonuç kaydı başka işlemde değişti; sağlık sonucu bu kaydın üzerine yazılmadı')
    now = max(time.time(), float(record.get('updated_at', 0)) + .000001)
    record.update(health=health, health_job_id=state['job_id'], health_result_at=expected, health_written_at=now,
                  ready=bool(state['result'].get('ready')) and health['ok'], updated_at=now)
    record['status'] = 'ready' if record['ready'] else 'attention'
    if not health['ok']:
        record['reason'] = str(health.get('message') or 'Sunucu sağlık denetimi başarısız')[:400]
    engine.write_registry(record, root=root)
    state['health'] = health
    checkpoint(state)


def _finish(root, job_id, result=None, error=None, rolled_back=False):
    _, job = _job(root, job_id)
    now = _timestamp(job.get('updated_at'))
    if error:
        state, message = 'failed', error
    elif rolled_back:
        state, message = 'rolled-back', 'Bu işe ait değişiklikler geri alındı'
    else:
        result = result or {}
        failed = result.get('ok') is False or result.get('ready') is False
        checks = result.get('checks', [])
        if isinstance(checks, dict):
            checks = list(checks.values())
        failed = failed or any(isinstance(check, dict) and check.get('ok') is False for check in checks)
        state = 'completed-with-warnings' if failed else 'completed'
        message = str(result.get('message') or ('Mail şablonu uygulandı; doğrulama bekleyen adımlar var' if failed else 'Mail şablonu tamamlandı'))[:400]
    changes = dict(state=state, message=message, queue_count=0, finished_at=now,
                   launch_pending=False, result=result or {})
    if error:
        changes['error'] = error
    else:
        changes['error'] = ''
    value = _update(root, job_id, **changes)
    if error or (isinstance(result, dict) and result.get('health', {}).get('ok') is False):
        _pause_batch(root, value, 'önceki işlem veya sunucu sağlık denetimi tamamlanamadı')
    print(value['domain'] + ': ' + message, flush=True)
    return _public(root, value)


def _run_job(job_id, root=None, wait_seconds=WAIT_SECONDS):
    root = _root(root)
    if os.geteuid() != ROOT_UID:
        raise JobError('Mail işçisi yetkili kullanıcıyla çalışmalıdır')
    require_central(root)
    _prepare(root)
    _, job = _job(root, job_id)
    if job['state'] not in ACTIVE:
        return _public(root, job)
    current_step = None
    try:
        if type(wait_seconds) not in (int, float) or not math.isfinite(wait_seconds) or not 0 <= wait_seconds <= WAIT_SECONDS:
            raise JobError('Mail bekleme süresi geçersiz')
        deadline = time.monotonic() + wait_seconds
        with contextlib.ExitStack() as stack:
            # One exact job cannot execute twice even when a CLI retry races the unit.
            try:
                stack.enter_context(_lock(root / 'mail-jobs' / (job_id + '.lock'), fcntl.LOCK_EX | fcntl.LOCK_NB))
            except BlockingIOError:
                return _public(root, _job(root, job_id)[1])
            if not _fifo(root, job_id, deadline):
                return _public(root, _job(root, job_id)[1])
            for filename, operation, reason in (
                    ('mail-worker.lock', fcntl.LOCK_EX, 'önceki mail işleminin bitmesi bekleniyor'),
                    ('dashboard-upgrade.lock', fcntl.LOCK_SH, 'yükseltmenin bitmesi bekleniyor'),
                    ('dns.lock', fcntl.LOCK_EX, 'önceki DNS işleminin bitmesi bekleniyor'),
                    ('mail-signer.lock', fcntl.LOCK_EX, 'imzalayıcı işleminin bitmesi bekleniyor')):
                fd = os.open(str(root / filename), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                handle = stack.enter_context(os.fdopen(fd, 'a'))
                _private(root / filename)
                if not _wait(handle, operation, deadline, root, job_id, reason):
                    return _public(root, _job(root, job_id)[1])
            _, job = _job(root, job_id)
            if job['state'] not in ACTIVE:
                return _public(root, job)
            if _source_fingerprint() != job['source_fingerprint']:
                raise JobError('Mail yazılımı değişti; kayıtlı işi inceleyip yeni sürümle yeniden planlayın')
            engine = _engine()
            _update(root, job_id, state='running', dispatched=True, launch_pending=False, started_at=_timestamp(),
                    queue_count=0, message='Çalışıyor…')
            state = job.get('execution', {'job_id': job_id})
            state['job_id'] = job_id
            checkpoint = lambda value: _checkpoint(root, job_id, value)
            if job.get('action') == 'rollback':
                current_step = 'rollback'
                _step(root, job_id, current_step, 'running', 'Sahipliği doğrulanan değişiklikler geri alınıyor')
                result = engine.rollback(job['plan'], state, root=root, checkpoint=checkpoint)
                checkpoint(state)
                if not isinstance(result, dict):
                    raise JobError('Geri alma geçerli bir sonuç döndürmedi')
                if result.get('ok') is False or result.get('state') == 'rollback-blocked':
                    message = str(result.get('message') or 'Geri alma tamamlanamadı')[:400]
                    _step(root, job_id, current_step, 'failed', message, result)
                    return _finish(root, job_id, result=result, error=message)
                _step(root, job_id, current_step, 'completed', str(result.get('message', 'Geri alma tamamlandı')), result)
                return _finish(root, job_id, result=result, rolled_back=True)
            final = job.get('result', {})
            for step_id in engine.STEPS:
                _, latest = _job(root, job_id)
                saved = next(item for item in latest['steps'] if item['id'] == step_id)
                if saved['state'] in ('completed', 'skipped', 'warning'):
                    if step_id == 'result':
                        final = saved.get('result', {})
                    continue
                current_step = step_id
                _step(root, job_id, step_id, 'running', 'Çalışıyor…')
                result = engine.execute_step(job['plan'], step_id, state, root=root, checkpoint=checkpoint)
                if not isinstance(result, dict):
                    raise JobError('Mail adımı geçerli bir sonuç döndürmedi')
                checkpoint(state)
                status = ('skipped' if result.get('skipped') is True or result.get('state') == 'skipped' else
                          'warning' if result.get('state') == 'warning' or result.get('ok') is False else 'completed')
                _step(root, job_id, step_id, status, str(result.get('message', 'Tamamlandı')), result)
                if step_id == 'result':
                    final = result
            try:
                health = engine.health_check(job['plan'], root=root)
                if not isinstance(health, dict) or type(health.get('ok')) is not bool:
                    raise JobError('Sunucu sağlık denetimi geçerli sonuç döndürmedi')
            except Exception as exc:
                health = {'ok': False, 'checks': [], 'message': _safe_error(exc)}
            _record_health(engine, job['plan'], state, health, root, checkpoint)
            final = dict(final, health=health)
            if not health['ok']:
                final.update(ready=False, message='Mail adımları tamamlandı; sunucu sağlık denetimi başarısız, toplu iş durduruldu')
                _step(root, job_id, 'result', 'warning', final['message'], final)
            return _finish(root, job_id, result=final)
    except Exception as exc:
        error = _safe_error(exc)
        if current_step:
            _step(root, job_id, current_step, 'failed', error)
        return _finish(root, job_id, error=error)


def run_job(job_id, root=None, wait_seconds=WAIT_SECONDS):
    root = _root(root)
    require_central(root)
    try:
        return _run_job(job_id, root, wait_seconds)
    finally:
        # This runs after all execution locks have been released. A genuine
        # process loss leaves a running record; startup/timer recovery handles it.
        try:
            if _job(root, job_id)[1]['state'] not in ACTIVE:
                _dispatch_next(root)
        except (JobError, OSError, ValueError) as exc:
            print('Sonraki mail işi başlatılamadı: ' + _safe_error(exc), flush=True)


def _transition(job_id, action, root):
    require_central(root)
    _prepare(root)
    with _lock(root / 'mail-job-submit.lock'):
        path, job = _job(root, job_id)
        if job['state'] not in RECOVERABLE:
            raise JobError('Bu iş için kurtarma işlemi kullanılamaz; çalışan işlem durdurulmadı')
        if _unit_state(job['unit']) in UNIT_ACTIVE:
            raise JobError('Mail işçisi henüz kapanmadı; kısa süre sonra yeniden deneyin')
        if any(row['domain'] == job['domain'] and row.get('server', 'netcup') == job.get('server', 'netcup')
               and row['state'] in ACTIVE for row in _all(root)):
            raise JobError('Bu alan adında başka bir mail işi çalışıyor')
        if action == 'abandon':
            return _public(root, _update(root, job_id, state='abandoned', message='İş terk edildi; mevcut değişiklikler korundu',
                                         finished_at=_timestamp(), queue_count=0))
        if action == 'rollback':
            if not hasattr(_engine(), 'rollback'):
                raise JobError('Bu iş için doğrulanmış geri alma kullanılamıyor')
            job['action'] = 'rollback'
        elif job.get('action') != 'rollback':
            # Verification results may change after public DNS publication. Re-run
            # read-only checks without replaying the key/account/DNS mutations.
            for step in job['steps']:
                if step['id'] in ('propagation', 'local_signature', 'result'):
                    step['state'] = 'pending'
            execution = job.setdefault('execution', {'job_id': job['job_id']})
            execution['verification_epoch'] = int(execution.get('verification_epoch', 0)) + 1
        job.update(state='queued', message='Kaldığı yerden devam etmek için kuyrukta', launch_pending=False, dispatched=False,
                   updated_at=_timestamp(job.get('updated_at')), launch_at=_timestamp())
        _write(path, job)
    _dispatch_next(root)
    return _public(root, _job(root, job_id)[1])


def resume(job_id, root=None):
    return _transition(job_id, 'resume', _root(root))


def rollback(job_id, root=None):
    return _transition(job_id, 'rollback', _root(root))


def abandon(job_id, root=None):
    return _transition(job_id, 'abandon', _root(root))


def recover(root=None):
    """Restart interrupted workers from private checkpoints, at most three times."""
    root = _root(root)
    require_central(root)
    if not (root / 'mail-jobs').exists():
        return []
    _prepare(root)
    recovered = []
    with _lock(root / 'mail-job-submit.lock'):
        for job in _all(root):
            if job['state'] not in ACTIVE or not job.get('dispatched'):
                continue
            launch_at = _instant(job.get('launch_at') or job['requested_at'])
            age = (datetime.datetime.now(datetime.timezone.utc) - launch_at).total_seconds() if launch_at else LAUNCH_GRACE_SECONDS
            if job.get('launch_pending') and age < LAUNCH_GRACE_SECONDS:
                continue
            if _unit_state(job['unit']) in UNIT_ACTIVE:
                continue
            # Probe the exact OS lock too: a manual worker may not have a unit.
            try:
                with _lock(root / 'mail-jobs' / (job['job_id'] + '.lock'), fcntl.LOCK_EX | fcntl.LOCK_NB):
                    # The worker can finish between the unit query and OS lock.
                    # A terminal result must never be resurrected from a stale read.
                    latest = _job(root, job['job_id'])[1]
                    if latest['state'] not in ACTIVE:
                        continue
                    if latest.get('recoveries', 0) >= MAX_RECOVERIES or _source_fingerprint() != latest['source_fingerprint']:
                        stopped = _update(root, job['job_id'], state='interrupted', launch_pending=False,
                            message='İşçi durdu; kayıtlı adımları inceleyip Devam et, Geri al veya Terk et seçin')
                        _pause_batch(root, stopped, 'önceki mail işçisi kurtarma sınırına ulaştı')
                        recovered.append(_public(root, stopped))
                        continue
                    updated = _update(root, job['job_id'], state='queued', launch_pending=False, dispatched=False,
                                      recoveries=latest.get('recoveries', 0) + 1, launch_at=_timestamp(),
                                      message='Kesilen işlem kayıtlı adımdan sürdürülecek')
            except BlockingIOError:
                continue
            recovered.append(_public(root, updated))
    dispatched = _dispatch_next(root)
    if dispatched and all(job['job_id'] != dispatched['job_id'] for job in recovered):
        recovered.append(dispatched)
    recovered = [get(job['job_id'], root) for job in recovered]
    return recovered


def observe(root=None):
    """Expose a stopped worker promptly without executing work from a GET."""
    root = _root(root)
    require_central(root)
    if not (root / 'mail-jobs').exists():
        return
    try:
        with _lock(root / 'mail-job-submit.lock', fcntl.LOCK_EX | fcntl.LOCK_NB):
            for job in _all(root):
                if job['state'] not in ACTIVE or not job.get('dispatched'):
                    continue
                launched = _instant(job.get('launch_at') or job['requested_at'])
                age = (datetime.datetime.now(datetime.timezone.utc) - launched).total_seconds() if launched else 0
                if age < LAUNCH_GRACE_SECONDS:
                    continue
                if _unit_state(job['unit']) in UNIT_ACTIVE:
                    continue
                try:
                    with _lock(root / 'mail-jobs' / (job['job_id'] + '.lock'), fcntl.LOCK_EX | fcntl.LOCK_NB):
                        latest = _job(root, job['job_id'])[1]
                        if latest['state'] in ACTIVE:
                            _update(root, job['job_id'], state='interrupted', launch_pending=False,
                                    message='Mail işçisi durdu; Devam et ile kayıtlı adımdan sürdürebilirsiniz')
                except BlockingIOError:
                    continue
    except BlockingIOError:
        return


def credentials(job_id, root=None):
    """Return credentials once; retain an owner-only recovery copy on the server."""
    root = _root(root)
    require_central(root)
    with _lock(root / 'mail-credentials.lock'):
        job = _job(root, job_id)[1]
        if not _credential_available(root, job):
            raise JobError('Bu iş için gösterilmemiş hesap şifresi yok')
        path = root / 'mail-secrets' / (job_id + '.json')
        value = _read(path)
        if not isinstance(value.get('account'), str) or not isinstance(value.get('password'), str):
            raise JobError('Hesap bilgisi doğrulanamadı')
        if (value['account'] != job.get('account') or value.get('job_id', job_id) != job_id or
                not 1 <= len(value['password']) <= 512):
            raise JobError('Hesap bilgisi iş kapsamıyla eşleşmiyor')
        delivered = path.with_name(job_id + '.delivered.json')
        if delivered.exists() or delivered.is_symlink():
            raise JobError('Hesap bilgisi daha önce gösterildi')
        os.replace(path, delivered)
        return {'account': value['account'], 'password': value['password']}


def preview(data, root=None):
    if not isinstance(data, dict):
        raise JobError('Mail planı bir nesne olmalıdır')
    server = data.get('server', 'auto')
    if server not in ('auto', 'netcup', 'hetzner'):
        raise JobError('Mail sunucusu seçimi geçersiz')
    requests = []
    if 'csv' in data:
        if not isinstance(data['csv'], str) or len(data['csv']) > 100000:
            raise JobError('Mail listesi boyutu geçersiz')
        for index, row in enumerate(csv.reader(io.StringIO(data['csv'])), 1):
            if not row or all(not item.strip() for item in row):
                continue
            if len(row) != 2:
                raise JobError('Satır ' + str(index) + ': alan_adı,hesap gerekir')
            requests.append({'domain': row[0].strip(), 'account': row[1].strip(),
                             'profile': data.get('profile', 'self-hosted'), 'operation': 'apply', 'server': server})
    else:
        requests = [data]
    if not 1 <= len(requests) <= 100:
        raise JobError('Mail listesinde 1–100 alan adı gerekir')
    try:
        plans = [_engine().preview(request, root=root) for request in requests]
    except Exception as exc:
        raise JobError(_safe_error(exc)) from exc
    names = [(plan.get('server', 'netcup'), plan['domain']) for plan in plans]
    if len(set(names)) != len(names):
        raise JobError('Mail listesinde aynı alan adı birden fazla kez var')
    _no_secrets(plans)
    return plans


def status(root=None):
    root = _root(root)
    config = importlib.import_module('mail_config')
    monitor = importlib.import_module('mail_monitor')
    try:
        observe(root)
        engine = _engine()
        if getattr(engine, 'ROUTED', False):
            result = engine.status(root=root)
            if not isinstance(result, dict) or not isinstance(result.get('domains'), list):
                raise JobError('Merkezi mail durumu doğrulanamadı')
            return dict(result, jobs=history(root=root))
        return {'settings': config.public_settings(root=root), 'domains': monitor.status(root=root),
                'jobs': history(root=root)}
    except config.ConfigError as exc:
        raise JobError(str(exc)[:400]) from exc


if __name__ == '__main__':
    os.umask(0o077)
    try:
        if len(sys.argv) == 2 and sys.argv[1] == 'recover':
            recover()
        elif len(sys.argv) == 3 and sys.argv[1] == 'run':
            outcome = run_job(sys.argv[2])
            raise SystemExit(1 if outcome['state'] == 'failed' else 0)
        else:
            raise JobError('Kullanım: mail_jobs.py run <iş-kimliği> | recover')
    except (JobError, OSError, ValueError) as exc:
        print(_safe_error(exc), flush=True)
        raise SystemExit(1)
