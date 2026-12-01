"""Read-only inventory of AGFO additions for CyberPanel.

No shell interpolation, network access, root privileges, or service mutation.
"""
from pathlib import Path
import json
import re
import subprocess
import xml.etree.ElementTree as ET

from django.conf import settings

CYBERCP = Path('/usr/local/CyberCP')
DOCKER = Path('/opt/agfo-apps')
NATIVE = Path('/opt')
SYSTEMD = Path('/etc/systemd/system')
UNIT_PATTERN = re.compile(r'^agfo-[a-zA-Z0-9_.@-]+\.service$')
ID_PATTERN = re.compile(r'^(django|service|docker|native):([a-zA-Z0-9_.@-]{1,100})$')


def _safe_text(value, length=160):
    return re.sub(r'[\x00-\x1f\x7f]', ' ', str(value or '')).strip()[:length]


def _text_file(path, limit=8192):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
            return ''
        return path.read_text(encoding='utf-8', errors='replace')
    except (OSError, UnicodeError):
        return ''


def _version(directory):
    for name in ('VERSION', 'version.txt'):
        value = _text_file(directory / name, 512).strip()
        if value:
            return _safe_text(value.splitlines()[0], 64)
    for name in ('MANIFEST.json', 'manifest.json'):
        value = _text_file(directory / name, 32768)
        if value:
            try:
                obj = json.loads(value)
                if isinstance(obj, dict):
                    for key in ('version', 'Version', 'release'):
                        if obj.get(key):
                            return _safe_text(obj[key], 64)
            except (TypeError, ValueError):
                pass
    return '—'


def _meta_title(directory, fallback):
    source = _text_file(directory / 'meta.xml', 8192)
    if source:
        try:
            root = ET.fromstring(source)
            for tag in ('name', 'title', 'displayName'):
                val = root.findtext('.//' + tag)
                if val:
                    return _safe_text(val)
        except ET.ParseError:
            pass
    return fallback.replace('agfo', 'AGFO ', 1).replace('-', ' ').strip()


def _unit_states():
    try:
        result = subprocess.run(
            ['/bin/systemctl', 'list-units', '--all', '--type=service', '--no-legend', '--no-pager', '--plain'],
            capture_output=True, text=True, timeout=5, check=False)
        if result.returncode != 0:
            return {}
        states = {}
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 4 and UNIT_PATTERN.fullmatch(parts[0]):
                states[parts[0]] = parts[2]  # ACTIVE column
        return states
    except (OSError, subprocess.TimeoutExpired):
        return {}


def inventory():
    """Bounded discovery, not a general-purpose filesystem explorer."""
    apps = []
    installed = set(getattr(settings, 'INSTALLED_APPS', []))
    if CYBERCP.is_dir():
        # Only AGFO-branded Django modules, never assume that arbitrary CyberPanel
        # core apps are custom components.
        for directory in sorted(CYBERCP.glob('agfo*'))[:120]:
            try:
                if directory.is_symlink() or not directory.is_dir():
                    continue
                if not (directory / 'apps.py').is_file() and not (directory / 'urls.py').is_file():
                    continue
                name = directory.name
                if not re.fullmatch(r'agfo[A-Za-z0-9_-]{1,96}', name):
                    continue
                apps.append({
                    'id': 'django:' + name,
                    'name': _meta_title(directory, name),
                    'slug': name,
                    'kind': 'CyberPanel',
                    'version': _version(directory),
                    'state': 'Etkin' if name in installed else 'Kurulu / kayıtlı değil',
                    'path': str(directory),
                    'route': '',
                    'manageable': False,
                    'note': 'Django uygulaması; etkinleştirme/devre dışı bırakma için bağımlılık kontrolü gerekir.',
                })
            except OSError:
                continue

    states = _unit_states()
    if SYSTEMD.is_dir():
        for unit in sorted(SYSTEMD.glob('agfo-*.service'))[:120]:
            try:
                if unit.is_symlink() or not unit.is_file() or not UNIT_PATTERN.fullmatch(unit.name):
                    continue
                value = states.get(unit.name, 'Bilinmiyor')
                apps.append({
                    'id': 'service:' + unit.name,
                    'name': unit.name,
                    'slug': unit.name,
                    'kind': 'systemd',
                    'version': '—',
                    'state': _safe_text(value, 40),
                    'path': str(unit),
                    'route': '',
                    'manageable': False,
                    'note': 'Servis durumu yalnızca görüntülenir. Yönetim için izinli yardımcı gerekir.',
                })
            except OSError:
                continue

    if DOCKER.is_dir():
        for directory in sorted(DOCKER.iterdir())[:120]:
            try:
                if directory.is_symlink() or not directory.is_dir():
                    continue
                if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,100}', directory.name):
                    continue
                compose = directory / 'docker-compose.yml'
                if not compose.is_file() or compose.is_symlink():
                    continue
                apps.append({
                    'id': 'docker:' + directory.name,
                    'name': directory.name,
                    'slug': directory.name,
                    'kind': 'Docker',
                    'version': '—',
                    'state': 'Yapılandırma mevcut',
                    'path': str(directory),
                    'route': '/apps/app/' + directory.name + '/',
                    'manageable': False,
                    'note': 'Docker kurulum kaydı. Çalışma durumunu AGFO App Store üzerinden kontrol edin.',
                })
            except OSError:
                continue
    # Standalone AGFO installations outside CyberPanel/Docker.
    if NATIVE.is_dir():
        try:
            native_dirs = sorted(NATIVE.glob('agfo-*'))[:120]
        except OSError:
            native_dirs = []
        for directory in native_dirs:
            try:
                if directory == DOCKER or directory.is_symlink() or not directory.is_dir():
                    continue
                if not re.fullmatch(r'agfo-[a-zA-Z0-9_.-]{1,95}', directory.name):
                    continue
                apps.append({
                    'id': 'native:' + directory.name,
                    'name': directory.name,
                    'slug': directory.name,
                    'kind': 'Standalone',
                    'version': _version(directory),
                    'state': 'Kurulum dizini mevcut',
                    'path': str(directory),
                    'route': '',
                    'manageable': False,
                    'note': 'Bağımsız kurulum. Etkin servis bağlantısı ayrıca doğrulanmalıdır.',
                })
            except OSError:
                continue
    return sorted(apps, key=lambda app: (app['kind'], app['name'].lower(), app['id']))


def find_app(identifier):
    if not isinstance(identifier, str) or not ID_PATTERN.fullmatch(identifier):
        return None
    return next((app for app in inventory() if app['id'] == identifier), None)
