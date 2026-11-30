"""Reviewed, transactional no-mail DNS changes on the verified AGFO primary.

Public entry points are preview(domain) and apply(domain, fingerprint, confirm).
The web host can be either server; this module always runs on Netcup. It never
creates a zone, changes delegation, removes a mailbox, or edits another domain.
"""
import datetime
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import secrets
from pathlib import Path

import dns_sync as dns
from domain_manager import domain

ROOT = Path('/var/lib/agfo/domain-manager')
PROTECTED = {'agfo.app', 'agfocert.net', 'ns1.agfocert.net', 'ns2.agfocert.net'}
_NO_MAIL = json.loads((Path(__file__).parent / 'templates' / 'mail' / 'none.source.json').read_text())
TTL = _NO_MAIL['ttl']
SPF = _NO_MAIL['spf']
DMARC = _NO_MAIL['dmarc']
Blocked = dns.Blocked
RECORD_FIELDS = ('id', 'domain_id', 'name', 'type', 'content', 'ttl', 'prio',
                 'disabled', 'ordername', 'auth')
TEXT_FIELDS = {'name', 'type', 'content', 'ordername', 'master', 'kind'}
META_FIELDS = ('id', 'kind', 'content')
ZONE_FIELDS = ('id', 'name', 'type', 'master')


def _hex(text):
    return text.encode('utf-8').hex().upper()


def _text(row, key):
    value = row.get(key)
    if value is None:
        return ''
    try:
        return bytes.fromhex(value).decode('utf-8')
    except (ValueError, UnicodeError):
        raise Blocked('Unsupported text encoding in DNS data')


def _sql_value(key, value):
    if value is None:
        return 'NULL'
    if key in TEXT_FIELDS:
        if not re.fullmatch(r'(?:[0-9A-F]{2})*', value):
            raise Blocked('Invalid DNS snapshot encoding')
        return "X'" + value + "'"
    if isinstance(value, bool) or not isinstance(value, int):
        raise Blocked('Invalid DNS snapshot number')
    return str(value)


def _select_fields(fields):
    return ','.join("IF(%s IS NULL,'~',%s)" %
                    (key, 'HEX(' + key + ')' if key in TEXT_FIELDS else
                     'CAST(' + key + ' AS CHAR)') for key in fields)


def _parse(fields, values):
    if len(fields) != len(values):
        raise Blocked('Unsupported PowerDNS SQL row')
    result = {}
    for key, value in zip(fields, values):
        if value == '~':
            result[key] = None
        elif key in TEXT_FIELDS:
            if not re.fullmatch(r'(?:[0-9A-Fa-f]{2})*', value):
                raise Blocked('Unsupported PowerDNS SQL text')
            result[key] = value.upper()
        else:
            result[key] = int(value)
    return result


def _schema():
    out = dns.db("SELECT TABLE_NAME,ENGINE FROM information_schema.TABLES "
                 "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN "
                 "('domains','records','domainmetadata','cryptokeys')")
    engines = dict(line.split('\t') for line in out.splitlines())
    required = {'domains', 'records', 'domainmetadata'}
    if not required.issubset(engines) or any(v.lower() != 'innodb' for v in engines.values()):
        raise Blocked('No-mail apply requires the standard transactional InnoDB DNS tables')
    return 'cryptokeys' in engines


def _read_state(name):
    has_keys = _schema()
    zone_id = '(SELECT id FROM domains WHERE name=' + _sql_value('name', _hex(name)) + ')'
    sql = ('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ; '
           'START TRANSACTION WITH CONSISTENT SNAPSHOT; '
           "SELECT 'Z'," + _select_fields(ZONE_FIELDS) + ' FROM domains WHERE name=' +
           _sql_value('name', _hex(name)) + '; ' +
           "SELECT 'R'," + _select_fields(RECORD_FIELDS) + ' FROM records WHERE domain_id=' +
           zone_id + ' ORDER BY id; ' +
           "SELECT 'M'," + _select_fields(META_FIELDS) + ' FROM domainmetadata WHERE domain_id=' +
           zone_id + ' ORDER BY id; ' +
           ("SELECT 'K',COUNT(*) FROM cryptokeys WHERE domain_id=" + zone_id + '; ' if has_keys else
            "SELECT 'K',0; ") + 'COMMIT;')
    output = dns.db(sql)
    if len(output) > 2000000:
        raise Blocked('Zone is too large for reviewed no-mail changes')
    zones, records, metadata, key_counts = [], [], [], []
    for line in output.splitlines():
        values = line.split('\t')
        tag, values = values[0], values[1:]
        if tag == 'Z': zones.append(_parse(ZONE_FIELDS, values))
        elif tag == 'R': records.append(_parse(RECORD_FIELDS, values))
        elif tag == 'M': metadata.append(_parse(META_FIELDS, values))
        elif tag == 'K' and len(values) == 1: key_counts.append(int(values[0]))
        else: raise Blocked('Unsupported PowerDNS SQL result')
    if len(zones) != 1 or key_counts != [0] or len(records) > 1000:
        raise Blocked('Existing unique unsigned DNS zone required (maximum 1000 records)')
    if any(not isinstance(r['id'], int) or r['domain_id'] != zones[0]['id'] for r in records):
        raise Blocked('Invalid DNS record identity')
    return {'domain': name, 'zone': zones[0], 'records': records,
            'metadata': metadata, 'has_keys_table': has_keys, 'key_count': 0}


def _active(row):
    return not row.get('disabled') and bool(_text(row, 'type'))


def _payload(row):
    return dns.txt_bytes(_text(row, 'content'))


def _purpose(row, name):
    if not _active(row):
        return None
    owner, kind = dns.atom(_text(row, 'name')), _text(row, 'type').upper()
    if owner == name and kind == 'MX':
        return 'mx'
    if kind != 'TXT' or owner not in (name, '_dmarc.' + name):
        return None
    value = _payload(row)
    if owner == name and re.match(br'^v=spf1(?:[ \t]|$)', value, re.I):
        return 'spf'
    if owner == '_dmarc.' + name and re.match(br'^v=DMARC1(?:[ \t]*;|[ \t]*$)', value, re.I):
        return 'dmarc'
    return None


def _desired(name, zone_id, purpose, ttl=TTL):
    return dict(id=None, domain_id=zone_id, name=_hex('_dmarc.' + name if purpose == 'dmarc' else name),
                type=_hex('MX' if purpose == 'mx' else 'TXT'),
                content=_hex('.' if purpose == 'mx' else '"' + (SPF if purpose == 'spf' else DMARC) + '"'),
                ttl=ttl, prio=0, disabled=0, ordername=None, auth=1)


def _display(row):
    return {'content': (_payload(row).decode('ascii', 'backslashreplace') if _text(row, 'type').upper() == 'TXT'
                        else _text(row, 'content')),
            'ttl': row['ttl'], 'priority': row.get('prio') or 0}


def _equal_mail(left, right):
    kind = _text(right, 'type')
    content_equal = (_payload(left) == _payload(right) if kind == 'TXT' else
                     dns.atom(_text(left, 'content')) == dns.atom(_text(right, 'content')))
    return (content_equal and left['ttl'] == right['ttl'] and
            (left.get('prio') or 0) == (right.get('prio') or 0) and bool(left.get('auth')))


def _changes(state):
    changes = []
    for purpose in ('mx', 'spf', 'dmarc'):
        before = [r for r in state['records'] if _purpose(r, state['domain']) == purpose]
        owner = '_dmarc.' + state['domain'] if purpose == 'dmarc' else state['domain']
        kind = 'MX' if purpose == 'mx' else 'TXT'
        ttls = {r['ttl'] for r in state['records'] if _active(r) and
                dns.atom(_text(r, 'name')) == owner and _text(r, 'type').upper() == kind}
        if any(not isinstance(t, int) or not 0 <= t <= 2147483647 for t in ttls):
            raise Blocked('Invalid TTL in an affected DNS RRset')
        if kind == 'TXT' and len(ttls) > 1:
            raise Blocked('Mixed TTLs in the TXT RRset require review before no-mail changes')
        # SPF shares the apex TXT RRset with verification records. Preserve that
        # RRset's TTL rather than introducing conflicting TTLs for other TXT data.
        after = _desired(state['domain'], state['zone']['id'], purpose, min(ttls) if ttls else TTL)
        if len(before) == 1 and _equal_mail(before[0], after):
            continue
        changes.append({'owner': _text(after, 'name'), 'type': _text(after, 'type'),
                        'purpose': purpose, 'before': [_display(r) for r in before],
                        'after': [_display(after)], '_before': before, '_after': after})
    return changes


def _state_checks(state):
    name = state['domain']
    if _text(state['zone'], 'type').upper() not in ('NATIVE', 'MASTER', 'PRIMARY') or _text(state['zone'], 'master'):
        raise Blocked('No-mail changes require an existing local primary zone')
    live = [r for r in state['records'] if _active(r)]
    ns = {dns.atom(_text(r, 'content')) for r in live if _text(r, 'type').upper() == 'NS' and dns.atom(_text(r, 'name')) == name}
    if ns != dns.NS:
        raise Blocked('Local apex nameservers are not the AGFO authority pair')
    if any(_text(r, 'type').upper() in dns.DNSSEC for r in live) or any(
            _text(r, 'kind').upper() in ('PRESIGNED', 'NSEC3PARAM', 'SOA-EDIT', 'SOA-EDIT-API') for r in state['metadata']):
        raise Blocked('Signed zones or automatic SOA serial transforms require separate review')
    for row in live:
        owner, kind = dns.atom(_text(row, 'name')), _text(row, 'type').upper()
        if (kind == 'CNAME' and owner in (name, '_dmarc.' + name)) or (kind in ('NS', 'DNAME') and owner == '_dmarc.' + name):
            raise Blocked('Apex or DMARC alias/delegation conflicts with the no-mail profile')
    soas = [r for r in live if _text(r, 'type').upper() == 'SOA' and dns.atom(_text(r, 'name')) == name]
    if len(soas) != 1:
        raise Blocked('Exactly one active apex SOA is required')
    soa = dns.canonical('SOA', _text(soas[0], 'content')).split()
    if not 0 <= int(soa[2]) <= 4294967295:
        raise Blocked('Invalid SOA serial')
    return soas[0], int(soa[2])


def _resolve(name, kind):
    if not re.fullmatch(r'[a-z0-9_.-]+', name) or kind not in ('NS', 'A'):
        raise Blocked('Unsupported DNS lookup')
    out = dns.call(['dig', '+short', '+time=2', '+tries=1', name, kind], timeout=5)
    if kind == 'A':
        try: return sorted({str(ipaddress.IPv4Address(x)) for x in out.splitlines()})
        except ValueError: raise Blocked('Ambiguous nameserver address')
    return sorted({dns.atom(x) for x in out.splitlines() if re.fullmatch(r'[a-zA-Z0-9_.-]+', x)})


def _parent_query(ip, name, kind):
    ip = str(ipaddress.IPv4Address(ip))
    out = dns.call(['dig', '@' + ip, name, kind, '+norecurse', '+time=2', '+tries=1',
                    '+noall', '+comments', '+answer', '+authority'], timeout=5)
    flags, status = re.search(r'flags:([^;]*);', out), re.search(r'status: ([A-Z]+)', out)
    if not flags or not status or 'tc' in flags.group(1).split() or status.group(1) not in ('NOERROR', 'NXDOMAIN'):
        raise Blocked('Parent DNS delegation response unavailable')
    rows = []
    for line in out.splitlines():
        if not line.strip() or line.startswith(';'): continue
        fields = line.split(None, 4)
        if len(fields) != 5 or fields[2] != 'IN': raise Blocked('Unsupported parent DNS response')
        rows.append((dns.atom(fields[0]), fields[3].upper(), fields[4]))
    return set(flags.group(1).split()), rows


def _delegation(name):
    # A recursive NS answer alone can describe a stale local copy. Obtain the
    # actual referral from the closest public parent authority, and check DS there.
    labels = name.split('.')
    for offset in range(1, len(labels)):
        parent = '.'.join(labels[offset:])
        parents = _resolve(parent, 'NS')
        if not parents: continue
        for parent_ns in parents[:3]:
            for ip in _resolve(parent_ns, 'A')[:2]:
                try:
                    flags, referral = _parent_query(ip, name, 'NS')
                    targets = {dns.atom(v) for n, t, v in referral if n == name and t == 'NS'}
                    if 'aa' in flags:
                        raise Blocked('Parent answered the child zone directly; delegation cannot be verified')
                    if targets != dns.NS:
                        raise Blocked('Public parent delegation does not point to the AGFO authority pair')
                    ds_flags, ds = _parent_query(ip, name, 'DS')
                    if any(n == name and t == 'DS' for n, t, _ in ds):
                        raise Blocked('Public DS/DNSSEC delegation requires separate review')
                    if 'aa' not in ds_flags or not any(n == parent and t == 'SOA' for n, t, _ in ds):
                        raise Blocked('Absence of public DS could not be verified at the parent')
                    return {'parent': parent, 'nameservers': sorted(targets), 'dnssec': False}
                except Blocked as exc:
                    if str(exc).startswith(('command ', 'Parent DNS delegation response unavailable')):
                        continue
                    raise
        raise Blocked('Public parent authority could not be reached')
    raise Blocked('Public parent authority could not be identified')


def _configuration(name):
    try: cfg = json.loads((ROOT / 'config.json').read_text())
    except (OSError, ValueError): raise Blocked('Domain Manager configuration unavailable')
    excluded = set(dns.EXTERNAL_DNS) | set(cfg.get('external_dns', {})) | PROTECTED
    if name in excluded:
        raise Blocked('Protected domain or external DNS authority; no local DNS changes allowed')
    if cfg.get('role') != 'netcup':
        raise Blocked('No-mail DNS changes run on Netcup only')
    ns1, ns2 = _resolve('ns1.agfocert.net', 'A'), _resolve('ns2.agfocert.net', 'A')
    local = {a['local'] for i in json.loads(dns.call(['ip', '-j', '-4', 'addr'])) for a in i.get('addr_info', [])}
    if len(ns1) != 1 or len(ns2) != 1 or ns1[0] not in local or ns2[0] in local:
        raise Blocked('Netcup primary identity could not be verified')
    if cfg.get('peer') != ns2[0]:
        # Since 0.6.2 the peer is reached over Tailscale (name or 100.x address):
        # accept it only when that host proves it is the Hetzner secondary.
        try:
            peer = dns.ssh(cfg['peer'], cfg['key'], 'identity')
        except Exception:
            peer = {}
        if not isinstance(peer, dict) or peer.get('role') != 'hetzner':
            raise Blocked('Configured DNS peer differs from the public secondary')
    cfg = dict(cfg, primary_ip=ns1[0], secondary_ip=ns2[0])
    return cfg


def _wire_rows(state, owner, kind):
    rows = []
    for row in state['records']:
        if not _active(row) or dns.atom(_text(row, 'name')) != owner or _text(row, 'type').upper() != kind: continue
        content = dns.canonical(kind, _text(row, 'content'))
        if kind == 'MX': content = str(row.get('prio') or 0) + ' ' + content
        rows.append((owner, kind, content, row['ttl']))
    return set(rows)


def _verify_wire(state, ip):
    name = state['domain']
    for owner, kind in ((name, 'MX'), (name, 'TXT'), ('_dmarc.' + name, 'TXT'), (name, 'SOA')):
        status, rows = dns.wire_snapshot(ip, owner, kind)
        expected = _wire_rows(state, owner, kind)
        if (expected and status != 'NOERROR') or set(rows) != expected:
            return False
    return True


def _fingerprint(state):
    return hashlib.sha256(json.dumps(state, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


def _inspect(name):
    name = domain(name)
    cfg = _configuration(name)
    state = _read_state(name)
    _, serial = _state_checks(state)
    authority = _delegation(name)
    if not _verify_wire(state, cfg['primary_ip']):
        raise Blocked('Primary authoritative answers differ from stored records; refresh DNS first')
    return cfg, state, serial, authority


def preview(name):
    cfg, state, serial, authority = _inspect(name)
    changes = _changes(state)
    warnings = ['Bu profil alan adını e-posta kabul etmeyen ve yetkili göndericisi olmayan alan adı olarak ilan eder. Posta kutuları silinmez.']
    if any(c['purpose'] == 'mx' and any(dns.atom(r['content']) for r in c['before']) for c in changes):
        warnings.append('Mevcut MX kayıtları Null MX ile değiştirilecek; bu alan adında kullanılan e-posta varsa uygulamayın.')
    return {'domain': state['domain'], 'profile': 'no-mail', 'fingerprint': _fingerprint(state),
            'serial': serial, 'authority': authority, 'executable': True,
            'already_configured': not changes, 'warnings': warnings,
            'changes': [{k: v for k, v in c.items() if not k.startswith('_')} for c in changes]}


def _row_guard(row, fields):
    return '(' + ' AND '.join(('BINARY ' if key in TEXT_FIELDS else '') + '`' + key + '` <=> ' +
                             _sql_value(key, row[key]) for key in fields) + ')'


def _guard(state):
    zid = str(state['zone']['id'])
    parts = ['(SELECT COUNT(*) FROM domains WHERE ' + _row_guard(state['zone'], ZONE_FIELDS) + ')=1']
    for table, rows, fields in [('records', state['records'], RECORD_FIELDS), ('domainmetadata', state['metadata'], META_FIELDS)]:
        parts.append('(SELECT COUNT(*) FROM ' + table + ' WHERE domain_id=' + zid + ')=' + str(len(rows)))
        if rows:
            parts.append('(SELECT COUNT(*) FROM ' + table + ' WHERE domain_id=' + zid + ' AND (' +
                         ' OR '.join(_row_guard(row, fields) for row in rows) + '))=' + str(len(rows)))
    if state['has_keys_table']:
        parts.append('(SELECT COUNT(*) FROM cryptokeys WHERE domain_id=' + zid + ')=0')
    return ' AND '.join(parts)


def _transaction_sql(state, deletes, inserts, soa_content):
    zid = str(state['zone']['id'])
    soa_row, _ = _state_checks(state)
    sql = ['SET SESSION TRANSACTION ISOLATION LEVEL SERIALIZABLE',
           'SET SESSION innodb_lock_wait_timeout=5', 'START TRANSACTION',
           'SELECT id FROM domains WHERE id=' + zid + ' FOR UPDATE',
           'SELECT id FROM records WHERE domain_id=' + zid + ' FOR UPDATE',
           'SELECT id FROM domainmetadata WHERE domain_id=' + zid + ' FOR UPDATE']
    if state['has_keys_table']:
        sql.append('SELECT id FROM cryptokeys WHERE domain_id=' + zid + ' FOR UPDATE')
    sql.append('SET @agfo_mail_ok=(' + _guard(state) + ')')
    if deletes:
        sql.append('DELETE FROM records WHERE domain_id=' + zid + ' AND id IN (' +
                   ','.join(str(int(i)) for i in deletes) + ') AND @agfo_mail_ok=1')
    for index, row in enumerate(inserts):
        fields = RECORD_FIELDS if row['id'] is not None else RECORD_FIELDS[1:]
        sql.append('INSERT INTO records (' + ','.join('`' + key + '`' for key in fields) +
                   ') SELECT ' + ','.join(_sql_value(key, row[key]) for key in fields) + ' WHERE @agfo_mail_ok=1')
        sql.append('SET @agfo_mail_new' + str(index) + '=IF(@agfo_mail_ok=1,' +
                   (str(row['id']) if row['id'] is not None else 'LAST_INSERT_ID()') + ',0)')
    sql.append('UPDATE records SET content=' + _sql_value('content', _hex(soa_content)) +
               ' WHERE domain_id=' + zid + ' AND id=' + str(soa_row['id']) + ' AND @agfo_mail_ok=1')
    sql.append('COMMIT')
    pieces = ["'AGFO-MAIL-CAS'", '@agfo_mail_ok'] + ['@agfo_mail_new' + str(i) for i in range(len(inserts))]
    sql.append("SELECT CONCAT_WS(':'," + ','.join(pieces) + ')')
    return ';\n'.join(sql) + ';\n'


def _transaction(sql):
    # Do not use dns.db for writes: its authentication fallback retries commands.
    # A lost response after COMMIT must never cause the transaction to be replayed.
    args = ['mysql', '--no-defaults', '-uroot', '--batch', '--skip-column-names',
            '--raw', '--binary-mode', '--skip-reconnect', '--connect-timeout=5', 'cyberpanel']
    env = os.environ.copy()
    env.pop('MYSQL_PWD', None)
    try:
        dns.call(args, timeout=8, env=env, payload='SELECT 1;')
    except Blocked:
        password = Path('/etc/cyberpanel/mysqlPassword')
        if not password.is_file(): raise Blocked('CyberPanel DB credentials unavailable')
        env['MYSQL_PWD'] = password.read_text().splitlines()[0].strip()
        dns.call(args, timeout=8, env=env, payload='SELECT 1;')
    out = dns.call(args, timeout=40, env=env, payload=sql)
    markers = [line.split(':') for line in out.splitlines() if line.startswith('AGFO-MAIL-CAS:')]
    if len(markers) != 1 or markers[0][1] not in ('0', '1'):
        raise Blocked('No-mail transaction outcome could not be confirmed')
    return markers[0][1] == '1', [int(i) for i in markers[0][2:]]


def _after_state(before, deletes, inserts, ids, new_soa):
    if len(inserts) != len(ids) or any(i <= 0 for i in ids):
        raise Blocked('No-mail transaction record identities could not be confirmed')
    soa_row, _ = _state_checks(before)
    rows = [dict(r) for r in before['records'] if r['id'] not in deletes]
    for row in rows:
        if row['id'] == soa_row['id']: row['content'] = _hex(new_soa)
    rows.extend(dict(row, id=rid) for row, rid in zip(inserts, ids))
    return dict(before, records=sorted(rows, key=lambda r: r['id']))


def _new_soa(state, serial):
    row, _ = _state_checks(state)
    values = dns.canonical('SOA', _text(row, 'content')).split()
    values[2] = str((serial + 1) % 4294967296)
    return ' '.join(values)


def _backup(state, changes):
    folder = ROOT / 'mail-dns-backups'
    if folder.is_symlink(): raise Blocked('Unsafe DNS backup path')
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.stat().st_uid != os.geteuid() or folder.stat().st_mode & 0o077:
        raise Blocked('DNS backup directory must be private')
    filename = (datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') +
                '-' + state['domain'] + '-' + secrets.token_hex(6) + '.json')
    path = folder / filename
    payload = {'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
               'profile': 'no-mail', 'before': state, 'fingerprint': _fingerprint(state),
               'reviewed_changes': [{k: v for k, v in c.items() if not k.startswith('_')} for c in changes],
               'status': 'prepared'}
    dns.write_json(path, payload, 0o600)
    return path, payload


def _save_result(path, backup, result):
    try: dns.write_json(path, dict(backup, result=result), 0o600)
    except OSError:
        result.setdefault('warnings', []).append('DNS backup exists, but its result journal could not be updated.')
    return result


def apply(name, fingerprint, confirm):
    name = domain(name)
    if confirm != 'APPLY-NO-MAIL' or not isinstance(fingerprint, str) or not re.fullmatch(r'[0-9a-f]{64}', fingerprint):
        raise Blocked('Reviewed no-mail plan and explicit APPLY-NO-MAIL confirmation required')
    if ROOT.is_symlink() or not ROOT.is_dir(): raise Blocked('Domain Manager state directory unavailable')
    lockpath = ROOT / 'dns.lock'
    if lockpath.is_symlink(): raise Blocked('Unsafe DNS lock path')
    with lockpath.open('a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Blocked('DNS Sync or another DNS change is running; retry after it finishes')
        cfg, before, serial, authority = _inspect(name)
        if not secrets.compare_digest(_fingerprint(before), fingerprint):
            raise Blocked('DNS changed since review; generate and approve a new no-mail plan')
        changes = _changes(before)
        if not changes:
            try: secondary_ok = _verify_wire(before, cfg['secondary_ip'])
            except Blocked: secondary_ok = False
            return {'domain': name, 'ok': True, 'applied': False,
                    'status': 'already-configured' if secondary_ok else 'already-configured-pending-replication',
                    'verified': secondary_ok, 'primary_verified': True, 'secondary_verified': secondary_ok}
        deletes = {row['id'] for c in changes for row in c['_before']}
        inserts = [c['_after'] for c in changes]
        new_soa = _new_soa(before, serial)
        path, backup = _backup(before, changes)
        result = {'domain': name, 'backup': str(path), 'profile': 'no-mail', 'ok': False,
                  'applied': False, 'verified': False, 'authority': authority}
        try:
            changed, ids = _transaction(_transaction_sql(before, deletes, inserts, new_soa))
        except (Blocked, OSError, ValueError):
            result.update(status='apply-outcome-unknown', error='Transaction outcome uncertain; inspect current DNS and the backup before retrying', applied=None)
            return _save_result(path, backup, result)
        if not changed:
            result.update(status='stale-plan', error='DNS changed during approval; no records were written')
            return _save_result(path, backup, result)
        result.update(applied=True, serial=(serial + 1) % 4294967296)
        try:
            after = _after_state(before, deletes, inserts, ids, new_soa)
            if _fingerprint(_read_state(name)) != _fingerprint(after):
                raise Blocked('DNS changed immediately after application')
            dns.call(['pdns_control', 'purge', name + '$'])
            if not _verify_wire(after, cfg['primary_ip']):
                raise Blocked('Primary authoritative verification failed')
        except (Blocked, OSError, ValueError):
            # Only restore while the exact state produced by this transaction is
            # still present. An unrelated edit makes the rollback CAS refuse.
            rollback_outcome = None
            try:
                if 'after' not in locals(): raise Blocked('Applied record identities unknown')
                originals = [r for r in before['records'] if r['id'] in deletes]
                restored_soa = _new_soa(before, (serial + 1) % 4294967296)
                restored, restore_ids = _transaction(_transaction_sql(after, set(ids), originals, restored_soa))
                rollback_outcome = restored
                if not restored: raise Blocked('Concurrent DNS edit prevents automatic rollback')
                rollback_state = _after_state(after, set(ids), originals, restore_ids, restored_soa)
                result.update(applied=False, status='rolled-back', error='Primary verification failed; reviewed records restored with an advanced SOA serial')
                try:
                    dns.call(['pdns_control', 'purge', name + '$'])
                    result['rollback_verified'] = _verify_wire(rollback_state, cfg['primary_ip'])
                    if result['rollback_verified']:
                        dns.call(['pdns_control', 'notify', name])
                except Blocked: result['rollback_verified'] = False
            except (Blocked, OSError, ValueError):
                result.update(status='rollback-blocked', applied=True if rollback_outcome is False else None,
                              error='Primary verification failed; concurrent or uncertain state prevented automatic rollback; inspect the saved backup')
            return _save_result(path, backup, result)
        result.update(ok=True, primary_verified=True, secondary_verified=False,
                      status='applied-pending-replication')
        try:
            dns.call(['pdns_control', 'notify', name])
            current = dns.snapshot(name)
            if current['serial'] != result['serial']:
                result.update(ok=False, status='applied-needs-review', primary_verified=False,
                              error='Zone changed after application, before secondary verification')
                return _save_result(path, backup, result)
            dns.ssh(cfg['peer'], cfg['key'], 'peer-apply', name, dns.tail_ip(), current['serial'], current['digest'])
            if not _verify_wire(after, cfg['secondary_ip']):
                raise Blocked('Secondary verification pending')
            if not _verify_wire(after, cfg['primary_ip']):
                result.update(ok=False, status='applied-needs-review', primary_verified=False,
                              error='Primary DNS changed during secondary verification')
                return _save_result(path, backup, result)
            result.update(status='applied-and-verified', verified=True, secondary_verified=True)
        except (Blocked, OSError, ValueError, KeyError):
            result['warnings'] = ['Primary DNS was updated and verified; NS2/public verification is still pending. DNS Sync will retry.']
        return _save_result(path, backup, result)
