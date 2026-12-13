"""Broadcast labels for players, independent of game identities."""

import unicodedata


MAX_ALIASES = 128
MAX_PLAYER_NAME = 256
MAX_DISPLAY_NAME = 80


def _name(value):
    return unicodedata.normalize('NFC', value.strip()) if isinstance(value, str) else ''


def clean_aliases(values):
    if not isinstance(values, dict):
        return {}
    aliases = {}
    for raw, display in values.items():
        if len(aliases) == MAX_ALIASES:
            break
        raw, display = _name(raw), _name(display)
        if 0 < len(raw) <= MAX_PLAYER_NAME and 0 < len(display) <= MAX_DISPLAY_NAME and raw != display:
            aliases[raw] = display
    return aliases


def roster_names(telemetry):
    return tuple(dict.fromkeys(
        _name(player.get('name')) for team in (telemetry or {}).get('teams', ())
        for player in team.get('players', ())
        if isinstance(player.get('name'), str) and player['name'].strip()
    ))


def with_display_names(telemetry, aliases):
    if telemetry is None:
        return None

    def label(item, key):
        name = item.get(key) if isinstance(item, dict) else None
        return {**item, 'displayName': aliases.get(_name(name), name)} if isinstance(name, str) and name else item

    view = dict(telemetry)
    if isinstance(telemetry.get('selected'), dict):
        view['selected'] = label(telemetry['selected'], 'player')
    if isinstance(telemetry.get('teams'), list):
        view['teams'] = [
            {**team, 'players': [label(player, 'name') for player in team['players']]}
            if isinstance(team, dict) and isinstance(team.get('players'), list) else team
            for team in telemetry['teams']
        ]
    return view


def with_tournament_display_names(telemetry, aliases, history=None, identity_reference=None, *, nickname_draft=None, directory=None):
    """Decorate labels and size overrides without exposing private match identities."""
    view = with_display_names(telemetry, aliases)
    from .tournaments import _observed_account
    if view is None or (history is None and not directory):
        return view
    reference = {team.get('side'): team.get('players', ()) for team in
                 (identity_reference or {}).get('teams', ())}
    sheet=history.sheet_display_names(identity_reference or telemetry) if hasattr(history,'sheet_display_names') else {}
    fallback = history.presentation_members(identity_reference or telemetry) if hasattr(history, 'presentation_members') else {}
    roster = []
    for team in view.get('teams', ()) or ():
        side = team.get('side')
        for index, player in enumerate(team.get('players', ()) or ()):
            player = dict(player)
            team['players'][index] = player
            observed = player
            if not player.get('_accountId') and not player.get('accountId'):
                candidates = [raw for raw in reference.get(side, ())
                              if raw.get('name') == player.get('name') and
                              (not player.get('heroId') or raw.get('heroId') == player.get('heroId'))]
                if len(candidates) == 1:
                    observed = candidates[0]
            member = fallback.get((side, player.get('name')))
            if member and not _observed_account(observed):
                observed = {**observed, '_accountId': member['accountId']}
            display = directory.get(_observed_account(observed)) if directory else None
            if not display and history is not None:
                display = history.player_display_name(side, observed) or sheet.get((side,player.get('name')))
            if display:
                player['displayName'] = display
            roster.append((side, player))
            if history is None:
                continue
            scale = (history.player_nickname_scale(side, observed, draft=nickname_draft) if nickname_draft
                     else history.player_nickname_scale(side, observed))
            if scale != 100:
                player['nicknameScale'] = scale
            else:
                player.pop('nicknameScale', None)
    selected = view.get('selected')
    if isinstance(selected, dict):
        selected = dict(selected)
        view['selected'] = selected
        selected.pop('nicknameScale', None)
        candidates = [(side, player) for side, player in roster
                      if player.get('name') == selected.get('player') and
                      (not selected.get('heroId') or selected.get('heroId') == player.get('heroId')) and
                      (selected.get('side') not in (2, 3) or selected['side'] == side)]
        if len(candidates) == 1:
            selected['displayName'] = candidates[0][1].get('displayName', selected.get('player'))
            if 'nicknameScale' in candidates[0][1]:
                selected['nicknameScale'] = candidates[0][1]['nicknameScale']
    return view
