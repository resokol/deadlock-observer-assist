"""Select columns for the player preview and the vMix data source."""

from math import isfinite

if __package__:
    from .field_view import FIELD_NAMES, SOURCES
    from .network_export import iter_fields, value_at
    from .stat_manager import COLUMNS, PLAYER_HEADERS
else:
    from field_view import FIELD_NAMES, SOURCES
    from network_export import iter_fields, value_at
    from stat_manager import COLUMNS, PLAYER_HEADERS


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


def valid_column_keys(value):
    if not isinstance(value, list):
        return None
    keys = []
    for key in value:
        if not isinstance(key, str) or key in keys:
            continue
        mode, _, rest = key.partition(':')
        source, _, path = rest.partition(':')
        if key in DEFAULT_LABELS or (mode in ('player', 'global') and source and path.startswith('/')):
            keys.append(key)
    return tuple(keys) if keys and tuple(keys) != DEFAULT_COLUMNS else None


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


def identity(side, player):
    name = player.get('name')
    return (side, name.casefold()) if isinstance(name, str) and name else None


def identify_players(frame):
    found = {}
    for _, side, player in player_entries(frame):
        key = identity(side, player)
        if key is not None:
            found[key] = None if key in found else player
    return found


def cell(value):
    if value is None or isinstance(value, (list, dict)) or isinstance(value, float) and not isfinite(value):
        return ''
    return value


def player_value(players, side, row, path):
    owner = players.get(identity(side, row))
    if owner is None:
        return ''
    hero, other_hero = row.get('heroId'), owner.get('heroId')
    if hero is not None and other_hero is not None and str(hero) != str(other_hero):
        return ''
    return cell(value_at(owner, path))


def display_table(snapshots, columns, player_data, match_id, ordinary_rows):
    if columns is None:
        return PLAYER_HEADERS, ordinary_rows
    active = {name: frame for source, snapshot in snapshots.items() if current_frame(snapshot, match_id)
              for name, _, frame in frames(source, snapshot) if current_frame(frame, match_id)}
    selected = [key.split(':', 2) for key in columns if key not in DEFAULT_LABELS]
    player_sources = {source: identify_players(active.get(source))
                      for mode, source, _ in selected if mode == 'player'}
    shared = {(source, path): cell(value_at(active.get(source), path))
              for mode, source, path in selected if mode == 'global'}
    headers = tuple(map(column_label, columns))
    out = []
    for index, baseline in enumerate(ordinary_rows):
        side, player = player_data[index] if index < len(player_data) else (None, {})
        values = dict(zip(DEFAULT_COLUMNS, baseline))
        for key in columns:
            if key in DEFAULT_LABELS:
                continue
            mode, source, path = key.split(':', 2)
            values[key] = (
                player_value(player_sources[source], side, player, path) if mode == 'player'
                else shared[source, path]
            )
        out.append(tuple(values[key] for key in columns))
    return headers, out


def vmix_rows(headers, rows):
    return [dict(zip(headers, map(cell, row))) for row in rows]
