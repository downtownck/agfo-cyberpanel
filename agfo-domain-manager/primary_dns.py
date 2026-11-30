"""Prepare only the fresh local zones created by this website operation.

No registrar, delegation, RRset, global PowerDNS configuration or existing
zone is changed here. Hetzner and explicitly external DNS remain untouched.
"""
import copy
import datetime
import fcntl
import ipaddress
import json
import os
import stat
import tempfile
import time
from pathlib import Path

import dns_sync as dns
from domain_manager import domain


class Blocked(RuntimeError):
    pass


def _require_root():
    if os.geteuid() != 0:
        raise Blocked('New primary zone setup requires root')


def _private(path, directory=False):
    info = Path(path).lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise Blocked('Unsafe private Domain Manager state')
    if not directory and info.st_nlink != 1:
        raise Blocked('Unsafe private Domain Manager state')


def _config():
    path = dns.ROOT / 'config.json'
    _private(dns.ROOT, directory=True)
    _private(path)
    if path.stat().st_size > 1048576:
        raise Blocked('Invalid Domain Manager DNS configuration')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict) or value.get('role') != 'netcup':
        raise Blocked('New primary zones require the Netcup configuration')
    return value


def primary_enabled():
    # current-config is from the running daemon, not a guessed config path.
    # Its other fields can contain credentials: never return or log it.
    values = {}
    for line in dns.call(['pdns_control', 'current-config', 'diff']).splitlines():
        text = line.strip()
        if not text or text.startswith('#') or '=' not in text:
            continue
        key, value = text.split('=', 1)
        if key.strip() in ('primary', 'master'):
            values.setdefault(key.strip(), []).append(value.strip().lower())
    enabled = values.get('primary', values.get('master', []))
    if len(enabled) != 1 or enabled[0] not in ('yes', 'true', 'on', '1'):
        raise Blocked('PowerDNS primary mode is not enabled in the running daemon')


def _local_identity():
    local = {a['local'] for row in json.loads(dns.call(['ip', '-j', '-4', 'addr']))
             for a in row.get('addr_info', [])}
    first = set(dns.call(['dig', '+short', '+time=3', '+tries=1', 'ns1.agfocert.net', 'A']).splitlines())
    second = set(dns.call(['dig', '+short', '+time=3', '+tries=1', 'ns2.agfocert.net', 'A']).splitlines())
    if not local.intersection(first) or local.intersection(second):
        raise Blocked('Netcup primary identity could not be verified')
    return dns.tail_ip()


def preflight_new_zone(name, server, resume=False):
    """Read-only checks. Call while holding the DNS lock, before createWebsite.
    resume=True: the zone was created by an earlier run of this same operation."""
    name = domain(name)
    if server != 'netcup':
        return {'name': name, 'managed': False, 'reason': 'hosting-only'}
    _require_root()
    cfg = _config()
    if name in dns.zones() and not resume:
        raise Blocked('Existing local DNS zone: primary setup is only for a newly created website zone')
    external = dict(dns.EXTERNAL_DNS)
    external.update(cfg.get('external_dns', {}))
    if name in external:
        return {'name': name, 'managed': False, 'reason': 'external-authority',
                'provider': str(external[name])}
    local_tail = _local_identity()
    primary_enabled()
    peer = dns.ssh(cfg['peer'], cfg['key'], 'identity')
    if peer.get('role') != 'hetzner':
        raise Blocked('Hetzner secondary identity could not be verified')
    peer_tail = str(ipaddress.IPv4Address(peer['tail']))
    if ipaddress.IPv4Address(peer_tail) not in ipaddress.IPv4Network('100.64.0.0/10') or peer_tail == local_tail:
        raise Blocked('Invalid Hetzner Tailscale notification target')
    return {'name': name, 'managed': True, 'peer_tail': peer_tail, 'primary_tail': local_tail,
            'auto_acl': cfg.get('auto_acl') is True}


def _metadata(snapshot):
    return {key: sorted(snapshot.get('meta', {}).get(key, []))
            for key in ('ALLOW-AXFR-FROM', 'ALSO-NOTIFY')}


def _backup(name, zone, before):
    folder = dns.ROOT / 'backups'
    folder.mkdir(mode=0o700, exist_ok=True)
    _private(folder, directory=True)
    fd, filename = tempfile.mkstemp(prefix=name + '-primary-', suffix='.json', dir=str(folder))
    with os.fdopen(fd, 'w') as handle:
        os.fchmod(handle.fileno(), 0o600)
        json.dump({'domain': name, 'zone': zone, 'metadata': _metadata(before),
                   'records_digest': before['digest'],
                   'at': datetime.datetime.now(datetime.timezone.utc).isoformat()}, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    return filename


def _verify(name, before, expected_meta, expected_kinds):
    zone = dns.zones().get(name)
    after = dns.snapshot(name)
    if not zone or zone['kind'] not in expected_kinds or zone.get('master'):
        raise Blocked('New primary zone type could not be verified')
    if after['digest'] != before['digest'] or not dns.eligible(after) or _metadata(after) != expected_meta:
        raise Blocked('New zone changed during primary setup; retained for review')
    return zone, after


def _adopt_cyberpanel_defaults(name, snapshot):
    """CyberPanel opens some new zones with its own ns1/ns2.<domain> pair. This
    operation just created the zone, so the apex NS and SOA are set to the AGFO
    pair; every other record stays as CyberPanel wrote it."""
    own = {'ns1.' + name, 'ns2.' + name}
    if snapshot.get('signed') or set(snapshot.get('ns') or []) != own:
        return snapshot
    serial = time.strftime('%Y%m%d', time.gmtime()) + '01'
    dns.call(['pdnsutil', 'replace-rrset', name, '@', 'SOA', '3600',
              'ns1.agfocert.net. hostmaster.agfocert.net. ' + serial + ' 10800 3600 1209600 3600'])
    dns.call(['pdnsutil', 'replace-rrset', name, '@', 'NS', '3600', 'ns1.agfocert.net.', 'ns2.agfocert.net.'])
    return dns.snapshot(name)


def configure_created_zone(name, context):
    """Configure this operation's newly created zone without changing its records."""
    name = domain(name)
    if context.get('name') != name:
        raise Blocked('New zone context mismatch')
    if not context.get('managed'):
        return {'status': context['reason'], 'records_changed': False}
    primary_enabled()
    zone = dns.zones().get(name)
    if not zone or zone['kind'] not in ('NATIVE', 'MASTER', 'PRIMARY') or zone.get('master'):
        raise Blocked('CyberPanel did not create the expected local zone; site retained for review')
    before = dns.snapshot(name)
    if not dns.eligible(before):
        before = _adopt_cyberpanel_defaults(name, before)
    if not dns.eligible(before):
        raise Blocked('New zone needs the AGFO apex NS pair, one SOA and no DNSSEC; site and records retained for review')
    if before.get('meta', {}).get('TSIG-ALLOW-AXFR'):
        raise Blocked('New TSIG zone requires a separate DNS review')
    peer_tail = context['peer_tail']
    original = _metadata(before)
    desired = copy.deepcopy(original)
    if peer_tail not in desired['ALLOW-AXFR-FROM'] and peer_tail + '/32' not in desired['ALLOW-AXFR-FROM']:
        if not context['auto_acl']:
            raise Blocked('New zone needs peer AXFR permission; auto_acl is disabled')
        desired['ALLOW-AXFR-FROM'].append(peer_tail)
    if peer_tail not in desired['ALSO-NOTIFY'] and peer_tail + ':53' not in desired['ALSO-NOTIFY']:
        desired['ALSO-NOTIFY'].append(peer_tail)
    desired = {key: sorted(values) for key, values in desired.items()}
    backup = _backup(name, zone, before)
    expected = copy.deepcopy(original)
    changed = False
    try:
        for key in original:
            if desired[key] != original[key]:
                changed = True
                dns.call(['pdnsutil', 'add-meta', name, key, peer_tail])
                expected[key] = list(desired[key])
                _verify(name, before, expected, {zone['kind']})
        if zone['kind'] == 'NATIVE':
            # Clear a newly created zone's negative/placeholder cache before
            # enabling automatic primary notifications, and again at publish.
            dns.call(['pdns_control', 'purge', name + '$'])
            changed = True
            dns.call(['pdnsutil', 'set-kind', name, 'primary'])
            dns.call(['pdns_control', 'rediscover'])
        _verify(name, before, desired, {'MASTER', 'PRIMARY'})
    except Exception as exc:
        # The shared lock excludes Domain Manager jobs, not an administrator
        # changing metadata through CyberPanel/pdnsutil. A read-then-set-meta
        # rollback could erase their concurrent addition. Keep the exact
        # private before-backup for review instead of rewriting whole lists.
        detail = str(exc) if isinstance(exc, (Blocked, dns.Blocked)) else type(exc).__name__
        state = 'site and zone settings retained for review' if changed else 'site retained; no zone settings changed'
        raise Blocked('Primary setup failed; ' + state + '; backup: ' + backup + '; ' + detail) from exc
    result = {'status': 'primary-notified', 'records_changed': False, 'backup': backup,
              'secondary': 'Hetzner', 'replication_verified': False,
              'primary_configured': True, 'notification_queued': False}
    try:
        dns.publish_zone(name, primary=context['primary_tail'], expected_serial=before['serial'])
    except (dns.Blocked, OSError, ValueError) as exc:
        # A queue/cache/verification failure is not a reason to undo valid
        # primary settings. The retained zone can be retried by DNS Sync.
        result.update(status='primary-notification-pending',
                      warning=str(exc)[:240] if isinstance(exc, dns.Blocked) else type(exc).__name__)
    else:
        result['notification_queued'] = True
    return result


def create_site(name, server, create):
    """Keep reconciliation out of the fresh-zone creation/configuration window."""
    name = domain(name)
    if server != 'netcup':
        create()
        return {'status': 'hosting-only', 'records_changed': False}
    _require_root()
    _private(dns.ROOT, directory=True)
    fd = os.open(str(dns.ROOT / 'dns.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as lock:
        _private(dns.ROOT / 'dns.lock')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Blocked('DNS operation is running; no website created, retry after completion') from exc
        context = preflight_new_zone(name, server)
        create()
        try:
            return configure_created_zone(name, context)
        except Exception as exc:
            raise Blocked('CyberPanel website was created; DNS setup did not finish: ' +
                          (str(exc) if isinstance(exc, (Blocked, dns.Blocked)) else type(exc).__name__)) from exc


def resume_site(name, server):
    """Finish DNS for a site whose earlier creation stopped after CyberPanel created it."""
    name = domain(name)
    if server != 'netcup':
        return {'status': 'hosting-only', 'records_changed': False}
    _require_root()
    fd = os.open(str(dns.ROOT / 'dns.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Blocked('DNS operation is running; retry after completion') from exc
        zone = dns.zones().get(name)
        if not zone:
            raise Blocked('Site zone not found; manual review required')
        if zone['kind'] in ('MASTER', 'PRIMARY') and dns.eligible(dns.snapshot(name)):
            return {'status': 'netcup-primary', 'records_changed': False, 'resumed': True}
        context = preflight_new_zone(name, server, resume=True)
        return dict(configure_created_zone(name, context), resumed=True)
