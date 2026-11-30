#!/usr/bin/env python3
"""Verified Netcup-to-Hetzner SSH transport; no remote application install."""
import hashlib
import ipaddress
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import mail_config

ROOT = Path('/var/lib/agfo/domain-manager')
TAILNET = ipaddress.ip_network('100.64.0.0/10')
MAX_SOURCE = 4 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024


class TransportError(ValueError):
    def __init__(self, message, code='transport'):
        super().__init__(message)
        self.code = code


# Only these summaries reach status files; never echo SSH stderr or addresses.
ERRORS = {
    'ssh-host-key-unknown': 'SSH sunucu anahtarı mevcut known_hosts kayıtlarında bulunamadı',
    'ssh-host-key-changed': 'SSH sunucu anahtarı kayıtla uyuşmuyor; bağlantı durduruldu',
    'ssh-host-key-revoked': 'SSH sunucu anahtarı iptal edilmiş; bağlantı durduruldu',
    'ssh-host-key-check': 'SSH sunucu anahtarı denetimi başarısız oldu',
    'ssh-auth': 'Hetzner mevcut SSH özel anahtarıyla girişe izin vermedi',
    'ssh-private-key': 'Mevcut SSH özel anahtarı okunamadı veya kullanılamadı',
    'ssh-timeout': 'Hetzner Tailscale SSH bağlantısı zaman aşımına uğradı',
    'ssh-refused': 'Hetzner Tailscale SSH bağlantısını reddetti',
    'ssh-route': 'Hetzner Tailscale SSH adresine ağ üzerinden erişilemiyor',
    'ssh-closed': 'Hetzner Tailscale SSH bağlantısı kapandı',
    'ssh-unavailable': 'Yerel SSH komutu bulunamadı',
    'ssh-start': 'Yerel SSH işlemi başlatılamadı',
    'ssh-failure': 'Hetzner SSH işlemi tamamlanamadı',
    'remote-python': 'Hetzner üzerinde Python başlatılamadı',
    'identity-root': 'Hetzner SSH oturumu gerekli root yetkisine sahip değil',
    'identity-addresses': 'Hetzner yerel ağ adresleri okunamadı',
    'identity-dns': 'Hetzner kimliği için ns1/ns2 DNS kayıtları okunamadı',
    'identity-role': 'Uzak sunucunun yerel adresleri Hetzner ns2 kimliğiyle uyuşmuyor',
    'identity-machine': 'Hetzner makine kimliği okunamadı',
    'identity-response': 'Hetzner kimlik yanıtı beklenen biçimde değil',
    'identity-tail': 'Hetzner kimliği veya Tailscale adresi uyuşmuyor',
    'identity-changed': 'Hetzner makine kimliği değişti; bağlantı yeniden incelenmeli',
    'config-changed': 'SSH ayarı veya anahtarı doğrulama sırasında değişti; yeniden deneyin',
}
IDENTITY_ERRORS = {'identity-root', 'identity-addresses', 'identity-dns',
                   'identity-role', 'identity-machine'}


def _error(code):
    return TransportError(ERRORS[code] + ' [' + code + ']', code=code)


def _root(root):
    return ROOT if root is None else Path(root)


def _config(root):
    root = _root(root)
    if mail_config.server_role(root) != 'netcup':
        raise TransportError('Merkez yalnız Netcup sunucusunda çalışır')
    mail_config._safe_path(root, directory=True, private=True)
    value = mail_config.read_json(root / 'config.json', private=True)
    if value.get('role') != 'netcup':
        raise TransportError('SSH merkez kimliği Netcup değil')
    key = Path(str(value.get('key', '')))
    if not key.is_absolute():
        raise TransportError('Özel SSH anahtarı bulunamadı')
    mail_config._safe_path(key, private=True)
    if key.stat().st_size > 65536:
        raise TransportError('SSH anahtarı boyutu geçersiz')
    return value


def _tail(value):
    try:
        address = ipaddress.IPv4Address(str(value))
    except ValueError as exc:
        raise TransportError('Hetzner için Tailscale IPv4 adresi gerekli') from exc
    if address not in TAILNET:
        raise TransportError('Hetzner bağlantısı yalnız Tailscale üzerinden yapılır')
    return str(address)


def _alias(value):
    if value is None or value == '':
        return ''
    value = str(value)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,252}', value):
        raise TransportError('SSH sunucu anahtarı adı geçersiz')
    return value


def _argv(config, arguments=()):
    peer = _tail(config.get('peer'))
    alias = _alias(config.get('ssh_host_key_alias'))
    # Keep existing trust files read-only, including older OpenSSH defaults
    # that otherwise append IP/key records after successful authentication.
    argv = ['ssh', '-T', '-i', str(config['key']), '-o', 'IdentitiesOnly=yes',
            '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
            '-o', 'UpdateHostKeys=no', '-o', 'CheckHostIP=no',
            '-o', 'ClearAllForwardings=yes', '-o', 'ConnectTimeout=7']
    if alias:
        argv.extend(['-o', 'HostKeyAlias=' + alias])
    argv.extend(['root@' + peer,
                 shlex.join(['/usr/bin/python3', '-B', '-'] + list(map(str, arguments)))])
    return argv


def _invoke(config, source, timeout, arguments=()):
    if not isinstance(source, str) or len(source.encode('utf-8')) > MAX_SOURCE:
        raise TransportError('Uzak işçi kaynağı boyutu geçersiz')
    try:
        result = subprocess.run(_argv(config, arguments), input=source, text=True,
                                encoding='utf-8', stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, shell=False, check=False,
                                errors='replace', env=dict(os.environ, LC_ALL='C'),
                                timeout=max(1, min(int(timeout), 7200)))
    except subprocess.TimeoutExpired as exc:
        raise _error('ssh-timeout') from exc
    except FileNotFoundError as exc:
        raise _error('ssh-unavailable') from exc
    except OSError as exc:
        raise _error('ssh-start') from exc
    except subprocess.SubprocessError as exc:
        raise _error('ssh-failure') from exc
    if result.returncode:
        raise _process_error(result, source)
    if len(result.stdout.encode('utf-8')) > MAX_OUTPUT:
        raise TransportError('Hetzner yanıtı boyutu aşıldı')
    return result.stdout


def _process_error(result, source):
    """Classify without publishing stderr, credentials, host names or IPs."""
    stderr = str(result.stderr or '')[:65536].lower()
    if ('remote host identification has changed' in stderr
            or re.search(r'host key for .* has changed', stderr)
            or re.search(r'offending .* key in ', stderr)):
        return _error('ssh-host-key-changed')
    if 'revoked host key' in stderr:
        return _error('ssh-host-key-revoked')
    if ('no ' in stderr and 'host key is known for ' in stderr
            and 'strict checking' in stderr):
        return _error('ssh-host-key-unknown')
    if 'host key verification failed' in stderr:
        return _error('ssh-host-key-check')
    if any(text in stderr for text in ('unprotected private key file', 'bad permissions',
                                       'invalid format', 'error in libcrypto')):
        return _error('ssh-private-key')
    if 'permission denied' in stderr:
        return _error('ssh-auth')
    if any(text in stderr for text in ('connection timed out', 'operation timed out',
                                       'timeout during banner exchange')):
        return _error('ssh-timeout')
    if 'connection refused' in stderr:
        return _error('ssh-refused')
    if any(text in stderr for text in ('no route to host', 'network is unreachable')):
        return _error('ssh-route')
    if any(text in stderr for text in ('connection closed', 'connection reset')):
        return _error('ssh-closed')
    if source == IDENTITY_SOURCE:
        try:
            value = json.loads(result.stdout)
        except (ValueError, TypeError):
            value = None
        if (isinstance(value, dict) and isinstance(value.get('error'), str)
                and value['error'] in IDENTITY_ERRORS):
            return _error(value['error'])
    if result.returncode in (126, 127) and 'python' in stderr:
        return _error('remote-python')
    return _error('ssh-failure')


IDENTITY_SOURCE = '''import hashlib,ipaddress,json,os,subprocess
from pathlib import Path
def fail(code):
 print(json.dumps({'error':code}))
 raise SystemExit(1)
def run(args,code):
 try:
  p=subprocess.run(args,shell=False,check=False,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
 except (OSError,subprocess.SubprocessError): fail(code)
 if p.returncode: fail(code)
 return p.stdout
if os.geteuid()!=0: fail('identity-root')
try:
 local={str(ipaddress.IPv4Address(a['local'])) for i in json.loads(run(['ip','-j','-4','addr'],'identity-addresses')) for a in i.get('addr_info',[]) if a.get('family')=='inet'}
except (ValueError,TypeError,KeyError,AttributeError): fail('identity-addresses')
def addresses(host):
 values=set()
 for value in run(['dig','+short','+time=2','+tries=1',host,'A'],'identity-dns').splitlines():
  try: values.add(str(ipaddress.IPv4Address(value)))
  except ValueError: pass
 if not values: fail('identity-dns')
 return values
second=addresses('ns2.agfocert.net')
first=addresses('ns1.agfocert.net')
if not second.intersection(local) or first.intersection(local): fail('identity-role')
try:
 machine=Path('/etc/machine-id').read_text().strip()
except (OSError,ValueError): fail('identity-machine')
if len(machine)!=32 or any(c not in '0123456789abcdef' for c in machine.lower()): fail('identity-machine')
print(json.dumps({'role':'hetzner','machine':hashlib.sha256(machine.encode()).hexdigest(),'tails':[v for v in local if ipaddress.IPv4Address(v) in ipaddress.ip_network('100.64.0.0/10')]}))
'''


def _probe(config):
    try:
        result = json.loads(_invoke(config, IDENTITY_SOURCE, 35))
    except TransportError:
        raise
    except (ValueError, TypeError) as exc:
        raise _error('identity-response') from exc
    if not isinstance(result, dict):
        raise _error('identity-response')
    if (result.get('role') != 'hetzner' or not isinstance(result.get('tails'), list)
            or config['peer'] not in result['tails']
            or not re.fullmatch(r'[0-9a-f]{64}', str(result.get('machine', '')))):
        raise _error('identity-tail')
    expected = config.get('remote_machine_id')
    if expected and expected != result['machine']:
        raise _error('identity-changed')
    return result


def _candidates(config):
    try:
        inventory = json.loads(mail_config.command(['tailscale', 'status', '--json']))
    except (ValueError, OSError) as exc:
        raise TransportError('Tailscale eş envanteri okunamadı') from exc
    own = set(inventory.get('Self', {}).get('TailscaleIPs', []))
    explicit = str(config.get('peer', ''))
    choices = set()
    for peer in inventory.get('Peer', {}).values():
        names = {str(peer.get(k, '')).lower().split('.', 1)[0] for k in ('HostName', 'DNSName')}
        named = bool(names.intersection({'hetzner', 'agfo-hetzner', 'ns2'}))
        for address in peer.get('TailscaleIPs', []):
            try:
                address = _tail(address)
            except TransportError:
                continue
            if address not in own and (named or address == explicit):
                choices.add(address)
    if explicit in choices:
        return [explicit]
    if len(choices) != 1:
        raise TransportError('Hetzner Tailscale eşi tekil olarak bulunamadı; özel peer ayarını doğrulayın')
    return sorted(choices)


def _aliases(previous):
    explicit = _alias(previous.get('ssh_host_key_alias'))
    if explicit:
        # A configured pin is never replaced by another trust lookup.
        return [explicit]
    old = str(previous.get('peer', ''))
    aliases = []
    if old:
        try:
            _tail(old)
        except TransportError:
            aliases.append(_alias(old))
    # These are key lookup aliases only: the connection always targets the
    # same Tailscale peer. OpenSSH performs strict known_hosts verification.
    # https://man.openbsd.org/ssh_config#HostKeyAlias
    aliases.extend(['', 'ns2.agfocert.net'])
    return list(dict.fromkeys(aliases))


class PreparedTransport:
    """Private, read-only proof for an upgrade; repr never exposes its data."""
    __slots__ = ('_root', '_before', '_after', '_config_digest', '_key_digest')

    def __init__(self, root, before, after, config_digest, key_digest):
        self._root = root
        self._before = json.dumps(before, sort_keys=True)
        self._after = json.dumps(after, sort_keys=True)
        self._config_digest = config_digest
        self._key_digest = key_digest

    def __repr__(self):
        return '<PreparedTransport private verified configuration>'


def _digests(root, config):
    return (hashlib.sha256((root / 'config.json').read_bytes()).hexdigest(),
            hashlib.sha256(Path(config['key']).read_bytes()).hexdigest())


def _unchanged(root, before, config_digest, key_digest):
    current = _config(root)
    if current != before or _digests(root, current) != (config_digest, key_digest):
        raise _error('config-changed')


def prepare(root=None):
    """Verify existing trust and identity without changing config or services."""
    root = _root(root).absolute()
    previous = _config(root)
    config_digest, key_digest = _digests(root, previous)
    peers = _candidates(previous)
    aliases = _aliases(previous)
    verified = None
    last_error = None
    for peer in peers:
        for key_name in aliases:
            candidate = dict(previous, peer=peer, ssh_host_key_alias=key_name)
            try:
                identity = _probe(candidate)
            except TransportError as exc:
                # Only an absent key may use another existing name for the
                # same host. A changed key, auth or identity failure is final.
                if exc.code != 'ssh-host-key-unknown':
                    raise
                last_error = exc
                continue
            candidate['remote_machine_id'] = identity['machine']
            verified = candidate
            break
        if verified:
            break
    if verified is None:
        raise last_error if last_error is not None else _error('ssh-failure')
    _unchanged(root, previous, config_digest, key_digest)
    return PreparedTransport(root, previous, verified, config_digest, key_digest)


def apply_prepared(plan, root=None, writer=None):
    """Apply a proof only while the original private config and key are intact."""
    root = _root(root).absolute()
    if not isinstance(plan, PreparedTransport) or plan._root != root:
        raise _error('config-changed')
    previous, verified = json.loads(plan._before), json.loads(plan._after)
    _unchanged(root, previous, plan._config_digest, plan._key_digest)
    if verified != previous:
        mail_config.write_json(root / 'config.json', verified, writer=writer)
    if mail_config.read_json(root / 'config.json', private=True) != verified:
        raise TransportError('SSH yapılandırması yazıldıktan sonra doğrulanamadı')
    return {'server': 'hetzner', 'transport': 'tailscale-ssh', 'verified': True}


def configure(root=None, writer=None):
    """Migrate private config only after strict host-key and actual role checks."""
    return apply_prepared(prepare(root=root), root=root, writer=writer)


def transport_fingerprint(root=None):
    config = _config(root)
    value = {'peer': _tail(config.get('peer')), 'alias': _alias(config.get('ssh_host_key_alias')),
             'machine': config.get('remote_machine_id', ''),
             'key': hashlib.sha256(Path(config['key']).read_bytes()).hexdigest()}
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode('utf-8')).hexdigest()


def run_python(source, timeout, root=None, arguments=(), peer=None, key=None):
    config = _config(root)
    _tail(config.get('peer'))
    if ((peer is not None and str(peer) != config['peer']) or
            (key is not None and Path(key) != Path(config['key']))):
        raise TransportError('SSH isteği doğrulanan eş yapılandırmasıyla uyuşmuyor')
    _probe(config)
    return _invoke(config, source, timeout, arguments)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        if sys.argv[1:] == ['check']:
            prepare()
            result = {'server': 'hetzner', 'transport': 'tailscale-ssh',
                      'verified': True, 'read_only': True}
        elif sys.argv[1:] == ['configure']:
            result = configure()
        else:
            raise TransportError('Geçerli işlemler: check, configure')
        print(json.dumps(result, ensure_ascii=False), flush=True)
    except (TransportError, mail_config.ConfigError, OSError, ValueError) as exc:
        print('SSH yapılandırılamadı: ' + (str(exc) if isinstance(exc, (TransportError, mail_config.ConfigError)) else type(exc).__name__), flush=True)
        raise SystemExit(1)
