#!/usr/bin/env python3
"""Private, detected mail settings. No server address belongs in a release."""
import copy
import datetime
import ipaddress
import json
import os
import pwd
import re
import shlex
import stat
import subprocess
import tempfile
from pathlib import Path

from domain_manager import domain

ROOT = Path('/var/lib/agfo/domain-manager')
SERVER = Path('/var/lib/agfo/server.json')
APP = Path(__file__).resolve().parent
OPENDKIM = Path('/etc/opendkim.conf')
ROOT_UID = 0
EDITABLE = {'server_ipv4', 'mail_host', 'dns_mode', 'primary_ns',
            'secondary_ns', 'notify_targets'}
PENDING = ('agfocert.com', 'agfocert.es')


class ConfigError(ValueError):
    pass


def command(argv, timeout=10):
    try:
        proc = subprocess.run(argv, shell=False, check=False, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ConfigError('Sunucu ayarı okunamadı: ' + argv[0]) from exc
    if proc.returncode:
        raise ConfigError('Sunucu ayarı okunamadı: ' + argv[0])
    return proc.stdout.strip()


def _safe_path(path, directory=False, private=False, owners=None):
    path = Path(path)
    # Parent links must not redirect a root operation outside the named tree.
    if path.resolve() != path.absolute() or path.is_symlink():
        raise ConfigError('Yapılandırma yolunda sembolik bağlantı var')
    info = path.stat()
    if (not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            or info.st_uid not in (owners or {ROOT_UID}) or info.st_mode & (0o077 if private else 0o022)
            or (not directory and info.st_nlink != 1)):
        raise ConfigError('Yapılandırma dosyası sahipliği veya izinleri geçersiz')
    return path


def read_json(path, private=False):
    path = _safe_path(path, private=private)
    if path.stat().st_size > 1048576:
        raise ConfigError('Yapılandırma dosyası çok büyük')
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ConfigError('Yapılandırma dosyası okunamadı') from exc
    if not isinstance(value, dict):
        raise ConfigError('Yapılandırma nesnesi gerekli')
    return value


def write_json(path, value, writer=None):
    path = Path(path)
    _safe_path(path.parent, directory=True, private=True)
    if path.exists() or path.is_symlink():
        _safe_path(path, private=True)
    if writer is not None:
        data = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        writer(path, data, 0o600)
        return
    fd, temporary = tempfile.mkstemp(prefix='.mail-config-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _role(value):
    # Historical AGFO tools used either server or provider; reject ambiguity.
    found = set()
    for key in ('server', 'provider', 'role', 'name', 'id'):
        raw = value.get(key)
        if isinstance(raw, str) and raw.lower() in ('netcup', 'hetzner'):
            found.add(raw.lower())
    if len(found) != 1:
        raise ConfigError('/var/lib/agfo/server.json sunucu kimliği belirsiz')
    return found.pop()


def server_role(root=None, run=None):
    root = Path(root) if root is not None else ROOT
    if SERVER.exists() or SERVER.is_symlink():
        role = _role(read_json(SERVER))
        if (root / 'config.json').exists():
            previous = read_json(root / 'config.json', private=True).get('role')
            if previous and previous != role:
                raise ConfigError('Sunucu kimliği ile Domain Manager rolü uyuşmuyor')
        return role
    # Upgrade older installations that predate the shared identity file.
    runner = run or command
    local = {str(ipaddress.IPv4Address(a['local']))
             for interface in json.loads(runner(['ip', '-j', '-4', 'addr']))
             for a in interface.get('addr_info', []) if a.get('family') == 'inet'}
    matches = []
    for role, host in (('netcup', 'ns1.agfocert.net'), ('hetzner', 'ns2.agfocert.net')):
        addresses = set(runner(['dig', '+short', '+time=2', '+tries=1', host, 'A']).splitlines())
        if addresses.intersection(local):
            matches.append(role)
    if len(matches) != 1:
        raise ConfigError('Sunucu kimliği yerel adreslerden doğrulanamadı')
    explicit = os.environ.get('AGFO_SERVER')
    if explicit and explicit != matches[0]:
        raise ConfigError('AGFO_SERVER doğrulanan sunucu ile uyuşmuyor')
    return matches[0]


def _address(value):
    ip = ipaddress.IPv4Address(str(value))
    if ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_link_local:
        raise ConfigError('Geçerli sunucu IPv4 adresi gerekli')
    return str(ip)


def _resolver(value):
    value = str(value).strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return domain(value)


def _table_path(value):
    # Only plain file/refile datasets can be safely edited as line tables.
    for prefix in ('refile:', 'file:'):
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    path = Path(value)
    if (not path.is_absolute() or ':' in value or any(c in value for c in '\r\n\x00')
            or '..' in path.parts or path.resolve() != path.absolute()):
        raise ConfigError('İmzalayıcı tablo türü otomatik düzenlemeye uygun değil')
    if not path.is_file():
        raise ConfigError('İmzalayıcı tablo dosyası bulunamadı')
    owners = {ROOT_UID}
    try:
        owners.add(pwd.getpwnam('opendkim').pw_uid)
    except KeyError:
        pass
    _safe_path(path, owners=owners)
    return str(path)


def signer_settings():
    result = {'signer': 'unknown', 'dkim_supported': False,
              'keytable': '/etc/opendkim/KeyTable',
              'signingtable': '/etc/opendkim/SigningTable',
              'key_root': '/etc/opendkim/keys',
              'relay_by_sender': '/etc/postfix/relay_by_sender'}
    if not OPENDKIM.exists():
        return result
    try:
        _safe_path(OPENDKIM)
        rows = {}
        for line in OPENDKIM.read_text(encoding='utf-8').splitlines():
            words = shlex.split(line, comments=True)
            if words and words[0].lower() in ('keytable', 'signingtable', 'include'):
                rows.setdefault(words[0].lower(), []).append(words[1:])
        # An Include may override these directives. Do not guess its effective value.
        if rows.get('include'):
            return dict(result, signer='opendkim-include-needs-review')
        for key in ('keytable', 'signingtable'):
            choices = rows.get(key, [])
            if len(choices) != 1 or len(choices[0]) != 1:
                return dict(result, signer='opendkim-needs-review')
            if key == 'signingtable' and not choices[0][0].startswith('refile:'):
                # *@domain is a wildcard only in a refile dataset. Never change
                # the daemon dataset type while preparing a mail-domain plan.
                return dict(result, signer='opendkim-signingtable-needs-refile')
            result[key] = _table_path(choices[0][0])
        result.update(signer='opendkim', dkim_supported=True)
    except (ValueError, OSError):
        result.update(signer='opendkim-needs-review', dkim_supported=False)
    return result


def detect(root=None, run=None):
    root = Path(root) if root is not None else ROOT
    runner = run or command
    value = {'role': server_role(root, runner), 'server_ipv4': '', 'mail_host': '',
             'dns_mode': 'auto', 'primary_ns': 'ns1.agfocert.net',
             'secondary_ns': 'ns2.agfocert.net', 'notify_targets': [],
             'external_domains': {'agfocert.com': 'Directnic'},
             'pending_domains': list(PENDING), 'warnings': []}
    value.update(signer_settings())
    try:
        output = runner(['ip', '-4', 'route', 'get', '1.1.1.1'])
        match = re.search(r'(?:^|\s)src\s+(\S+)', output)
        if not match:
            raise ConfigError('Genel IPv4 tespit edilemedi')
        address = ipaddress.IPv4Address(match.group(1))
        if not address.is_global:
            raise ConfigError('Varsayılan yol genel IPv4 kullanmıyor; ayarlardan seçin')
        value['server_ipv4'] = _address(address)
    except (ValueError, OSError):
        value['warnings'].append('Genel IPv4 tespit edilemedi; ayarlardan seçin')
    try:
        value['mail_host'] = domain(runner(['postconf', '-h', 'myhostname']))
    except (ValueError, OSError):
        value['warnings'].append('Postfix adı tespit edilemedi; ayarlardan seçin')
    legacy_path = root / 'config.json'
    legacy = read_json(legacy_path, private=True) if legacy_path.exists() else {}
    if isinstance(legacy.get('external_dns'), dict):
        value['external_domains'].update(legacy['external_dns'])
    # Read actual per-node Tailscale metadata; never substitute a public peer address.
    if value['role'] == 'netcup':
        try:
            status = json.loads(runner(['tailscale', 'status', '--json']))
            peers = status.get('Peer', {})
            for peer in peers.values():
                host = str(peer.get('HostName', '')).lower()
                dns_name = str(peer.get('DNSName', '')).lower().rstrip('.')
                if 'hetzner' not in host and not dns_name.startswith('agfo-hetzner.'):
                    continue
                for address in peer.get('TailscaleIPs', []):
                    ip = ipaddress.ip_address(address)
                    if ip.version == 4 and ip in ipaddress.ip_network('100.64.0.0/10'):
                        value['notify_targets'].append(str(ip))
            value['notify_targets'] = sorted(set(value['notify_targets']))
            if len(value['notify_targets']) != 1:
                value['notify_targets'] = []
        except (ValueError, OSError, AttributeError):
            pass
        if not value['notify_targets']:
            # Existing verified ALSO-NOTIFY entries are a better source than a hostname guess.
            try:
                output = runner(['pdnsutil', 'get-meta', 'agfocert.net', 'ALSO-NOTIFY'])
                candidates = set()
                for token in re.findall(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])', output):
                    ip = ipaddress.IPv4Address(token)
                    if ip in ipaddress.ip_network('100.64.0.0/10'):
                        candidates.add(str(ip))
                if len(candidates) == 1:
                    value['notify_targets'] = sorted(candidates)
            except (ValueError, OSError):
                pass
    return value


def _validate_edits(data):
    if not isinstance(data, dict) or not data or set(data) - EDITABLE:
        raise ConfigError('Desteklenmeyen mail ayarı')
    result = {}
    for key, value in data.items():
        if key == 'server_ipv4':
            result[key] = _address(value)
        elif key == 'mail_host':
            result[key] = domain(str(value))
        elif key == 'dns_mode':
            if value not in ('auto', 'local-primary', 'external'):
                raise ConfigError('Geçersiz DNS modu')
            result[key] = value
        elif key in ('primary_ns', 'secondary_ns'):
            result[key] = _resolver(value)
        else:
            if not isinstance(value, list) or len(value) > 8:
                raise ConfigError('Bildirim hedefleri listesi geçersiz')
            addresses = [_address(item) for item in value]
            if any(ipaddress.ip_address(item) not in ipaddress.ip_network('100.64.0.0/10')
                   for item in addresses):
                raise ConfigError('Bildirim hedefi Tailscale adresi olmalı')
            result[key] = sorted(set(addresses))
    return result


def settings(root=None, run=None, refresh=False):
    root = Path(root) if root is not None else ROOT
    path = root / 'mail-settings.json'
    saved = read_json(path, private=True) if path.exists() or path.is_symlink() else {}
    if saved and not refresh:
        value = copy.deepcopy(saved.get('detected', {}))
        value['role'] = server_role(root, run)
        value.update(signer_settings())
    else:
        value = detect(root, run)
    overrides = saved.get('overrides', {})
    if overrides:
        value.update(_validate_edits(overrides))
    value.setdefault('pending_domains', list(PENDING))
    # Decisions are private root-maintained domain entries, not a blanket UI switch.
    decisions = saved.get('domain_decisions', {})
    value['pending_domains'] = [name for name in PENDING
                                if not (isinstance(decisions.get(name), dict)
                                        and decisions[name].get('mail_template') is True)]
    return value


def public_settings(root=None):
    value = settings(root)
    return {key: value.get(key) for key in sorted(EDITABLE | {
        'role', 'signer', 'dkim_supported', 'warnings', 'pending_domains'})}


def save_settings(data, root=None):
    root = Path(root) if root is not None else ROOT
    edits = _validate_edits(data)
    path = root / 'mail-settings.json'
    saved = read_json(path, private=True) if path.exists() else {'detected': detect(root)}
    saved.setdefault('overrides', {}).update(edits)
    saved['updated_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    write_json(path, saved)
    # Both templates continue to use the current private settings after an edit.
    install_templates(root=root)
    return public_settings(root)


def template(profile, root=None):
    if profile == 'no-mail':
        profile = 'none'
    if profile not in ('self-hosted', 'none'):
        raise ConfigError('Geçersiz mail profili')
    target = _safe_path(APP / 'templates' / 'mail' / (profile + '.json'))
    value = json.loads(target.read_text())
    config = settings(root)
    if profile == 'self-hosted':
        # Canonical variable-bearing source is kept beside installed rendered templates.
        seed = APP / 'templates' / 'mail' / (profile + '.source.json')
        if seed.exists() or seed.is_symlink():
            value = json.loads(_safe_path(seed).read_text())
        text = json.dumps(value, ensure_ascii=False)
        text = text.replace('{server_ipv4}', str(config.get('server_ipv4', '')))
        text = text.replace('{mail_host}', str(config.get('mail_host', '')))
        value = json.loads(text)
    if (not isinstance(value, dict) or value.get('id') != profile
            or type(value.get('ttl')) is not int or not 60 <= value['ttl'] <= 86400
            or not isinstance(value.get('mx'), list) or len(value['mx']) != 1
            or not isinstance(value.get('spf'), str) or not value['spf'].startswith('v=spf1 ')
            or not isinstance(value.get('dmarc'), str) or not value['dmarc'].startswith('v=DMARC1;')):
        raise ConfigError('Mail şablonu doğrulanamadı')
    return value


def install_templates(root=None, app=None, writer=None):
    root = Path(root) if root is not None else ROOT
    app = Path(app) if app is not None else APP
    config = settings(root)
    folder = app / 'templates' / 'mail'
    _safe_path(folder, directory=True)
    for profile in ('self-hosted', 'none'):
        target = folder / (profile + '.json')
        source = folder / (profile + '.source.json')
        _safe_path(target)
        if source.exists() or source.is_symlink():
            _safe_path(source)
        if not source.exists():
            # Keep exact variable-bearing seed for settings updates without losing edits.
            if writer is not None:
                writer(source, target.read_bytes(), 0o644, exclusive=True)
            else:
                fd = os.open(str(source), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
                with os.fdopen(fd, 'wb') as handle:
                    handle.write(target.read_bytes()); handle.flush(); os.fsync(handle.fileno())
                    os.fchmod(handle.fileno(), 0o644)
        value = json.loads(source.read_text())
        text = json.dumps(value, ensure_ascii=False, indent=2)
        text = text.replace('{server_ipv4}', str(config.get('server_ipv4', '')))
        text = text.replace('{mail_host}', str(config.get('mail_host', '')))
        if target.is_symlink():
            raise ConfigError('Şablon yolu sembolik bağlantı olamaz')
        if writer is not None:
            writer(target, (text + '\n').encode('utf-8'), 0o644)
            continue
        fd, temporary = tempfile.mkstemp(prefix='.mail-template-', dir=str(folder))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(text + '\n'); handle.flush(); os.fsync(handle.fileno())
                os.fchmod(handle.fileno(), 0o644)
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)


def initialize(root=None, app=None, writer=None):
    root = Path(root) if root is not None else ROOT
    _safe_path(root, directory=True, private=True)
    value = detect(root)
    path = root / 'mail-settings.json'
    saved = read_json(path, private=True) if path.exists() else {}
    saved['detected'] = value
    write_json(path, saved, writer=writer)
    if not SERVER.exists():
        # Do not edit an existing shared registry owned by another AGFO tool.
        data = (json.dumps({'server': value['role']}) + '\n').encode('utf-8')
        if writer is not None:
            writer(SERVER, data, 0o600, exclusive=True)
        else:
            fd = os.open(str(SERVER), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as handle:
                handle.write(data); handle.flush(); os.fsync(handle.fileno())
    install_templates(root=root, app=app, writer=writer)
    return public_settings(root)


if __name__ == '__main__':
    import sys
    try:
        if sys.argv[1:] == ['role']:
            print(server_role())
        elif sys.argv[1:] == ['initialize']:
            result = initialize()
            print('Mail şablonları hazır: ' + str(result['role']) + ' · ' + str(result['signer']))
        else:
            raise ConfigError('Kullanım: mail_config.py role|initialize')
    except (ConfigError, OSError, ValueError) as error:
        print('Mail ayarı hazırlanamadı: ' + (str(error) if isinstance(error, ConfigError)
                                           else type(error).__name__), flush=True)
        sys.exit(1)
