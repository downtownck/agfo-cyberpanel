"""Persistent menu credentials. Never print credentials or include them in logs."""
import copy
import hmac
import re
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit


def ensure_auth(cfg):
    """Return a copy; preserve password material and every existing valid token."""
    out = copy.deepcopy(cfg)
    auth = out.setdefault('auth', {})
    if not isinstance(auth, dict):
        raise ValueError('Invalid panel authentication configuration')
    auth.setdefault('token_login', True)
    if type(auth['token_login']) is not bool:
        raise ValueError('auth.token_login must be true or false')
    if not auth.get('login_token'):
        auth['login_token'] = secrets.token_urlsafe(32)
    if not token_shape(auth['login_token']):
        raise ValueError('Invalid existing menu token; configuration was not changed')
    return out


def token_shape(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{32,256}', value) is not None


def valid_token(cfg, candidate):
    auth = cfg.get('auth', {})
    if not isinstance(auth, dict) or auth.get('token_login') is not True:
        return False
    expected = auth.get('login_token')
    return token_shape(expected) and token_shape(candidate) and hmac.compare_digest(expected, candidate)


def query_token(path):
    """None means no token; empty means malformed token request, never authenticate."""
    try:
        values = parse_qs(urlsplit(path).query, keep_blank_values=True, max_num_fields=20)
    except ValueError:
        return ''
    if 'token' not in values:
        return None
    tokens = values['token']
    return tokens[0] if len(tokens) == 1 and token_shape(tokens[0]) else ''


def public_url(cfg):
    p = urlsplit(cfg.get('public_url', ''))
    try:
        port = p.port
    except ValueError:
        raise ValueError('Invalid panel public URL')
    if (p.scheme != 'https' or not p.hostname or p.username or p.password or
            p.path not in ('', '/') or port != int(cfg.get('port', 8825)) or
            any(c.isspace() for c in p.netloc)):
        raise ValueError('Invalid panel public URL')
    return urlunsplit(('https', p.netloc, '/', '', ''))


def menu_url(cfg):
    url = public_url(cfg)
    auth = cfg.get('auth', {})
    if isinstance(auth, dict) and auth.get('token_login') is False:
        return url
    if not valid_token(cfg, auth.get('login_token') if isinstance(auth, dict) else None):
        raise ValueError('Menu token is not configured')
    return url + '?' + urlencode({'token': auth['login_token']})
