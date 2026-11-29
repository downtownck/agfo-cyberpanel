#!/usr/bin/env python3
"""Stage a verified upgrade outside Runner's temporary tree and queue it."""
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import package_archive
import upgrade_dashboard

STATE = Path('/var/lib/agfo/domain-manager')
ROOT_UID = 0
WAIT_SECONDS = 25 * 60
BUSY_STATES = {'active', 'activating', 'reloading', 'deactivating'}
UNIT_RE = re.compile(r'agfo-domain-manager-upgrade-[0-9a-f]{12}\.service')
REQUIRED = {'upgrade_queue.py', 'upgrade_dashboard.py', 'package_archive.py',
            'dns_timer.py', 'menu_integration.py', 'token_auth.py'}


def _directory(path):
    if (path.is_symlink() or not path.is_dir() or path.stat().st_uid != ROOT_UID
            or path.stat().st_mode & 0o077):
        raise ValueError('Upgrade state must be a private root-owned directory')


def _regular(path):
    if (path.is_symlink() or not path.is_file() or path.stat().st_uid != ROOT_UID
            or path.stat().st_mode & 0o077):
        raise ValueError('Upgrade metadata must be a private root-owned file')


def _read(path):
    _regular(path)
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError('Invalid upgrade metadata')
    return value


def _write(path, value):
    _directory(path.parent)
    if path.exists() or path.is_symlink():
        _regular(path)
    fd, temporary = tempfile.mkstemp(prefix='.upgrade-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w') as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(value, handle, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextlib.contextmanager
def _queue_lock():
    _directory(STATE)
    path = STATE / 'upgrade-queue.lock'
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as handle:
        _regular(path)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('An upgrade submission is already in progress')
        yield


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def _report(job, state, message, expected_state=None, **extra):
    directory = Path(job['directory'])
    _directory(directory)
    lock_path = directory / 'status.lock'
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as handle:
        _regular(lock_path)
        fcntl.flock(handle, fcntl.LOCK_EX)
        previous = _read(directory / 'status.json')
        if expected_state is not None and previous.get('state') != expected_state:
            return previous
        value = dict(job_id=job['job_id'], version=job['version'], unit=job['unit'],
                     state=state, message=message, updated_at=_now(), **extra)
        _write(directory / 'status.json', value)
        current = STATE / 'upgrade-status.json'
        # An older job must never overwrite a newer job's public status.
        if not current.exists() or _read(current).get('job_id') == job['job_id']:
            _write(current, value)
        return value


def _service_state(unit):
    if not isinstance(unit, str) or not UNIT_RE.fullmatch(unit):
        raise ValueError('Unrecognized upgrade service')
    result = subprocess.run(
        ['systemctl', 'show', unit, '-p', 'LoadState', '-p', 'ActiveState'],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
    fields = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if fields.get('LoadState') == 'not-found':
        return 'inactive'
    if result.returncode or fields.get('LoadState') != 'loaded' or 'ActiveState' not in fields:
        raise RuntimeError('Cannot verify the previous upgrade service state')
    return fields['ActiveState']


def submit(source):
    if os.geteuid() != ROOT_UID:
        raise RuntimeError('Root required')
    source = Path(source).resolve()
    release, files = package_archive.payload(source)
    if release['version'] != upgrade_dashboard.VERSION:
        raise ValueError('Upgrade release mismatch')
    if not REQUIRED.issubset({row['path'] for row in files}):
        raise ValueError('Incomplete background upgrade payload')
    with _queue_lock():
        current = STATE / 'upgrade-status.json'
        previous = _read(current) if current.exists() else None
        if previous and _service_state(previous.get('unit')) in BUSY_STATES:
            if previous.get('version') != release['version']:
                raise RuntimeError('A different upgrade version is already running')
            print('Upgrade already queued or running; no duplicate job created.', flush=True)
            print('Status: ' + str(current), flush=True)
            return dict(previous, already_queued=True)
        job_id = secrets.token_hex(6)
        directory = STATE / ('revision-upgrade-' + job_id)
        directory.mkdir(mode=0o700)
        directory.chmod(0o700)
        candidate = directory / 'payload'
        candidate.mkdir(mode=0o700)
        candidate.chmod(0o700)
        # Copy only manifest-listed files; never depend on Runner's work path.
        for row in files:
            target = candidate / row['path']
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            target.write_bytes((source / row['path']).read_bytes())
            target.chmod(row['mode'])
        shutil.copyfile(source / 'release.json', candidate / 'release.json')
        (candidate / 'release.json').chmod(0o600)
        package_archive.payload(candidate)
        manifest_hash = hashlib.sha256((candidate / 'release.json').read_bytes()).hexdigest()
        job = {'job_id': job_id, 'version': release['version'],
               'unit': 'agfo-domain-manager-upgrade-' + job_id + '.service',
               'directory': str(directory), 'manifest_sha256': manifest_hash}
        job_path = directory / 'job.json'
        _write(job_path, job)
        initial = dict(job_id=job_id, version=job['version'], unit=job['unit'],
                       state='queued', message='Verified package queued; installation is not complete.',
                       updated_at=_now())
        _write(current, initial)
        _write(directory / 'status.json', initial)
        try:
            subprocess.run(
                ['systemd-run', '--quiet', '--collect', '--unit=' + job['unit'],
                 '--property=Type=exec', '--property=User=root', '--property=UMask=0077',
                 '--property=WorkingDirectory=' + str(candidate),
                 '/usr/bin/python3', '-B', '-u', str(candidate / 'upgrade_queue.py'),
                 'run', str(job_path)],
                check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        except (OSError, subprocess.SubprocessError) as exc:
            # Keep the staged source: a lost launch acknowledgement is ambiguous.
            _report(job, 'launch-unconfirmed',
                    'Service launch could not be confirmed; inspect the recorded unit before retrying.',
                    expected_state='queued', error_type=type(exc).__name__)
            raise RuntimeError('Background upgrade launch could not be confirmed')
        latest = _read(current)
        if latest.get('job_id') != job_id:
            raise RuntimeError('Upgrade status identity changed during submission')
        if latest.get('state') == 'failed':
            raise RuntimeError('Background upgrade failed: ' + str(latest.get('message', 'see status file'))[:200])
        if latest.get('state') == 'installed-menu-pending':
            print('AGFO Domain Manager ' + job['version'] + ' installed; menu reload pending.', flush=True)
        else:
            print('AGFO Domain Manager ' + job['version'] + ' queued; NOT installed yet.', flush=True)
            print('The worker waits up to 25 minutes for running operations, then upgrades automatically.', flush=True)
            print('No active DNS operation is stopped. Runner may now close safely.', flush=True)
        print('Status: ' + str(current), flush=True)
        print('Service: ' + job['unit'], flush=True)
        return dict(latest, already_queued=False)


def run_job(job_path):
    if os.geteuid() != ROOT_UID:
        raise RuntimeError('Root required')
    _directory(STATE)
    job_path = Path(job_path)
    _directory(job_path.parent)
    job = _read(job_path)
    job_id = job.get('job_id', '')
    if not isinstance(job_id, str) or not re.fullmatch(r'[0-9a-f]{12}', job_id):
        raise ValueError('Invalid upgrade job identity')
    expected = STATE / ('revision-upgrade-' + job_id)
    candidate = expected / 'payload'
    if (job_path != expected / 'job.json' or job.get('directory') != str(expected)
            or job.get('unit') != 'agfo-domain-manager-upgrade-' + job_id + '.service'
            or Path(__file__).resolve().parent != candidate
            or job.get('version') != upgrade_dashboard.VERSION):
        raise ValueError('Upgrade job must execute from its verified staged payload')
    _directory(candidate)
    try:
        release, _ = package_archive.payload(candidate)
        if (release['version'] != job['version'] or
                hashlib.sha256((candidate / 'release.json').read_bytes()).hexdigest() != job['manifest_sha256']):
            raise ValueError('Staged upgrade manifest changed')
        _report(job, 'starting', 'Waiting for existing operations before validating the live installation.')
        def progress(state, message):
            _report(job, state, message)
            print(message, flush=True)
        upgrade_dashboard.main(progress=progress, wait_seconds=WAIT_SECONDS)
        return _report(job, 'installed-menu-pending',
                       'Code installed and panel checked; deferred CyberPanel menu reload must finish.',
                       menu_status_file=str(STATE / 'menu-status.json'))
    except Exception as exc:
        message = (str(exc)[:250] if isinstance(exc, (RuntimeError, TimeoutError, ValueError))
                   else type(exc).__name__)
        _report(job, 'failed', message, error_type=type(exc).__name__)
        print('Upgrade failed: ' + message, flush=True)
        raise


if __name__ == '__main__':
    os.umask(0o077)
    if len(sys.argv) == 2 and sys.argv[1] == 'submit':
        submit(Path(__file__).resolve().parent)
    elif len(sys.argv) == 3 and sys.argv[1] == 'run':
        run_job(Path(sys.argv[2]))
    else:
        raise SystemExit('Usage: upgrade_queue.py submit | run <private-job.json>')
