#!/usr/bin/env python3
"""Keep DNS submission and maintenance locks for the entire removal."""
import contextlib
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path('/var/lib/agfo/domain-manager')
MANIFEST = Path('/var/lib/agfo/installed/agfo-domain-manager.json')
ROOT_UID = 0
ACTIVE = {'queued', 'running'}
TERMINAL = {'completed', 'completed-with-warnings', 'failed'}
JOB_ID = re.compile(r'[0-9a-f]{16}')

# Preserve menu rollback, role-specific cleanup and retained private state.
# This body has no standalone or environment-controlled unguarded entry point.
REMOVAL_SCRIPT = r'''#!/bin/bash
set -euo pipefail
[ "$(id -u)" = 0 ] || exit 1
M=/var/lib/agfo/installed/agfo-domain-manager.json
[ -f "$M" ] || { echo 'No managed installation'; exit 0; }
ROLE=$(python3 -c 'import json,sys; m=json.load(open(sys.argv[1])); assert m["slug"]=="agfo-domain-manager"; print(m["server"])' "$M")
if [ "$ROLE" = netcup ] || [ "$ROLE" = hetzner ]; then
 if [ -f /opt/agfo-domain-manager/panel_setup.py ]; then
  python3 /opt/agfo-domain-manager/panel_setup.py remove-menu || { echo 'Menu removal blocked or rolled back; service removal was not started'; exit 1; }
 fi
 systemctl disable --now agfo-domain-manager-panel.service 2>/dev/null || true
 rm -f /etc/systemd/system/agfo-domain-manager-panel.service
 python3 - "$M" <<'PYFW'
import json,sys,subprocess,shutil
for p in json.load(open(sys.argv[1])).get('ports',[]):
 if p.get('via')!='firewalld' or p.get('port')!=8825 or not shutil.which('firewall-cmd'):continue
 for permanent,key in [(False,'runtime_added'),(True,'permanent_added')]:
  if p.get(key):subprocess.run(['firewall-cmd']+(['--permanent'] if permanent else [])+['--zone='+p['zone'],'--remove-port=8825/tcp'],check=False,shell=False)
PYFW
 systemctl disable --now agfo-domain-manager-dns.timer || true
 systemctl stop agfo-domain-manager-dns.service
 rm -f /etc/systemd/system/agfo-domain-manager-dns.timer /etc/systemd/system/agfo-domain-manager-dns.service
 systemctl daemon-reload
fi
# Existing mailboxes, signer tables, keys, DNS data and private job state remain intact.
rm -rf /opt/agfo-domain-manager
rm -f "$M"
echo 'Worker removed; DNS zones and private state retained. Own CyberPanel menu removal reload is pending with guarded rollback.'
if [ "$ROLE" = hetzner ]; then echo 'Hetzner Console içindeki TCP 8825 kuralını yalnız bu panel için eklediyseniz kaldırın.'; fi
'''


class RemovalBlocked(RuntimeError):
    pass


def _directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != ROOT_UID or info.st_mode & 0o077:
        raise RemovalBlocked('Özel yönetim dizininin sahipliği doğrulanamadı.')


def _file_info(handle, private=True):
    info = os.fstat(handle.fileno())
    disallowed = 0o077 if private else 0o022
    if not stat.S_ISREG(info.st_mode) or info.st_uid != ROOT_UID or info.st_mode & disallowed or info.st_nlink != 1:
        raise RemovalBlocked('Yönetim dosyasının sahipliği veya izinleri doğrulanamadı.')
    return info


def _read(path, private=True):
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding='utf-8') as handle:
        if _file_info(handle, private).st_size > 2097152:
            raise RemovalBlocked('Yönetim kaydı boyutu geçersiz.')
        data = json.load(handle)
    if not isinstance(data, dict):
        raise RemovalBlocked('Yönetim kaydı biçimi geçersiz.')
    return data


@contextlib.contextmanager
def _lock(path, message):
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as handle:
        _file_info(handle)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RemovalBlocked(message) from exc
        yield handle


def _check_current():
    pointer = ROOT / 'dns-current.json'
    if not pointer.exists() and not pointer.is_symlink():
        return
    job_id = _read(pointer).get('job_id')
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise RemovalBlocked('DNS iş kimliği doğrulanamadı; kaldırma yapılmadı.')
    _directory(ROOT / 'dns-jobs')
    job = _read(ROOT / 'dns-jobs' / (job_id + '.json'))
    if job.get('job_id') != job_id or job.get('unit') != 'agfo-domain-manager-sync-' + job_id + '.service':
        raise RemovalBlocked('DNS iş kaydı doğrulanamadı; kaldırma yapılmadı.')
    state = job.get('state')
    if not isinstance(state, str):
        raise RemovalBlocked('DNS iş durumu doğrulanamadı; kaldırma yapılmadı.')
    if state in ACTIVE:
        raise RemovalBlocked('DNS işi kuyrukta veya çalışıyor; tamamlandıktan sonra kaldırmayı yeniden deneyin. Çalışan işlem durdurulmadı.')
    if state not in TERMINAL:
        raise RemovalBlocked('DNS iş durumu doğrulanamadı; kaldırma yapılmadı.')


def _check_mail_jobs():
    directory = ROOT / 'mail-jobs'
    if not directory.exists() and not directory.is_symlink():
        return
    _directory(directory)
    terminal = TERMINAL | {'interrupted', 'abandoned', 'rolled-back'}
    for path in directory.glob('*.json'):
        if not JOB_ID.fullmatch(path.stem):
            raise RemovalBlocked('Mail iş kimliği doğrulanamadı; kaldırma yapılmadı.')
        job = _read(path)
        if (job.get('job_id') != path.stem or
                job.get('unit') != 'agfo-domain-manager-mail-' + path.stem + '.service'):
            raise RemovalBlocked('Mail iş kaydı doğrulanamadı; kaldırma yapılmadı.')
        state = job.get('state')
        if not isinstance(state, str) or state not in ACTIVE | terminal:
            raise RemovalBlocked('Mail iş durumu doğrulanamadı; kaldırma yapılmadı.')
        if state in ACTIVE:
            raise RemovalBlocked('Mail işi kuyrukta veya çalışıyor; tamamlandıktan sonra kaldırmayı yeniden deneyin. Çalışan işlem durdurulmadı.')


def main(arguments=None):
    try:
        if arguments:
            raise RemovalBlocked('Kaldırma ek parametre kabul etmez.')
        if os.geteuid() != ROOT_UID:
            raise RemovalBlocked('Kaldırma için root yetkisi gerekli.')
        if not MANIFEST.exists() and not MANIFEST.is_symlink():
            print('No managed installation', flush=True)
            return 0
        manifest = _read(MANIFEST, private=False)
        if manifest.get('slug') != 'agfo-domain-manager' or manifest.get('server') not in ('netcup', 'hetzner'):
            raise RemovalBlocked('Yönetilen kurulum ve sunucu rolü doğrulanamadı.')
        _directory(ROOT)
        with contextlib.ExitStack() as stack:
            submission = stack.enter_context(_lock(
                ROOT / 'dns-job-submit.lock',
                'DNS isteği kaydediliyor; kaldırmayı kısa süre sonra yeniden deneyin.'))
            mail_submission = stack.enter_context(_lock(
                ROOT / 'mail-job-submit.lock',
                'Mail isteği kaydediliyor; kaldırmayı kısa süre sonra yeniden deneyin.'))
            _check_current()
            _check_mail_jobs()
            maintenance = stack.enter_context(_lock(
                ROOT / 'dashboard-upgrade.lock',
                'Yükseltme, web veya DNS işlemi çalışıyor; tamamlandıktan sonra kaldırmayı yeniden deneyin.'))
            # Both descriptors stay open in this parent and the removal child.
            # A waiting panel request cannot submit until the panel is stopped
            # and cleanup has finished. No environment flag can skip this gate.
            result = subprocess.run(
                ['/bin/bash', '-s'], input=REMOVAL_SCRIPT, text=True,
                shell=False, check=False,
                pass_fds=(submission.fileno(), mail_submission.fileno(), maintenance.fileno()),
            )
            return result.returncode if result.returncode >= 0 else 1
    except RemovalBlocked as exc:
        print('Kaldırma engellendi: ' + str(exc), flush=True)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # Never echo parsed configuration or raw OS/JSON errors.
        print('Kaldırma denetimi tamamlanamadı (' + type(exc).__name__ + ').', flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
