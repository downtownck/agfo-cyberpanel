"""AGFO Remote: CyberPanel menu linki (yalnizca CyberPanel yoneticisine).

Link giris gecidine gider; gecit her tiklamada tek kullanimlik MeshCentral jetonu uretir.
"""
import json, os, re, stat
from urllib.parse import urlencode, urlsplit, urlunsplit
from django import template
from plogical.acl import ACLManager
register = template.Library()
CONFIG = '/opt/agfo-remote/config/config.json'
MIRROR = '/var/lib/agfo/remote-menu/access.json'


@register.simple_tag(takes_context=True)
def agfo_remote_menu_url(context):
    return _url(context, '')


@register.simple_tag(takes_context=True)
def agfo_remote_settings_url(context):
    return _url(context, 'ayarlar')


@register.simple_tag(takes_context=True)
def agfo_remote_connect_url(context):
    return _url(context, 'baglan')


def _url(context, path):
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
        uid = os.geteuid()
        source = CONFIG
        if uid != 0:
            parent = os.lstat(os.path.dirname(MIRROR))
            if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0 or parent.st_mode & 0o022:
                return ''
            source = MIRROR
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'r') as handle:
            st = os.fstat(handle.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or st.st_mode & 0o077:
                return ''
            cfg = json.load(handle)
        parsed = urlsplit(cfg.get('public_url', ''))
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.path not in ('', '/'):
            return ''
        base = urlunsplit(('https', parsed.netloc, '/' + path, '', ''))
        auth = cfg.get('auth', {})
        token = auth.get('login_token') if isinstance(auth, dict) else None
        if auth.get('token_login') is not True or not isinstance(token, str) or re.fullmatch(r'[A-Za-z0-9_-]{32,256}', token) is None:
            return '' if path else base
        return base + '?' + urlencode({'t': token})
    except Exception:
        return ''
