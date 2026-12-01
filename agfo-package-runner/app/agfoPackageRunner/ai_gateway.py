"""Opt-in read-only inventory API credentials. Never authorizes shell commands."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile

from django.utils.crypto import constant_time_compare

DATA_DIR = Path('/var/lib/agfo-package-runner/inbox/.agfo-ai-gateway')
KEY_FILE = DATA_DIR / 'read-only-key.json'


def _load():
    try:
        if KEY_FILE.is_symlink():
            return {}
        data = json.loads(KEY_FILE.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, TypeError):
        pass
    return {}


def enabled():
    data = _load()
    return bool(data.get('enabled') and isinstance(data.get('sha256'), str) and len(data['sha256']) == 64)


def authorized(raw):
    if not isinstance(raw, str) or len(raw) < 36 or len(raw) > 160:
        return False
    data = _load()
    expected = data.get('sha256', '')
    if not data.get('enabled') or not isinstance(expected, str) or len(expected) != 64:
        return False
    return constant_time_compare(hashlib.sha256(raw.encode('utf-8')).hexdigest(), expected)


def _write(data):
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if DATA_DIR.is_symlink():
        raise OSError('Gateway credentials directory cannot be a symlink')
    os.chmod(DATA_DIR, 0o700)
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, prefix='.credentials-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            os.fchmod(f.fileno(), 0o600)
            json.dump(data, f, separators=(',', ':'))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, KEY_FILE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def create_key():
    raw = secrets.token_urlsafe(48)
    _write({'enabled': True, 'sha256': hashlib.sha256(raw.encode('utf-8')).hexdigest(), 'scope': 'apps.read'})
    return raw


def revoke_key():
    _write({'enabled': False, 'sha256': '', 'scope': 'apps.read'})
