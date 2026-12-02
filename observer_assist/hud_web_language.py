"""Localize built-in web resources before handing them to the browser."""

from functools import lru_cache
import re

from .hud_web_english import HTML_COPY, JS_COPY

STOCK_PACKAGES = {'deadlock-default', 'battle-report', 'amber-sapphire', 'contour-esports', 'deadlock-sideline'}
_LITERAL = re.compile('|'.join(re.escape(s) for s in sorted(JS_COPY, key=len, reverse=True)))
_LABEL = re.compile(r'[А-Яа-яЁё]+(?:[ \u00a0–—-]+[А-Яа-яЁё]+)*')


@lru_cache(maxsize=256)
def localize(body, kind, language):
    if 'text/html' in kind:
        if language == 'en':
            text = body.decode('utf-8')
            text = _LABEL.sub(lambda m: HTML_COPY.get(m[0], m[0]), text).replace('lang="ru"', 'lang="en"')
            body = text.encode('utf-8')
        return body.replace(b'</head>', b'<script defer src="/hud-language-watch.js"></script></head>', 1)
    if language != 'en':
        return body
    if 'javascript' in kind:
        text = _LITERAL.sub(lambda m: JS_COPY[m[0]], body.decode('utf-8'))
        return text.replace("'ru-RU'", "'en-US'").encode('utf-8')
    if 'text/css' in kind:
        return _LABEL.sub(lambda m: HTML_COPY.get(m[0], m[0]), body.decode('utf-8')).encode('utf-8')
    return body
