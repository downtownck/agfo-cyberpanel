"""Shared sender selection; integration requires the current mail callers.

Return the From header and its single bare envelope address. This module
does not read configuration files, discover host names, or send messages.
"""
from collections.abc import Mapping
from email import policy


DEFAULT_FROM = 'AGFO Firewall AI <agfo@agfocert.net>'


def sender(config=None):
    """Use the general sender, preserve a legacy peer sender, then default.

    Callers must use the second return value as the argument immediately
    following sendmail's ``-f`` option. Configuration is never modified.
    Invalid configured values are rejected instead of silently replaced.
    """
    if config is None:
        config = {}
    if not isinstance(config, Mapping):
        raise ValueError('Gönderen yapılandırması bir nesne olmalıdır')
    value = config.get('from')
    if value is None or (isinstance(value, str) and not value.strip()):
        peers = config.get('peers', {})
        value = peers.get('from') if isinstance(peers, Mapping) else None
    if value is None or (isinstance(value, str) and not value.strip()):
        value = DEFAULT_FROM
    if not isinstance(value, str):
        raise ValueError('Gönderen adresi metin olmalıdır')
    value = value.strip()
    if len(value) > 998 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError('Geçersiz gönderen başlığı')
    try:
        parsed = policy.default.header_factory('From', value)
        addresses = parsed.addresses
    except (ValueError, IndexError):
        raise ValueError('Geçersiz gönderen adresi')
    if (parsed.defects or len(addresses) != 1 or
            any(group.display_name is not None for group in parsed.groups)):
        raise ValueError('Tek bir geçerli gönderen adresi gereklidir')
    address = addresses[0]
    if not address.username or not address.domain:
        raise ValueError('Gönderen adresinin kullanıcı ve alan adı gereklidir')
    return str(parsed), address.addr_spec
