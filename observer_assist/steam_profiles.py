"""Retrieve only the public display nickname for an explicitly supplied Steam ID."""
import json
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .tournaments import _account, _name


def _read(url, accept):
    request = Request(url, headers={'Accept': accept, 'User-Agent': 'DeadlockHUDManager'})
    with urlopen(request, timeout=5) as response:
        body = response.read(2 * 1024 * 1024 + 1)
    if len(body) > 2 * 1024 * 1024:
        raise ValueError('Profile response too large')
    return body


def lookup_steam_nickname(account_id):
    account = _account(account_id)
    if not account:
        return None
    steam_id = 76561197960265728 + account
    # Steam's public profile carries the current display name without a key.
    # Its legacy XML endpoint can be unavailable; use the existing public
    # Deadlock API profile index as a fallback (no private profile access).
    try:
        raw = _read(f'https://steamcommunity.com/profiles/{steam_id}/?xml=1', 'application/xml')
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            raise ValueError('Unsupported XML')
        root = ElementTree.fromstring(raw)
        if root.tag == 'profile' and root.findtext('steamID64') == str(steam_id):
            return _name(root.findtext('steamID'))
    except (OSError, ValueError, ElementTree.ParseError):
        pass
    try:
        rows = json.loads(_read(f'https://api.deadlock-api.com/v1/players/steam?account_ids={account}',
                                'application/json'))
        if isinstance(rows, list):
            for row in rows:
                try:
                    if isinstance(row, dict) and _account(row.get('account_id')) == account:
                        return _name(row.get('personaname'))
                except ValueError:
                    continue
    except (OSError, ValueError, TypeError, UnicodeError):
        pass
    return None
