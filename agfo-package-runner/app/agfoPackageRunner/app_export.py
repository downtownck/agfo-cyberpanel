"""Bounded, admin-only source archive exporter for registered AGFO apps.

No arbitrary paths and no network/shell execution. Output is an ephemeral, unlinked
local tempfile that Django's FileResponse closes when download completes.
"""
import fnmatch
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from datetime import datetime, timezone
import zipfile

CYBERCP_ROOT = Path('/usr/local/CyberCP')
NATIVE_ROOT = Path('/opt')
DOCKER_ROOT = Path('/opt/agfo-apps')
MAX_FILES = 10000
MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_SINGLE_FILE = 80 * 1024 * 1024
MAX_DEPTH = 20
CHUNK_SIZE = 128 * 1024

SKIP_DIRS = frozenset({
    '__pycache__', '.git', '.hg', '.svn', '.venv', 'venv', 'env',
    'node_modules', '.tox', '.mypy_cache', '.pytest_cache',
    'logs', 'log', 'tmp', 'temp', 'cache', '.cache',
    'backups', 'backup', 'uploads', 'uploaded', 'storage', 'data',
    'sessions', 'run', '.ssh', '.gnupg', '.aws', '.docker',
})
SENSITIVE_NAMES = frozenset({
    '.env', '.htpasswd', '.htaccess', 'id_rsa', 'id_ed25519',
    'wp-config.php', 'configuration.php', 'config.php',
    'local_settings.py', 'settings_local.py', 'secrets.json',
    'credentials.json', 'auth.json', '.npmrc', '.pypirc',
    'authorized_keys', 'known_hosts', 'client.token',
})
SENSITIVE_GLOBS = (
    '.env.*', '*.pem', '*.key', '*.p12', '*.pfx', '*.jks',
    '*.crt', '*.cer', '*.pub', '*.asc', '*.gpg', '*.kdbx',
    '*.sqlite', '*.sqlite3', '*.db', '*.sql', '*.sql.gz',
    '*.log', '*.log.*', '*.bak', '*.swp', '*.swo', '*~',
    '*secret*', '*credential*', '*password*', '*token*',
    '*.pyc', '*.pyo',
)

class ExportLimitError(Exception):
    pass


def _approved_directory(app):
    kind = app.get('kind')
    slug = app.get('slug', '')
    if kind == 'CyberPanel' and re.fullmatch(r'agfo[A-Za-z0-9_-]{1,96}', slug):
        root = CYBERCP_ROOT
    elif kind == 'Docker' and re.fullmatch(r'[a-zA-Z0-9_.-]{1,100}', slug):
        root = DOCKER_ROOT
    elif kind == 'Standalone' and re.fullmatch(r'agfo-[a-zA-Z0-9_.-]{1,95}', slug):
        root = NATIVE_ROOT
    else:
        raise ValueError('Unsupported app')
    expected = root / slug
    if app.get('path') != str(expected):
        raise ValueError('App location mismatch')
    if root.is_symlink() or expected.is_symlink() or not expected.is_dir():
        raise ValueError('Invalid application directory')
    if expected.resolve().parent != root.resolve():
        raise ValueError('Directory escaped approved root')
    return expected


def _exclude(name, is_dir):
    lower = name.lower()
    if is_dir and lower in SKIP_DIRS:
        return True
    return (lower in SENSITIVE_NAMES or
            any(fnmatch.fnmatch(lower, pat) for pat in SENSITIVE_GLOBS))


def _collect(root):
    result = []
    total = 0
    skipped = 0
    for current, dirs, files in os.walk(root, topdown=True, followlinks=False,
                                         onerror=lambda err: (_ for _ in ()).throw(err)):
        base = Path(current)
        rel = base.relative_to(root)
        if len(rel.parts) > MAX_DEPTH:
            raise ExportLimitError('Archive nesting limit exceeded.')
        clean_dirs = []
        for d in sorted(dirs):
            p = base / d
            if p.is_symlink() or _exclude(d, True):
                skipped += 1
                continue
            clean_dirs.append(d)
        dirs[:] = clean_dirs
        for name in sorted(files):
            p = base / name
            if _exclude(name, False) or p.is_symlink():
                skipped += 1
                continue
            if p.resolve().is_relative_to(root.resolve()) is False:
                raise ValueError('Unsafe file path')
            mode = p.lstat().st_mode
            if not stat.S_ISREG(mode):
                skipped += 1
                continue
            size = p.stat().st_size
            if size > MAX_SINGLE_FILE:
                raise ExportLimitError('An application file exceeds the single-file export limit.')
            total += size
            if total > MAX_TOTAL_BYTES:
                raise ExportLimitError('Application exceeds the maximum source archive size.')
            result.append((p, (Path(root.name) / p.relative_to(root)).as_posix(), size))
            if len(result) > MAX_FILES:
                raise ExportLimitError('Application exceeds the maximum source file count.')
    return result, skipped, total


def build_source_zip(app):
    root = _approved_directory(app)
    entries, excluded, size_total = _collect(root)
    if not entries:
        raise ValueError('No exportable files')
    tmp = tempfile.TemporaryFile(mode='w+b')
    try:
        with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED,
                             compresslevel=1, allowZip64=True) as archive:
            manifest = {
                'schema': 'agfo-source-export/v1',
                'application': app['slug'],
                'kind': app['kind'],
                'created_at_utc': datetime.now(timezone.utc).isoformat(),
                'source_files': len(entries),
                'source_bytes': size_total,
                'excluded_entries': excluded,
                'note': 'Source snapshot only. Sensitive/runtime files excluded; review before sharing. Not a full system/database backup.'
            }
            archive.writestr('AGFO_EXPORT_INFO.json', json.dumps(manifest, indent=2))
            archive.writestr('README-EXPORT.txt',
                'AGFO source ZIP: app code and bundled files only.\n'
                'Excludes common secrets/keys, logs, caches, data, uploads, backups and environments.\n'
                'No database dump or system service dependencies. Do not assume it is independently installable.\n'
                'Review remaining source code for embedded secrets before sharing.\n')
            written = 0
            for path, arcname, limit in entries:
                flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
                fd = os.open(str(path), flags)
                with os.fdopen(fd, 'rb') as source:
                    st = os.fstat(source.fileno())
                    if not stat.S_ISREG(st.st_mode):
                        raise ValueError('Source changed during export')
                    info = zipfile.ZipInfo(arcname,
                        datetime.fromtimestamp(max(st.st_mtime, 315532800),
                                               timezone.utc).timetuple()[:6])
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = (stat.S_IFREG | 0o644) << 16
                    info.flag_bits |= 0x800
                    with archive.open(info, 'w', force_zip64=True) as output:
                        copied = 0
                        while True:
                            chunk = source.read(CHUNK_SIZE)
                            if not chunk:
                                break
                            copied += len(chunk)
                            written += len(chunk)
                            if copied > MAX_SINGLE_FILE or written > MAX_TOTAL_BYTES:
                                raise ExportLimitError('Application changed or exceeds export limit.')
                            output.write(chunk)
        tmp.seek(0)
        return tmp
    except BaseException:
        tmp.close()
        raise
