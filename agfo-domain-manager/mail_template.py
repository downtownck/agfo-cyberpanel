"""Reviewed, resumable mail provisioning. All mutations run under mail_jobs locks.

The queue owns authorization and persistence; this module owns scoped snapshots,
idempotent effects and verification. Native program output is never a public error.
"""
import base64
import copy
import datetime
import email.parser
import email.policy
import email.utils
import grp
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import subprocess
import tempfile
import time

import dns_sync
import mail_config
from domain_manager import domain

ROOT = Path('/var/lib/agfo/domain-manager')
STEPS = ('preflight', 'dkim_key', 'signer_tables', 'dns_records', 'mail_account',
         'signer_recheck', 'propagation', 'local_signature', 'result')
STEP_LABELS = dict(zip(STEPS, ('Ön kontrol', 'DKIM anahtarı', 'İmzalayıcı tabloları',
                              'DNS kayıtları', 'Mail hesabı', 'Yeniden imza kontrolü',
                              'Yayılım kontrolü', 'Yerel imza denemesi', 'Sonuç')))
SELECTOR = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,62}')
LOCALPART = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}')
JOB_ID = re.compile(r'[0-9a-f]{16}')
RETAIN_SECONDS = 7 * 86400
PROPAGATION_SECONDS = 60
DELIVERY_SECONDS = 60
# Public resolver endpoints explicitly required by the mail verification contract.
PUBLIC_RESOLVERS = ('8.8.8.8', '1.1.1.1')
READY_NOTE = ('Hazır. İlk günlerde Gmail spama atabilir; alan adının itibarı oturana '
              'kadar Postmaster Tools ile izleyin')


class MailError(RuntimeError):
    """A bounded, user-safe explanation of a failed operation."""


def command(argv, timeout=20, input_text=None):
    try:
        result = subprocess.run(argv, input=input_text, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, shell=False, timeout=timeout,
                                check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise MailError('Komut çalıştırılamadı veya süre doldu: ' + Path(argv[0]).name)
    if result.returncode:
        raise MailError('Komut başarısız: ' + Path(argv[0]).name +
                        ' (çıkış ' + str(result.returncode) + ')')
    if len(result.stdout) > 4194304:
        raise MailError('Komut yanıtı izin verilen boyutu aşıyor')
    return result.stdout


def _root(root):
    return ROOT if root is None else Path(root)


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode('utf-8')).hexdigest()


def _safe_path(path, optional=False, directory=False):
    path = Path(path)
    if not path.is_absolute():
        raise MailError('Mutlak dosya yolu gerekli')
    for parent in [path] + list(path.parents):
        if parent.is_symlink():
            raise MailError('Sembolik bağlantı üzerinden mail dosyası işlenemez')
    if optional and not path.exists():
        return path
    info = path.lstat()
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise MailError('Mail dosyası türü doğrulanamadı')
    if not directory and info.st_nlink != 1:
        raise MailError('Birden fazla bağlantısı olan mail dosyası işlenemez')
    if info.st_mode & 0o022:
        raise MailError('Mail dosyası başkaları tarafından yazılabilir')
    if path.parent.stat().st_mode & 0o022 and not path.parent.stat().st_mode & stat.S_ISVTX:
        raise MailError('Mail dosyasının dizini başkaları tarafından yazılabilir')
    return path


def _read_text(path, optional=True):
    path = _safe_path(path, optional=optional)
    if not path.exists():
        return ''
    if path.stat().st_size > 2097152:
        raise MailError('Mail dosyası izin verilen boyutu aşıyor')
    return path.read_text(encoding='utf-8')


def _private_directory(path):
    path = _safe_path(path, optional=True, directory=True)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise MailError('Özel mail dizininin izinleri doğrulanamadı')
    return path


def _atomic_text(path, text, mode=0o600, owner=None):
    path = _safe_path(path, optional=True)
    _safe_path(path.parent, directory=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.agfo-mail-', dir=str(path.parent))
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            os.fchmod(handle.fileno(), mode)
            if owner is not None:
                os.fchown(handle.fileno(), owner[0], owner[1])
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, str(path))
        directory = os.open(str(path.parent), os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _write_json(path, value):
    _private_directory(Path(path).parent)
    _atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def _checkpoint(state, checkpoint):
    if checkpoint is not None:
        checkpoint(state)


def _read_json(path, default=None):
    text = _read_text(path)
    if not text:
        return default
    value = json.loads(text)
    if not isinstance(value, dict):
        raise MailError('Mail durum dosyası biçimi geçersiz')
    return value


def read_registry(name=None, root=None):
    folder = _root(root) / 'mail-domains'
    if name is not None:
        return _read_json(folder / (domain(name) + '.json'), {})
    if not folder.exists():
        return []
    _safe_path(folder, directory=True)
    result = []
    for path in sorted(folder.glob('*.json')):
        value = _read_json(path, {})
        if value and value.get('domain') == domain(path.stem):
            result.append(value)
    return result


def write_registry(record, root=None):
    name = domain(record['domain'])
    _write_json(_root(root) / 'mail-domains' / (name + '.json'), record)


def _json_output(output):
    # CyberPanel listEmailsJson double-encodes its JSON array on older installs.
    candidates = [output.strip()] + list(reversed(output.splitlines()))
    for candidate in candidates:
        try:
            result = json.loads(candidate)
            if isinstance(result, str):
                result = json.loads(result)
        except (ValueError, TypeError):
            continue
        if isinstance(result, (list, dict)):
            return result
    raise MailError('CyberPanel geçerli JSON yanıtı döndürmedi')


def cyberpanel_result(output):
    value = _json_output(output)
    if not isinstance(value, dict):
        raise MailError('CyberPanel hesap sonucu doğrulanamadı')
    success = value.get('success', value.get('status', value.get('createEmailStatus')))
    error = value.get('errorMessage', value.get('error_message'))
    if str(success).lower() not in ('1', 'true') or error not in (None, '', 'None'):
        raise MailError('CyberPanel hesap oluşturmayı reddetti; errorMessage hata bildiriyor')
    return True


def _mailbox_inventory(name):
    try:
        value = _json_output(command(['cyberpanel', 'listEmailsJson', '--domainName', name], 30))
        if not isinstance(value, list) or any(not isinstance(row, dict) or not isinstance(row.get('email'), str)
                                              or not row['email'].lower().endswith('@' + name) for row in value):
            raise MailError('CyberPanel mail hesabı listesi doğrulanamadı')
        return {'domain_exists': True, 'accounts': sorted({row['email'].lower() for row in value})}
    except MailError:
        # Older CLI versions print 0 for a registered website with no mail-domain
        # row yet. Prove absence in CyberPanel's documented tables rather than
        # interpreting an arbitrary CLI failure as an empty mailbox inventory.
        try:
            output = dns_sync.db("SELECT d.domain,HEX(e.email) FROM e_domains d LEFT JOIN e_users e "
                                 "ON e.emailOwner_id=d.domain WHERE d.domain='" + name + "'")
            accounts, found = [], False
            for line in output.splitlines():
                fields = line.split('\t')
                if len(fields) != 2 or fields[0] != name:
                    raise ValueError('unexpected mail inventory')
                found = True
                if fields[1] not in ('', 'NULL'):
                    address = bytes.fromhex(fields[1]).decode('utf-8').lower()
                    if not address.endswith('@' + name):
                        raise ValueError('unexpected mail owner')
                    accounts.append(address)
            return {'domain_exists': found, 'accounts': sorted(set(accounts))}
        except (dns_sync.Blocked, ValueError, UnicodeError):
            raise MailError('CyberPanel mail hesabı envanteri okunamadı; hesap oluşturulmadı')


def mailbox_list(name):
    return _mailbox_inventory(domain(name))['accounts']


def cyberpanel_domain(name):
    """Read registered domains, not public_html; never create a website for mail."""
    registered = False
    try:
        rows = _json_output(command(['cyberpanel', 'listWebsitesJson'], 30))
        registered = isinstance(rows, list) and any(isinstance(row, dict) and
                      str(row.get('domain', '')).lower().rstrip('.') == name for row in rows)
    except MailError:
        pass
    try:
        inventory = _mailbox_inventory(name)
        if inventory['domain_exists'] or registered:
            return {'registered': True, 'accounts': inventory['accounts']}
    except MailError:
        pass
    if not registered:
        # ChildDomains may have no website of their own. Fixed table name and a
        # domain validated by domain() keep this read-only query non-arbitrary.
        try:
            if dns_sync.db("SHOW TABLES LIKE 'websiteFunctions_childdomains'"):
                registered = dns_sync.db("SELECT COUNT(*) FROM websiteFunctions_childdomains "
                                         "WHERE domain='" + name + "'").strip() == '1'
        except (dns_sync.Blocked, ValueError):
            pass
    return {'registered': registered, 'accounts': []}


def account_address(value, name, required=True):
    value = str(value or '').strip()
    if not value and not required:
        return ''
    if '@' in value:
        local, owner = value.rsplit('@', 1)
        if domain(owner) != name:
            raise MailError('İlk hesap seçilen alan adına ait olmalı')
    else:
        local = value
    if not LOCALPART.fullmatch(local) or '..' in local or local.endswith('.'):
        raise MailError('İlk hesap adı geçersiz')
    return local.lower() + '@' + name


def _dns_server(value):
    value = str(value or '').strip().rstrip('.')
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return domain(value)


def query(name, kind, server, deadline=None):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', name) or kind not in ('TXT', 'MX', 'A', 'SOA', 'NS', 'PTR'):
        raise MailError('DNS sorgusu geçersiz')
    timeout = 6
    if deadline is not None:
        timeout = min(timeout, deadline - time.monotonic())
        if timeout <= 0:
            raise MailError('DNS doğrulama süresi doldu')
    result = command(['dig', '+short', '+time=2', '+tries=1', '@' + _dns_server(server), name, kind], timeout)
    # A successful dig process may still report SERVFAIL or a timeout. These are
    # never equal to an empty authoritative RRset in write decisions.
    if any(line.startswith(';;') for line in result.splitlines()):
        raise MailError('DNS sunucusundan geçerli yanıt alınamadı')
    return [line.strip() for line in result.splitlines() if line.strip()]


def _txt(value):
    try:
        return dns_sync.txt_bytes(value).decode('utf-8')
    except (dns_sync.Blocked, UnicodeError):
        raise MailError('TXT kaydının içeriği çözümlenemedi')


def txt_chunks(text, size=240):
    """Encode one TXT RR without splitting an UTF-8 sequence or exceeding255 octets."""
    parts, current = [], ''
    for char in text:
        if len((current + char).encode('utf-8')) > size:
            parts.append(current)
            current = ''
        current += char
    parts.append(current)
    return ' '.join('"' + part.replace('\\', '\\\\').replace('"', '\\"') + '"' for part in parts)


def dkim_value(public_key):
    if not re.fullmatch(r'[A-Za-z0-9+/]+={0,2}', public_key):
        raise MailError('DKIM açık anahtarı geçersiz')
    return '"v=DKIM1; k=rsa; " ' + txt_chunks('p=' + public_key)


def public_key_from_txt(text):
    quoted = re.findall(r'"(?:[^"\\]|\\.)*"', text, re.S)
    logical = _txt(' '.join(quoted)) if quoted else text.strip()
    match = re.search(r'(?:^|;)\s*p\s*=\s*([A-Za-z0-9+/=\s]+)', logical)
    if not match:
        raise MailError('DKIM TXT açık anahtarı bulunamadı')
    key = re.sub(r'\s+', '', match.group(1))
    try:
        decoded = base64.b64decode(key, validate=True)
    except (ValueError, TypeError):
        raise MailError('DKIM açık anahtar kodlaması geçersiz')
    if len(decoded) < 128:
        raise MailError('DKIM açık anahtar uzunluğu geçersiz')
    return key


def public_key_from_private(path):
    path = _safe_path(path)
    output = command(['openssl', 'pkey', '-in', str(path), '-pubout'], 10)
    lines = output.strip().splitlines()
    if not lines or lines[0] != '-----BEGIN PUBLIC KEY-----' or lines[-1] != '-----END PUBLIC KEY-----':
        raise MailError('Özel anahtardan açık anahtar doğrulanamadı')
    return public_key_from_txt('v=DKIM1; k=rsa; p=' + ''.join(lines[1:-1]))


def _key_paths(settings, name, selector):
    if not SELECTOR.fullmatch(str(selector)):
        raise MailError('DKIM seçicisi geçersiz')
    folder = Path(settings['key_root']) / domain(name)
    _safe_path(folder, optional=True, directory=True)
    return folder, folder / (selector + '.private'), folder / (selector + '.txt')


def _plan_key_paths(plan):
    folder, private, public = _key_paths(plan['settings'], plan['domain'], plan['selector'])
    prior = plan['snapshot']['registry'] or plan['snapshot']['signer']
    if prior.get('selector') == plan['selector'] and prior.get('key_path'):
        existing = Path(prior['key_path'])
        try:
            existing.relative_to(Path(plan['settings']['key_root']))
        except ValueError:
            raise MailError('Mevcut anahtar yolu yönetilen anahtar dizini dışında; yalnızca denetlenebilir')
        if existing.name != plan['selector'] + '.private':
            raise MailError('Mevcut anahtar dosyası adlandırması ayrıca incelenmeli')
        private, public, folder = existing, existing.with_suffix('.txt'), existing.parent
        _safe_path(folder, optional=True, directory=True)
    return folder, private, public


def _owned_lines(text, name, signing=False):
    lines = []
    for line in text.splitlines():
        content = line.strip()
        if not content or content.startswith('#'):
            continue
        fields = content.split()
        if signing:
            owner = fields[0].rsplit('@', 1)[-1].lower().rstrip('.')
            owned = '@' in fields[0] and owner == name
        else:
            owned = (len(fields) >= 2 and fields[1].split(':', 1)[0].lower().rstrip('.') == name)
            owned = owned or (fields[0].lower().endswith('._domainkey.' + name) and
                              SELECTOR.fullmatch(fields[0][:-len('._domainkey.' + name)]) is not None)
        if owned:
            lines.append(line)
    return lines


def signer_info(name, settings):
    keytext = _read_text(settings['keytable'])
    signingtext = _read_text(settings['signingtable'])
    keys = _owned_lines(keytext, name)
    signings = _owned_lines(signingtext, name, True)
    result = {'key_lines': keys, 'signing_lines': signings, 'selector': '', 'key_path': ''}
    if len(keys) == 1 and len(signings) == 1:
        fields = keys[0].split()
        value = fields[1].split(':', 2) if len(fields) == 2 else []
        signing_fields = signings[0].split()
        if len(value) == 3 and value[0] == name and SELECTOR.fullmatch(value[1]) and len(signing_fields) == 2:
            expected = value[1] + '._domainkey.' + name
            if fields[0] == expected and signing_fields[0] == '*@' + name and signing_fields[1] == expected:
                result.update(selector=value[1], key_path=value[2])
    return result


def parse_zone(output, name):
    rows = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith((';', '#', '$')):
            continue
        match = re.fullmatch(r'(\S+)\s+(\d+)\s+(?:IN\s+)?([A-Za-z]+)\s+(.+)', line)
        if not match:
            raise MailError('Yerel DNS bölgesi biçimi doğrulanamadı')
        owner, ttl, kind, content = match.groups()
        owner = owner.lower().rstrip('.')
        if owner == '@':
            owner = name
        if owner != name and not owner.endswith('.' + name):
            raise MailError('DNS bölgesinde alan adı dışı kayıt bulundu')
        rows.append({'owner': owner, 'type': kind.upper(), 'ttl': int(ttl), 'content': content.strip()})
    if not any(row['owner'] == name and row['type'] == 'SOA' for row in rows):
        raise MailError('Yerel DNS bölgesinde SOA bulunamadı')
    return rows


def zone_state(name, settings):
    external = settings.get('external_domains', {})
    if settings.get('dns_mode') == 'external' or any(name == item or name.endswith('.' + item) for item in external):
        return {'mode': 'external', 'zone': name, 'kind': '', 'records': [], 'metadata': {}, 'reason': 'Harici DNS'}
    try:
        zones = dns_sync.zones()
    except (dns_sync.Blocked, OSError, ValueError):
        zones = {}
    candidates = [item for item in zones if name == item or name.endswith('.' + item)]
    zone_name = max(candidates, key=len) if candidates else name
    zone = zones.get(zone_name)
    if not zone:
        return {'mode': 'external', 'zone': name, 'kind': '', 'records': [], 'metadata': {}, 'reason': 'Yerel bölge yok'}
    kind = str(zone.get('kind', '')).upper()
    if kind not in ('NATIVE', 'MASTER', 'PRIMARY') or zone.get('master'):
        return {'mode': 'external', 'zone': zone_name, 'kind': kind, 'records': [], 'metadata': {},
                'reason': 'İkincil bölge; kayıtları birincil sunucuda uygulayın'}
    rows = parse_zone(command(['pdnsutil', 'list-zone', zone_name]), zone_name)
    if any(row['type'] in dns_sync.DNSSEC for row in rows):
        raise MailError('İmzalı DNS bölgesinin mail değişikliği ayrıca incelenmeli')
    # Reject a stale local copy whose public delegation points elsewhere.
    local_ns = sorted(row['content'].lower().rstrip('.') for row in rows if row['owner'] == zone_name and row['type'] == 'NS')
    try:
        public_ns = sorted(value.lower().rstrip('.') for value in query(zone_name, 'NS', PUBLIC_RESOLVERS[0]))
    except MailError:
        raise MailError('Genel DNS yetkisi doğrulanamadı; kayıt yazılmadı')
    if public_ns and local_ns and public_ns != local_ns:
        return {'mode': 'external', 'zone': zone_name, 'kind': kind, 'records': [], 'metadata': {},
                'reason': 'Genel DNS yerel bölgeden farklı'}
    if not public_ns or not local_ns:
        raise MailError('Alan adının DNS yetkisi doğrulanamadı')
    # A delegated child must never be written into its stale parent copy.
    child_delegations = [row['owner'] for row in rows if row['type'] == 'NS' and row['owner'] != zone_name
                         and (name == row['owner'] or name.endswith('.' + row['owner']))]
    if child_delegations:
        return {'mode': 'external', 'zone': name, 'kind': kind, 'records': [], 'metadata': {},
                'reason': 'Alt alan adı farklı DNS yetkisine devredilmiş'}
    if zone_name != name and query(name, 'NS', PUBLIC_RESOLVERS[0]):
        return {'mode': 'external', 'zone': name, 'kind': kind, 'records': [], 'metadata': {},
                'reason': 'Alt alan adının genel DNS yetkisi ayrıca doğrulanmalı'}
    snapshot = dns_sync.snapshot(zone_name)
    if snapshot.get('signed'):
        raise MailError('İmzalı DNS bölgesinin mail değişikliği ayrıca incelenmeli')
    return {'mode': 'local-primary', 'zone': zone_name, 'kind': kind, 'records': rows,
            'metadata': snapshot.get('meta', {}), 'reason': ''}


def _rrset(rows, owner, kind):
    return sorted((dict(row) for row in rows if row['owner'] == owner and row['type'] == kind),
                  key=lambda row: (row['content'], row['ttl']))


def _same_rrset(left, right):
    def normalized(rows):
        return sorted((row['owner'], row['type'], row['ttl'],
                       _txt(row['content']) if row['type'] == 'TXT' else row['content'].rstrip('.'))
                      for row in rows)
    return normalized(left) == normalized(right)


def _external_authority(name):
    """Find the actual external authority, including a nondelegated child."""
    parts = name.split('.')
    for index in range(len(parts) - 1):
        owner = '.'.join(parts[index:])
        try:
            values = query(owner, 'NS', PUBLIC_RESOLVERS[0])
            servers = sorted({domain(value) for value in values})
        except (MailError, ValueError):
            continue
        if servers:
            return {'zone': owner, 'servers': servers[:2]}
    return {'zone': name, 'servers': []}


def _snapshot(name, settings, root):
    registered = cyberpanel_domain(name)
    zone = zone_state(name, settings)
    if zone['mode'] == 'external':
        authority = _external_authority(name)
        zone['zone'] = authority['zone']
        zone['authority'] = authority['servers']
    return {'cyberpanel': registered, 'zone': zone,
            'signer': signer_info(name, settings), 'registry': read_registry(name, root),
            'settings': settings}


def _fingerprint_snapshot(snapshot, name, settings):
    """Scope stale-plan detection to the mail diff, not sibling domains' SOA.

    A preceding queued domain may have promoted the same parent zone and added
    the same notification target. Those are already-approved, monotone effects.
    Original complete snapshots are retained separately for guarded rollback.
    """
    value = copy.deepcopy(snapshot)
    zone = value['zone']
    zone_name = zone.get('zone', name)
    owners = {name, '_dmarc.' + name}
    mail_host = str(settings.get('mail_host', '')).rstrip('.')
    if mail_host == name or mail_host.endswith('.' + name):
        owners.add(mail_host)
    zone['records'] = [row for row in zone['records']
                       if (row['owner'] in owners and row['type'] in ('TXT', 'MX', 'A', 'CNAME', 'DNAME'))
                       or row['owner'].endswith('._domainkey.' + name)
                       or (row['owner'] == zone_name and row['type'] == 'NS')]
    zone['records'].sort(key=lambda row: (row['owner'], row['type'], row['ttl'], row['content']))
    if zone['kind'] in ('NATIVE', 'MASTER', 'PRIMARY'):
        zone['kind'] = 'primary-capable'
    metadata = zone.get('metadata', {})
    notify = [item for item in metadata.get('ALSO-NOTIFY', []) if item not in settings.get('notify_targets', [])]
    metadata.pop('ALSO-NOTIFY', None)
    if notify:
        metadata['ALSO-NOTIFY'] = sorted(notify)
    return value


def _next_selector(occupied, year):
    base = 's' + str(year)
    if base not in occupied:
        return base
    # The first replacement in a year is b; then c..z, ba, bb, etc.
    for number in range(1, 10000):
        value, suffix = number, ''
        while value:
            suffix = chr(ord('a') + value % 26) + suffix
            value //= 26
        candidate = base + suffix
        if candidate not in occupied:
            return candidate
    raise MailError('Boş DKIM seçicisi bulunamadı')


def _select_selector(name, operation, snapshot, settings):
    registry = snapshot['registry']
    existing = registry.get('selector') or snapshot['signer'].get('selector')
    if operation != 'rotate' and existing:
        folder, private, public = _key_paths(settings, name, existing)
        previous = registry if registry.get('selector') == existing else snapshot['signer']
        if previous.get('key_path'):
            private = Path(previous['key_path'])
        if private.exists():
            return existing
        if operation == 'reapply':
            raise MailError('Mevcut özel anahtar yok; yeniden uygulama yeni anahtar üretmez')
    if operation == 'reapply':
        raise MailError('Yeniden uygulamak için kayıtlı bir DKIM anahtarı gerekli')
    folder = Path(settings['key_root']) / name
    occupied = set()
    if folder.exists():
        _safe_path(folder, directory=True)
        occupied.update(path.stem for path in folder.glob('*.private'))
        occupied.update(path.stem for path in folder.glob('*.txt'))
    for row in snapshot['zone']['records']:
        suffix = '._domainkey.' + name
        if row['owner'].endswith(suffix):
            occupied.add(row['owner'][:-len(suffix)])
    if existing:
        occupied.add(existing)
    year = datetime.datetime.now(datetime.timezone.utc).year
    for unused in range(30):
        candidate = _next_selector(occupied, year)
        if query(candidate + '._domainkey.' + name, 'TXT', PUBLIC_RESOLVERS[0]):
            occupied.add(candidate)
        else:
            return candidate
    raise MailError('DKIM seçicileri DNS üzerinde çakışıyor')


def _records(name, selector, public_key, template, settings):
    ttl = int(template.get('ttl', 3600))
    values = {'domain': name, 'mail_host': settings['mail_host'], 'server_ipv4': settings['server_ipv4']}
    rows = []
    for mx in template.get('mx', []):
        target = str(mx['target']).format(**values)
        owner = name if mx.get('host') == '@' else str(mx.get('host', name)).format(**values).rstrip('.')
        rows.append({'owner': owner, 'type': 'MX', 'ttl': ttl,
                     'content': str(int(mx.get('prio', 10))) + ' ' + target})
    for key, owner in (('spf', name), ('dmarc', '_dmarc.' + name)):
        rows.append({'owner': owner, 'type': 'TXT', 'ttl': ttl,
                     'content': txt_chunks(str(template[key]).format(**values))})
    if selector and public_key:
        rows.append({'owner': selector + '._domainkey.' + name, 'type': 'TXT',
                     'ttl': int(template.get('dkim', {}).get('ttl', 3600)),
                     'content': dkim_value(public_key)})
    host = settings.get('mail_host', '').rstrip('.')
    if template['id'] == 'self-hosted' and (host == name or host.endswith('.' + name)):
        rows.append({'owner': host, 'type': 'A', 'ttl': ttl, 'content': settings['server_ipv4']})
    return rows


def preview(data, root=None):
    if not isinstance(data, dict):
        raise MailError('Mail isteği nesne olmalı')
    name = domain(str(data.get('domain', '')))
    profile = str(data.get('profile', 'self-hosted'))
    operation = str(data.get('operation', 'apply'))
    if profile not in ('self-hosted', 'none') or operation not in ('apply', 'reapply', 'rotate'):
        raise MailError('Mail profili veya işlem geçersiz')
    if profile == 'none' and operation == 'rotate':
        raise MailError('Mail yok profilinde anahtar yenilenmez')
    settings = mail_config.settings(root=root)
    if name in settings.get('pending_domains', []):
        raise MailError('Bu alan adı kullanıcı kararını bekliyor; değişiklik yapılmadı')
    if profile == 'none':
        protected = {'agfo.app', 'agfocert.net', 'ns1.agfocert.net', 'ns2.agfocert.net',
                     str(settings.get('mail_host', '')).rstrip('.'),
                     str(settings.get('server_domain', '')).rstrip('.')}
        if name in protected:
            raise MailError('Sunucu kimliği alan adında Mail yok profili uygulanamaz')
    if profile == 'self-hosted':
        try:
            address = ipaddress.IPv4Address(settings.get('server_ipv4', ''))
            if address.is_unspecified or address.is_multicast or address.is_loopback:
                raise ValueError('not a mail source')
            domain(str(settings.get('mail_host', '')))
        except (ValueError, TypeError):
            raise MailError('Sunucunun genel IPv4 ve mail sunucusu adı ayarlarda doğrulanmalı')
    template = mail_config.template(profile, root=root)
    snapshot = _snapshot(name, settings, root)
    account = account_address(data.get('account') or snapshot['registry'].get('account'), name,
                              required=profile == 'self-hosted')
    if not snapshot['cyberpanel']['registered'] and profile == 'self-hosted':
        raise MailError('Alan adı CyberPanel kayıtlarında bulunamadı; mail için site oluşturulmadı')
    if profile == 'self-hosted' and not settings.get('dkim_supported'):
        raise MailError('Bu sunucunun OpenDKIM imzalayıcı yapısı doğrulanamadı')
    selector = _select_selector(name, operation, snapshot, settings) if profile == 'self-hosted' else ''
    public_key = ''
    if selector:
        unused, private, unused_public = _key_paths(settings, name, selector)
        previous = snapshot['registry'] or snapshot['signer']
        if previous.get('selector') == selector and previous.get('key_path'):
            private = Path(previous['key_path'])
        if private.exists():
            public_key = public_key_from_private(private)
    records = _records(name, selector, public_key, template, settings)
    authority = snapshot['zone'].get('authority', [])
    verification_servers = (authority if snapshot['zone']['mode'] == 'external' else
                            [settings.get('primary_ns'), settings.get('secondary_ns')])
    verification_servers = (list(verification_servers) + [None, None])[:2]
    plan = {'domain': name, 'account': account, 'profile': profile, 'operation': operation,
            'selector': selector, 'settings': settings, 'template': template,
            'existing_public_key': public_key,
            'dns_mode': snapshot['zone']['mode'], 'snapshot': snapshot,
            'dns_zone': snapshot['zone']['zone'],
            'verification_servers': verification_servers,
            'steps': [{'id': step, 'label': STEP_LABELS[step]} for step in STEPS],
            'records': records, 'external_records': records if snapshot['zone']['mode'] == 'external' else [],
            'warnings': [], 'executable': True}
    if snapshot['zone']['reason']:
        plan['warnings'].append(snapshot['zone']['reason'])
    if profile == 'self-hosted' and not public_key:
        plan['warnings'].append('DKIM kaydı anahtar adımında tamamlanır')
    if selector == 'default':
        plan['warnings'].append('Mevcut default seçicisi korunur; değiştirmek için Anahtarı yenile')
    # Fingerprint includes template and selected key identity, not creation time.
    plan['fingerprint'] = _hash({'request': {key: plan[key] for key in ('domain', 'account', 'profile', 'operation', 'selector')},
                                 'snapshot': _fingerprint_snapshot(snapshot, name, settings),
                                 'template': template, 'public_key': public_key})
    return plan


def preview_primary_dns(remote_plan, root=None):
    """Plan Netcup DNS for a verified Hetzner signer without local mail setup.

    Only public mail settings cross this boundary. The authoritative snapshot,
    notification targets and DNS ownership are always read on Netcup.
    """
    if not isinstance(remote_plan, dict):
        raise MailError('Uzak mail planı geçersiz')
    name = domain(str(remote_plan.get('domain', '')))
    profile = remote_plan.get('profile', 'self-hosted')
    operation = remote_plan.get('operation', 'apply')
    selector = str(remote_plan.get('selector', ''))
    source = remote_plan.get('settings', {})
    if (profile not in ('self-hosted', 'none') or operation not in ('apply', 'reapply', 'rotate')
            or not isinstance(source, dict) or source.get('role') != 'hetzner'
            or (profile == 'self-hosted' and not SELECTOR.fullmatch(selector))
            or (profile == 'none' and (selector or operation == 'rotate'))):
        raise MailError('Uzak mail planının alanları doğrulanamadı')
    settings = mail_config.settings(root=root)
    if settings.get('role') != 'netcup':
        raise MailError('Birincil DNS işlemi yalnız Netcup üzerinde çalışır')
    if name in settings.get('pending_domains', []):
        raise MailError('Bu alan adı kullanıcı kararını bekliyor; DNS yazılmadı')
    if profile == 'none' and name in {
            'agfo.app', 'agfocert.net', 'ns1.agfocert.net', 'ns2.agfocert.net',
            str(settings.get('mail_host', '')).rstrip('.'), str(source.get('mail_host', '')).rstrip('.'),
            str(settings.get('server_domain', '')).rstrip('.')}:
        raise MailError('Sunucu kimliği alan adında Mail yok profili uygulanamaz')
    source_settings = {key: source.get(key, '') for key in ('role', 'server_ipv4', 'mail_host')}
    if profile == 'self-hosted':
        try:
            address = ipaddress.IPv4Address(source_settings['server_ipv4'])
            if address.is_unspecified or address.is_multicast or address.is_loopback:
                raise ValueError('invalid source')
            source_settings['server_ipv4'] = str(address)
            source_settings['mail_host'] = domain(source_settings['mail_host'])
        except (ValueError, TypeError):
            raise MailError('Hetzner mail adresi veya sunucu adı doğrulanamadı')
    settings = copy.deepcopy(settings)
    settings.update({key: source_settings[key] for key in ('server_ipv4', 'mail_host')})
    template = copy.deepcopy(remote_plan.get('template', {}))
    if (not isinstance(template, dict) or template.get('id') != profile
            or type(template.get('ttl')) is not int or not 60 <= template['ttl'] <= 86400
            or not isinstance(template.get('mx'), list) or len(template['mx']) != 1
            or not isinstance(template.get('spf'), str) or not template['spf'].startswith('v=spf1 ')
            or not isinstance(template.get('dmarc'), str) or not template['dmarc'].startswith('v=DMARC1;')):
        raise MailError('Uzak mail şablonu doğrulanamadı')
    public_key = str(remote_plan.get('existing_public_key') or '')
    if public_key and public_key_from_txt(dkim_value(public_key)) != public_key:
        raise MailError('Uzak DKIM açık anahtarı doğrulanamadı')
    try:
        records = _records(name, selector, public_key, template, settings)
    except (KeyError, ValueError, TypeError):
        raise MailError('Uzak mail kayıt listesi doğrulanamadı')
    if any(row['owner'] != name and not row['owner'].endswith('.' + name) for row in records):
        raise MailError('Mail kaydı onaylanan alan adının dışında')
    zone = zone_state(name, settings)
    if zone['mode'] == 'external':
        authority = _external_authority(name)
        zone.update(zone=authority['zone'], authority=authority['servers'])
        servers = authority['servers']
    else:
        servers = [settings.get('primary_ns'), settings.get('secondary_ns')]
    source_plan = {'domain': name, 'profile': profile, 'operation': operation,
                   'selector': selector, 'settings': source_settings, 'template': template,
                   'existing_public_key': public_key}
    plan = {'kind': 'primary-mail-dns', 'domain': name, 'profile': profile,
            'operation': operation, 'selector': selector, 'template': template,
            'source_settings': source_settings, 'source_plan': source_plan,
            'existing_public_key': public_key, 'settings': settings, 'snapshot': {'zone': zone},
            'dns_mode': zone['mode'], 'dns_zone': zone['zone'],
            'verification_servers': (list(servers) + [None, None])[:2],
            'records': records, 'external_records': records if zone['mode'] == 'external' else [],
            'warnings': [zone['reason']] if zone.get('reason') else []}
    plan['fingerprint'] = _hash({'request': source_plan, 'settings': settings,
                                 'snapshot': _fingerprint_snapshot(plan['snapshot'], name, settings)})
    return plan


def validate_primary_dns(plan, root=None):
    if not isinstance(plan, dict) or plan.get('kind') != 'primary-mail-dns':
        raise MailError('Birincil DNS planı geçersiz')
    current = preview_primary_dns(plan['source_plan'], root=root)
    if current['fingerprint'] != plan.get('fingerprint'):
        raise MailError('Birincil DNS planından sonra durum değişti; yeniden planlayın')
    return {'ok': True, 'fingerprint': current['fingerprint']}


def _bind_primary_key(plan, public_key, state):
    public_key = str(public_key or '')
    if plan['profile'] == 'self-hosted':
        if not public_key or public_key_from_txt(dkim_value(public_key)) != public_key:
            raise MailError('Hetzner DKIM açık anahtarı doğrulanamadı')
        if plan.get('existing_public_key') and plan['existing_public_key'] != public_key:
            raise MailError('Hetzner DKIM anahtarı onaydan sonra değişti')
        if state.get('public_key') and state['public_key'] != public_key:
            raise MailError('DNS işi farklı bir DKIM anahtarıyla devam edemez')
    elif public_key:
        raise MailError('Mail yok profiline DKIM anahtarı eklenemez')
    state['public_key'] = public_key
    state['selector'] = plan['selector']
    state['records'] = _records(plan['domain'], plan['selector'], public_key, plan['template'], plan['settings'])


def execute_primary_dns(plan, public_key, state, root=None, checkpoint=None):
    if not JOB_ID.fullmatch(str(state.get('job_id', ''))):
        raise MailError('Birincil DNS işi geçersiz')
    if not state.get('primary_dns_approved'):
        validate_primary_dns(plan, root=root)
        snapshot = _root(root) / 'snapshots' / plan['domain'] / ('primary-mail-' + state['job_id'] + '.json')
        if not snapshot.exists():
            _write_json(snapshot, {'domain': plan['domain'], 'fingerprint': plan['fingerprint'],
                                   'before': plan['snapshot'], 'created_at': time.time()})
        state['primary_dns_approved'] = True
        _checkpoint(state, checkpoint)
    current = zone_state(plan['domain'], mail_config.settings(root=root))
    if plan['dns_mode'] == 'local-primary' and (current['mode'] != 'local-primary' or current['zone'] != plan['dns_zone']):
        raise MailError('Birincil DNS yetkisi değişti; DNS yazılmadı')
    _bind_primary_key(plan, public_key, state)
    _checkpoint(state, checkpoint)
    return _dns(plan, state, root, checkpoint)


def verify_primary_dns(plan, public_key, state, root=None, checkpoint=None):
    _bind_primary_key(plan, public_key, state)
    return _propagation(plan, state, root, checkpoint)


def rollback_primary_dns(plan, state, root=None, checkpoint=None):
    if state.get('signer_changes') or state.get('account_creation_started'):
        raise MailError('Birincil DNS durumu yerel mail işlemi içeremez')
    return rollback(dict(plan, dns_only=True), state, root=root, checkpoint=checkpoint)


def _result(message, **fields):
    return dict({'ok': True, 'state': 'completed', 'message': message}, **fields)


def _preflight(plan, state, root, checkpoint):
    if state.get('preflight_done'):
        return _result('Ön kontrol daha önce tamamlandı')
    current = preview({key: plan[key] for key in ('domain', 'account', 'profile', 'operation')}, root)
    if current['fingerprint'] != plan['fingerprint']:
        raise MailError('Plan hazırlanırken görülen durum değişti; yeniden planlayın')
    state['warnings'] = list(plan.get('warnings', []))
    settings, name = plan['settings'], plan['domain']
    relay = _read_text(settings['relay_by_sender'])
    if any(re.search(r'(?:^|@)' + re.escape(name) + r'(?:\s|$)', line.split('#', 1)[0]) for line in relay.splitlines()):
        state['warnings'].append('Bu alan adında gönderene göre relay tanımlı; doğrudan gönderimi kontrol edin')
    try:
        reverse = ipaddress.ip_address(settings['server_ipv4']).reverse_pointer
        values = query(reverse, 'PTR', PUBLIC_RESOLVERS[0])
        ptr_ok = settings['mail_host'].rstrip('.').lower() in {item.rstrip('.').lower() for item in values}
    except (MailError, ValueError):
        ptr_ok = False
    state['ptr'] = {'ok': ptr_ok, 'reason': 'Ters kayıt mail sunucusuyla eşleşiyor' if ptr_ok else 'Ters kayıt mail sunucusuyla eşleşmiyor'}
    if not ptr_ok:
        state['warnings'].append('PTR kaydını sunucu sağlayıcısında kontrol edin')
    snapshot_folder = _private_directory(_root(root) / 'snapshots' / name)
    snapshot_path = snapshot_folder / ('mail-' + state['job_id'] + '.json')
    if not snapshot_path.exists():
        _write_json(snapshot_path, {'domain': name, 'fingerprint': plan['fingerprint'],
                                    'before': plan['snapshot'], 'created_at': time.time()})
    state['snapshot_ref'] = str(snapshot_path.relative_to(_root(root)))
    state['preflight_done'] = True
    _checkpoint(state, checkpoint)
    return _result('Ön kontrol tamamlandı', warnings=state['warnings'])


def _key(plan, state, root, checkpoint):
    if plan['profile'] == 'none':
        return _result('Mail yok; DKIM anahtarı oluşturulmadı', state='skipped')
    settings, name, selector = plan['settings'], plan['domain'], plan['selector']
    folder, private, public = _plan_key_paths(plan)
    user, group = pwd.getpwnam('opendkim'), grp.getgrnam('opendkim')
    if not folder.exists():
        _safe_path(folder.parent, directory=True)
        folder.mkdir(mode=0o750)
        os.chown(str(folder), user.pw_uid, group.gr_gid)
    _safe_path(folder, directory=True)
    # mkdir() honours the process umask (077 in the worker), which leaves the
    # folder 0700 and OpenDKIM's group unable to read the key: set it explicitly.
    if os.stat(str(folder)).st_mode & 0o750 != 0o750:
        os.chmod(str(folder), 0o750)
    temporary = folder / ('.agfo-' + state['job_id'])
    interrupted_private = temporary / (selector + '.private')
    if private.exists() and state.get('key_generation_started') and interrupted_private.exists():
        _safe_path(temporary, directory=True)
        if not private.is_symlink() and not interrupted_private.is_symlink() and os.path.samefile(str(private), str(interrupted_private)):
            interrupted_private.unlink()
            state['key_created'] = True
            _checkpoint(state, checkpoint)
        else:
            raise MailError('Seçiciye bağımsız bir anahtar eklendi; devam etme mevcut anahtarı benimsemez')
    if private.exists() and not plan.get('existing_public_key') and not state.get('key_generation_started'):
        raise MailError('Plan sonrasında aynı seçiciye bir anahtar eklendi; yeniden planlayın')
    if not private.exists():
        if selector == 'default' or plan['operation'] == 'reapply':
            raise MailError('Yeniden uygulama mevcut anahtarı gerektirir; anahtar üretilmedi')
        state['key_generation_started'] = True
        _checkpoint(state, checkpoint)
        # A private temporary directory avoids publishing half-written key files.
        if not temporary.exists():
            temporary.mkdir(mode=0o700)
        _safe_path(temporary, directory=True)
        generated_private = temporary / (selector + '.private')
        generated_public = temporary / (selector + '.txt')
        if not generated_private.exists():
            command(['opendkim-genkey', '-b', '2048', '-d', name, '-s', selector, '-D', str(temporary) + '/'], 30)
        key = public_key_from_private(generated_private)
        if generated_public.exists() and public_key_from_txt(_read_text(generated_public)) != key:
            raise MailError('Üretilen DKIM açık ve özel anahtarı uyuşmuyor')
        state['generated_public_key'] = key
        _checkpoint(state, checkpoint)
        _safe_path(generated_private)
        os.chmod(str(generated_private), 0o600)
        os.chown(str(generated_private), user.pw_uid, group.gr_gid)
        try:
            # link() is exclusive: another actor's newly created selector is
            # never overwritten by rename between our absence check and commit.
            os.link(str(generated_private), str(private), follow_symlinks=False)
        except FileExistsError:
            raise MailError('Aynı seçiciye başka anahtar eklendi; mevcut anahtar korunuyor')
        generated_private.unlink()
        state['key_created'] = True
        _checkpoint(state, checkpoint)
        if generated_public.exists():
            generated_public.unlink()
        temporary.rmdir()
    key = public_key_from_private(private)
    if state.get('generated_public_key') and key != state['generated_public_key']:
        raise MailError('Üretilen anahtar sonradan değişti; işlem durduruldu')
    if (not plan.get('existing_public_key') and state.get('key_generation_started')
            and not state.get('key_created') and not state.get('generated_public_key')):
        raise MailError('Üretilen anahtarın işlem sahipliği doğrulanamadı')
    if plan.get('existing_public_key') and key != plan['existing_public_key']:
        raise MailError('Plan sonrasında mevcut özel anahtar değişti')
    if state.get('public_key') and key != state['public_key']:
        raise MailError('DKIM özel anahtarı işlem sırasında değişti')
    if public.exists() and public_key_from_txt(_read_text(public)) != key:
        raise MailError('Dosyadaki DKIM açık ve özel anahtarı uyuşmuyor')
    os.chmod(str(private), 0o600)
    os.chown(str(private), user.pw_uid, group.gr_gid)
    if not public.exists():
        _atomic_text(public, selector + '._domainkey IN TXT (' + dkim_value(key) + ')\n',
                     mode=0o644, owner=(user.pw_uid, group.gr_gid))
    if temporary.exists() and state.get('key_generation_started'):
        _safe_path(temporary, directory=True)
        temporary_public = temporary / (selector + '.txt')
        if temporary_public.exists():
            if public_key_from_txt(_read_text(temporary_public)) != key:
                raise MailError('Yarım kalan anahtar dosyası farklı; dosyalar korundu')
            temporary_public.unlink()
        if not list(temporary.iterdir()):
            temporary.rmdir()
    state.update(selector=selector, public_key=key,
                 records=_records(name, selector, key, plan['template'], settings))
    old = plan['snapshot']['registry'].get('selector') or plan['snapshot']['signer'].get('selector')
    if old and old != selector:
        state['retired_selector'] = old
    _checkpoint(state, checkpoint)
    return _result('DKIM anahtarı doğrulandı', selector=selector, generated=bool(state.get('key_created')),
                   records=state['records'])


def _replace_owned(text, name, replacement, signing=False):
    owned = _owned_lines(text, name, signing)
    lines = [line for line in text.splitlines() if line not in owned]
    if replacement:
        lines.extend(replacement)
    return '\n'.join(lines) + '\n'


def _signer_expected(plan):
    name, selector = plan['domain'], plan['selector']
    unused, private, unused_public = _plan_key_paths(plan)
    key = selector + '._domainkey.' + name
    return {'keytable': [key + ' ' + name + ':' + selector + ':' + str(private)],
            'signingtable': ['*@' + name + ' ' + key]}


def _signer(plan, state, root, checkpoint, repair=False):
    if plan['profile'] == 'none':
        return _result('Mail yok; imzalayıcı korunuyor', state='skipped')
    expected = _signer_expected(plan)
    changed = False
    state.setdefault('signer_changes', {})
    if not repair:
        for field in ('keytable', 'signingtable'):
            current = _owned_lines(_read_text(plan['settings'][field], optional=False),
                                   plan['domain'], field == 'signingtable')
            original = plan['snapshot']['signer']['signing_lines' if field == 'signingtable' else 'key_lines']
            if field not in state['signer_changes'] and current != expected[field] and current != original:
                raise MailError('Onaydan sonra imzalayıcı satırı değişti; yeni plan gerekli')
    for field in ('keytable', 'signingtable'):
        path = Path(plan['settings'][field])
        text = _read_text(path, optional=False)
        signing = field == 'signingtable'
        owned = _owned_lines(text, plan['domain'], signing)
        if owned == expected[field]:
            continue
        prior = state['signer_changes'].get(field)
        if prior is None:
            approved = plan['snapshot']['signer']['signing_lines' if signing else 'key_lines']
            if not repair and owned != approved:
                raise MailError('Onaydan sonra imzalayıcı satırı değişti; yeni plan gerekli')
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d%H%M%S%f')
            backup = Path(str(path) + '.agfo-bak-' + stamp)
            info = path.stat()
            _atomic_text(backup, text, stat.S_IMODE(info.st_mode), (info.st_uid, info.st_gid))
            state['signer_changes'][field] = {'before': approved, 'after': expected[field],
                                             'backup': str(backup), 'applied': False}
            _checkpoint(state, checkpoint)
        elif not repair and owned not in (prior['before'], prior['after']):
            raise MailError('İmzalayıcı başka bir işlem tarafından değiştirildi')
        # Re-read immediately before replacement; keep other domains' latest rows.
        current = _read_text(path, optional=False)
        if _owned_lines(current, plan['domain'], signing) != owned:
            raise MailError('İmzalayıcı satırı işlem sırasında değişti')
        info = path.stat()
        # Persist the need to restart BEFORE replacing either table. After a
        # crash the installed rows may already match while the daemon still
        # holds its previous key in memory.
        state['signer_restart_required'] = True
        _checkpoint(state, checkpoint)
        _atomic_text(path, _replace_owned(current, plan['domain'], expected[field], signing),
                     stat.S_IMODE(info.st_mode), (info.st_uid, info.st_gid))
        if _owned_lines(_read_text(path, optional=False), plan['domain'], signing) != expected[field]:
            raise MailError('İmzalayıcı satırı yazımdan sonra doğrulanamadı')
        state['signer_changes'][field]['applied'] = True
        changed = True
        _checkpoint(state, checkpoint)
    if changed or state.get('signer_restart_required'):
        command(['systemctl', 'restart', 'opendkim'], 60)
        command(['systemctl', 'is-active', '--quiet', 'opendkim'])
        state['signer_restart_required'] = False
        _checkpoint(state, checkpoint)
    verified = signer_info(plan['domain'], plan['settings'])
    if (verified['selector'] != plan['selector'] or verified['key_lines'] != expected['keytable']
            or verified['signing_lines'] != expected['signingtable']):
        raise MailError('OpenDKIM seçicisi yeniden doğrulanamadı')
    if repair and changed:
        state.setdefault('warnings', []).append('CyberPanel sonrası imzalayıcı satırları onarıldı')
    return _result('İmzalayıcı satırları onarıldı' if repair and changed else 'İmzalayıcı tabloları doğrulandı', repaired=repair and changed)


def _current_records(name):
    return parse_zone(command(['pdnsutil', 'list-zone', name]), name)


def _serial(rows, name):
    values = [row['content'].split() for row in rows
              if row['owner'] == name and row['type'] == 'SOA']
    if len(values) != 1 or len(values[0]) != 7:
        raise MailError('Bölgenin tek SOA kaydı doğrulanamadı')
    try:
        value = int(values[0][2])
    except (ValueError, TypeError):
        raise MailError('SOA seri numarası geçersiz')
    if not 0 <= value <= 4294967295:
        raise MailError('SOA seri numarası geçersiz')
    return value


def _wire_serial(name, server):
    values = query(name, 'SOA', server)
    return _serial([{'owner': name, 'type': 'SOA', 'content': value} for value in values], name)


def _publish(plan, state, checkpoint, field='dns_publication'):
    """Publish only a read-back serial; a zero exit code is never proof."""
    name = plan.get('dns_zone', plan['domain'])
    publication = state.setdefault(field, {})
    before = _serial(_current_records(name), name)
    if 'serial' not in publication:
        publication['before'] = before
        _checkpoint(state, checkpoint)
        command(['pdnsutil', 'increase-serial', name])
        serial = _serial(_current_records(name), name)
        if dns_sync.serial_cmp(serial, before) != 1:
            raise MailError('DNS seri artışı okunarak doğrulanamadı; bildirim gönderilmedi')
        publication['serial'] = serial
        _checkpoint(state, checkpoint)
    else:
        serial = before
        if dns_sync.serial_cmp(serial, publication['serial']) < 0:
            raise MailError('DNS seri numarası işlem sırasında geriledi')
        publication['serial'] = serial
    command(['pdns_control', 'purge', name + '$'])
    if _wire_serial(name, plan['settings'].get('primary_ns')) != serial:
        raise MailError('Birincil SOA önbellek temizliğinden sonra eşleşmedi; bildirim gönderilmedi')
    command(['pdns_control', 'notify', name])
    publication['notified'] = True
    _checkpoint(state, checkpoint)
    return serial


def _logical_rrset(values, kind):
    return sorted(_txt(value) if kind == 'TXT' else dns_sync.canonical(kind, value)
                  for value in values)


def _verify_dns_changes(plan, changes, field='after'):
    """Read both authorities after restore/cleanup, including empty RRsets."""
    name = plan.get('dns_zone', plan['domain'])
    try:
        serial = _serial(_current_records(name), name)
        for server in (plan['settings'].get('primary_ns'), plan['settings'].get('secondary_ns')):
            if _wire_serial(name, server) != serial:
                return {'ok': False, 'reason': 'SOA eşleşmesi bekleniyor', 'serial': serial}
            for change in changes:
                expected = _logical_rrset([row['content'] for row in change[field]], change['type'])
                actual = _logical_rrset(query(change['owner'], change['type'], server), change['type'])
                if actual != expected:
                    return {'ok': False, 'reason': 'İkincil DNS kayıtlarının eşleşmesi bekleniyor', 'serial': serial}
        return {'ok': True, 'reason': 'Birincil ve ikincil SOA ile kayıtlar eşleşiyor', 'serial': serial}
    except (MailError, dns_sync.Blocked, ValueError, TypeError, KeyError):
        return {'ok': False, 'reason': 'Birincil veya ikincil DNS yanıtı doğrulanamadı'}


def _pdns_rel(zone, owner):
    # pdnsutil 4.x takes rrset names relative to the zone ('@' for the apex)
    zone = zone.rstrip('.').lower()
    owner = owner.rstrip('.').lower()
    if owner == zone:
        return '@'
    if owner.endswith('.' + zone):
        return owner[:-len(zone) - 1]
    raise MailError('Kayıt adı bölgenin dışında: ' + owner)


def _write_rrset(name, owner, kind, rows):
    owner = _pdns_rel(name, owner)
    if not rows:
        command(['pdnsutil', 'delete-rrset', name, owner, kind])
        return
    ttls = {row['ttl'] for row in rows}
    if len(ttls) != 1:
        raise MailError('Aynı DNS kayıt kümesinde farklı TTL var')
    command(['pdnsutil', 'replace-rrset', name, owner, kind, str(next(iter(ttls)))] +
            [row['content'] for row in rows])


def _dns(plan, state, root, checkpoint):
    desired = state.get('records') or plan['records']
    state['records'] = desired
    if plan['dns_mode'] == 'external':
        state['external_records'] = desired
        _checkpoint(state, checkpoint)
        return _result('Harici DNS; kayıt listesi hazır, DNS yazılmadı', state='skipped', records=desired,
                       external_records=desired, dns_writes=0)
    name = plan['domain']
    zone_name = plan.get('dns_zone', name)
    zone = dns_sync.zones().get(zone_name, {})
    if zone.get('kind') not in ('NATIVE', 'MASTER', 'PRIMARY') or zone.get('master'):
        raise MailError('Bölge artık yerel birincil değil; DNS yazılmadı')
    running = command(['pdns_control', 'current-config', 'diff'])
    active = {}
    for line in running.splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            if key.strip() in ('primary', 'master'):
                active[key.strip()] = value.strip().lower()
    if active.get('primary', active.get('master')) not in ('yes', 'on', 'true', '1'):
        raise MailError('PowerDNS birincil bildirim modu etkin değil; DNS yazılmadı')
    rows = _current_records(zone_name)
    state.setdefault('dns_changes', [])
    grouped = {}
    for row in desired:
        grouped.setdefault((row['owner'], row['type']), []).append(dict(row))
    if any(row['owner'] in {key[0] for key in grouped} and row['type'] in ('CNAME', 'DNAME') for row in rows):
        raise MailError('Mail kayıtlarında CNAME veya DNAME çakışması var; DNS yazılmadı')
    for owner, kind in grouped:
        old = next((change for change in state['dns_changes'] if change['owner'] == owner and change['type'] == kind), None)
        if old is None and not _same_rrset(_rrset(rows, owner, kind),
                                           _rrset(plan['snapshot']['zone']['records'], owner, kind)):
            raise MailError('Onaydan sonra ilgili DNS kaydı değişti; yeni plan gerekli')
    for (owner, kind), after in grouped.items():
        old = next((change for change in state['dns_changes'] if change['owner'] == owner and change['type'] == kind), None)
        before = _rrset(rows, owner, kind)
        if old:
            after = old['after']
            if _same_rrset(before, after):
                old['applied'] = True
                continue
            if not _same_rrset(before, old['before']):
                raise MailError('DNS kaydı başka bir işlem tarafından değiştirildi')
        else:
            approved = _rrset(plan['snapshot']['zone']['records'], owner, kind)
            if not _same_rrset(before, approved):
                raise MailError('Onaydan sonra ilgili DNS kaydı değişti; yeni plan gerekli')
            if kind == 'TXT':
                purpose = 'v=spf1' if owner == name else 'v=dmarc1' if owner == '_dmarc.' + name else None
                if purpose:
                    retained = [row for row in before if not re.match(r'^' + purpose + r'(?:\s|;|$)', _txt(row['content']), re.I)]
                    after = retained + after
                    # One TXT RRset has one TTL. Preserve verification-record TTLs.
                    ttls = {row['ttl'] for row in before}
                    if len(ttls) > 1:
                        raise MailError('TXT kayıt kümesindeki TTL farkını önce düzeltin')
                    if ttls:
                        for row in after:
                            row['ttl'] = next(iter(ttls))
            if kind == 'A' and before:
                expected_addresses = {row['content'] for row in after}
                if {row['content'] for row in before} != expected_addresses:
                    raise MailError('Mail sunucusunun mevcut A kaydı farklı; otomatik değiştirilmedi')
                after = before
            if _same_rrset(before, after):
                continue
            old = {'owner': owner, 'type': kind, 'before': before, 'after': after, 'applied': False}
            state['dns_changes'].append(old)
            _checkpoint(state, checkpoint)
        live = _rrset(_current_records(zone_name), owner, kind)
        if not _same_rrset(live, old['before']):
            raise MailError('DNS kaydı yazma öncesi değişti; uygulama durduruldu')
        _write_rrset(zone_name, owner, kind, after)
        if not _same_rrset(_rrset(_current_records(zone_name), owner, kind), after):
            raise MailError('Yazılan DNS kayıt kümesi doğrulanamadı')
        old['applied'] = True
        _checkpoint(state, checkpoint)
    if zone['kind'] == 'NATIVE':
        state.setdefault('zone_kind_before', 'NATIVE')
        state['zone_kind_changed'] = True
        _checkpoint(state, checkpoint)
        command(['pdnsutil', 'set-kind', zone_name, 'primary'])
        written_zone = dns_sync.zones().get(zone_name, {})
        if written_zone.get('kind') not in ('MASTER', 'PRIMARY') or written_zone.get('master'):
            raise MailError('Birincil bölge türü yazımdan sonra doğrulanamadı')
        command(['pdns_control', 'rediscover'])
        _checkpoint(state, checkpoint)
    metadata = dns_sync.snapshot(zone_name).get('meta', {})
    state.setdefault('notify_added', [])
    for target in plan['settings'].get('notify_targets', []):
        target = str(ipaddress.ip_address(target))
        if target not in metadata.get('ALSO-NOTIFY', []):
            state.setdefault('notify_intent', []).append(target)
            if target not in state['notify_added']:
                state['notify_added'].append(target)
            _checkpoint(state, checkpoint)
            command(['pdnsutil', 'add-meta', zone_name, 'ALSO-NOTIFY', target])
            expected = sorted(metadata.get('ALSO-NOTIFY', []) + [target])
            metadata = dns_sync.snapshot(zone_name).get('meta', {})
            if sorted(metadata.get('ALSO-NOTIFY', [])) != expected:
                raise MailError('DNS bildirim hedefi yazımdan sonra doğrulanamadı')
            _checkpoint(state, checkpoint)
    if not state.get('dns_published'):
        # Repeating increase-serial after an uncertain crash is safe and never
        # decreases the serial; purge must always finish before NOTIFY.
        _publish(plan, state, checkpoint)
        state['dns_published'] = True
        _checkpoint(state, checkpoint)
    return _result('DNS kayıtları yazıldı; önbellek temizlendi ve bildirim gönderildi', records=desired)


def _account(plan, state, root, checkpoint):
    if plan['profile'] == 'none':
        return _result('Mail yok; mevcut hesaplar korunuyor', state='skipped')
    name, address = plan['domain'], plan['account']
    existing = mailbox_list(name)
    if address in existing:
        # The CLI may have created the account just before a lost response.
        # Recover only this job's prior absent-inventory/creation intent and
        # matching private credential; never change an existing password.
        if state.get('account_creation_started') and not state.get('account_created'):
            secret = _read_json(_root(root) / 'mail-secrets' / (state['job_id'] + '.json'), {})
            if secret.get('account') == address and isinstance(secret.get('password'), str) and secret['password']:
                state['account_created'] = True
                state['account_creation_recovered'] = True
                _checkpoint(state, checkpoint)
        return _result('Mevcut hesap korunuyor', account=address, created=bool(state.get('account_created')),
                       credential_available=bool(state.get('account_created')))
    secret_path = _root(root) / 'mail-secrets' / (state['job_id'] + '.json')
    secret = _read_json(secret_path, {})
    if not secret:
        secret = {'account': address, 'password': secrets.token_urlsafe(24)}
        _write_json(secret_path, secret)
    if secret.get('account') != address or not isinstance(secret.get('password'), str):
        raise MailError('Hesap kimlik bilgisi kaydı doğrulanamadı')
    state['secret_ref'] = secret_path.name
    state['account_creation_started'] = True
    _checkpoint(state, checkpoint)
    # CyberPanel CLI documents this argument; it is never echoed or stored in
    # plan/job output. Parsing errorMessage is essential even with exit code0.
    try:
        # '--password=' form: a generated password may start with '-', which
        # argparse would read as an option and exit 2 without creating anything.
        output = command(['cyberpanel', 'createEmail', '--domainName', name, '--userName',
                          address.split('@', 1)[0], '--password=' + secret['password']], 120)
        cyberpanel_result(output)
    except MailError:
        # A failed CLI call may already have reset the signer. Protect existing
        # accounts before exposing the failure and offering resume/rollback.
        _signer(plan, state, root, checkpoint, repair=True)
        raise
    if address not in mailbox_list(name):
        raise MailError('CyberPanel hesabı başarı yanıtından sonra bulunamadı')
    state['account_created'] = True
    _checkpoint(state, checkpoint)
    return _result('Mail hesabı oluşturuldu', account=address, created=True, credential_available=True)


def _logical_dns(rows, purpose):
    values = [_txt(item) for item in rows]
    return [item for item in values if re.match(r'^v=' + purpose + r'(?:\s|;|$)', item, re.I)]


def verify_records(plan, state, deadline=None):
    name, settings, selector = plan['domain'], plan['settings'], state.get('selector', plan.get('selector', ''))
    records = state.get('records') or plan['records']
    expected_spf = next(_txt(row['content']) for row in records if row['type'] == 'TXT' and row['owner'] == name)
    expected_dmarc = next(_txt(row['content']) for row in records if row['type'] == 'TXT' and row['owner'] == '_dmarc.' + name)
    expected_mx = sorted(row['content'].rstrip('.').lower() for row in records if row['type'] == 'MX')
    authority = plan.get('verification_servers', [settings.get('primary_ns'), settings.get('secondary_ns')])
    servers = [('ns1', authority[0]), ('ns2', authority[1])]
    servers.extend([('google', PUBLIC_RESOLVERS[0]), ('cloudflare', PUBLIC_RESOLVERS[1])])
    results = []
    def lookup(owner, kind, server):
        return query(owner, kind, server) if deadline is None else query(owner, kind, server, deadline=deadline)
    for label, server in servers:
        item = {'server': label, 'resolver': str(server or ''), 'spf': False, 'dkim': plan['profile'] == 'none',
                'dmarc': False, 'mx': False, 'serial': None, 'reason': ''}
        try:
            if not server:
                raise MailError('DNS sunucusu tanımlı değil')
            item['spf'] = _logical_dns(lookup(name, 'TXT', server), 'spf1') == [expected_spf]
            item['dmarc'] = _logical_dns(lookup('_dmarc.' + name, 'TXT', server), 'dmarc1') == [expected_dmarc]
            item['mx'] = sorted(value.rstrip('.').lower() for value in lookup(name, 'MX', server)) == expected_mx
            if plan['profile'] == 'self-hosted':
                keys = lookup(selector + '._domainkey.' + name, 'TXT', server)
                item['dkim'] = len(keys) == 1 and public_key_from_txt(keys[0]) == state.get('public_key')
            soa = lookup(plan.get('dns_zone', name), 'SOA', server)
            if len(soa) == 1 and len(soa[0].split()) == 7:
                item['serial'] = int(soa[0].split()[2])
            item['reason'] = 'Kayıtlar eşleşiyor' if all(item[key] for key in ('spf', 'dkim', 'dmarc', 'mx')) else 'Beklenen kayıtlar henüz eşleşmiyor'
        except (MailError, ValueError):
            item['reason'] = 'DNS yanıtı doğrulanamadı'
        results.append(item)
    return results


def retrieve_secondary(plan, root=None):
    """Retrieve an existing, verified secondary through the existing SSH worker.

    Creating a new secondary belongs to the separate hosting workflow. A mail
    retry never widens its authority to create or overwrite a conflicting zone.
    """
    if plan.get('dns_mode') != 'local-primary':
        raise MailError('Harici DNS için ikincil aktarım yapılmaz')
    name = plan.get('dns_zone', plan['domain'])
    settings = mail_config.settings(root=root)
    if settings.get('role') != 'netcup':
        raise MailError('İkincil aktarımı yalnız Netcup başlatabilir')
    authority = zone_state(plan['domain'], settings)
    if authority['mode'] != 'local-primary' or authority['zone'] != name:
        raise MailError('DNS yetkisi değişti; ikincil aktarım yapılmadı')
    import primary_dns
    try:
        cfg = _read_json(_root(root) / 'config.json', {})
        if cfg.get('role') != 'netcup' or not cfg.get('peer') or not cfg.get('key'):
            raise MailError('Doğrulanmış DNS eş yapılandırması bulunamadı')
        primary = primary_dns._local_identity()
        peer = dns_sync.ssh(cfg['peer'], cfg['key'], 'identity')
        if peer.get('role') != 'hetzner' or dns_sync.source_check(peer.get('tail')) == primary:
            raise MailError('Hetzner DNS eşinin kimliği doğrulanamadı')
        before = dns_sync.snapshot(name)
        if not dns_sync.eligible(before):
            raise MailError('Bölge doğrulanmış AGFO DNS aktarımına uygun değil')
        secondary = dns_sync.ssh(cfg['peer'], cfg['key'], 'peer-status', name, primary)
        if secondary.get('kind') != 'secondary':
            raise MailError('Hetzner üzerinde mevcut ve doğru bir ikincil bölge gerekli')
        result = dns_sync.ssh(cfg['peer'], cfg['key'], 'peer-apply', name, primary,
                              before['serial'], before['digest'])
        if (result.get('serial') != before['serial'] or result.get('served') != before['serial']
                or result.get('digest') != before['digest']):
            raise MailError('Hetzner aktarımı tamamlandıktan sonra kayıtlar eşleşmedi')
        return {'ok': True, 'message': 'Hetzner ikincil aktarımı doğrulandı'}
    except (dns_sync.Blocked, primary_dns.Blocked, OSError, ValueError, TypeError, KeyError):
        raise MailError('Doğrulanmış Hetzner ikincil aktarımı tamamlanamadı')


def _secondary_matches(plan, state, values):
    first, second = values[0], values[1]
    expected_serial = state.get('dns_publication', {}).get('serial')
    return (all(second[key] for key in ('spf', 'dkim', 'dmarc', 'mx')) and
            first['serial'] is not None and first['serial'] == second['serial'] and
            (expected_serial is None or first['serial'] == expected_serial))


def _propagation(plan, state, root, checkpoint):
    deadline = time.monotonic() + PROPAGATION_SECONDS
    while True:
        values = verify_records(plan, state,
                                deadline if PROPAGATION_SECONDS > 0 and plan['dns_mode'] != 'external' else None)
        matched = _secondary_matches(plan, state, values)
        if matched or time.monotonic() >= deadline or plan['dns_mode'] == 'external':
            break
        time.sleep(min(5, max(0, deadline - time.monotonic())))
    if not matched and plan['dns_mode'] == 'local-primary':
        state['retrieval'] = {'state': 'running', 'message': 'Hetzner ikincil aktarımı başlatılıyor'}
        _checkpoint(state, checkpoint)
        try:
            transfer = retrieve_secondary(plan, root=root)
            state['retrieval'] = dict(transfer, state='completed')
        except MailError as exc:
            state['retrieval'] = {'ok': False, 'state': 'failed', 'message': str(exc)}
        _checkpoint(state, checkpoint)
        # Queue acceptance is not success; reread complete records and serials.
        values = verify_records(plan, state, time.monotonic() + PROPAGATION_SECONDS if PROPAGATION_SECONDS > 0 else None)
        matched = _secondary_matches(plan, state, values)
    second = values[1]
    state['propagation'] = values
    if plan['dns_mode'] == 'external':
        reason = ('Harici DNS ikinci yetkili sunucusuyla SOA ve mail kayıtları eşleşiyor' if matched else
                  'Harici DNS ikinci yetkili sunucusu doğrulanamadı' if second.get('resolver') else
                  'Harici DNS için ikinci yetkili sunucu bulunamadı')
    else:
        reason = ('SOA ve mail kayıtları eşleşiyor' if matched else
                  'Hetzner aktarımı sonrası ikincil DNS hâlâ eşleşmiyor' if state.get('retrieval', {}).get('ok') else
                  state.get('retrieval', {}).get('message', 'İkincil DNS doğrulanamadı'))
    state['ns2'] = {'ok': matched, 'reason': reason}
    _checkpoint(state, checkpoint)
    all_ok = all(all(value[key] for key in ('spf', 'dkim', 'dmarc', 'mx')) for value in values) and matched
    return _result('Yayılım doğrulandı' if all_ok else 'Yayılım tamamlanmadı; sonuç kartını kontrol edin',
                   state='completed' if all_ok else 'warning', verification=values, ns2=state['ns2'],
                   retrieval=state.get('retrieval'))


def _fetch_message(address, message_id):
    output = command(['doveadm', '-f', 'json', 'fetch', '-u', address, 'text', 'mailbox', 'INBOX',
                      'HEADER', 'Message-ID', message_id], 15)
    if not output.strip():
        return None
    try:
        values = json.loads(output)
    except ValueError:
        raise MailError('Dovecot mesaj yanıtı JSON biçiminde değil')
    if not isinstance(values, list):
        raise MailError('Dovecot mesaj yanıtı doğrulanamadı')
    for value in values:
        raw = value.get('text') if isinstance(value, dict) else None
        if isinstance(raw, str):
            parsed = email.parser.Parser(policy=email.policy.default).parsestr(raw)
            if str(parsed.get('Message-ID', '')).strip() == message_id:
                return raw
    return None


def _expected_signature_input(raw, expected_domain, selector):
    """Retain exact bytes of the message and only the signature being proved.

    libopendkim may accept a message if a different signature passes. Removing
    unrelated DKIM headers ensures testmsg proves this selected domain/key.
    Oversigning those removed headers can fail conservatively, never pass the
    wrong key. No email object is reserialized, preserving folded headers/body.
    """
    separator = re.search(r'\r?\n\r?\n', raw)
    if not separator:
        raise MailError('Yerel iletinin başlıkları ayrıştırılamadı')
    header, body = raw[:separator.start()], raw[separator.end():]
    lines = header.splitlines(keepends=True)
    blocks = []
    for line in lines:
        if line[:1] in (' ', '\t') and blocks:
            blocks[-1] += line
        else:
            blocks.append(line)
    kept, matched = [], 0
    for block in blocks:
        if block.lower().startswith('dkim-signature:'):
            value = block.split(':', 1)[1]
            fields = dict((key.strip().lower(), content.strip()) for item in value.split(';')
                          if '=' in item for key, content in [item.split('=', 1)])
            if fields.get('d') != expected_domain or fields.get('s') != selector:
                continue
            matched += 1
        kept.append(block)
    if not matched:
        raise MailError('Yerel iletide beklenen DKIM imzası yok')
    return ''.join(kept).rstrip('\r\n') + separator.group(0) + body


def _local_signature(plan, state, root, checkpoint):
    if plan['profile'] == 'none':
        state['local_signature'] = {'ok': True, 'reason': 'Mail yok; imza denemesi gerekmiyor'}
        return _result('Mail yok; yerel mail gönderilmedi', state='skipped')
    address = plan['account']
    message_id = state.get('message_id')
    if not message_id:
        message_id = email.utils.make_msgid(idstring='agfo-' + state['job_id'], domain=plan['domain'])
        state['message_id'] = message_id
        _checkpoint(state, checkpoint)
    try:
        if not state.get('message_send_intent'):
            message = ('From: ' + address + '\nTo: ' + address + '\nMessage-ID: ' + message_id +
                       '\nDate: ' + email.utils.formatdate(localtime=False) +
                       '\nSubject: AGFO mail imza denetimi\nMIME-Version: 1.0\n'
                       'Content-Type: text/plain; charset=UTF-8\nContent-Transfer-Encoding: 8bit\n\n'
                       'AGFO Domain Manager yerel imza denetimi.\n')
            state['message_send_intent'] = True
            _checkpoint(state, checkpoint)
            command(['/usr/sbin/sendmail', '-i', '-f', address, '--', address], 20, input_text=message)
            state['message_sent'] = True
            _checkpoint(state, checkpoint)
        deadline = time.monotonic() + DELIVERY_SECONDS
        raw = None
        while raw is None:
            raw = _fetch_message(address, message_id)
            if raw is not None or time.monotonic() >= deadline:
                break
            time.sleep(min(3, max(0, deadline - time.monotonic())))
        if raw is None:
            raise MailError('Yerel ileti INBOX içinde bulunamadı; gönderim tekrarlanmadı')
        parsed = email.parser.Parser(policy=email.policy.default).parsestr(raw)
        signatures = []
        for header in parsed.get_all('DKIM-Signature', []):
            fields = dict((key.strip().lower(), value.strip()) for part in str(header).split(';')
                          if '=' in part for key, value in [part.split('=', 1)])
            signatures.append(fields)
        if not any(value.get('d') == plan['domain'] and value.get('s') == plan['selector'] for value in signatures):
            raise MailError('Yerel iletide beklenen alan adı ve seçiciyle DKIM imzası yok')
        command(['opendkim-testmsg'], 30,
                input_text=_expected_signature_input(raw, plan['domain'], plan['selector']))
        state['local_signature'] = {'ok': True, 'reason': 'Yerel iletinin DKIM imzası doğrulandı'}
    except MailError as exc:
        state['local_signature'] = {'ok': False, 'reason': str(exc)}
    _checkpoint(state, checkpoint)
    return _result(state['local_signature']['reason'], state='completed' if state['local_signature']['ok'] else 'warning',
                   verification=state['local_signature'])


def _finish(plan, state, root, checkpoint):
    values = state.get('propagation', [])
    checks = []
    for kind in ('spf', 'dkim', 'dmarc', 'mx'):
        ok = bool(values) and all(value.get(kind) for value in values)
        reason = 'Tüm çözümleyicilerde eşleşiyor' if ok else 'DNS kayıtları tam eşleşmiyor'
        if kind == 'dkim' and plan['profile'] == 'self-hosted':
            local = state.get('local_signature', {'ok': False, 'reason': 'Yerel imza doğrulanmadı'})
            ok = ok and local['ok']
            if not local['ok']:
                reason = local['reason']
        if kind == 'dkim' and plan['profile'] == 'none':
            ok, reason = True, 'Mail yok; DKIM gerekmiyor'
        checks.append({'name': kind, 'ok': ok, 'reason': reason})
    for kind in ('ptr', 'ns2'):
        value = state.get(kind, {'ok': False, 'reason': 'Doğrulanmadı'})
        if kind == 'ptr' and plan['profile'] == 'none':
            value = {'ok': True, 'reason': 'Mail yok; PTR gerekmiyor'}
        checks.append(dict(name=kind, **value))
    ready = all(value['ok'] for value in checks)
    now = time.time()
    record = copy.deepcopy(plan['snapshot']['registry'])
    record.update(domain=plan['domain'], profile=plan['profile'], account=plan['account'],
                  selector=plan['selector'], public_key=state.get('public_key', ''),
                  dns_mode=plan['dns_mode'], checks=checks, ready=ready, updated_at=now,
                  dns_zone=plan.get('dns_zone', plan['domain']),
                  verification_servers=copy.deepcopy(plan.get('verification_servers', [])),
                  records=state.get('records', plan['records']), verification=values,
                  status='ready' if ready else 'attention', managed=True, monitor_only=False,
                  can_reapply=True, can_rotate=plan['profile'] == 'self-hosted',
                  local_signature=copy.deepcopy(state.get('local_signature', {})),
                  key_path=str(_plan_key_paths(plan)[1]) if plan['selector'] else '')
    retired = state.get('retired_selector')
    if retired:
        entries = record.setdefault('retired_keys', [])
        if not any(value.get('selector') == retired for value in entries):
            old_rows = _rrset(plan['snapshot']['zone']['records'], retired + '._domainkey.' + plan['domain'], 'TXT')
            entries.append({'selector': retired, 'delete_after': now + RETAIN_SECONDS,
                            'records': old_rows, 'dns_mode': plan['dns_mode']})
    write_registry(record, root)
    state['result'] = {'domain': plan['domain'], 'checks': checks, 'ready': ready,
                       'message': READY_NOTE if ready and plan['profile'] == 'self-hosted' else
                                  'Mail yok kayıtları hazır' if ready else 'Doğrulama bekliyor',
                       'records': state.get('records', plan['records']),
                       'external_records': state.get('external_records', []),
                       'warnings': state.get('warnings', []), 'updated_at': now}
    _checkpoint(state, checkpoint)
    return dict(state['result'], ok=True, state='completed' if ready else 'warning')


def execute_step(plan, step_id, state, root=None, checkpoint=None):
    if step_id not in STEPS or not JOB_ID.fullmatch(str(state.get('job_id', ''))):
        raise MailError('Mail işi veya adımı geçersiz')
    if step_id != 'preflight' and not state.get('preflight_done'):
        raise MailError('Ön kontrol tamamlanmadan mail adımı çalışmaz')
    actions = {'preflight': _preflight, 'dkim_key': _key, 'signer_tables': _signer,
               'dns_records': _dns, 'mail_account': _account,
               'signer_recheck': lambda p, s, r, c: _signer(p, s, r, c, repair=True),
               'propagation': _propagation, 'local_signature': _local_signature, 'result': _finish}
    return actions[step_id](plan, state, root, checkpoint)


def rollback(plan, state, root=None, checkpoint=None):
    """Restore only owned rows that still match this job's writes.

    Accounts, delivered messages and private keys are deliberately retained.
    Concurrent changes block the corresponding reversal instead of being erased.
    """
    name, errors, restored = plan['domain'], [], []
    zone_name = plan.get('dns_zone', name)
    state.setdefault('rollback_done', [])
    dns_allowed = plan['dns_mode'] != 'external'
    if dns_allowed and (state.get('dns_changes') or state.get('notify_added') or state.get('zone_kind_changed')):
        try:
            authority = zone_state(name, mail_config.settings(root=root))
            dns_allowed = authority['mode'] == 'local-primary' and authority['zone'] == zone_name
        except (MailError, dns_sync.Blocked, OSError, ValueError):
            dns_allowed = False
        if not dns_allowed:
            errors.append('DNS yetkisi değişmiş; geri alma DNS kayıtlarını korudu')
    for change in reversed(state.get('dns_changes', [])):
        identity = change['owner'] + ' ' + change['type']
        try:
            if not dns_allowed:
                raise MailError('Harici DNS üzerinde geri alma yazması yapılmaz')
            current = _rrset(_current_records(zone_name), change['owner'], change['type'])
            if _same_rrset(current, change['before']):
                pass
            elif _same_rrset(current, change['after']):
                state['rollback_dns_dirty'] = True
                state.pop('rollback_publication', None)
                _checkpoint(state, checkpoint)
                _write_rrset(zone_name, change['owner'], change['type'], change['before'])
                if not _same_rrset(_rrset(_current_records(zone_name), change['owner'], change['type']), change['before']):
                    raise MailError('Geri yazılan DNS kaydı okunarak doğrulanamadı')
            else:
                raise MailError('DNS kaydı değişti; geri alma bu kaydı korudu')
            if identity not in state['rollback_done']:
                state['rollback_done'].append(identity)
            restored.append(identity)
            _checkpoint(state, checkpoint)
        except MailError as exc:
            errors.append(str(exc))
    signer_changed = False
    for field, change in state.get('signer_changes', {}).items():
        try:
            path = Path(plan['settings'][field])
            text = _read_text(path, optional=False)
            signing = field == 'signingtable'
            current = _owned_lines(text, name, signing)
            if current == change['before']:
                pass
            elif current == change['after']:
                info = path.stat()
                state['rollback_signer_restart_required'] = True
                _checkpoint(state, checkpoint)
                _atomic_text(path, _replace_owned(text, name, change['before'], signing),
                             stat.S_IMODE(info.st_mode), (info.st_uid, info.st_gid))
                if _owned_lines(_read_text(path, optional=False), name, signing) != change['before']:
                    raise MailError('Geri yazılan imzalayıcı satırı okunarak doğrulanamadı')
                signer_changed = True
            else:
                raise MailError('İmzalayıcı satırı değişti; geri alma bu satırı korudu')
            if field not in state['rollback_done']:
                state['rollback_done'].append(field)
            restored.append(field)
            _checkpoint(state, checkpoint)
        except MailError as exc:
            errors.append(str(exc))
    if signer_changed or state.get('rollback_signer_restart_required'):
        command(['systemctl', 'restart', 'opendkim'], 60)
        command(['systemctl', 'is-active', '--quiet', 'opendkim'])
        state['rollback_signer_restart_required'] = False
        _checkpoint(state, checkpoint)
    if dns_allowed and (state.get('notify_added') or state.get('zone_kind_changed')):
        try:
            if 'notify-metadata' not in state['rollback_done']:
                metadata = dns_sync.snapshot(zone_name).get('meta', {})
                before_values = plan['snapshot']['zone']['metadata'].get('ALSO-NOTIFY', [])
                owned = set(state.get('notify_added', [])) - set(before_values)
                current_values = metadata.get('ALSO-NOTIFY', [])
                retained = [value for value in current_values if value not in owned]
                if current_values != retained:
                    command(['pdnsutil', 'set-meta', zone_name, 'ALSO-NOTIFY'] + retained)
                    after = dns_sync.snapshot(zone_name).get('meta', {}).get('ALSO-NOTIFY', [])
                    if sorted(after) != sorted(retained):
                        raise MailError('Geri yazılan DNS bildirim hedefleri doğrulanamadı')
                state['rollback_done'].append('notify-metadata')
                _checkpoint(state, checkpoint)
            if state.get('zone_kind_changed') and 'zone-kind' not in state['rollback_done']:
                kind = dns_sync.zones().get(zone_name, {}).get('kind')
                if kind not in ('NATIVE', 'PRIMARY', 'MASTER'):
                    raise MailError('Bölge türü başka işlemde değişti; geri alma bu türü korudu')
                if kind != state['zone_kind_before']:
                    command(['pdnsutil', 'set-kind', zone_name, state['zone_kind_before'].lower()])
                    after = dns_sync.zones().get(zone_name, {})
                    if after.get('kind') != state['zone_kind_before'] or after.get('master'):
                        raise MailError('Geri yazılan DNS bölge türü doğrulanamadı')
                state['rollback_done'].append('zone-kind')
                _checkpoint(state, checkpoint)
        except (MailError, dns_sync.Blocked) as exc:
            errors.append(str(exc) if isinstance(exc, MailError) else 'DNS meta verisi geri alınamadı')
    pending = False
    if dns_allowed and state.get('rollback_dns_dirty'):
        try:
            _publish(plan, state, checkpoint, field='rollback_publication')
            changes = [change for change in state.get('dns_changes', [])
                       if change['owner'] + ' ' + change['type'] in restored]
            verification = _verify_dns_changes(plan, changes, field='before')
            state['rollback_verification'] = verification
            pending = not verification['ok']
            _checkpoint(state, checkpoint)
        except (MailError, dns_sync.Blocked) as exc:
            errors.append(str(exc) if isinstance(exc, MailError) else 'DNS geri alma yayını doğrulanamadı')
    if not errors and not pending and not plan.get('dns_only'):
        previous = plan['snapshot']['registry']
        if previous:
            write_registry(previous, root)
        else:
            path = _root(root) / 'mail-domains' / (name + '.json')
            current = _read_json(path, {})
            if current and current.get('selector') == plan['selector']:
                _safe_path(path).unlink()
    warnings = []
    if state.get('account_creation_started'):
        warnings.append('Mail hesabı ve iletiler korundu; hesap otomatik silinmez')
    if state.get('key_created'):
        warnings.append('DKIM özel anahtarı kurtarma için korundu')
    return {'ok': not errors and not pending,
            'state': 'rollback-blocked' if errors else 'rollback-pending' if pending else 'rolled-back',
            'message': ('Geri alma başka değişiklikleri korumak için durdu' if errors else
                        'Geri alma yerelde doğrulandı; ikincil DNS eşleşmesi bekleniyor' if pending else 'Kayıtlar geri alındı'),
            'restored': restored, 'errors': errors, 'warnings': warnings,
            'verification': state.get('rollback_verification'), 'pending': pending}


def inspect_domain(name, root=None):
    """Read-only drift evidence for the monitor; no key generation or DNS writes."""
    name = domain(name)
    settings = mail_config.settings(root=root)
    record = read_registry(name, root)
    if name in settings.get('pending_domains', []):
        return {'domain': name, 'status': 'awaiting-decision', 'ready': False,
                'reason': 'Kullanıcı kararı bekleniyor', 'checks': [], 'can_reapply': False}
    if not record:
        return {'domain': name, 'status': 'unmanaged', 'ready': False,
                'reason': 'Mail şablonu kaydı yok', 'checks': [], 'can_reapply': False}
    if record.get('profile') == 'none':
        return record
    info = signer_info(name, settings)
    expected = record.get('selector')
    matches = bool(expected) and info['selector'] == expected
    reason = 'İmzalayıcı seçicisi eşleşiyor' if matches else 'İmzalayıcı seçicisi değişmiş'
    try:
        path = Path(info['key_path']) if info.get('key_path') else _key_paths(settings, name, expected)[1]
        key = public_key_from_private(path)
        expected_key = record.get('public_key')
        if expected_key and key != expected_key:
            matches, reason = False, 'Dosyadaki açık anahtar değişmiş'
        authority = record.get('verification_servers') or [settings.get('primary_ns'), settings.get('secondary_ns')]
        for server in tuple(authority) + PUBLIC_RESOLVERS:
            values = query(expected + '._domainkey.' + name, 'TXT', server)
            if len(values) != 1 or public_key_from_txt(values[0]) != key:
                matches, reason = False, 'DNS ve dosyadaki DKIM anahtarının tamamı eşleşmiyor'
    except (MailError, OSError, ValueError):
        matches, reason = False, 'Anahtar dosyası veya DNS doğrulanamadı'
    return dict(record, domain=name, status='ready' if matches else 'drift', ready=matches,
                reason=reason, can_reapply=True,
                drift={'ok': matches, 'reason': reason, 'selector': info.get('selector')})


def adopt_existing(name, root=None):
    """Enroll a proven installed signer without changing mail or DNS settings."""
    name = domain(name)
    settings = mail_config.settings(root=root)
    if name in settings.get('pending_domains', []):
        return {'domain': name, 'status': 'awaiting-decision', 'ready': False,
                'reason': 'Kullanıcı kararı bekleniyor', 'checks': [], 'can_reapply': False}
    prior = read_registry(name, root)
    if prior:
        return inspect_domain(name, root)
    info = signer_info(name, settings)
    if not settings.get('dkim_supported') or not info.get('selector'):
        return {'domain': name, 'status': 'unmanaged', 'ready': False,
                'reason': 'Alan adının yerel imzalayıcı yapısı doğrulanamadı', 'can_reapply': False, 'checks': []}
    path = Path(info['key_path'])
    # Existing selectors, including default, may be observed in their actual
    # location. Provisioning never guesses a new location for an existing key.
    key = public_key_from_private(path)
    try:
        accounts = mailbox_list(name)
    except MailError:
        accounts = []
    zone = zone_state(name, settings)
    authority = _external_authority(name) if zone['mode'] == 'external' else {
        'zone': zone['zone'], 'servers': [settings.get('primary_ns'), settings.get('secondary_ns')]}
    record = {'domain': name, 'profile': 'self-hosted', 'selector': info['selector'],
              'key_path': str(path), 'public_key': key, 'dns_mode': zone['mode'], 'dns_zone': authority['zone'],
              'verification_servers': (authority['servers'] + [None, None])[:2],
              'account': accounts[0] if accounts else '', 'monitor_only': True,
              'managed': False, 'updated_at': time.time(), 'checks': [], 'ready': False}
    write_registry(record, root)
    return inspect_domain(name, root)


def retire_expired(root=None, now=None):
    """Delete only journaled old DKIM RRsets after seven days and a healthy new key.

    Caller must hold the same DNS/signer locks as provisioning. External records
    are returned as manual instructions; they are never sent to pdnsutil.
    """
    now = time.time() if now is None else float(now)
    settings = mail_config.settings(root=root)
    results = []
    for record in read_registry(root=root):
        if record.get('server') == 'hetzner':
            continue
        results.extend(_retire_record(record, settings, lambda name: inspect_domain(name, root), now, root))
    return results


def _retire_record(record, settings, inspector, now, root, writer=None):
    name = domain(record['domain'])
    zone_name = domain(record.get('dns_zone', name))
    persist = writer if writer is not None else lambda value: write_registry(value, root)
    if name in settings.get('pending_domains', []):
        return []
    results = []
    for entry in record.get('retired_keys', []):
        if entry.get('removed_at') or float(entry.get('delete_after', now + 1)) > now:
            continue
        selector = str(entry.get('selector', ''))
        if not SELECTOR.fullmatch(selector) or selector == record.get('selector'):
            continue
        owner = selector + '._domainkey.' + name
        if (entry.get('dns_mode') == 'external' or record.get('dns_mode') == 'external'
                or any(name == value or name.endswith('.' + value) for value in settings.get('external_domains', {}))):
            results.append({'domain': name, 'selector': selector, 'state': 'manual',
                            'message': 'Eski DKIM kaydını harici DNS üzerinden kaldırın', 'owner': owner, 'type': 'TXT'})
            continue
        try:
            live = inspector(name)
            if (not isinstance(live, dict) or not live.get('ready') or live.get('domain') != name
                    or live.get('selector') != record.get('selector')
                    or not record.get('public_key') or live.get('public_key') != record['public_key']
                    or not record.get('local_signature', {}).get('ok')):
                raise MailError('Yeni DKIM anahtarı doğrulanmadı; eski kayıt korundu')
            authority = zone_state(name, settings)
            if authority['mode'] != 'local-primary' or authority['zone'] != zone_name:
                raise MailError('DNS yetkisi değişmiş; eski DKIM kaydı yazılmadan korundu')
            zone = dns_sync.zones().get(zone_name, {})
            if zone.get('kind') not in ('MASTER', 'PRIMARY') or zone.get('master'):
                raise MailError('Eski DKIM kaydı yalnızca yerel birincilde kaldırılabilir')
            rows = _rrset(_current_records(zone_name), owner, 'TXT')
            expected = entry.get('records', [])
            if rows:
                if not expected or not _same_rrset(rows, expected):
                    raise MailError('Eski DKIM kaydı değişmiş; otomatik kaldırılmadı')
                backup = _root(root) / 'snapshots' / name / ('retire-' + selector + '-' + str(int(now)) + '.json')
                if not backup.exists():
                    _write_json(backup, {'domain': name, 'owner': owner, 'records': rows, 'created_at': now})
                entry['cleanup_started_at'] = now
                entry.pop('publication', None)
                persist(record)
                _write_rrset(zone_name, owner, 'TXT', [])
                if _rrset(_current_records(zone_name), owner, 'TXT'):
                    raise MailError('Eski DKIM kaydının silinmesi okunarak doğrulanamadı')
            plan = {'domain': name, 'dns_zone': zone_name, 'settings': settings, 'dns_mode': 'local-primary'}
            if entry.get('cleanup_started_at'):
                _publish(plan, entry, lambda unused: persist(record), field='publication')
            verification = _verify_dns_changes(plan, [{'owner': owner, 'type': 'TXT', 'after': []}])
            entry['cleanup_verification'] = verification
            if verification['ok']:
                entry['removed_at'] = now
                results.append({'domain': name, 'selector': selector, 'state': 'removed',
                                'message': 'Yedi günlük eski DKIM kaydı iki DNS sunucusunda kaldırıldı'})
            else:
                results.append({'domain': name, 'selector': selector, 'state': 'pending',
                                'message': 'Eski DKIM kaydı yerelde kaldırıldı; ikincil doğrulaması bekleniyor'})
            persist(record)
        except (MailError, dns_sync.Blocked, OSError, ValueError, TypeError, KeyError):
            results.append({'domain': name, 'selector': selector, 'state': 'warning',
                            'message': 'Eski DKIM kaydı temizliği doğrulanamadı; tamamlandı sayılmadı'})
    return results


def retire_primary_dns(record, inspector, now=None, root=None):
    """Retire mirrored Hetzner keys using a fresh trusted SSH inspector.

    Caller holds Netcup DNS/signer locks. The local mirror is checkpointed before
    every mutation, so a lost remote response or process exit can be resumed.
    """
    if not callable(inspector) or not isinstance(record, dict):
        raise MailError('Uzak imzalayıcı denetimi gerekli')
    if record.get('server') != 'hetzner' or record.get('dns_server') != 'netcup':
        raise MailError('Merkezî mail DNS kaydı doğrulanamadı')
    settings = mail_config.settings(root=root)
    if settings.get('role') != 'netcup':
        raise MailError('Eski mail DNS kayıtlarını yalnız Netcup kaldırabilir')
    updated = copy.deepcopy(record)
    def mirror(value):
        path = _root(root) / 'mail-remote-registry' / 'hetzner' / (domain(value['domain']) + '.json')
        _write_json(path, value)
    results = _retire_record(updated, settings, inspector,
                             time.time() if now is None else float(now), root, writer=mirror)
    return {'record': updated, 'results': results}


def health_check(plan, root=None):
    """Read-only health gate between domains in one submitted bulk request."""
    checks = []
    try:
        web_unit = None
        for candidate in ('lsws.service', 'lshttpd.service'):
            if command(['systemctl', 'show', candidate, '--property=LoadState', '--value'], 10).strip() == 'loaded':
                web_unit = candidate
                break
        units = ['lscpd.service']
        if web_unit:
            units.append(web_unit)
        else:
            checks.append({'name': 'ols', 'ok': False, 'reason': 'Web servisinin kimliği doğrulanamadı'})
        if plan.get('dns_mode') == 'local-primary':
            units.append('pdns.service')
        if plan.get('profile') == 'self-hosted':
            units.extend(('opendkim.service', 'dovecot.service', 'postfix.service'))
        for unit in units:
            try:
                command(['systemctl', 'is-active', '--quiet', unit], 10)
                checks.append({'name': unit, 'ok': True, 'reason': 'Etkin'})
            except MailError:
                checks.append({'name': unit, 'ok': False, 'reason': 'Servis etkin değil'})
    except MailError:
        checks.append({'name': 'services', 'ok': False, 'reason': 'Servis sağlığı doğrulanamadı'})
    ok = bool(checks) and all(item['ok'] for item in checks)
    return {'ok': ok, 'checks': checks,
            'message': 'Sunucu servisleri sağlıklı' if ok else 'Servis sağlığı doğrulanamadı; toplu iş duraklatıldı'}
