#!/usr/bin/env python3
"""The single Netcup timer: local DNS and both servers' mail evidence."""
import contextlib
import fcntl
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import mail_config
import mail_jobs
import mail_monitor

ROOT = Path('/var/lib/agfo/domain-manager')
APP = Path(__file__).resolve().parent


@contextlib.contextmanager
def maintenance_locks(root):
    """Same order as a mail job; a running operation is skipped, never stopped."""
    with contextlib.ExitStack() as stack:
        mail_config._safe_path(root, directory=True, private=True)
        for filename, mode in (('mail-worker.lock', fcntl.LOCK_EX),
                               ('dashboard-upgrade.lock', fcntl.LOCK_SH)):
            fd = os.open(str(root / filename), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            handle = stack.enter_context(os.fdopen(fd, 'a'))
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_nlink != 1:
                raise ValueError('Bakım kilidi doğrulanamadı')
            fcntl.flock(handle, mode | fcntl.LOCK_NB)
        yield stack


def run(root=None):
    root = Path(root) if root is not None else ROOT
    # Guard before queue recovery, lock creation or any remote operation.
    if mail_config.server_role(root) != 'netcup':
        raise mail_config.ConfigError('Mail denetimi yalnız Netcup merkezinden çalışır')
    import mail_routing
    recovered = mail_jobs.recover(root=root)
    try:
        with maintenance_locks(root) as stack:
            role = mail_config.server_role(root)
            # Publish mail evidence first. A stalled DNS peer must not prevent
            # the next mail drift report, and its child needs the DNS lock free.
            with contextlib.ExitStack() as audit_locks:
                for filename in ('dns.lock', 'mail-signer.lock'):
                    fd = os.open(str(root / filename), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                    handle = audit_locks.enter_context(os.fdopen(fd, 'a'))
                    mail_config._safe_path(root / filename, private=True)
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                report = mail_routing.audit(root=root)
            dns_code = 0
            if role == 'netcup':
                # The unchanged reconciler obtains its own global DNS lock.
                try:
                    result = subprocess.run([sys.executable, '-B', str(APP / 'dns_sync.py'), 'sync'],
                                            shell=False, check=False, timeout=1100)
                    dns_code = result.returncode
                except subprocess.TimeoutExpired:
                    dns_code = 2
                    print('DNS denetimi zaman aşımına uğradı; mail denetim raporu kaydedildi.', flush=True)
            summary = {'role': role, 'dns_exit_code': dns_code,
                       'mail_domains': len(report['domains']), 'mail_drift': report['drift_count'],
                       'updated_at': report['updated_at']}
            print(json.dumps(summary, ensure_ascii=False), flush=True)
            return 0 if dns_code == 0 else 2
    except BlockingIOError:
        print('Bir işlem çalışıyor; bu denetim atlandı. Sonraki denetim 15 dakika içinde.', flush=True)
        return 0


if __name__ == '__main__':
    os.umask(0o077)
    try:
        raise SystemExit(run())
    except (mail_config.ConfigError, mail_jobs.JobError, mail_monitor.mail_template.MailError, OSError, ValueError,
            subprocess.SubprocessError) as exc:
        print('Mail denetimi tamamlanamadı: ' + type(exc).__name__, flush=True)
        raise SystemExit(1)
