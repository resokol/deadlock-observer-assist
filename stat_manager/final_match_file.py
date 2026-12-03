"""A portable, single native game-final snapshot using the existing LAN schema."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .stat_manager import MAX_FINAL_MATCH_PAGE_BYTES, validate_final_matches_page


FINAL_MATCH_FILE_SCHEMA = 'deadlock-hud-final-match'
_PAGE_FIELDS = ('version', 'archiveId', 'nextCursor', 'records')
_PAGE_KEYS = set(_PAGE_FIELDS)
_RECORD_KEYS = {'revision', 'observedAt', 'snapshot'}
# Match statistics, including Steam account IDs, belong in the portable
# archive. Connection credentials and private transport locations do not.
_PRIVATE_KEYS = {
    'token', 'lantoken', 'accesstoken', 'refreshtoken', 'authtoken', 'apitoken', 'apikey',
    'xapikey', 'authorization', 'password', 'secret', 'connectioncode', 'dsmcode',
    'povurl', 'sourceurl', 'broadcasturl',
}
_PRIVATE_QUERY_KEYS = _PRIVATE_KEYS | {'key', 'auth', 'signature', 'sig', 'session', 'sessionid', 'accesscode', 'code'}


def _key(value):
    return ''.join(c for c in value.casefold() if c.isalnum())


def _private_url(value):
    if not isinstance(value, str):
        return False
    try:
        url = urlsplit(value)
        return bool(url.username or url.password or any(_key(name) in _PRIVATE_QUERY_KEYS
                                                        for name in parse_qs(url.query, keep_blank_values=True)))
    except ValueError:
        return False


def portable_snapshot(value):
    if isinstance(value, dict):
        return {key: portable_snapshot(child) for key, child in value.items()
                if _key(key) not in _PRIVATE_KEYS and not (
                    _key(key).endswith('url') and _private_url(child))}
    if isinstance(value, list):
        return [portable_snapshot(child) for child in value]
    return value


def canonical_final_snapshot(value):
    """Comparison and storage representation, independent of JSON key ordering."""
    return json.dumps(portable_snapshot(value), ensure_ascii=False, allow_nan=False,
                      separators=(',', ':'), sort_keys=True)


def validate_final_match_file(document):
    """Return a validated, transport-sanitized copy; never infer a final result."""
    if (not isinstance(document, dict) or document.get('schema') != FINAL_MATCH_FILE_SCHEMA or
            set(document) != _PAGE_KEYS | {'schema'} or not isinstance(document.get('records'), list) or
            len(document['records']) != 1 or not isinstance(document['records'][0], dict) or
            set(document['records'][0]) != _RECORD_KEYS):
        raise ValueError('Некорректный файл финала матча.')
    validate_final_matches_page(document, 0)
    record = document['records'][0]
    try:
        snapshot = portable_snapshot(record['snapshot'])
        # Validate all numbers and Unicode before publication or writing to SQLite.
        canonical_final_snapshot(snapshot).encode('utf-8')
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError('Некорректный файл финала матча.') from exc
    return {**document, 'records': [{**record, 'snapshot': snapshot}]}


def make_final_match_file(page):
    if not isinstance(page, dict) or not page.get('records'):
        raise ValueError('Игра ещё не подтвердила завершение этого матча.')
    document = {'schema': FINAL_MATCH_FILE_SCHEMA, **{key: page[key] for key in _PAGE_FIELDS if key in page}}
    return validate_final_match_file(document)


def encode_final_match_file(page):
    document = make_final_match_file(page)
    payload = json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2).encode('utf-8')
    if len(payload) > MAX_FINAL_MATCH_PAGE_BYTES:
        raise ValueError('Слишком большой пакет финальных матчей.')
    return payload


def _object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Некорректный файл финала матча.')
        result[key] = value
    return result


def _reject_constant(_):
    raise ValueError('Некорректный файл финала матча.')


def parse_final_match_file(filename):
    with Path(filename).open('rb') as stream:
        raw = stream.read(MAX_FINAL_MATCH_PAGE_BYTES + 1)
    if len(raw) > MAX_FINAL_MATCH_PAGE_BYTES:
        raise ValueError('Слишком большой пакет финальных матчей.')
    try:
        document = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_object_pairs,
                              parse_constant=_reject_constant)
        return validate_final_match_file(document)
    except (UnicodeError, json.JSONDecodeError, RecursionError, OverflowError) as exc:
        raise ValueError('Некорректный файл финала матча.') from exc
