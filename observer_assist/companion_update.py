"""Release configuration and update actions shared by the POV and Stat managers."""

from http.client import HTTPException
import subprocess
import sys
from threading import Thread

from .activation import activation_origin
from .release_security import decode
from .release_update import https_url, version_tuple


DEVELOPMENT_VERSIONS = {'dpm': '2.8.12', 'dsm': '1.0.8'}


def config_for(product):
    try:
        from ._companion_release import RELEASE
    except ImportError:
        return {'product': product, 'version': DEVELOPMENT_VERSIONS[product], 'channel': '', 'updateKey': ''}
    if not isinstance(RELEASE, dict) or RELEASE.get('product') != product:
        raise ValueError('Конфигурация предназначена для другого приложения.')
    version_tuple(RELEASE.get('version'))
    if len(decode(RELEASE.get('updateKey'))) != 32:
        raise ValueError('Некорректный ключ обновлений.')
    if len(decode(RELEASE.get('licenseKey'))) != 32 or RELEASE['licenseKey'] == RELEASE['updateKey']:
        raise ValueError('Некорректный ключ активации.')
    activation_origin(RELEASE.get('activation'))
    if RELEASE.get('channel'):
        https_url(RELEASE['channel'])
    return RELEASE.copy()


def fetch_update(operation, complete):
    def worker():
        try:
            result = operation()
        except (OSError, ValueError, HTTPException) as error:
            complete(None, error)
        else:
            complete(result, None)

    Thread(target=worker, daemon=True).start()


def install_update(installer):
    if sys.platform != 'win32':
        raise OSError('Установка обновлений доступна в Windows.')
    subprocess.Popen([str(installer), '/CLOSEAPPLICATIONS', '/NORESTART'],
                     cwd=installer.parent, close_fds=True)
