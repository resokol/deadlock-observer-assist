"""Verify release metadata and stage a Windows installer before executing it."""

from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
from tempfile import mkdtemp
from time import time_ns
from urllib.error import URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

import certifi
import truststore

from .release_security import UPDATE, verified_record


MAX_INSTALLER_BYTES = 512 * 1024 * 1024
MAX_CHANNEL_BYTES = 16384
PRODUCT_NAMES = {'dhm': 'Deadlock-HUD-Manager', 'dpm': 'Deadlock-POV-Manager',
                 'dsm': 'Deadlock-Stat-Manager'}


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}', value):
        raise ValueError('Некорректный номер версии.')
    return tuple(map(int, value.split('.')))


def https_url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(ord(char) <= 32 for char in value):
        raise ValueError('Для обновлений нужен HTTPS URL.')
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None or parsed.fragment:
        raise ValueError('Для обновлений нужен HTTPS URL.')
    parsed.port  # Validate the port if present.
    return value


class _HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _tls_context(*, native=True):
    """Use Windows chain building, with a packaged public CA bundle as backup."""
    if native and sys.platform == 'win32':
        # The native verifier also retrieves missing intermediates using the
        # operating system chain engine. Python's OpenSSL alone cannot do so.
        context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    else:
        # The bundle is packaged with the app. Keep ordinary TLS validation
        # independent of an outdated or incomplete Windows root certificate set.
        context = ssl.create_default_context(cafile=certifi.where())
        if sys.platform != 'win32':
            context.load_default_certs()
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    return context


def _open(url):
    request = Request(https_url(url), headers={'User-Agent': 'Deadlock-HUD-Manager', 'Accept-Encoding': 'identity'})

    def open_with(context):
        return build_opener(HTTPSHandler(context=context), _HTTPSRedirects()).open(request, timeout=12)

    try:
        return open_with(_tls_context())
    except (URLError, ssl.SSLCertVerificationError) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        if sys.platform != 'win32' or not isinstance(reason, ssl.SSLCertVerificationError):
            raise
        # A second, independently verified HTTPS connection is allowed.
        # Never disable hostname checks or accept an untrusted certificate.
        return open_with(_tls_context(native=False))

@dataclass(frozen=True)
class Update:
    version: str
    url: str
    size: int
    sha256: str
    product: str = 'dhm'

    @classmethod
    def parse(cls, record):
        version = record.get('version')
        version_tuple(version)
        url = https_url(record.get('url'))
        size, digest = record.get('size'), record.get('sha256')
        if (type(size) is not int or not 1 <= size <= MAX_INSTALLER_BYTES
                or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)):
            raise ValueError('Некорректные данные установщика.')
        product = record.get('product', 'dhm')  # Published HUD manifests before this change omit it.
        if not isinstance(product, str) or product not in PRODUCT_NAMES:
            raise ValueError('Неизвестное приложение в канале обновлений.')
        return cls(version, url, size, digest, product)


def available_update(channel, key, installed, *, product='dhm', opener=_open):
    address = https_url(channel)
    # GitHub can cache a redirect to the previous channel asset after publishing.
    # Keep the same signed channel and signature check, but request a fresh redirect.
    parsed = urlsplit(address)
    if opener is _open and parsed.hostname == 'github.com' and parsed.path.endswith('/channel.txt') and '/releases/' in parsed.path:
        query = parsed.query + ('&' if parsed.query else '') + 'doa_check=' + str(time_ns())
        address = urlunsplit(parsed._replace(query=query))
    with opener(address) as stream:
        raw = stream.read(MAX_CHANNEL_BYTES + 1)
    if len(raw) > MAX_CHANNEL_BYTES:
        raise ValueError('Слишком большой ответ канала обновлений.')
    release = Update.parse(verified_record(UPDATE, raw.decode('ascii').strip(), key, limit=MAX_CHANNEL_BYTES))
    if release.product != product:
        raise ValueError('Канал предназначен для другого приложения.')
    return release if version_tuple(release.version) > version_tuple(installed) else None


PROGRESS_STAGES = {'check': 'Проверяем обновления…', 'download': 'Скачивание установщика',
                   'verify': 'Проверяем размер и контрольную сумму…', 'launch': 'Запускаем установщик…'}


def progress_amount(done, total):
    if not total:
        return ''
    sizes = (f'{done} / {total} B' if total < 1024 ** 2 else
             f'{done / 1024 ** 2:.1f} / {total / 1024 ** 2:.1f} MiB')
    return f'{sizes}   {100 * done // total}%'


def download_update(release, *, opener=_open, progress=lambda stage, done, size: None):
    directory = Path(mkdtemp(prefix=f'{release.product}-update-'))
    stage = directory / 'download.part'
    installer = directory / f'{PRODUCT_NAMES[release.product]}-Setup-{release.version}.exe'
    digest = sha256()
    total = 0
    try:
        progress('download', 0, release.size)
        with opener(https_url(release.url)) as source, stage.open('xb') as output:
            while block := source.read(1024 * 1024):
                total += len(block)
                if total > release.size:
                    raise ValueError('Размер загрузки отличается от подписанного размера.')
                output.write(block)
                progress('download', total, release.size)
        progress('verify', 0, release.size)
        if total != release.size:
            raise ValueError('Размер загрузки отличается от подписанного размера.')
        verified = 0
        with stage.open('rb') as staged:
            while block := staged.read(1024 * 1024):
                digest.update(block)
                verified += len(block)
                progress('verify', verified, release.size)
        if verified != release.size or digest.hexdigest() != release.sha256:
            raise ValueError('Контрольная сумма установщика не совпала.')
        os.replace(stage, installer)
        return installer
    except (OSError, HTTPException, ValueError):
        stage.unlink(missing_ok=True)
        directory.rmdir()
        raise


def install_update(installer):
    if sys.platform != 'win32':
        raise OSError('Установка обновлений доступна в Windows.')
    arguments = [str(installer), '/SP-', '/SILENT', '/CLOSEAPPLICATIONS', '/NORESTART', '/DEADLOCKUPDATE=1']
    if getattr(sys, 'frozen', False):
        arguments.append(f'/DIR={Path(sys.executable).parent}')
    subprocess.Popen(arguments, cwd=installer.parent, close_fds=True)
