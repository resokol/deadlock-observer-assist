"""Negotiated lossless JSON compression; legacy clients retain plain JSON."""
import gzip
from functools import lru_cache


def accepts_gzip(header):
    accepted = {}
    for part in (header or '').split(','):
        name, *params = part.strip().lower().split(';')
        quality = 1.0
        for param in params:
            key, _, value = param.strip().partition('=')
            if key == 'q':
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
        accepted[name.strip()] = 0 < quality <= 1
    return accepted.get('gzip', accepted.get('*', False))


@lru_cache(maxsize=8)
def _compressed(body):
    return gzip.compress(body, compresslevel=1, mtime=0)


def encode_response(body, kind, accept_encoding):
    if kind.startswith('application/json') and 2048 <= len(body) <= 4 * 1024 * 1024 and accepts_gzip(accept_encoding):
        result = _compressed(body)
        if len(result) < len(body):
            return result, 'gzip'
    return body, None


COMPACT_MEDIA = 'application/vnd.deadlock.shared-logos+json'
COMPACT_FORMAT = 'deadlock-shared-logos-v1'


def pack_shared_logos(value):
    """Opt-in wire format; keep repeated logo objects once per response."""
    logos = []
    references = 0

    def visit(item):
        nonlocal references
        if isinstance(item, list):
            return [visit(child) for child in item]
        if isinstance(item, dict):
            result = {}
            for key, child in item.items():
                if key == 'teamLogos' and isinstance(child, dict) and child and all(isinstance(v,str) for v in child.values()):
                    if child not in logos:
                        logos.append(child)
                    result[key] = {'$logoRef': logos.index(child)}
                    references += 1
                else:
                    result[key] = visit(child)
            return result
        return item

    data = visit(value)
    if references <= len(logos):
        return value
    return {'format': COMPACT_FORMAT, 'logos': logos, 'data': data}


def unpack_shared_logos(value):
    if not isinstance(value, dict) or value.get('format') != COMPACT_FORMAT:
        return value
    logos = value.get('logos')
    if not isinstance(logos, list) or 'data' not in value or not all(isinstance(logo,dict) for logo in logos):
        raise ValueError('Invalid shared logos document')

    def visit(item):
        if isinstance(item, list):
            return [visit(child) for child in item]
        if isinstance(item, dict):
            result = {}
            for key, child in item.items():
                if key == 'teamLogos' and isinstance(child, dict) and set(child) == {'$logoRef'}:
                    index = child['$logoRef']
                    if type(index) is not int or not 0 <= index < len(logos):
                        raise ValueError('Invalid logo reference')
                    result[key] = dict(logos[index])
                else:
                    result[key] = visit(child)
            return result
        return item

    return visit(value['data'])
