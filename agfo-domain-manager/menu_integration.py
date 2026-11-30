"""Own-menu integration with live structural and administrator-access checks.

The shared template never contains the bearer token. A small, independently
owned Django tag obtains it only for a live CyberPanel administrator session.
"""
import hashlib
import html
import json
import os
import re
import stat
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from token_auth import menu_url

START = '<!-- agfo-menu:agfo-domain-manager:start -->'
END = '<!-- agfo-menu:agfo-domain-manager:end -->'
TAG_PATH = Path('/usr/local/CyberCP/baseTemplate/templatetags/agfo_dm_menu.py')
MIRROR_PATH = Path('/var/lib/agfo/domain-manager-menu/access.json')
CONFIG_PATH = Path('/var/lib/agfo/domain-manager/panel-config.json')
# The upstream installer copies the compiled worker to CyberCP/bin/lswsgi:
# https://github.com/usmannasir/cyberpanel/blob/stable/install/install.py
# Keep the legacy fcgi-bin location exact; never accept arbitrary root Python
# processes or an unrelated executable merely beginning with "lswsgi".
WORKER_EXECUTABLES = frozenset(('/usr/local/CyberCP/bin/lswsgi',
                                '/usr/local/lscp/fcgi-bin/lswsgi'))
PREFIX = '\n{% load agfo_dm_menu %}\n{% agfo_dm_menu_url as agfo_dm_entry_url %}\n{% if agfo_dm_entry_url %}\n'
SUFFIX = '\n{% endif %}\n'
URL_VARIABLE = '{{ agfo_dm_entry_url }}'

# Standalone inside CyberPanel; imports no third-party package beyond its own
# installed Django. No secret or configurable file path is embedded here.
TAG_SOURCE = '''"""AGFO Domain Manager: administrator-only menu URL, no shared-template secret."""
import json, os, re, stat
from urllib.parse import urlencode, urlsplit, urlunsplit
from django import template
from plogical.acl import ACLManager
register = template.Library()
CONFIG = '/var/lib/agfo/domain-manager/panel-config.json'
MIRROR = '/var/lib/agfo/domain-manager-menu/access.json'

@register.simple_tag(takes_context=True)
def agfo_dm_menu_url(context):
    try:
        request = context.get('request')
        if request is None:
            return ''
        user_id = request.session.get('userID')
        if isinstance(user_id, bool) or not str(user_id).isdigit() or int(user_id) <= 0:
            return ''
        acl = ACLManager.loadedACL(int(user_id))
        if not isinstance(acl, dict) or type(acl.get('admin')) is not int or acl['admin'] != 1:
            return ''
        effective_uid = os.geteuid()
        source = CONFIG
        if effective_uid != 0:
            parent = os.lstat(os.path.dirname(MIRROR))
            if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0 or parent.st_mode & 0o022:
                return ''
            source = MIRROR
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'r') as handle:
            st = os.fstat(handle.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != effective_uid or
                    st.st_mode & 0o077):
                return ''
            cfg = json.load(handle)
        parsed = urlsplit(cfg.get('public_url', ''))
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or
                parsed.password or parsed.path not in ('', '/') or
                parsed.port != int(cfg.get('port', 8825)) or
                any(c.isspace() for c in parsed.netloc)):
            return ''
        base = urlunsplit(('https', parsed.netloc, '/', '', ''))
        auth = cfg.get('auth', {})
        if not isinstance(auth, dict):
            return ''
        if auth.get('token_login') is False:
            return base
        token = auth.get('login_token')
        if (auth.get('token_login') is not True or not isinstance(token, str) or
                re.fullmatch(r'[A-Za-z0-9_-]{32,256}', token) is None):
            return ''
        return base + '?' + urlencode({'token': token})
    except Exception:
        # Never reveal private config, ACL data, exception text or credentials.
        return ''
'''


class _Elements(HTMLParser):
    VOID = set('area base br col embed hr img input link meta param source track wbr'.split())

    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0]
        for m in re.finditer('\n', source):
            self.lines.append(m.end())
        self.stack, self.nodes = [], []
        self.feed(source)
        self.close()

    def source_offset(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text()
        node = {'tag': tag, 'attrs': attrs, 'raw': raw, 'start': self.source_offset(),
                'open_end': self.source_offset() + len(raw), 'end': None,
                'parent': self.stack[-1] if self.stack else None}
        self.nodes.append(node)
        if tag in self.VOID:
            node['end'] = node['open_end']
        else:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.stack and self.stack[-1]['start'] == self.source_offset():
            self.stack.pop()['end'] = self.source_offset() + len(self.get_starttag_text())

    def handle_endtag(self, tag):
        index = next((i for i in range(len(self.stack) - 1, -1, -1)
                      if self.stack[i]['tag'] == tag), None)
        if index is not None:
            node = self.stack[index]
            node['end'] = self.source.find('>', self.source_offset()) + 1
            node['balanced'] = index == len(self.stack) - 1
            del self.stack[index:]


def _fragment(source, node):
    if node['end'] is None or not node.get('balanced', True):
        raise ValueError('Incomplete menu element; template unchanged')
    return source[node['start']:node['end']]


def _label(source, node):
    text = _fragment(source, node)
    return ' '.join(html.unescape(re.sub(r'<[^>]*>', '', text)).split())


def _safe_anchor(node):
    names = [name.lower() for name, value in node['attrs']]
    if names.count('href') != 1 or len(names) != len(set(names)):
        raise ValueError('Ambiguous menu link attributes; template unchanged')
    if any(name.startswith('on') for name in names):
        raise ValueError('Scripted menu link cannot be changed automatically')
    if '{%' in node['raw'] or ('{{' in node['raw'] and URL_VARIABLE not in node['raw']):
        raise ValueError('Dynamic menu link cannot be changed automatically')


def _link(source, node):
    _safe_anchor(node)
    raw = node['raw']
    pattern = r'(\bhref\s*=\s*)([\"\'])(.*?)\2'
    updated, count = re.subn(pattern, lambda m: m.group(1) + '"' + URL_VARIABLE + '"', raw,
                             count=1, flags=re.I | re.S)
    if count != 1:
        raise ValueError('Quoted menu href required')
    for attr, value in (('target', '_blank'), ('rel', 'noopener noreferrer')):
        rx = r'\b' + attr + r'\s*=\s*([\"\'])(.*?)\1'
        updated, count = re.subn(rx, attr + '="' + value + '"', updated, count=1, flags=re.I | re.S)
        if not count:
            updated = updated[:-1] + ' ' + attr + '="' + value + '">'
    return source[:node['start']] + updated + source[node['open_end']:]


def _marked(source):
    if source.count(START) != source.count(END) or source.count(START) > 1:
        raise ValueError('Unexpected Domain Manager menu markers; template unchanged')
    if START not in source:
        return None
    start, end = source.index(START), source.index(END)
    if end <= start:
        raise ValueError('Reversed Domain Manager menu markers')
    return start, end + len(END)


def strip_menu(source):
    bounds = _marked(source)
    if bounds is None:
        return source
    a, b = bounds
    if source[b:b + 1] == '\n':
        b += 1
    return source[:a] + source[b:]


def _wrap(fragment):
    return START + PREFIX + fragment + SUFFIX + END


def prepare_menu(source, cfg=None):
    """Inspect actual input structure before changing only this tool's entry.

    cfg, when supplied, is validated without being placed in the output.
    Existing own blocks/anchors are preferred. On a fresh install, clone only a
    fully parsed unique Package Runner leaf, using its actual parent structure.
    """
    if cfg is not None:
        menu_url(cfg)
    bounds = _marked(source)
    if bounds:
        a, b = bounds
        fragment = source[a + len(START):b - len(END)]
        if fragment.startswith(PREFIX) and fragment.endswith(SUFFIX):
            fragment = fragment[len(PREFIX):-len(SUFFIX)]
        fragment = fragment.strip('\n')
        parsed = _Elements(fragment)
        anchors = [n for n in parsed.nodes if n['tag'] == 'a']
        if len(anchors) != 1:
            raise ValueError('Own menu block must contain exactly one link')
        _fragment(fragment, anchors[0])
        new_fragment = _link(fragment, anchors[0])
        return source[:a] + _wrap(new_fragment) + source[b:]
    parsed = _Elements(source)
    own = [n for n in parsed.nodes if n['tag'] == 'a' and
           _label(source, n) == 'AGFO Domain Manager']
    if len(own) > 1:
        raise ValueError('Multiple Domain Manager links; template unchanged')
    if own:
        node = own[0]
        fragment = _fragment(source, node)
        anchor = next(n for n in _Elements(fragment).nodes if n['tag'] == 'a')
        return source[:node['start']] + _wrap(_link(fragment, anchor)) + source[node['end']:]
    seeds = [n for n in parsed.nodes if n['tag'] == 'a' and
             dict(n['attrs']).get('href') == '/package-runner/']
    if len(seeds) != 1:
        raise ValueError('Unique Package Runner anchor not found; template unchanged')
    seed = seeds[0]
    _safe_anchor(seed)
    parent = seed['parent']
    if parent and parent['tag'] == 'li':
        container = parent
        descendants = [n for n in parsed.nodes if n['start'] > parent['start'] and
                       n['start'] < (parent['end'] or parent['start']) and n['tag'] in ('a', 'li', 'ul')]
        if descendants != [seed]:
            raise ValueError('Package Runner list item is not a unique leaf')
    elif parent and parent['tag'] in ('nav', 'div'):
        container = seed
    else:
        raise ValueError('Package Runner parent structure not supported; template unchanged')
    fragment = _fragment(source, container)
    if '{{' in fragment or '{%' in fragment or '<script' in fragment.lower():
        raise ValueError('Dynamic Package Runner entry cannot be cloned')
    if _label(source, seed) != 'Package Runner':
        raise ValueError('Package Runner label is not exact; template unchanged')
    # Replace only the observed label; preserve its icon and all layout classes.
    if fragment.count('Package Runner') != 1:
        raise ValueError('Ambiguous Package Runner label; template unchanged')
    fragment = fragment.replace('Package Runner', 'AGFO Domain Manager')
    fragment = re.sub(r'\s+id\s*=\s*([\"\']).*?\1', '', fragment, flags=re.I | re.S)
    anchor = next(n for n in _Elements(fragment).nodes if n['tag'] == 'a')
    return source[:container['end']] + _wrap(_link(fragment, anchor)) + '\n' + source[container['end']:]


def _status(proc, pid):
    text = (proc / str(pid) / 'status').read_text()
    fields = {line.split(':', 1)[0]: line.split(':', 1)[1].split()
              for line in text.splitlines() if ':' in line}
    return int(fields['Uid'][1]), int(fields['PPid'][0])


def _lscpd_main_pid(proc):
    result = subprocess.run(['systemctl', 'show', '-p', 'MainPID', '--value', 'lscpd'],
                            check=True, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=5)
    value = result.stdout.strip()
    if not value.isdigit() or int(value) <= 1:
        raise ValueError('Active lscpd management service was not identified')
    pid = int(value)
    binary = proc / str(pid) / 'exe'
    exe = os.readlink(str(binary))
    if exe.endswith(' (deleted)'):
        exe = exe[:-10]
    st = binary.stat()
    if (exe != '/usr/local/lscp/bin/lscpd' or not stat.S_ISREG(st.st_mode) or
            st.st_uid != 0 or st.st_mode & 0o022 or _status(proc, pid)[0] != 0):
        raise ValueError('Unexpected lscpd management executable or owner')
    return pid


def worker_uids(proc=Path('/proc'), main_pid=None):
    """Effective UIDs of exact CyberPanel workers descended from live lscpd."""
    main_pid = _lscpd_main_pid(proc) if main_pid is None else main_pid
    found = set()
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            exe = os.readlink(str(entry / 'exe'))
            if exe.endswith(' (deleted)'):
                exe = exe[:-10]
            if exe not in WORKER_EXECUTABLES:
                continue
            args = (entry / 'cmdline').read_bytes().split(b'\0')
            module = b'/usr/local/CyberCP/CyberCP/wsgi.py'
            if not any(args[i:i + 2] == [b'-m', module] for i in range(len(args) - 1)):
                continue
            uid, parent = _status(proc, int(entry.name))
            seen = {int(entry.name)}
            for _ in range(64):
                if parent == main_pid:
                    found.add(uid)
                    break
                if parent <= 1 or parent in seen:
                    break
                seen.add(parent)
                parent = _status(proc, parent)[1]
        except (OSError, KeyError, IndexError, ValueError):
            continue
    if not found:
        raise ValueError('No active CyberPanel WSGI descendant of lscpd found')
    return found


def mirror_config(cfg):
    """Credential-only projection: no password hash, salt, IP policy or keys."""
    menu_url(cfg)
    return {'public_url': cfg['public_url'], 'port': int(cfg.get('port', 8825)),
            'auth': {'token_login': cfg['auth']['token_login'],
                     'login_token': cfg['auth']['login_token']}}


def _mirror_state(path=MIRROR_PATH):
    parent = path.parent
    if parent.is_symlink() or (parent.exists() and
            (not parent.is_dir() or parent.stat().st_uid != 0 or
             stat.S_IMODE(parent.stat().st_mode) != 0o711)):
        raise ValueError('Menu credential directory must be root-owned mode0711')
    if path.is_symlink():
        raise ValueError('Menu credential mirror must not be a symlink')
    if path.exists():
        st = path.stat()
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o600:
            raise ValueError('Menu credential mirror must be a private regular file')
        value = json.loads(path.read_text())
        if (not isinstance(value, dict) or set(value) != {'public_url', 'port', 'auth'} or
                not isinstance(value['auth'], dict) or set(value['auth']) != {'token_login', 'login_token'}):
            raise ValueError('Unrecognized menu credential mirror')
        mirror_config(value)
        return st.st_uid
    return None


def verify_worker_access(config_path, uids=None):
    st = config_path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o077:
        raise ValueError('Panel authentication file must be a private root-owned regular file')
    actual = worker_uids() if uids is None else set(uids)
    nonroot = actual - {0}
    if not actual or len(nonroot) > 1:
        raise ValueError('Management WSGI identity is missing or ambiguous')
    uid = next(iter(nonroot)) if nonroot else None
    return {'uids': sorted(actual), 'mirror_uid': uid}


def sync_mirror(cfg):
    """Refresh only an existing tracked location, never broaden original state.

    Startup may precede lscpd. Report a diagnostic then; do not stop the panel.
    Root-only workers revoke a stale nonroot mirror by taking ownership back.
    """
    if not MIRROR_PATH.exists() and not MIRROR_PATH.is_symlink():
        return {'ok': True, 'synced': False, 'reason': 'no-mirror-needed'}
    try:
        _mirror_state(MIRROR_PATH)
        access = verify_worker_access(CONFIG_PATH)
        uid = access['mirror_uid'] if access['mirror_uid'] is not None else 0
        atomic_text(MIRROR_PATH, json.dumps(mirror_config(cfg), indent=2) + '\n', 0o600, uid, 0)
        return {'ok': True, 'synced': True, 'worker_uid': uid}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'ok': False, 'synced': False, 'reason': 'worker-or-mirror-validation-failed'}


VALIDATE_SCRIPT = r'''
import importlib.util, inspect, json, os, sys, types
import django
django.setup()
from django.template import engines, Context
from django.apps import apps
from django.test import RequestFactory
from loginSystem.models import Administrator
from plogical.acl import ACLManager
payload = json.load(sys.stdin)
module = types.ModuleType('agfo_dm_menu_candidate')
exec(compile(payload['tag_source'], '<agfo-menu-candidate>', 'exec'), module.__dict__)
module.CONFIG = payload['config_path']
engine = engines['django'].engine
if not any(app.name == 'baseTemplate' and os.path.realpath(app.path) == os.path.realpath(payload['app_path'])
           for app in apps.get_app_configs()):
    raise RuntimeError('Menu tag parent is not the installed baseTemplate app')
if 'django.template.context_processors.request' not in engine.context_processors:
    raise RuntimeError('CyberPanel templates do not expose the authenticated request')
engine.template_libraries['agfo_dm_menu'] = module.register
engine.from_string(payload['template'])
fragment = engine.from_string(payload['fragment'])
cfg = json.load(open(payload['config_path']))
auth = cfg.get('auth', {})
secret = auth.get('login_token', '')
# Real live ACL results; no database writes, saved sessions or user creation.
accounts = list(Administrator.objects.all()[:1001])
if len(accounts) > 1000:
    raise RuntimeError('Too many accounts for bounded menu preflight')
admin_seen = False
factory = RequestFactory()
for account in accounts:
    acl = ACLManager.loadedACL(account.pk)
    if not isinstance(acl, dict) or type(acl.get('admin')) is not int or acl['admin'] not in (0, 1):
        raise RuntimeError('Unsupported live CyberPanel ACL result')
    request = factory.get('/')
    request.session = {'userID': account.pk}
    rendered = fragment.render(Context({'request': request, 'admin': 1}))
    if acl['admin'] == 1:
        admin_seen = True
        expected = module.agfo_dm_menu_url({'request': request})
        if not expected or (auth.get('token_login') is True and secret not in rendered):
            raise RuntimeError('Admin token link did not render')
    elif (secret and secret in rendered) or 'AGFO Domain Manager' in rendered:
        raise RuntimeError('Non-admin menu link was exposed')
if not admin_seen:
    raise RuntimeError('No live administrator available for menu render verification')
for context in ({}, {'admin': 1}, {'request': types.SimpleNamespace(session={}), 'admin': 1}):
    rendered = fragment.render(Context(context))
    if (secret and secret in rendered) or 'AGFO Domain Manager' in rendered:
        raise RuntimeError('Unauthenticated menu link was exposed')
# Exercise a denied ACL even on a single-admin installation.
request = factory.get('/')
request.session = {'userID': accounts[0].pk}
from unittest.mock import patch
with patch.object(ACLManager, 'loadedACL', return_value={'admin': 0}):
    denied = fragment.render(Context({'request': request, 'admin': 1}))
    if (secret and secret in denied) or 'AGFO Domain Manager' in denied:
        raise RuntimeError('Denied ACL exposed menu link')
print(json.dumps({'compiled': True, 'admin_visible': True, 'nonadmin_hidden': True}))
'''


def verify_candidate_mirror(config_path, cfg, uid):
    """Prove a credential-only candidate can be read as the actual WSGI UID.

    The original state is never made traversable. The short-lived candidate
    sits under a new root-owned directory beside the eventual mirror parent.
    The child prints only bounded verification flags, never file contents.
    """
    parent = MIRROR_PATH.parent.parent
    st = parent.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
        raise ValueError('Credential working-copy parent must be a trusted root directory')
    folder = Path(tempfile.mkdtemp(prefix='.agfo-menu-check-', dir=str(parent)))
    candidate = folder / 'access.json'
    try:
        folder.chmod(0o711)
        atomic_text(candidate, json.dumps(mirror_config(cfg)) + '\n', 0o600, uid, 0)
        script = r'''
import json, os, stat, sys
p=json.load(sys.stdin)
os.setgroups([])
os.setgid(65534)
os.setuid(p['uid'])
with open(p['candidate']) as f:
    s=os.fstat(f.fileno())
    assert s.st_uid == os.geteuid() and stat.S_IMODE(s.st_mode) == 0o600
    value=json.load(f)
assert set(value)=={'public_url','port','auth'}
assert set(value['auth'])=={'token_login','login_token'}
try:
    with open(p['original']) as f: f.read(1)
except PermissionError:
    pass
else:
    raise RuntimeError('Original configuration is unexpectedly accessible')
print(json.dumps({'readable':True,'original_private':True}))
'''
        result = subprocess.run(['/usr/bin/python3', '-c', script],
                                input=json.dumps({'uid': uid, 'candidate': str(candidate),
                                                  'original': str(config_path)}),
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        if result.returncode or json.loads(result.stdout) != {'readable': True, 'original_private': True}:
            raise ValueError('Actual WSGI identity cannot read the private credential candidate')
    finally:
        if candidate.exists():
            candidate.unlink()
        folder.rmdir()


def validate_live(template, config_path, tag_path=TAG_PATH, cfg=None, worker_access=None):
    access = verify_worker_access(config_path) if worker_access is None else worker_access
    if access['mirror_uid'] is not None:
        verify_candidate_mirror(config_path, cfg or json.loads(config_path.read_text()), access['mirror_uid'])
    package = tag_path.parent
    app = package.parent
    if not app.is_dir() or app.is_symlink():
        raise ValueError('CyberPanel baseTemplate app directory is unavailable')
    if package.is_symlink() or (package.exists() and not package.is_dir()):
        raise ValueError('CyberPanel templatetags path conflicts; template unchanged')
    init = package / '__init__.py'
    if init.is_symlink() or (init.exists() and not init.is_file()):
        raise ValueError('CyberPanel templatetags initializer conflicts; template unchanged')
    if tag_path.exists():
        if tag_path.is_symlink() or tag_path.read_text() != TAG_SOURCE:
            raise ValueError('Existing menu tag is not the owned implementation; unchanged')
    a, b = _marked(template)
    staged = None
    if cfg is not None:
        # Candidate authentication is tested without modifying the live config.
        # This file has the same private parent and permissions as the real file.
        fd, staged = tempfile.mkstemp(dir=str(config_path.parent), prefix='.menu-check-')
        with os.fdopen(fd, 'w') as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(cfg, handle)
    payload = {'template': template, 'fragment': template[a:b],
               'tag_source': TAG_SOURCE, 'config_path': staged or str(config_path),
               'app_path': str(app)}
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='CyberCP.settings')
    try:
        result = subprocess.run(['/usr/local/CyberCP/bin/python3', '-c', VALIDATE_SCRIPT],
                                input=json.dumps(payload), text=True, cwd='/usr/local/CyberCP',
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    finally:
        if staged:
            os.unlink(staged)
    if result.returncode:
        # Tracebacks can contain private server data; emit a bounded category.
        raise ValueError('Live Django/administrator menu preflight failed; template unchanged')
    proof = json.loads(result.stdout)
    if proof != {'compiled': True, 'admin_visible': True, 'nonadmin_hidden': True}:
        raise ValueError('Live menu preflight did not return valid evidence')
    return proof


def file_hash(path):
    if path.is_symlink():
        raise ValueError('Menu integration target is not a regular file')
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError('Menu integration target is not a regular file')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare_live(menu_path, config_path, cfg, tag_path=TAG_PATH, registry_path=None):
    """Prepare exact writes and live evidence for the installer's transaction.

    Never log the returned plan: the existing template might hold other tools'
    links. Parent backs up every returned path before calling apply_plan().
    """
    menu_path, config_path = Path(menu_path), Path(config_path)
    registry_path = (Path(registry_path) if registry_path is not None else
                     config_path.parent.parent / 'menu.d' / 'agfo-domain-manager.json')
    if file_hash(menu_path) is None:
        raise ValueError('Live CyberPanel menu template is missing')
    access = verify_worker_access(config_path)
    mirror_before_uid = _mirror_state(MIRROR_PATH)
    use_mirror = access['mirror_uid'] is not None or mirror_before_uid is not None
    original = menu_path.read_text()
    before = hashlib.sha256(original.encode()).hexdigest()
    observed = {str(menu_path): before, str(tag_path): file_hash(tag_path),
                str(registry_path): file_hash(registry_path),
                str(tag_path.parent / '__init__.py'): file_hash(tag_path.parent / '__init__.py')}
    if use_mirror:
        observed[str(MIRROR_PATH)] = file_hash(MIRROR_PATH)
    new = prepare_menu(original, cfg)
    proof = validate_live(new, config_path, tag_path=tag_path, cfg=cfg, worker_access=access)
    st = menu_path.stat()
    registry = json.loads(registry_path.read_text()) if registry_path.exists() else {}
    if not isinstance(registry, dict) or registry.get('slug', 'agfo-domain-manager') != 'agfo-domain-manager':
        raise ValueError('Unrecognized Domain Manager menu registry entry')
    registry.setdefault('label', 'AGFO Domain Manager')
    registry.setdefault('icon', 'fa-globe')
    registry.setdefault('order', 60)
    registry.update(slug='agfo-domain-manager', url_from=str(config_path), token_param=True,
                    target='blank', template_tag=str(tag_path), template=str(menu_path), auth_scope='cyberpanel-admin')
    candidates = {
        str(menu_path): (new, stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid),
        str(tag_path): (TAG_SOURCE, 0o644, 0, 0),
        str(registry_path): (json.dumps(registry, ensure_ascii=False, indent=2) + '\n', 0o600, 0, 0),
    }
    if use_mirror:
        uid = access['mirror_uid'] if access['mirror_uid'] is not None else 0
        candidates[str(MIRROR_PATH)] = (json.dumps(mirror_config(cfg), indent=2) + '\n', 0o600, uid, 0)
    init = tag_path.parent / '__init__.py'
    if not init.exists():
        candidates[str(init)] = ('# Created by AGFO Domain Manager; do not remove if other tags use this package.\n', 0o644, 0, 0)
    files = {}
    for name, (text, mode, uid, gid) in candidates.items():
        path = Path(name)
        old_hash = file_hash(path)
        if old_hash != observed[name]:
            raise ValueError('Menu integration target changed during preflight')
        old_stat = path.stat() if old_hash is not None else None
        if path == MIRROR_PATH and (old_stat.st_uid if old_stat else None) != mirror_before_uid:
            raise ValueError('Menu credential owner changed during preflight')
        digest = hashlib.sha256(text.encode()).hexdigest()
        metadata_changed = old_stat is not None and (stat.S_IMODE(old_stat.st_mode), old_stat.st_uid, old_stat.st_gid) != (mode, uid, gid)
        if old_hash != digest or metadata_changed:
            files[name] = {'text': text, 'mode': mode, 'uid': uid, 'gid': gid,
                           'before_sha256': old_hash, 'before_uid': old_stat.st_uid if old_stat else None}
    parents = [(tag_path.parent, 0o755), (registry_path.parent, 0o755)]
    if use_mirror:
        parents.append((MIRROR_PATH.parent, 0o711))
    directory_modes = {str(p): mode for p, mode in parents if not p.exists()}
    return {'files': files, 'proof': proof, 'changed_paths': sorted(files),
            'created_directories': list(directory_modes), 'directory_modes': directory_modes,
            'worker_access': access, 'observed_hashes': observed}


def apply_plan(plan):
    """Apply a backed-up plan, preserving concurrent external changes.

    The caller owns the complete transaction and rollback if a later write or
    delayed reload fails. All structural validation already ran in prepare_live.
    """
    for name, entry in plan['files'].items():
        path = Path(name)
        if file_hash(path) != entry['before_sha256']:
            raise ValueError('Menu integration target changed after preflight')
        if 'before_uid' in entry and path.exists() and path.stat().st_uid != entry['before_uid']:
            raise ValueError('Menu integration owner changed after preflight')
    for name in plan.get('created_directories', []):
        path = Path(name)
        if not path.exists():
            if path.name not in ('menu.d', 'templatetags') and path != MIRROR_PATH.parent:
                raise ValueError('Unexpected missing menu integration parent')
            mode = plan.get('directory_modes', {}).get(name, 0o755)
            path.mkdir(mode=mode)
            path.chmod(mode)  # Installer umask077 must not hide tags or mirror.
    for name, entry in plan['files'].items():
        path = Path(name)
        if not path.parent.exists():
            raise ValueError('Menu integration parent disappeared')
        atomic_text(path, entry['text'], entry['mode'], entry['uid'], entry['gid'])
        if path.read_text() != entry['text']:
            raise ValueError('Menu integration write verification failed')
    return {'changed_paths': plan['changed_paths'], 'proof': plan['proof']}


def atomic_text(path, text, mode=0o644, uid=0, gid=0):
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.agfo-dm-')
    try:
        with os.fdopen(fd, 'w') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
            os.fchown(handle.fileno(), uid, gid)
            os.fchmod(handle.fileno(), mode)
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def preflight_summary(template):
    """Safe structural evidence only: no link values, account data or tokens."""
    bounds = _marked(template)
    return {'template_sha256': hashlib.sha256(template.encode()).hexdigest(),
            'own_marker': bool(bounds),
            'own_links': sum(n['tag'] == 'a' and _label(template, n) == 'AGFO Domain Manager'
                             for n in _Elements(template).nodes)}
