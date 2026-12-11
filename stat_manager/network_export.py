"""Read-only JSON export for the standalone statistics application."""

import json
import subprocess
import sys
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Interface
from urllib.parse import urlsplit
from collections import OrderedDict
from threading import Lock
from time import monotonic
from sqlite3 import Error as SqliteError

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


class OverlayHistoryFeed:
    """Shared short-lived cache for several observers requesting the same scope."""
    def __init__(self, store_provider, *, clock=monotonic):
        self.store_provider=store_provider
        self.clock=clock
        self.lock=Lock()
        self.cache=OrderedDict()

    def __call__(self,identifier):
        from observer_assist.dsm_overlay_history import parse_lan_history_selection,encode_history
        try:
            tournament_id,season,day,qualified,cohort_key,period_key=parse_lan_history_selection(identifier)
        except (ValueError,UnicodeError):
            return None
        with self.lock:
            cached=self.cache.get(identifier)
            if cached and self.clock()-cached[0]<10:
                self.cache.move_to_end(identifier)
                return cached[1]
            store=self.store_provider()
            if store is None:
                return None
            try:
                ids=None
                if period_key is not None:
                    season=store.stage_scope_name(tournament_id,period_key)
                    if season is None:ids=set()
                if day is not None:
                    ids={m['match_id'] for m in store.matches(tournament_id=tournament_id,start=day,end=day)}
                data=store.tournament_analytics_data(tournament_id,match_ids=ids)
                if not data:
                    return None
                projection=data[0]
                if cohort_key is not None:
                    projection=store.qualified_overlay_data(tournament_id,projection,
                        team_ids=store.advanced_team_ids(tournament_id,cohort_key))
                elif qualified:
                    projection=store.qualified_overlay_data(tournament_id,projection)
                body=encode_history(projection,season=season)
            except (OSError,ValueError,TypeError,SqliteError):
                return None
            self.cache[identifier]=(self.clock(),body)
            self.cache.move_to_end(identifier)
            while len(self.cache)>16:
                self.cache.popitem(last=False)
            return body


def start_export(address, token, snapshot, port=PORT, *, players_snapshot=None, profiles_snapshot=None,
                 history_profile=None, manual_response=None, encoded_snapshot=None, overlay_history=None, graphics=None,
                 datasets=None, dataset_document=None):
    # Historical report projections are substantially more expensive than live
    # snapshot reads. Share a short cache across multiple graphics clients.
    report_cache=OrderedDict()
    report_lock=Lock()

    def profile_response(identifier, file_format):
        is_graphics=identifier.startswith('graphics-')
        dataset_id = identifier[len('dataset-'):] if identifier.startswith('dataset-') else None
        dataset = None
        if dataset_id is not None:
            if datasets is None or dataset_document is None or file_format != 'json':
                return None
            dataset = datasets(dataset_id)
            if dataset is None:
                return None
        if is_graphics and (graphics is None or file_format!='json'):return None
        if dataset is not None or is_graphics or identifier.startswith('report-') and history_profile is not None:
            key=(identifier,file_format,dataset)
            with report_lock:
                cached=report_cache.get(key)
                if cached and monotonic()-cached[0]<3:
                    report_cache.move_to_end(key)
                    return cached[1]
                if dataset is not None or is_graphics:
                    document = (dataset_document(dataset.scope, dataset.sections) if dataset is not None
                                else graphics(identifier))
                    if document is None:return None
                    if dataset is not None:
                        document = {'id': dataset_id, 'name': dataset.name, **document}
                    response=(json.dumps(document,ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8')
                else:
                    table=history_profile(identifier)
                    if table is None:return None
                    from .export_profiles import csv_text,profile_rows
                    response=(csv_text(*table).encode('utf-8'),'text/csv; charset=utf-8') if file_format=='csv' else (
                        json.dumps(profile_rows(*table),ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8')
                report_cache[key]=(monotonic(),response)
                while len(report_cache)>32:report_cache.popitem(last=False)
                return response
        if identifier.startswith('dsm-overlay-'):
            if overlay_history is None or file_format!='json':
                return None
            body=overlay_history(identifier)
            return (body,'application/json; charset=utf-8') if body is not None else None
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
                          dataset_api=datasets is not None,
                          profile_response=profile_response if profiles_snapshot or history_profile or overlay_history or graphics or datasets else None)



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
