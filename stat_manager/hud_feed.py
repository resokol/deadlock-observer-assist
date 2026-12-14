"""Decode one HUD connection. Only rows of the bound, live game may supply player statistics."""
import re

from observer_assist.match_analytics import clock_seconds, exact_souls, number


KDA_FIELDS = ('kills', 'deaths', 'assists')
COMBAT_FIELDS = ('heroDamage', 'objectiveDamage', 'healing')


def player_account(player):
    accounts = set()
    for key in ('accountId', '_accountId'):
        value = player.get(key)
        if value is None or value == '' or type(value) in (int, str) and str(value) == '0':
            continue
        if not re.fullmatch(r'[0-9]{1,20}', str(value)):
            return None
        account = int(value)
        if account >= 76561197960265728:
            account -= 76561197960265728
        if not 0 < account <= 0xffffffff:
            return None
        accounts.add(account)
    return next(iter(accounts)) if len(accounts) == 1 else None


def player_match_score(player, candidate):
    """Prefer a confirmed account, then a matching nickname and hero."""
    account, other_account = player_account(player), player_account(candidate)
    if account is not None and other_account is not None:
        return 3 if account == other_account else 0
    name, other_name = player.get('name'), candidate.get('name')
    if (not isinstance(name, str) or not name or not isinstance(other_name, str) or
            name.casefold() != other_name.casefold()):
        return 0
    hero, other_hero = player.get('heroId'), candidate.get('heroId')
    if hero is not None and other_hero is not None:
        return 2 if str(hero) == str(other_hero) else 0
    # A native packet may contain the known hero label but lose the
    # SourceTV numeric ID. Do not carry account identity to a different
    # hero merely because another player shares the same nickname.
    label, other_label = player.get('hero'), candidate.get('hero')
    if isinstance(label, str) and label.strip() and isinstance(other_label, str) and other_label.strip():
        return 2 if label.strip().casefold() == other_label.strip().casefold() else 0
    return 1


def matching_player_slot(player, candidates):
    scores = {index: player_match_score(player, candidate) for index, candidate in candidates.items()}
    highest = max(scores.values(), default=0)
    if not highest:
        return None
    matches = [index for index, score in scores.items() if score == highest]
    return matches[0] if len(matches) == 1 else None


def roster_assignments(slots, roster, *, supplement):
    """Reserve returning players' slots before assigning any new arrivals."""
    incoming = {index: player for index, player in enumerate(roster[:6])
                if isinstance(player, dict) and isinstance(player.get('name'), str) and player['name']}
    available = dict(slots)
    unassigned = dict(incoming)
    reserved = {}
    priorities = {index: max((player_match_score(player, current) for current in slots.values()), default=0)
                  for index, player in incoming.items()}
    for index in sorted(incoming, key=priorities.get, reverse=True):
        position = matching_player_slot(incoming[index], available)
        if position is not None and matching_player_slot(available[position], unassigned) == index:
            reserved[index] = position, available.pop(position)
            del unassigned[index]
    # Compact frames omit known players without identifying which positions
    # are vacant. Only a full roster can replace an unconfirmed occupant.
    occupied = {position for position, _ in reserved.values()} if len(incoming) == 6 else slots.keys()
    vacant = set(range(6)) - occupied
    for index, player in incoming.items():
        if index in reserved:
            position, current = reserved[index]
        elif not supplement and vacant and not priorities[index]:
            position = index if index in vacant else min(vacant, key=lambda slot: (slot in slots, slot))
            vacant.remove(position)
            current = {}
        else:
            continue
        yield position, player, current


def match_id(frame):
    if isinstance(frame, dict):
        value = str(frame.get('matchId') or '')
        if re.fullmatch(r'[1-9][0-9]{0,19}', value):
            return value
    return None


def ended(frame):
    return frame.get('matchEnded') is True or frame.get('final') is True


def roster_frame(frame):
    """Reject an invalid response as a whole; never pair rows by array position."""
    if not isinstance(frame, dict) or frame.get('preview') or frame.get('terminalUnverified'):
        return False
    if frame.get('status') == 'preview' or (frame.get('matchId') and not match_id(frame)):
        return False
    teams = frame.get('teams')
    if not isinstance(teams, list) or len(teams) > 2:
        return False
    sides = set()
    for team in teams:
        if not isinstance(team, dict) or team.get('side') not in (2, 3) or team['side'] in sides:
            return False
        sides.add(team['side'])
        players = team.get('players')
        if not isinstance(players, list) or len(players) > 6 or any(
                p is not None and (not isinstance(p, dict) or not isinstance(p.get('name'), str))
                for p in players):
            return False
    return True


def has_roster(frame):
    return any(p and p['name'] for t in frame['teams'] for p in t['players'])


def player_values(player):
    """One spelling for aliases in the HUD's public scoreboard and telemetry."""
    row = dict(player)
    if row.get('heroId') is None:
        if __package__:
            from .hero_names import panorama_hero_id
        else:
            from hero_names import panorama_hero_id
        hero = panorama_hero_id(row.get('hero'))
        if hero is not None:
            row['heroId'] = hero
    for field in (*KDA_FIELDS, *COMBAT_FIELDS):
        value = row.get(field)
        if field == 'healing' and number(row.get('heroHealing')) is not None:
            value = row['heroHealing']
        numeric = number(value)
        if numeric is None or not float(numeric).is_integer():
            row.pop(field, None)
            if field == 'healing':
                row.pop('heroHealing', None)
            continue
        row[field] = int(numeric)
        if field == 'healing':
            row['heroHealing'] = row[field]
    if (total := exact_souls(row)) is not None:
        row['souls'] = total
    items = row.get('ownedItemIds')
    if items is None:
        items = row.get('ownedItems')
    if isinstance(items, list) and len(items) <= 128 and all(type(v) is int and v > 0 for v in items):
        row['ownedItemIds'] = items
    return row


def merge_player_fields(row, extra, *, same_tick):
    reset = all(row.get(k) == 0 for k in KDA_FIELDS) and any(extra.get(k, 0) > 0 for k in KDA_FIELDS)
    for key in (*KDA_FIELDS, *COMBAT_FIELDS):
        if key in row.get('postgameFields', ()):
            continue
        if key in extra and (row.get(key) is None or reset and key in KDA_FIELDS or
                key == 'objectiveDamage' and row.get(key) == 0 and extra[key] > 0):
            row[key] = extra[key]
    if row.get('healing') is not None:
        row['heroHealing'] = row['healing']
    if same_tick:
        if exact_souls(row) is None and (total := exact_souls(extra)) is not None:
            row['souls'] = total
        if row.get('ownedItemIds') is None and extra.get('ownedItemIds') is not None:
            row['ownedItemIds'] = extra['ownedItemIds']
            if extra.get('inventoryGameSeconds') is not None:
                row['inventoryGameSeconds'] = extra['inventoryGameSeconds']
        for key in ('souls', 'netWorth', 'hero', 'heroId', 'accountId', 'displayName',
                    'purchaseHistory', 'loadout', 'nativeInvestment', 'estimatedInvestment',
                    'estimatedInvestmentLowerBound', 'abilitySlots', 'visibleItemIds', 'lastSeenInventory', 'lastSeenSouls'):
            if row.get(key) is None and extra.get(key) is not None:
                row[key] = extra[key]


def enrich_players(primary, details):
    """Merge only corroborated players, at a compatible game time, in a single document."""
    mid = match_id(primary)
    seconds = clock_seconds(primary.get('gameClock'))
    frame = {**primary, 'teams': [
        {**team, 'players': [player_values(p) if p else None for p in team['players']]}
        for team in primary['teams']]}
    if not mid or seconds is None:
        return frame
    by_side = {t['side']: t['players'] for t in frame['teams']}
    for sample in details:
        if not roster_frame(sample) or match_id(sample) != mid:
            continue
        tick = clock_seconds(sample.get('gameClock'))
        if tick is None or not 0 <= seconds - tick <= 2:
            continue
        for team in sample['teams']:
            rows = by_side.get(team['side'], [])
            slots = {i: p for i, p in enumerate(rows) if p}
            for slot, raw, row in roster_assignments(slots, team['players'], supplement=True):
                extra = player_values(raw)
                merge_player_fields(row, extra, same_tick=tick == seconds)
    return frame


def bundle_frame(bundle):
    """Read the identity, scoreboard and native telemetry under one HUD publication lock."""
    mid = match_id(bundle)
    if not mid or bundle.get('preview') or bundle.get('terminalUnverified'):
        return None
    def member(key):
        value = bundle.get(key)
        if roster_frame(value) and match_id(value) in (None, mid):
            return {**value, 'matchId': mid}
        return None

    match = member('match')
    # An explicitly foreign primary means the whole response is unbound.
    if match is None and isinstance(bundle.get('match'), dict) and bundle['match'].get('matchId'):
        return None
    native = member('telemetry')
    heroes = member('heroes')
    candidates = [f for f in (match, native) if f is not None and (has_roster(f) or ended(f))]
    if not candidates:
        # HUD can know the exact identity before Panorama publishes its roster.
        # This is a match boundary, not a result or a source of player data.
        if (match is not None and match.get('status') == 'waiting' and
                not match.get('teams') and (bundle.get('telemetry') is None or native is not None)):
            return {'matchId':mid, 'status':'waiting', 'teams':[]}
        return None
    # The hero graphic contains projections and historical statistics. It may
    # fill measured fields but it cannot advance the match clock or lifecycle.
    def order(f):
        seconds = clock_seconds(f.get('gameClock'))
        return (ended(f), seconds if seconds is not None else -1,
                f['sampledAt'] if type(f.get('sampledAt')) is int else -1)
    primary = max(candidates, key=order)
    details = [f for f in (match, native, heroes) if f is not None and f is not primary]
    if primary is native:
        # Keep presentation names from the public scoreboard but never copy a
        # previous clock, selected player, prediction or combat observation.
        common = {k: match[k] for k in ('version', 'tournamentName', 'teamNames', 'teamColors', 'teamLogos',
                                         'hudPackage', 'hudVariant') if match and k in match}
        primary = {**common, **native}
        if 'status' not in primary:
            primary['status'] = 'live' if has_roster(primary) else 'waiting'
    return enrich_players(primary, details)


class HudReader:
    """Arbitrate the atomic HUD feed and legacy scoreboard on one connection."""
    def __init__(self):
        self.atomic = None

    def read(self, kind, value):
        if kind == 'hud':
            frame = bundle_frame(value)
            if frame is not None:
                self.atomic = frame
            return frame
        if not roster_frame(value):
            return None
        full = self.atomic
        if full and match_id(value) == match_id(full) and not ended(value) and has_roster(value):
            tick, full_tick = clock_seconds(value.get('gameClock')), clock_seconds(full.get('gameClock'))
            stamp, full_stamp = value.get('sampledAt'), full.get('sampledAt')
            if tick is not None and full_tick is not None:
                if tick < full_tick:
                    return None
                if tick == full_tick and not (type(stamp) is int and type(full_stamp) is int and stamp > full_stamp):
                    merged = enrich_players(full, [value])
                    return merged if merged != full else None
        return enrich_players(value, ())
