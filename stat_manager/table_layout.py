"""Select columns for the player preview and the vMix data source."""

import json
import re
from math import isfinite

if __package__:
    from .field_view import FIELD_NAMES, SOURCES
    from .network_export import iter_fields, value_at
    from .stat_manager import COLUMNS, PLAYER_HEADERS, matching_player_slot
else:
    from field_view import FIELD_NAMES, SOURCES
    from network_export import iter_fields, value_at
    from stat_manager import COLUMNS, PLAYER_HEADERS, matching_player_slot


DEFAULT_COLUMNS = tuple(f'base:{key}' for key in ('team', 'name', 'hero', *COLUMNS[2:]))
DEFAULT_LABELS = dict(zip(DEFAULT_COLUMNS, PLAYER_HEADERS))
NESTED_PLAYER_FRAMES = {'hud': ('match', 'telemetry', 'heroes'), 'pov': ('roster',)}


def column_label(key):
    if key in DEFAULT_LABELS:
        return DEFAULT_LABELS[key]
    mode, source, path = key.split(':', 2)
    root, _, branch = source.partition('/')
    source_name = SOURCES.get(root, root)
    if branch:
        source_name += f'/{branch}'
    field = FIELD_NAMES.get(path.rsplit('/', 1)[-1])
    label = f'{field} ({path[1:]})' if field else path[1:]
    group = 'Общие данные · ' if mode == 'global' else ''
    return f'{group}{source_name} · {label}'


def valid_column_key(key):
    if not isinstance(key, str):
        return False
    if key in DEFAULT_LABELS:
        return True
    mode, _, rest = key.partition(':')
    source, _, path = rest.partition(':')
    return (mode in ('player', 'global') and bool(source) and path.startswith('/') and
            re.search(r'~(?![01])', path) is None)


def valid_column_keys(value):
    """Migrate legacy column settings while keeping recognized entries."""
    if not isinstance(value, list):
        return None
    keys = tuple(dict.fromkeys(key for key in value if valid_column_key(key)))
    return keys if keys and keys != DEFAULT_COLUMNS else None


def player_entries(snapshot):
    """Find actual players in normalized HUD frames and the flat SourceTV feed."""
    if not isinstance(snapshot, dict):
        return
    teams = snapshot.get('teams')
    if isinstance(teams, list):
        for team_index, team in enumerate(teams):
            if not isinstance(team, dict) or team.get('side') not in (2, 3):
                continue
            players = team.get('players')
            if isinstance(players, list):
                for index, player in enumerate(players):
                    if isinstance(player, dict):
                        yield f'/teams/{team_index}/players/{index}', team['side'], player
    players = snapshot.get('players')
    if isinstance(players, list):
        for index, player in enumerate(players):
            if isinstance(player, dict) and player.get('team') in (2, 3):
                yield f'/players/{index}', player['team'], player


def frames(source, snapshot):
    yield source, '', snapshot
    for branch in NESTED_PLAYER_FRAMES.get(source, ()):
        frame = snapshot.get(branch) if isinstance(snapshot, dict) else None
        if isinstance(frame, dict):
            yield f'{source}/{branch}', f'/{branch}', frame


def available_columns(snapshots):
    options = dict(DEFAULT_LABELS)
    for source, snapshot in snapshots.items():
        player_paths = set()
        for frame_name, prefix, frame in frames(source, snapshot):
            for pointer, _, player in player_entries(frame):
                player_paths.add(prefix + pointer)
                for relative, _, _ in iter_fields(player):
                    key = f'player:{frame_name}:{relative}'
                    options[key] = column_label(key)
        for pointer, _, _ in iter_fields(snapshot):
            if pointer and not any(pointer.startswith(path + '/') for path in player_paths):
                key = f'global:{source}:{pointer}'
                options[key] = column_label(key)
    return options


def current_frame(frame, match_id):
    source_match = frame.get('matchId') if isinstance(frame, dict) else None
    return not source_match or not match_id or str(source_match) == str(match_id)


def identify_players(frame):
    found = {}
    for path, side, player in player_entries(frame):
        found.setdefault(side, {})[path] = player
    return found


def cell(value):
    if value is None or isinstance(value, (list, dict)) or isinstance(value, float) and not isfinite(value):
        return ''
    return value


def global_cell(value):
    if isinstance(value, (list, dict)):
        try:
            return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        except (TypeError, ValueError):
            return ''
    return cell(value)


def player_owner(team, roster, row_index):
    row = roster.get(row_index)
    if row is None:
        return None
    position = matching_player_slot(row, team)
    if position is None:
        return None
    owner = team[position]
    # A supplemental value must resolve back to the same player. Otherwise a
    # partial identity could supply the same value to multiple visible rows.
    if matching_player_slot(owner, roster) != row_index:
        return None
    hero, other_hero = row.get('heroId'), owner.get('heroId')
    if hero is not None and other_hero is not None and str(hero) != str(other_hero):
        return None
    return owner


def display_table(snapshots, columns, player_data, match_id, ordinary_rows):
    if columns is None:
        return PLAYER_HEADERS, ordinary_rows
    active = {name: frame for source, snapshot in snapshots.items() if current_frame(snapshot, match_id)
              for name, _, frame in frames(source, snapshot) if current_frame(frame, match_id)}
    selected = [key.split(':', 2) for key in columns if key not in DEFAULT_LABELS]
    player_sources = {source: identify_players(active.get(source))
                      for mode, source, _ in selected if mode == 'player'}
    shared = {(source, path): global_cell(value_at(active.get(source), path))
              for mode, source, path in selected if mode == 'global'}
    headers = tuple(map(column_label, columns))
    rosters = {}
    for index, entry in enumerate(player_data):
        rosters.setdefault(entry[0], {})[index] = entry[-1]
    out = []
    for index, baseline in enumerate(ordinary_rows):
        entry = player_data[index] if index < len(player_data) else (None, {})
        side = entry[0]
        roster = rosters.get(side, {})
        owners = {source: player_owner(players.get(side, {}), roster, index)
                  for source, players in player_sources.items()}
        values = dict(zip(DEFAULT_COLUMNS, baseline))
        for key in columns:
            if key in DEFAULT_LABELS:
                continue
            mode, source, path = key.split(':', 2)
            values[key] = (
                cell(value_at(owners[source], path)) if mode == 'player'
                else shared[source, path]
            )
        out.append(tuple(values[key] for key in columns))
    return headers, out


def vmix_rows(headers, rows):
    return [dict(zip(headers, map(cell, row))) for row in rows]
