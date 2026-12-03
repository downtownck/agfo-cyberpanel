"""Ephemeral Hetzner mail RPC with private, durable side-effect receipts.

Only the Netcup queue schedules work. The peer stores checkpoints and mail
evidence, never installs this source, a panel, a service or a timer.
"""
import contextlib
import copy
import datetime
import fcntl
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import stat
import tempfile
import time

import mail_config
import mail_monitor
import mail_template
from domain_manager import domain

ROOT = Path('/var/lib/agfo/domain-manager/ssh-mail')
ROOT_UID = 0
PROTOCOL = 1
MAX_BYTES = 4194304
MAX_JOBS = 2000
JOB_ID = re.compile(r'[0-9a-f]{16}')
HASH = re.compile(r'[0-9a-f]{64}')
ACTIONS = frozenset(('preview', 'step', 'rollback', 'health', 'audit', 'status',
                     'config', 'capabilities', 'credential', 'inspect', 'inventory', 'mailbox'))
# Actions whose request or answer may carry an account password. They are
# never written to a job record; the password travels once and is forgotten.
SECRET_ACTIONS = frozenset(('credential', 'mailbox'))
VERIFICATION = frozenset(('propagation', 'local_signature', 'result'))
CENTRAL_FIELDS = frozenset(('propagation', 'ns2', 'records', 'external_records', 'warnings'))
SECRET_FIELDS = frozenset(('password', 'passwd', 'secret', 'token', 'private_key', 'private_pem'))
MODULES = ('domain_manager', 'dns_sync', 'primary_dns', 'mail_config',
           'mail_template', 'mail_monitor', 'mail_remote', 'mailboxes')


class RemoteError(mail_template.MailError):
    def __init__(self, message, state=None):
        super().__init__(message)
        self.state = state


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _hash(value):
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _no_secrets(value):
    if isinstance(value, dict):
        for name, child in value.items():
            if str(name).lower() in SECRET_FIELDS:
                raise RemoteError('Gizli hesap bilgisi uzak iş kaydına yazılamaz')
            _no_secrets(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _no_secrets(child)
    elif isinstance(value, str) and 'PRIVATE KEY-----' in value:
        raise RemoteError('Özel anahtar uzak iş kaydına yazılamaz')


def _private(path, directory=False):
    path = Path(path)
    info = path.lstat()
    if (path.resolve() != path.absolute() or
            not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)) or
            info.st_uid != ROOT_UID or info.st_mode & 0o077 or
            (not directory and info.st_nlink != 1)):
        raise RemoteError('Uzak mail işlem dosyasının sahipliği veya izinleri geçersiz')


def _directory(path):
    path = Path(path)
    if path.exists() or path.is_symlink():
        _private(path, True)
        return
    missing = []
    current = path
    while not current.exists() and not current.is_symlink():
        missing.append(current)
        current = current.parent
    info = current.lstat()
    if (current.resolve() != current.absolute() or not stat.S_ISDIR(info.st_mode) or
            info.st_uid != ROOT_UID or info.st_mode & 0o022):
        raise RemoteError('Uzak mail işlem dizininin üst yolu doğrulanamadı')
    for item in reversed(missing):
        item.mkdir(mode=0o700)
        _private(item, True)


def _read(path):
    _private(path)
    if path.stat().st_size > MAX_BYTES:
        raise RemoteError('Uzak mail işlem kaydı boyutu geçersiz')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise RemoteError('Uzak mail işlem kaydı biçimi geçersiz')
    return value


def _write(path, value):
    _private(path.parent, True)
    if path.exists() or path.is_symlink():
        _private(path)
    encoded = (_json(value) + '\n').encode('utf-8')
    if len(encoded) > MAX_BYTES:
        raise RemoteError('Uzak mail işlem kaydı boyutu aşıldı')
    fd, temporary = tempfile.mkstemp(prefix='.mail-rpc-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(str(path.parent), os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        if _read(path) != value:
            raise RemoteError('Yazılan uzak mail işlem kaydı yeniden okunarak doğrulanamadı')
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextlib.contextmanager
def _locked(root):
    _directory(root)
    path = root / 'rpc.lock'
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as handle:
        _private(path)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RemoteError('Hetzner üzerinde başka bir mail adımı çalışıyor; kaldığı yerden yeniden deneyin')
        yield


@contextlib.contextmanager
def _external_settings():
    """The secondary may read public DNS, but no mail RPC may write its zones."""
    original = mail_config.settings
    def effective(*args, **kwargs):
        value = copy.deepcopy(original(*args, **kwargs))
        value['dns_mode'] = 'external'
        return value
    mail_config.settings = effective
    try:
        yield
    finally:
        mail_config.settings = original


def _identity(root):
    if os.geteuid() != ROOT_UID:
        raise RemoteError('Uzak mail işlemi yetkili kullanıcıyla çalışmalıdır')
    if mail_config.server_role(root=root) != 'hetzner':
        raise RemoteError('Uzak mail sunucusunun Hetzner kimliği doğrulanamadı')


def _safe_error(exc):
    if isinstance(exc, (RemoteError, mail_template.MailError, mail_config.ConfigError)):
        return str(exc)[:400]
    return 'Uzak mail işlemi tamamlanamadı (' + type(exc).__name__ + ')'


def _job_id(value):
    if not isinstance(value, str) or not JOB_ID.fullmatch(value):
        raise RemoteError('Uzak mail iş kimliği geçersiz')
    return value


def _plan(value):
    if (not isinstance(value, dict) or not HASH.fullmatch(str(value.get('fingerprint', ''))) or
            value.get('dns_mode') != 'external' or value.get('settings', {}).get('role') != 'hetzner' or
            value.get('snapshot', {}).get('zone', {}).get('mode') != 'external'):
        raise RemoteError('Uzak mail planı veya DNS yetkisi doğrulanamadı')
    domain(value.get('domain', ''))
    _no_secrets(value)
    return value


def _journal(root, data, source):
    job_id = _job_id(data.get('job_id'))
    plan = _plan(data.get('plan'))
    folder = root / 'receipts'
    _directory(folder)
    path = folder / (job_id + '.json')
    signature = _hash(plan)
    if path.exists() or path.is_symlink():
        record = _read(path)
        if (record.get('job_id') != job_id or record.get('plan_hash') != signature or
                record.get('source_fingerprint') != source):
            raise RemoteError('Uzak mail işi başka plan veya yazılım sürümüne ait; yeni inceleme gerekir')
    else:
        if sum(1 for ignored in folder.glob('*.json')) >= MAX_JOBS:
            raise RemoteError('Uzak mail işlem kaydı sınırı doldu; kayıtlar incelenmeli')
        record = {'job_id': job_id, 'domain': plan['domain'], 'account': plan.get('account', ''), 'plan_hash': signature,
                  'source_fingerprint': source, 'created_at': time.time(),
                  'state': {'job_id': job_id}, 'steps': {}}
        _write(path, record)
    return path, record, plan


def _step(root, data, source, rollback=False):
    path, record, plan = _journal(root, data, source)
    step_id = 'rollback' if rollback else data.get('step_id')
    if not rollback and step_id not in mail_template.STEPS:
        raise RemoteError('Uzak mail adımı geçersiz')
    if not rollback and record.get('rolled_back'):
        raise RemoteError('Geri alınmış uzak mail işi yeniden uygulanamaz')
    # Rollback checks exact owned before/after values itself. A failed daemon
    # or changed milter route must not prevent restoring those owned rows.
    if not rollback:
        _guard_signer(plan, root)
    epoch = data.get('epoch', 0)
    if type(epoch) is not int or not 0 <= epoch <= 10000:
        raise RemoteError('Uzak mail doğrulama sırası geçersiz')
    cache_key = step_id + (':' + str(epoch) if step_id in VERIFICATION else '')
    previous = record['steps'].get(cache_key, {})
    if previous.get('state') == 'completed':
        return {'result': previous['result'], 'state': record['state'], 'replayed': True}
    central = data.get('central', {})
    if (not isinstance(central, dict) or set(central) - CENTRAL_FIELDS or
            (central and step_id != 'result')):
        raise RemoteError('Merkezi DNS kanıtı bu uzak mail adımına ait değil')
    _no_secrets(central)
    state = copy.deepcopy(record['state'])
    state.update(copy.deepcopy(central))
    def checkpoint(value):
        _no_secrets(value)
        if value.get('job_id') != record['job_id']:
            raise RemoteError('Uzak mail checkpoint kimliği değişti')
        record['state'] = copy.deepcopy(value)
        record['updated_at'] = time.time()
        _write(path, record)
    record['steps'][cache_key] = {'state': 'running', 'started_at': time.time()}
    checkpoint(state)
    try:
        if rollback:
            result = mail_template.rollback(plan, state, root=root, checkpoint=checkpoint)
        else:
            result = mail_template.execute_step(plan, step_id, state, root=root, checkpoint=checkpoint)
        if not isinstance(result, dict):
            raise RemoteError('Uzak mail adımının sonucu doğrulanamadı')
        _no_secrets(result)
        checkpoint(state)
        completed = not rollback or (result.get('ok') is not False and result.get('state') != 'rollback-blocked')
        record['steps'][cache_key].update(state='completed' if completed else 'failed', result=result)
        if rollback and completed:
            record['rolled_back'] = True
        checkpoint(state)
        return {'result': result, 'state': record['state'], 'replayed': False}
    except Exception as exc:
        record['steps'][cache_key].update(state='failed', message=_safe_error(exc))
        checkpoint(state)
        raise RemoteError(_safe_error(exc), state=copy.deepcopy(record['state'])) from exc


def _credential(root, data):
    job_id = _job_id(data.get('job_id'))
    record = _read(root / 'receipts' / (job_id + '.json'))
    if record.get('job_id') != job_id:
        raise RemoteError('Uzak hesap iş kaydı doğrulanamadı')
    state = record.get('state', {})
    if not state.get('account_created'):
        raise RemoteError('Oluşturulduğu doğrulanmış bir uzak hesap şifresi yok')
    secret_path = root / 'mail-secrets' / (job_id + '.json')
    action = data.get('operation', 'read')
    if action not in ('read', 'ack'):
        raise RemoteError('Uzak hesap şifresi işlemi geçersiz')
    if record.get('credential_ack'):
        if action == 'ack' and data.get('receipt') == record['credential_ack']:
            if secret_path.exists() or secret_path.is_symlink():
                secret = _read(secret_path)
                proof = _hash({'job_id': job_id, 'account': secret.get('account'), 'password': secret.get('password')})
                if proof != record['credential_ack']:
                    raise RemoteError('Teslim edilmiş uzak hesap şifresi başka işlemde değişti')
                secret_path.unlink()
            return {'acknowledged': True}
        raise RemoteError('Uzak hesap şifresi merkezi sunucuya zaten teslim edildi')
    secret = _read(secret_path)
    if (secret.get('job_id', job_id) != job_id or not isinstance(secret.get('password'), str) or
            not 16 <= len(secret['password']) <= 256 or not isinstance(secret.get('account'), str) or
            secret.get('account') != record.get('account') or
            state.get('secret_ref', secret_path.name) != secret_path.name):
        raise RemoteError('Uzak hesap şifresi kaydı doğrulanamadı')
    receipt = _hash({'job_id': job_id, 'account': secret['account'], 'password': secret['password']})
    if action == 'read':
        return {'account': secret['account'], 'password': secret['password'], 'receipt': receipt}
    if data.get('receipt') != receipt:
        raise RemoteError('Uzak hesap şifresi teslim kanıtı eşleşmiyor')
    # Persist the acknowledgement first. A lost ACK response can be retried;
    # the central private file already exists before the caller sends ACK.
    record['credential_ack'] = receipt
    record['updated_at'] = time.time()
    _write(root / 'receipts' / (job_id + '.json'), record)
    secret_path.unlink()
    return {'acknowledged': True}


def _inventory(data, root):
    names = data.get('domains', [data.get('domain')] if data.get('domain') else [])
    if not isinstance(names, list) or not 1 <= len(names) <= 100:
        raise RemoteError('Uzak mail envanterinde 1–100 alan adı gerekir')
    settings = mail_config.settings(root=root)
    rows = []
    for name in names:
        name = domain(name)
        registered = mail_template.cyberpanel_domain(name)
        accounts = mail_template.mailbox_list(name)
        signer = mail_template.signer_info(name, settings) if settings.get('dkim_supported') else {}
        rows.append({'domain': name, 'registered': registered.get('registered') is True,
                     'mailbox_count': len(accounts), 'signer_present': bool(signer.get('selector')),
                     'selector': signer.get('selector', '')})
    return {'server': 'hetzner', 'domains': rows}


def _socket(value, daemon=False, queue_directory=''):
    value = value.strip()
    if value.startswith(('local:', 'unix:')):
        path = value.split(':', 1)[1]
        if not path.startswith('/') or '..' in Path(path).parts:
            return None
        return ('unix', str(Path(path)))
    try:
        kind, endpoint = value.split(':', 1)
        if kind not in ('inet', 'inet6'):
            return None
        if daemon:
            port, host = endpoint.split('@', 1)
        else:
            host, port = endpoint.rsplit(':', 1)
        host = host.strip('[]').lower()
        if host != 'localhost' and not ipaddress.ip_address(host).is_loopback:
            return None
        number = int(port)
        if not 1 <= number <= 65535:
            return None
        return ('inet', 'loopback', number)
    except (ValueError, TypeError):
        return None


def _matches_milter(value, socket_value, queue_directory):
    if not socket_value:
        return False
    for item in re.split(r'[\s,]+', value.strip()):
        parsed = _socket(item)
        if parsed == socket_value:
            return True
        if parsed and parsed[0] == 'unix' and socket_value[0] == 'unix' and queue_directory.startswith('/'):
            if str(Path(queue_directory) / parsed[1].lstrip('/')) == socket_value[1]:
                return True
    return False


def _capabilities(root):
    settings = mail_config.settings(root=root)
    tools = {name: shutil.which(name) is not None for name in
             ('opendkim-genkey', 'opendkim-testmsg', 'openssl', 'postconf', 'doveadm', 'sendmail', 'cyberpanel')}
    result = {'server': 'hetzner', 'signer': settings.get('signer'),
              'dkim_supported': settings.get('dkim_supported') is True,
              'keytable': settings.get('keytable'), 'signingtable': settings.get('signingtable'),
              'key_root': settings.get('key_root'), 'dns_writes': False, 'tools': tools,
              'opendkim_active': False, 'smtpd_milter_match': False, 'local_milter_match': False,
              'socket_kind': 'unknown', 'socket': 'Doğrulanamadı',
              'smtpd_milters': 'Doğrulanamadı', 'non_smtpd_milters': 'Doğrulanamadı',
              'supported': False, 'checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}
    try:
        mail_config._safe_path(mail_config.OPENDKIM)
        sockets = []
        for line in mail_config.OPENDKIM.read_text(encoding='utf-8').splitlines():
            words = shlex.split(line, comments=True)
            if words and words[0].lower() == 'socket':
                sockets.append(words[1:])
        if len(sockets) != 1 or len(sockets[0]) != 1:
            raise RemoteError('OpenDKIM bağlantı ayarı açıkça doğrulanamadı')
        raw_socket = sockets[0][0]
        smtp = mail_config.command(['postconf', '-h', 'smtpd_milters'])
        local = mail_config.command(['postconf', '-h', 'non_smtpd_milters'])
        if local.strip() in ('$smtpd_milters', '${smtpd_milters}'):
            local = smtp
        queue_directory = mail_config.command(['postconf', '-h', 'queue_directory'])
        parsed = _socket(raw_socket, daemon=True)
        result['socket_kind'] = parsed[0] if parsed else 'unknown'
        result['socket'] = ('unix:<yerel-soket>' if parsed and parsed[0] == 'unix' else
                            'inet:<yerel-adres>:' + str(parsed[2]) if parsed else 'Doğrulanamadı')
        result['smtpd_milter_match'] = _matches_milter(smtp, parsed, queue_directory)
        result['local_milter_match'] = _matches_milter(local, parsed, queue_directory)
        result['smtpd_milters'] = 'OpenDKIM ile eşleşiyor' if result['smtpd_milter_match'] else 'OpenDKIM ile eşleşmiyor'
        result['non_smtpd_milters'] = 'OpenDKIM ile eşleşiyor' if result['local_milter_match'] else 'OpenDKIM ile eşleşmiyor'
        result['milter_fingerprint'] = _hash({'socket': raw_socket, 'smtpd': smtp, 'local': local,
                                             'queue_directory': queue_directory})
        result['opendkim_active'] = mail_config.command(['systemctl', 'is-active', 'opendkim']) == 'active'
    except (RemoteError, mail_config.ConfigError, OSError, ValueError) as exc:
        result['reason'] = _safe_error(exc)
    result['supported'] = bool(result['dkim_supported'] and all(tools.values()) and
                               result['opendkim_active'] and result['local_milter_match'])
    if result['supported']:
        result['reason'] = 'OpenDKIM tabloları ve yerel gönderim imza yolu doğrulandı'
    elif not result.get('reason'):
        result['reason'] = ('OpenDKIM tablo yapısı doğrulanamadı' if not result['dkim_supported'] else
                            'Gerekli mail araçları eksik' if not all(tools.values()) else
                            'OpenDKIM çalışmıyor' if not result['opendkim_active'] else
                            'Yerel gönderimin OpenDKIM imza yolu doğrulanamadı')
    return result


def _guard_signer(plan, root):
    if plan.get('profile') != 'self-hosted':
        return
    capabilities = _capabilities(root)
    if not capabilities.get('supported'):
        raise RemoteError(capabilities.get('reason') or 'Hetzner imzalayıcı yapısı önce incelenmeli')
    current = mail_config.settings(root=root)
    for key in ('signer', 'keytable', 'signingtable', 'key_root'):
        if current.get(key) != plan.get('settings', {}).get(key):
            raise RemoteError('Onaydan sonra Hetzner imzalayıcı yapısı değişti; yeni plan gerekir')


def worker(request, root=None):
    """One authenticated SSH invocation. The optional path is for isolated checks."""
    root = ROOT if root is None else Path(root)
    try:
        if (not isinstance(request, dict) or request.get('protocol') != PROTOCOL or
                request.get('target') != 'hetzner' or request.get('action') not in ACTIONS or
                not HASH.fullmatch(str(request.get('source_fingerprint', '')))):
            raise RemoteError('Uzak mail çağrısı doğrulanamadı')
        data = request.get('data', {})
        if not isinstance(data, dict) or len(_json(data).encode('utf-8')) > MAX_BYTES:
            raise RemoteError('Uzak mail çağrısı boyutu veya biçimi geçersiz')
        action = request['action']
        if action != 'mailbox':
            _no_secrets(data)
        _identity(root)
        with _locked(root), _external_settings():
            if action in ('step', 'rollback'):
                result = _step(root, data, request['source_fingerprint'], action == 'rollback')
            elif action == 'preview':
                request_data = data.get('request')
                if isinstance(request_data, dict) and request_data.get('profile', 'self-hosted') == 'self-hosted':
                    capabilities = _capabilities(root)
                    if not capabilities.get('supported'):
                        raise RemoteError(capabilities.get('reason') or 'Hetzner imzalayıcı yapısı önce incelenmeli')
                result = mail_template.preview(data.get('request'), root=root)
                _plan(result)
            elif action == 'credential':
                result = _credential(root, data)
            elif action == 'config':
                result = (mail_config.save_settings(data['settings'], root=root) if 'settings' in data else
                          mail_config.public_settings(root=root))
            elif action == 'capabilities':
                result = _capabilities(root)
            elif action == 'inventory':
                result = _inventory(data, root)
            elif action == 'inspect':
                result = mail_template.inspect_domain(domain(data.get('domain', '')), root=root)
            elif action == 'health':
                result = mail_template.health_check(_plan(data.get('plan')), root=root)
            elif action == 'audit':
                result = mail_monitor.audit(root=root, retire=False)
            elif action == 'mailbox':
                import mailboxes
                result = mailboxes.run(data)
            else:
                result = {'server': 'hetzner', 'settings': mail_config.public_settings(root=root),
                          'domains': mail_monitor.status(root=root)}
            if action not in SECRET_ACTIONS:
                _no_secrets(result)
            response = {'ok': True, 'result': result}
            if len(_json(response).encode('utf-8')) > MAX_BYTES:
                raise RemoteError('Uzak mail yanıtı boyutu aşıldı')
            return response
    except Exception as exc:
        response = {'ok': False, 'error': _safe_error(exc)}
        state = getattr(exc, 'state', None)
        if isinstance(state, dict):
            _no_secrets(state)
            response['state'] = state
        return response


def sources():
    app = Path(__file__).resolve().parent
    files = {}
    for name in MODULES:
        path = app / (name + '.py')
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_BYTES:
            raise RemoteError('Uzak mail yazılım kaynağı doğrulanamadı')
        files[path.name] = path.read_text(encoding='utf-8')
    # Always transfer canonical placeholders, never Netcup-rendered addresses.
    for profile in ('self-hosted', 'none'):
        path = app / 'templates' / 'mail' / (profile + '.source.json')
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 65536:
            raise RemoteError('Uzak mail şablon kaynağı doğrulanamadı')
        content = path.read_text(encoding='utf-8')
        files['templates/mail/' + profile + '.json'] = content
        files['templates/mail/' + profile + '.source.json'] = content
    if len(_json(files).encode('utf-8')) > 2 * MAX_BYTES:
        raise RemoteError('Uzak mail kaynak paketi çok büyük')
    return files


def payload(action, data=None):
    if action not in ACTIONS:
        raise RemoteError('Uzak mail eylemi izinli değil')
    data = {} if data is None else data
    if not isinstance(data, dict) or len(_json(data).encode('utf-8')) > MAX_BYTES:
        raise RemoteError('Uzak mail çağrısı biçimi veya boyutu geçersiz')
    if action != 'mailbox':
        _no_secrets(data)
    files = sources()
    request = {'protocol': PROTOCOL, 'target': 'hetzner', 'action': action,
               'data': data, 'source_fingerprint': _hash(files)}
    return ('import contextlib,hashlib,io,json,os,pathlib,sys,tempfile\n'
            'os.umask(0o077)\nsys.dont_write_bytecode=True\n'
            'files=json.loads(' + repr(_json(files)) + ')\n'
            'request=json.loads(' + repr(_json(request)) + ')\n'
            'encoded=json.dumps(files,ensure_ascii=False,sort_keys=True,separators=(",",":"))\n'
            'if hashlib.sha256(encoded.encode("utf-8")).hexdigest()!=request["source_fingerprint"]: raise SystemExit(1)\n'
            'with tempfile.TemporaryDirectory(prefix="agfo-dm-mail-") as folder:\n'
            ' os.chmod(folder,0o700)\n'
            ' for name,text in files.items():\n'
            '  path=pathlib.Path(folder)/name\n'
            '  if name.startswith("/") or ".." in pathlib.PurePosixPath(name).parts: raise SystemExit(1)\n'
            '  path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)\n'
            '  path.write_text(text,encoding="utf-8");path.chmod(0o600)\n'
            ' sys.path.insert(0,folder)\n'
            ' import mail_remote\n'
            ' with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):\n'
            '  response=mail_remote.worker(request)\n'
            'response["temporary_sources_cleaned"]=True\n'
            'print(json.dumps(response,ensure_ascii=False),flush=True)\n')


def call(action, data=None, root=None, timeout=None):
    import ssh_transport
    source = payload(action, data)
    limit = timeout if timeout is not None else (240 if action in ('step', 'rollback', 'audit') else 60)
    try:
        output = ssh_transport.run_python(source, timeout=limit, root=root)
    except Exception as exc:
        reason = str(exc)[:300] if isinstance(exc, getattr(ssh_transport, 'TransportError', ())) else type(exc).__name__
        raise RemoteError('Hetzner mail çağrısı tamamlanamadı: ' + reason) from exc
    if not isinstance(output, str) or len(output.encode('utf-8')) > MAX_BYTES:
        raise RemoteError('Uzak mail yanıtının boyutu doğrulanamadı')
    try:
        response = json.loads(output)
    except ValueError as exc:
        raise RemoteError('Uzak mail yanıtı okunamadı; son adımı yeniden doğrulayın') from exc
    if not isinstance(response, dict) or type(response.get('ok')) is not bool:
        raise RemoteError('Uzak mail yanıtı biçimi doğrulanamadı')
    if not response['ok']:
        _no_secrets(response)
        raise RemoteError(str(response.get('error') or 'Uzak mail işlemi tamamlanamadı')[:400], response.get('state'))
    result = response.get('result')
    if action not in SECRET_ACTIONS:
        _no_secrets(result)
    return result
