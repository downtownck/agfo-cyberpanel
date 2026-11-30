"""Bring an existing domain under AGFO DNS (ns1 Netcup primary, ns2 Hetzner secondary).

Records are read from the current authority (pasted BIND export and/or live
queries), copied unchanged into a new Netcup primary zone, and the Hetzner
copy becomes a secondary of Netcup. Nothing is deleted at the old provider and
mail records are copied verbatim. The registrar NS change is left to the user
and is offered only after old provider, ns1 and ns2 answer identically.
"""
import json
import re
import time
from pathlib import Path

import dns_sync as dns
from domain_manager import domain

TYPES = ('A', 'AAAA', 'CNAME', 'MX', 'TXT', 'SRV', 'CAA')
NAMES = ('@', 'www', 'mail', 'webmail', 'ftp', 'autoconfig', 'autodiscover', 'cpanel', 'webdisk', '_dmarc',
         '_mta-sts', 'mta-sts', '_smtp._tls', '_autodiscover._tcp', '_submission._tcp', '_imaps._tcp')
SELECTORS = ('default', 'selector1', 'selector2', 'google', 'k1', 'k2', 's1', 's2', 'dkim', 'mail',
             'purelymail1', 'purelymail2', 'purelymail3', 'zoho', 'mxvault')
NS_PAIR = ('ns1.agfocert.net.', 'ns2.agfocert.net.')
TRANSITION_TTL = 300
BACKUPS = Path('/var/lib/agfo/domain-manager/zone-backups')
PROTECTED = {'agfo.app', 'agfocert.net', 'agfocert.com'}


class Blocked(dns.Blocked):
    pass


def _owner(name, zone):
    name = name.strip().rstrip('.').lower()
    if name in ('@', '', zone):
        return '@'
    if name.endswith('.' + zone):
        return name[:-(len(zone) + 1)]
    return name


def _fqdn(owner, zone):
    return zone if owner == '@' else owner + '.' + zone


def _norm(kind, content):
    if kind == 'TXT':
        content = content.strip()
        if not content.startswith('"'):
            content = '"' + content.replace('\\', '\\\\').replace('"', '\\"') + '"'
        return content
    content = ' '.join(content.split())
    if kind in ('CNAME',):
        return content.rstrip('.').lower() + '.'
    if kind == 'MX':
        prio, target = content.split(None, 1)
        return str(int(prio)) + ' ' + (target.rstrip('.').lower() + '.' if target != '.' else '.')
    if kind == 'SRV':
        a, b, c, target = content.split(None, 3)
        return ' '.join([str(int(a)), str(int(b)), str(int(c)), target.rstrip('.').lower() + '.'])
    return content


def parse_bind(text, zone):
    """Minimal zone-file reader: $ORIGIN, $TTL, inherited owner, optional TTL/class, quoted TXT."""
    rows, origin, default_ttl, last = [], zone + '.', 3600, '@'
    joined, depth = [], 0
    for raw in text.splitlines():
        line = re.sub(r'(?<!\\);.*$', '', raw) if '"' not in raw else _strip_comment(raw)
        if not line.strip() and depth == 0:
            continue
        depth += line.count('(') - line.count(')')
        joined.append(line.replace('(', ' ').replace(')', ' '))
        if depth > 0:
            continue
        line = ' '.join(joined) if len(joined) > 1 else joined[0]
        joined = []
        starts_blank = line[:1] in (' ', '\t')
        tokens = _tokens(line)
        if not tokens:
            continue
        if tokens[0].upper() == '$ORIGIN':
            origin = tokens[1] if tokens[1].endswith('.') else tokens[1] + '.' + origin
            continue
        if tokens[0].upper() == '$TTL':
            default_ttl = int(tokens[1])
            continue
        if starts_blank:
            owner = last
        else:
            owner = tokens.pop(0)
            if owner == '@':
                owner = origin
            elif not owner.endswith('.'):
                owner = owner + '.' + origin
            last = owner
        ttl = default_ttl
        while tokens and (tokens[0].isdigit() or tokens[0].upper() in ('IN', 'CH', 'HS')):
            t = tokens.pop(0)
            if t.isdigit():
                ttl = int(t)
        if not tokens:
            continue
        kind = tokens.pop(0).upper()
        if kind not in TYPES:
            continue
        rows.append({'owner': _owner(owner if isinstance(owner, str) else '@', zone), 'type': kind, 'ttl': ttl,
                     'content': _norm(kind, ' '.join(tokens)), 'source': 'bind'})
    return rows


def _strip_comment(line):
    out, quoted, i = [], False, 0
    while i < len(line):
        c = line[i]
        if c == '\\' and i + 1 < len(line):
            out.append(line[i:i + 2])
            i += 2
            continue
        if c == '"':
            quoted = not quoted
        if c == ';' and not quoted:
            break
        out.append(c)
        i += 1
    return ''.join(out)


def _tokens(line):
    return re.findall(r'"(?:\\.|[^"\\])*"|\S+', line)


def old_authority(zone):
    out = dns.call(['dig', '+short', '+time=3', '+tries=2', 'NS', zone, '@1.1.1.1'])
    servers = sorted({x.strip().rstrip('.').lower() for x in out.splitlines() if x.strip()})
    if not servers:
        raise Blocked('Alan adının yetkili DNS sunucusu bulunamadı (kayıtlı ve yetkilendirilmiş mi?)')
    return servers


def _answers(server, fqdn, kind):
    out = dns.call(['dig', '@' + server, fqdn, kind, '+norecurse', '+noall', '+answer', '+time=3', '+tries=1'], timeout=12)
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) == 5 and parts[3].upper() == kind and parts[0].rstrip('.').lower() == fqdn:
            rows.append((int(parts[1]), parts[4]))
    return rows


def live(zone, server, extra=()):
    rows = []
    names = list(NAMES) + [s + '._domainkey' for s in SELECTORS] + [n for n in extra if n not in NAMES]
    for owner in names:
        fqdn = _fqdn(owner, zone)
        cname = _answers(server, fqdn, 'CNAME')
        if cname:
            rows += [{'owner': owner, 'type': 'CNAME', 'ttl': t, 'content': _norm('CNAME', c), 'source': 'live'} for t, c in cname]
            continue
        for kind in TYPES:
            if kind == 'CNAME':
                continue
            rows += [{'owner': owner, 'type': kind, 'ttl': t, 'content': _norm(kind, c), 'source': 'live'}
                     for t, c in _answers(server, fqdn, kind)]
    return rows


def merge(bind_rows, live_rows):
    sets = {}
    for row in bind_rows + live_rows:
        key = (row['owner'], row['type'])
        entry = sets.setdefault(key, {'bind': set(), 'live': set(), 'ttl': row['ttl']})
        entry[row['source']].add(row['content'])
    out = []
    for (owner, kind), e in sorted(sets.items()):
        conflict = bool(e['bind']) and bool(e['live']) and e['bind'] != e['live']
        values = sorted(e['bind'] | e['live']) if not conflict else sorted(e['live'])
        source = 'ikisi' if e['bind'] and e['live'] else ('bind' if e['bind'] else 'canlı')
        for v in values:
            out.append({'owner': owner, 'type': kind, 'ttl': e['ttl'], 'content': v, 'source': source,
                        'conflict': conflict, 'bind_values': sorted(e['bind']) if conflict else []})
    return out


def preview(name, bind_text=''):
    zone = domain(name)
    if zone in PROTECTED or zone in dns.EXTERNAL_DNS:
        raise Blocked('Korumalı veya harici olarak işaretli alan adı')
    local = dns.zones()
    existing = local.get(zone)
    servers = old_authority(zone)
    already = set(servers) == {x.rstrip('.') for x in NS_PAIR}
    bind_rows = parse_bind(bind_text, zone) if bind_text.strip() else []
    extra = sorted({r['owner'] for r in bind_rows})
    live_rows = live(zone, servers[0], extra)
    rows = merge(bind_rows, live_rows)
    blockers = []
    if existing:
        blockers.append('Netcup\'ta bu alan adı için zaten ' + existing['kind'] + ' bölge var')
    if already:
        blockers.append('Alan adı zaten ns1/ns2.agfocert.net kullanıyor')
    if not rows:
        blockers.append('Hiç kayıt okunamadı')
    return {'domain': zone, 'old_ns': servers, 'rows': rows, 'blockers': blockers,
            'conflicts': sum(1 for r in rows if r['conflict'])}


def _validate_rows(zone, rows):
    clean = []
    for r in rows:
        kind = str(r.get('type', '')).upper()
        if kind not in TYPES:
            raise Blocked('Desteklenmeyen kayıt türü: ' + kind)
        owner = _owner(str(r.get('owner', '@')), zone)
        if not re.fullmatch(r'@|[a-z0-9_*]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)*', owner):
            raise Blocked('Geçersiz ad: ' + owner)
        content = _norm(kind, str(r.get('content', '')))
        if not content or '\n' in content or len(content) > 4000:
            raise Blocked('Geçersiz kayıt içeriği')
        clean.append((owner, kind, content))
    names = {}
    for owner, kind, _ in clean:
        names.setdefault(owner, set()).add(kind)
    for owner, kinds in names.items():
        if 'CNAME' in kinds and len(kinds) > 1:
            raise Blocked('CNAME başka kayıtla aynı adda olamaz: ' + owner)
    if ('@', 'CNAME') in {(o, k) for o, k, _ in clean}:
        raise Blocked('Apex CNAME olamaz')
    return clean


def create_primary(name, rows, peer_tail):
    """Netcup side. Creates the zone only if absent; records copied verbatim with transition TTL."""
    zone = domain(name)
    if zone in PROTECTED or zone in dns.EXTERNAL_DNS:
        raise Blocked('Korumalı alan adı')
    if zone in dns.zones():
        raise Blocked('Bölge zaten var; değişiklik yapılmadı')
    clean = _validate_rows(zone, rows)
    peer_tail = dns.source_check(peer_tail)
    dns.call(['pdnsutil', 'create-zone', zone, NS_PAIR[0].rstrip('.')], timeout=30)
    try:
        dns.call(['pdnsutil', 'replace-rrset', zone, '@', 'SOA', '3600',
                  NS_PAIR[0] + ' hostmaster.agfocert.net. ' + time.strftime('%Y%m%d', time.gmtime()) + '01 10800 3600 1209600 3600'], timeout=30)
        dns.call(['pdnsutil', 'replace-rrset', zone, '@', 'NS', '3600'] + list(NS_PAIR), timeout=30)
        grouped = {}
        for owner, kind, content in clean:
            grouped.setdefault((owner, kind), []).append(content)
        for (owner, kind), values in sorted(grouped.items()):
            dns.call(['pdnsutil', 'replace-rrset', zone, owner, kind, str(TRANSITION_TTL)] + values, timeout=30)
        dns.call(['pdnsutil', 'set-kind', zone, 'MASTER'], timeout=30)
        dns.call(['pdnsutil', 'set-meta', zone, 'ALSO-NOTIFY', peer_tail], timeout=30)
        dns.call(['pdnsutil', 'set-meta', zone, 'ALLOW-AXFR-FROM', peer_tail], timeout=30)
        dns.call(['pdnsutil', 'increase-serial', zone], timeout=30)
        dns.call(['pdns_control', 'purge', zone + '$'])
        snap = dns.snapshot(zone)
        if set(snap['ns']) != dns.NS or snap['serial'] is None:
            raise Blocked('Yeni bölge doğrulanamadı')
    except Exception:
        try:
            dns.call(['pdnsutil', 'delete-zone', zone], timeout=30)
        except dns.Blocked:
            pass
        raise
    return {'domain': zone, 'serial': snap['serial'], 'records': len(clean)}


def to_secondary(name, primary_tail):
    """Hetzner side. Back up any local zone, then make it a secondary of Netcup."""
    zone = domain(name)
    primary_tail = dns.source_check(primary_tail)
    z = dns.zones().get(zone)
    BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    if z is None:
        dns.call(['pdnsutil', 'create-secondary-zone', zone, primary_tail], timeout=30)
        backup = ''
    elif z['kind'] in ('SLAVE', 'SECONDARY'):
        if primary_tail not in re.split(r'[,;\s]+', z['master']):
            raise Blocked('ns2 bölgesi başka bir birincile bağlı; değişiklik yapılmadı')
        backup = ''
    else:
        folder = BACKUPS / zone
        folder.mkdir(exist_ok=True, mode=0o700)
        backup = str(folder / (time.strftime('%Y%m%d-%H%M%S', time.gmtime()) + '-' + z['kind'].lower() + '.zone'))
        Path(backup).write_text(dns.call(['pdnsutil', 'list-zone', zone], timeout=30) + '\n')
        Path(backup).chmod(0o600)
        before = z['kind']
        try:
            dns.call(['pdnsutil', 'set-kind', zone, 'secondary'], timeout=30)
            # pdnsutil 4.5 (Hetzner): change-secondary-zone-primary; there is no set-master.
            dns.call(['pdnsutil', 'change-secondary-zone-primary', zone, primary_tail], timeout=30)
        except Exception:
            dns.call(['pdnsutil', 'set-kind', zone, 'primary' if before == 'MASTER' else 'native'], timeout=30)
            raise
    z = dns.zones().get(zone)
    if not z or z['kind'] not in ('SLAVE', 'SECONDARY') or primary_tail not in re.split(r'[,;\s]+', z['master']):
        raise Blocked('ns2 ikincil bölgesi doğrulanamadı')
    dns.call(['pdns_control', 'rediscover'])
    dns.call(['pdns_control', 'retrieve', zone, primary_tail])
    return {'domain': zone, 'backup': backup}


def restore_secondary(name, backup):
    """Hetzner side rollback: previous kind and records from the private backup."""
    zone = domain(name)
    path = Path(backup)
    if not str(path).startswith(str(BACKUPS / zone) + '/') or not path.is_file():
        raise Blocked('Yedek bulunamadı')
    kind = 'MASTER' if path.name.endswith('-master.zone') else 'NATIVE'
    dns.call(['pdnsutil', 'set-kind', zone, kind], timeout=30)
    dns.call(['pdnsutil', 'load-zone', zone, str(path)], timeout=60)
    dns.call(['pdns_control', 'purge', zone + '$'])
    return {'domain': zone, 'kind': kind}


def _key(kind, values):
    if kind == 'TXT':
        return {dns.txt_bytes(v) for v in values}
    return set(values)


def compare(name, rows, old_server, servers):
    """Wire comparison per RRset: old authority vs ns1 vs ns2."""
    zone = domain(name)
    clean = _validate_rows(zone, rows)
    sets = {}
    for owner, kind, content in clean:
        sets.setdefault((owner, kind), set()).add(content)
    result, ok = [], True
    for (owner, kind), expected in sorted(sets.items()):
        fqdn = _fqdn(owner, zone)
        row = {'owner': owner, 'type': kind, 'expected': sorted(expected)}
        for label, server in [('eski', old_server)] + list(servers.items()):
            try:
                got = {_norm(kind, c) for _, c in _answers(server, fqdn, kind)}
            except dns.Blocked:
                got = set()
            row[label] = _key(kind, got) == _key(kind, expected)
            ok = ok and row[label]
        result.append(row)
    return {'domain': zone, 'ok': ok, 'rows': result}


def remove_secondary(name, primary_tail):
    """Hetzner side: remove only a secondary that follows Netcup."""
    zone = domain(name)
    primary_tail = dns.source_check(primary_tail)
    z = dns.zones().get(zone)
    if z is None:
        return {'domain': zone, 'removed': False}
    if z['kind'] not in ('SLAVE', 'SECONDARY') or primary_tail not in re.split(r'[,;\s]+', z['master']):
        raise Blocked('ns2 bölgesi Netcup ikincili değil; silinmedi')
    dns.call(['pdnsutil', 'delete-zone', zone], timeout=30)
    return {'domain': zone, 'removed': True}


def remove_primary(name):
    """Netcup side: remove a MASTER/NATIVE zone that uses the AGFO NS pair."""
    zone = domain(name)
    if zone in PROTECTED or zone in dns.EXTERNAL_DNS:
        raise Blocked('Korumalı alan adı')
    z = dns.zones().get(zone)
    if z is None:
        return {'domain': zone, 'removed': False}
    snap = dns.snapshot(zone)
    if set(snap['ns']) != dns.NS:
        raise Blocked('Bölge AGFO NS çiftini kullanmıyor; silinmedi')
    BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder = BACKUPS / zone
    folder.mkdir(exist_ok=True, mode=0o700)
    path = folder / (time.strftime('%Y%m%d-%H%M%S', time.gmtime()) + '-deleted.zone')
    path.write_text(dns.call(['pdnsutil', 'list-zone', zone], timeout=30) + '\n')
    path.chmod(0o600)
    dns.call(['pdnsutil', 'delete-zone', zone], timeout=30)
    return {'domain': zone, 'removed': True, 'backup': str(path)}
