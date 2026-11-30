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
    pass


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
    argv = ['ssh', '-T', '-i', str(config['key']), '-o', 'IdentitiesOnly=yes',
            '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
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
                                timeout=max(1, min(int(timeout), 7200)))
    except (OSError, subprocess.SubprocessError) as exc:
        raise TransportError('Hetzner SSH bağlantısı tamamlanamadı') from exc
    if result.returncode:
        raise TransportError('Hetzner SSH işlemi tamamlanamadı; çıkış ' + str(result.returncode))
    if len(result.stdout.encode('utf-8')) > MAX_OUTPUT:
        raise TransportError('Hetzner yanıtı boyutu aşıldı')
    return result.stdout


IDENTITY_SOURCE = '''import hashlib,ipaddress,json,os,subprocess
from pathlib import Path
def run(args):
 p=subprocess.run(args,shell=False,check=False,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
 if p.returncode: raise ValueError('Kimlik okunamadı')
 return p.stdout
try:
 if os.geteuid()!=0: raise ValueError('Yetki geçersiz')
 local={str(ipaddress.IPv4Address(a['local'])) for i in json.loads(run(['ip','-j','-4','addr'])) for a in i.get('addr_info',[]) if a.get('family')=='inet'}
 second=set(run(['dig','+short','+time=2','+tries=1','ns2.agfocert.net','A']).splitlines())
 first=set(run(['dig','+short','+time=2','+tries=1','ns1.agfocert.net','A']).splitlines())
 if not second.intersection(local) or first.intersection(local): raise ValueError('Hetzner kimliği doğrulanamadı')
 machine=Path('/etc/machine-id').read_text().strip()
 if len(machine)!=32 or any(c not in '0123456789abcdef' for c in machine.lower()): raise ValueError('Makine kimliği okunamadı')
 print(json.dumps({'role':'hetzner','machine':hashlib.sha256(machine.encode()).hexdigest(),'tails':[v for v in local if ipaddress.IPv4Address(v) in ipaddress.ip_network('100.64.0.0/10')]}))
except Exception:
 print('Hetzner kimliği doğrulanamadı')
 raise SystemExit(1)
'''


def _probe(config):
    try:
        result = json.loads(_invoke(config, IDENTITY_SOURCE, 35))
    except (ValueError, TypeError) as exc:
        raise TransportError('Hetzner kimliği doğrulanamadı') from exc
    if (result.get('role') != 'hetzner' or config['peer'] not in result.get('tails', [])
            or not re.fullmatch(r'[0-9a-f]{64}', str(result.get('machine', '')))):
        raise TransportError('Hetzner kimliği veya Tailscale adresi uyuşmuyor')
    expected = config.get('remote_machine_id')
    if expected and expected != result['machine']:
        raise TransportError('Hetzner makine kimliği değişti; bağlantı yeniden incelenmeli')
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


def configure(root=None, writer=None):
    """Migrate private config only after strict host-key and actual role checks."""
    root = _root(root)
    previous = _config(root)
    peers = _candidates(previous)
    alias = _alias(previous.get('ssh_host_key_alias'))
    old = str(previous.get('peer', ''))
    aliases = [alias] if alias else ['']
    if not alias and old:
        try:
            _tail(old)
        except TransportError:
            aliases = [_alias(old)]
    if not alias and not old:
        aliases.append('ns2.agfocert.net')
    verified = None
    for peer in peers:
        for key_name in aliases:
            candidate = dict(previous, peer=peer, ssh_host_key_alias=key_name)
            try:
                identity = _probe(candidate)
            except TransportError:
                continue
            candidate['remote_machine_id'] = identity['machine']
            verified = candidate
            break
        if verified:
            break
    if verified is None:
        raise TransportError('Hetzner Tailscale bağlantısı mevcut SSH sunucu anahtarıyla doğrulanamadı')
    if verified != previous:
        mail_config.write_json(root / 'config.json', verified, writer=writer)
    if mail_config.read_json(root / 'config.json', private=True) != verified:
        raise TransportError('SSH yapılandırması yazıldıktan sonra doğrulanamadı')
    return {'server': 'hetzner', 'transport': 'tailscale-ssh', 'verified': True}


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
        if sys.argv[1:] != ['configure']:
            raise TransportError('Geçerli işlem: configure')
        print(json.dumps(configure(), ensure_ascii=False), flush=True)
    except (TransportError, mail_config.ConfigError, OSError, ValueError) as exc:
        print('SSH yapılandırılamadı: ' + (str(exc) if isinstance(exc, (TransportError, mail_config.ConfigError)) else type(exc).__name__), flush=True)
        raise SystemExit(1)
