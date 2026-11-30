#!/usr/bin/env python3
"""Durable, observable manual DNS reconciliation; no arbitrary command input."""
import contextlib
import datetime
import fcntl
import hashlib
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

# The detached worker imports its engine before it can wait for an upgrade.
# Remember the source first, then reject changed code under the shared gate:
# peer_payload() reads these same installed files at execution time.
_ENGINE_FILES = tuple(Path(__file__).resolve().parent / name
                      for name in ('dns_sync.py', 'domain_manager.py'))


def _engine_signature():
    return tuple(hashlib.sha256(path.read_bytes()).digest() for path in _ENGINE_FILES)


_IMPORTED_ENGINE_SIGNATURE = _engine_signature()
import dns_sync
_ENGINE_IMPORT_STABLE = _engine_signature() == _IMPORTED_ENGINE_SIGNATURE

ROOT = Path('/var/lib/agfo/domain-manager')
ROOT_UID = 0
WAIT_SECONDS = 25 * 60
LAUNCH_GRACE_SECONDS = 30
EVENT_LIMIT = 2000
ACTIVE = {'queued', 'running'}
UNIT_ACTIVE = {'active', 'activating', 'reloading', 'deactivating'}
JOB_ID = re.compile(r'[0-9a-f]{16}')
STEPS = {'purge', 'notify', 'retrieve', 'soa_compare', 'zone'}


class JobError(RuntimeError):
    pass


def _root(root):
    return ROOT if root is None else Path(root)


def _private(path, directory=False):
    info = Path(path).lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or info.st_uid != ROOT_UID or info.st_mode & 0o077:
        raise JobError('DNS iş dosyalarının özel erişim izinleri doğrulanamadı')
    if not directory and info.st_nlink != 1:
        raise JobError('DNS iş dosyasının kimliği doğrulanamadı')


def _prepare(root):
    _private(root, True)
    directory = root / 'dns-jobs'
    directory.mkdir(mode=0o700, exist_ok=True)
    _private(directory, True)
    return directory


def _read(path):
    _private(path)
    if path.stat().st_size > 2097152:
        raise JobError('DNS iş kaydı boyutu geçersiz')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise JobError('DNS iş kaydı biçimi geçersiz')
    return data


def _write(path, value):
    _private(path.parent, True)
    if path.exists() or path.is_symlink():
        _private(path)
    fd, temporary = tempfile.mkstemp(prefix='.dns-job-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w') as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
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


def _job(root, job_id):
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise JobError('DNS iş kimliği geçersiz')
    path = root / 'dns-jobs' / (job_id + '.json')
    data = _read(path)
    if data.get('job_id') != job_id or data.get('unit') != 'agfo-domain-manager-sync-' + job_id + '.service':
        raise JobError('DNS iş kimliği dosyayla eşleşmiyor')
    return path, data


def _pointer(root):
    path = root / 'dns-current.json'
    if not path.exists() and not path.is_symlink():
        return None
    job_id = _read(path).get('job_id')
    return _job(root, job_id)[1]


def _unit_state(unit):
    if not re.fullmatch(r'agfo-domain-manager-sync-[0-9a-f]{16}\.service', unit):
        raise JobError('DNS servis kimliği geçersiz')
    try:
        result = subprocess.run(['systemctl', 'show', unit, '-p', 'LoadState', '-p', 'ActiveState', '-p', 'Result'],
                                shell=False, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        raise JobError('DNS işinin servis durumu okunamadı; durumu yeniden yenileyin') from exc
    values = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if values.get('LoadState') == 'not-found':
        return 'missing'
    if result.returncode or 'ActiveState' not in values:
        raise JobError('DNS işinin servis durumu doğrulanamadı; durumu yeniden yenileyin')
    return values['ActiveState']


def _safe_error(exc):
    if isinstance(exc, (JobError, dns_sync.Blocked)):
        return str(exc)[:300]
    return 'DNS işlemi tamamlanamadı (' + type(exc).__name__ + ')'


def _update(root, job_id, **changes):
    with _lock(root / 'dns-job-records.lock'):
        path, job = _job(root, job_id)
        if job.get('state') not in ACTIVE:
            return job
        job.update(changes, updated_at=_timestamp(job.get('updated_at')))
        _write(path, job)
        return job


def _finish(root, job_id, report=None, error=None):
    with _lock(root / 'dns-job-records.lock'):
        path, job = _job(root, job_id)
        if job.get('state') not in ACTIVE:
            return job
        report_path = root / 'dns-status.json'
        prior = _read(report_path) if report_path.exists() else {}
        finished = _timestamp(prior.get('at'), job.get('requested_at'), job.get('updated_at'))
        if error is not None:
            report = {'rows': [], 'health': 'error', 'warnings': 0, 'errors': 1, 'message': error, 'error': error}
        else:
            report = dict(report)
        report.update(at=finished, job_id=job_id, apply=True)
        rows = report.get('rows', [])
        matched = sum(row.get('status') == 'in-sync' for row in rows)
        result = {'matched': matched, 'errors': int(report.get('errors', 0)),
                  'warnings': int(report.get('warnings', 0)),
                  'excluded': sum(row.get('status') == 'excluded' for row in rows)}
        if error or result['errors']:
            state = 'failed'
            message = error or (str(matched) + ' bölge eşleşik; ' + str(result['errors']) + ' bölgede hata var')
        elif result['warnings']:
            state = 'completed-with-warnings'
            message = str(matched) + ' bölge eşleşik; ' + str(result['warnings']) + ' uyarı var'
        else:
            state, message = 'completed', str(matched) + ' bölge eşleşik'
        report['message'] = message
        current = _pointer(root)
        if current and current['job_id'] == job_id:
            # Publish the report first: observing a terminal job must imply
            # that its report is already on disk, not an older cached result.
            _write(report_path, report)
        job.update(state=state, queue_count=0, message=message, result=result,
                   report_at=finished, finished_at=finished, updated_at=finished)
        if error:
            job['error'] = error
        _write(path, job)
        print(message, flush=True)
        return job


def current(root=None, recover=True):
    root = _root(root)
    job = _pointer(root)
    if not job or job.get('state') not in ACTIVE or not recover:
        return job
    requested = _instant(job.get('requested_at'))
    age = (datetime.datetime.now(datetime.timezone.utc) - requested).total_seconds() if requested else LAUNCH_GRACE_SECONDS
    if job.get('launch_pending') and age < LAUNCH_GRACE_SECONDS:
        return job
    if _unit_state(job['unit']) not in UNIT_ACTIVE:
        return _finish(root, job['job_id'], error='DNS işçisi sonuç yazmadan sonlandı; işlem başarısız')
    return job


def history(root=None, limit=20):
    root = _root(root)
    directory = root / 'dns-jobs'
    if not directory.exists():
        return []
    _private(directory, True)
    current(root)
    paths = sorted(directory.glob('*.json'), key=lambda path: path.stat().st_mtime, reverse=True)
    result = []
    for path in paths[:max(1, min(int(limit), 50))]:
        result.append(_job(root, path.stem)[1])
    return result


def submit(root=None):
    root = _root(root)
    if os.geteuid() != ROOT_UID:
        raise JobError('DNS işi yetkili panel işlemiyle başlatılmalıdır')
    _prepare(root)
    if _read(root / 'config.json').get('role') != 'netcup':
        raise JobError('Elle DNS eşitleme Netcup üzerinde çalışır')
    current(root)
    with _lock(root / 'dns-job-submit.lock'):
        previous = _pointer(root)
        if previous and previous.get('state') in ACTIVE:
            return dict(previous, reused=True)
        job_id = secrets.token_hex(8)
        now = _timestamp(previous.get('updated_at') if previous else None)
        job = {'job_id': job_id, 'unit': 'agfo-domain-manager-sync-' + job_id + '.service',
               'name': 'DNS eşitleme', 'state': 'queued', 'queue_count': 1,
               'message': 'Kuyrukta, sırada 1 iş', 'requested_at': now, 'updated_at': now,
               'launch_pending': True, 'events': []}
        _write(root / 'dns-jobs' / (job_id + '.json'), job)
        _write(root / 'dns-current.json', {'job_id': job_id})
    try:
        subprocess.run(['systemd-run', '--quiet', '--collect', '--unit=' + job['unit'],
                        '--property=Type=exec', '--property=User=root', '--property=UMask=0077',
                        '--property=RuntimeMaxSec=45min', '--property=StandardOutput=journal',
                        '/usr/bin/python3', '-B', '-u', str(Path(__file__).resolve()), 'run', job_id],
                       shell=False, check=True, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        # A lost acknowledgement can still leave a running worker. Check the
        # exact fixed unit before allowing a second request or claiming failure.
        try:
            alive = False if isinstance(exc, OSError) else _unit_state(job['unit']) in UNIT_ACTIVE
        except JobError:
            return dict(_update(root, job_id, message='Başlatma yanıtı doğrulanamadı; işin durumu denetleniyor'), reused=False)
        if not alive:
            failed = _finish(root, job_id, error='DNS işi başlatılamadı (' + type(exc).__name__ + ')')
            raise JobError(failed['message']) from exc
    return dict(_update(root, job_id, launch_pending=False), reused=False)


def _event(root, job_id, event):
    if not isinstance(event, dict) or event.get('step') not in STEPS or event.get('state') not in ('running', 'completed', 'failed', 'skipped'):
        raise JobError('DNS işlem adımı biçimi geçersiz')
    name = dns_sync.domain(event['domain'])
    with _lock(root / 'dns-job-records.lock'):
        path, job = _job(root, job_id)
        if job.get('state') not in ACTIVE:
            return
        at = _timestamp(job.get('updated_at'))
        entry = {'at': at, 'domain': name, 'step': event['step'], 'state': event['state'],
                 'message': str(event.get('message', ''))[:300]}
        events = job.setdefault('events', [])
        if len(events) >= EVENT_LIMIT:
            events.pop(0)
            job['events_omitted'] = job.get('events_omitted', 0) + 1
        events.append(entry)
        job.update(updated_at=at, message=name + ': ' + entry['message'])
        _write(path, job)
    print(name + ': ' + entry['step'] + ' — ' + entry['state'] + ' — ' + entry['message'], flush=True)


def _wait(handle, operation, deadline, root, job_id, reason):
    reported = False
    while True:
        try:
            fcntl.flock(handle, operation | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if not reported:
                _update(root, job_id, state='queued', queue_count=1,
                        message='Kuyrukta, sırada 1 iş; ' + reason)
                reported = True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise JobError('DNS işi bekleme süresini aştı; çalışan işlem durdurulmadı')
            time.sleep(min(.25, remaining))


def run_job(job_id, root=None, wait_seconds=WAIT_SECONDS):
    root = _root(root)
    if os.geteuid() != ROOT_UID:
        raise JobError('DNS işçisi yetkili kullanıcıyla çalışmalıdır')
    _prepare(root)
    _, job = _job(root, job_id)
    if job.get('state') not in ACTIVE:
        return job
    try:
        if type(wait_seconds) not in (int, float) or not math.isfinite(wait_seconds) or not 0 <= wait_seconds <= WAIT_SECONDS:
            raise JobError('DNS bekleme süresi geçersiz')
        with contextlib.ExitStack() as stack:
            deadline = time.monotonic() + wait_seconds
            for filename, operation, reason in (
                    ('dashboard-upgrade.lock', fcntl.LOCK_SH, 'yükseltmenin bitmesi bekleniyor'),
                    ('dns.lock', fcntl.LOCK_EX, 'önceki DNS işleminin bitmesi bekleniyor')):
                fd = os.open(str(root / filename), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                handle = stack.enter_context(os.fdopen(fd, 'a'))
                _private(root / filename)
                _wait(handle, operation, deadline, root, job_id, reason)
            _, latest = _job(root, job_id)
            if latest.get('state') not in ACTIVE:
                return latest
            if not _ENGINE_IMPORT_STABLE or _engine_signature() != _IMPORTED_ENGINE_SIGNATURE:
                raise JobError('DNS yazılımı bekleme sırasında değişti; yeni sürümle eşitlemek için yeniden başlatın')
            cfg = _read(root / 'config.json')
            if cfg.get('role') != 'netcup':
                raise JobError('DNS işçisi için Netcup yapılandırması gerekli')
            _update(root, job_id, state='running', queue_count=0, launch_pending=False,
                    started_at=_timestamp(), message='Çalışıyor…')
            result = dns_sync.run_sync(cfg, apply=True, force=True,
                                       progress=lambda event: _event(root, job_id, event))
            return _finish(root, job_id, report=result)
    except Exception as exc:
        return _finish(root, job_id, error=_safe_error(exc))


if __name__ == '__main__':
    os.umask(0o077)
    try:
        if len(sys.argv) != 3 or sys.argv[1] != 'run':
            raise JobError('Kullanım: dns_jobs.py run <iş-kimliği>')
        outcome = run_job(sys.argv[2])
        raise SystemExit(1 if outcome['state'] == 'failed' else 0)
    except (JobError, OSError, ValueError) as exc:
        print(_safe_error(exc), flush=True)
        raise SystemExit(1)
