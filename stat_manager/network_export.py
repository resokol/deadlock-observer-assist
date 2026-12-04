"""Read-only JSON export for the standalone statistics application."""

import json
import subprocess
import sys
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Interface
from urllib.parse import urlsplit

from observer_assist.match_stats import (LAN_HOST_DENIED, LAN_PEER_DENIED, LAN_TOKEN_DENIED,
                                         StatsLanServer, data_value, is_lan_address)


PORT = 53559
VMIX_PLAYERS = '/api/v1/broadcast/players'
value_at = data_value


def snapshot_payload(snapshots, rows):
    return {'version': 1, 'sources': dict(snapshots), 'table': rows}


def iter_fields(value, pointer='', player=''):
    if isinstance(value, dict):
        player = value.get('name') or value.get('player') or player
        entries = value.items()
    elif isinstance(value, list):
        entries = enumerate(value)
    else:
        yield pointer, player, json.dumps(value, ensure_ascii=False)
        return
    for key, child in entries:
        segment = str(key).replace('~', '~0').replace('/', '~1')
        yield from iter_fields(child, f'{pointer}/{segment}', player)


def start_export(address, token, snapshot, port=PORT, *, players_snapshot=None, profiles_snapshot=None,
                 history_profile=None, manual_response=None, encoded_snapshot=None):
    def profile_response(identifier, file_format):
        table = profiles_snapshot().get(identifier) if profiles_snapshot is not None else None
        if table is None and history_profile is not None:
            table = history_profile(identifier)
        if table is None:
            return None
        if __package__:
            from .export_profiles import csv_text, profile_rows
        else:
            from export_profiles import csv_text, profile_rows
        if file_format == 'csv':
            return csv_text(*table).encode('utf-8'), 'text/csv; charset=utf-8'
        return json.dumps(profile_rows(*table), ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8'

    return StatsLanServer(address, token, lambda: snapshot()['sources'].get('match'),
                          port=port, all_snapshot=snapshot, allow_all_trailing_slash=True,
                          allow_routed_lan=True, encoded_all_snapshot=encoded_snapshot,
                          players_snapshot=players_snapshot, manual_response=manual_response,
                          profile_response=profile_response if profiles_snapshot or history_profile else None)



def interface_options(entries):
    options = {}
    for name, ip, prefix in entries:
        try:
            address = IPv4Interface(f'{ip}/{prefix}')
        except ValueError:
            continue
        if not name or not address.network.prefixlen or not is_lan_address(address.ip):
            continue
        options.setdefault(str(address), f'{name} · {address}')
    choices = sorted(((label, address) for address, label in options.items()), key=lambda row: row[0].casefold())
    return [*choices, ('Этот ПК (Loopback) · 127.0.0.1/8', '127.0.0.1/8')]


def selected_interface(choices, saved):
    for index, (_, address) in enumerate(choices):
        if address == saved:
            return index
    saved_ip = saved.partition('/')[0]
    return next((index for index, (_, address) in enumerate(choices) if address.partition('/')[0] == saved_ip), 0)


def lan_interfaces():
    """Read connected IPv4 interface names and prefixes without an extra runtime."""
    if sys.platform == 'win32':
        script = (
            '[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); '
            '$indices = @(Get-NetIPInterface -AddressFamily IPv4 -ConnectionState Connected | '
            'Select-Object -ExpandProperty InterfaceIndex); '
            'Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred | '
            'Where-Object { $_.InterfaceIndex -in $indices } | '
            'Select-Object InterfaceAlias, IPAddress, PrefixLength | ConvertTo-Json -Compress'
        )
        output = subprocess.check_output(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                                         encoding='utf-8-sig', timeout=8,
                                         creationflags=subprocess.CREATE_NO_WINDOW, stderr=subprocess.DEVNULL)
        values = json.loads(output) if output.strip() else []
        entries = [(item['InterfaceAlias'], item['IPAddress'], item['PrefixLength'])
                   for item in ([values] if isinstance(values, dict) else values)]
    else:
        output = subprocess.check_output(['ip', '-j', '-4', 'address', 'show', 'up'], encoding='utf-8',
                                         timeout=3, stderr=subprocess.DEVNULL)
        entries = [(item['ifname'], address['local'], address['prefixlen'])
                   for item in json.loads(output) for address in item['addr_info']]
    return interface_options(entries)


def verify_export(server, table_link=None):
    """Check DSM routes and the access token on the bound interface."""
    link = server.data_url()
    probe_json(server.data_url('/version'), b'1')
    if table_link is not None:
        probe_json(table_link, b'[')
    return link


def probe_json(link, initial):
    url = urlsplit(link)
    connection = HTTPConnection(url.hostname, url.port, timeout=2)
    try:
        connection.request('GET', f'{url.path}?{url.query}')
        with connection.getresponse() as response:
            if response.status != 200:
                # Only use known server reasons, never reflect a URL or a token
                # from an arbitrary HTTP response into the operator notice.
                reason = {
                    LAN_HOST_DENIED: 'DSM ответил HTTP 403: адрес сервера не совпадает. Скопируйте актуальный URL из LAN-выдачи.',
                    LAN_PEER_DENIED: 'DSM ответил HTTP 403: клиент вне разрешённой локальной сети. Проверьте сетевой интерфейс.',
                    LAN_TOKEN_DENIED: 'DSM ответил HTTP 403: ключ доступа отсутствует или неверен. Скопируйте ссылку целиком.',
                }.get(response.reason) if response.status == 403 else None
                raise ValueError(reason or f'DSM ответил HTTP {response.status}. Смените интерфейс и откройте доступ снова.')
            if response.headers.get_content_type() != 'application/json' or response.read(1) != initial:
                raise ValueError('DSM не вернул ожидаемый JSON. Закройте доступ и откройте его снова.')
    except (OSError, HTTPException):
        raise ValueError('Не удалось проверить JSON на этом интерфейсе. Выберите другой интерфейс и повторите.') from None
    finally:
        connection.close()
