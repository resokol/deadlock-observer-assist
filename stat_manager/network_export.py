"""Read-only JSON export for the standalone statistics application."""

import json

from observer_assist.match_stats import StatsLanServer, data_value


PORT = 53559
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


def start_export(address, token, snapshot, port=PORT):
    return StatsLanServer(address, token, lambda: snapshot()['sources'].get('match'),
                          port=port, all_snapshot=snapshot)
