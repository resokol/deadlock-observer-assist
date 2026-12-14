"""Backfill incomplete Panorama KDA from the same SourceTV broadcast clock."""

from collections import deque
import json
import math
import unicodedata
from pathlib import Path
from time import monotonic, time_ns
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QProcess

from .game_icons import aliases, icon_root
from .hero_state import _compatible, with_hero_state
from .match_analytics import exact_souls, number
from .source_tv_panel import SOURCE_TV, node_executable


STATS = ('kills', 'deaths', 'assists')
PROFILE_STATS = {
    'heroId': 1, 'heroDamage': 0, 'rank': 1, 'lane': 1, 'killStreak': 0, 'bestKillStreakObserved': 0,
    'heroHealing': 0, 'selfHealing': 0, 'objectiveDamage': 0,
}


def _clock(text):
    if not isinstance(text, str):
        return None
    minutes, delimiter, seconds = text.partition(':')
    if not delimiter or not minutes.isascii() or not seconds.isascii() or not minutes.isdecimal() or not seconds.isdecimal():
        return None
    return int(minutes) * 60 + int(seconds)


def _item_catalog(lookups=None):
    try:
        fallback = Path(__file__).with_name('hud_web') / 'item-economy.json'
        economy = json.loads(fallback.read_text(encoding='utf-8'))['itemEconomy']
    except (OSError, KeyError, ValueError):
        economy = {}
    names, signature_heroes, hero_names = {}, {}, {}
    try:
        # The shipped atlas includes the four signature spell keys even before
        # the user's installed game catalog has been generated. Its hero aliases
        # may share a spell kit; never interpret an atlas key as a game hero ID.
        atlas = json.loads((Path(__file__).with_name('hud_web') / 'default' / 'icons.json').read_text(encoding='utf-8'))
        kits = {key: tuple(spells) for key, spells in atlas['heroAbilities'].items() if any(spells)}
        owners = {}
        for kit in kits.values():
            for spell in filter(None, kit):
                parts = spell.split('-', 2)
                if len(parts) == 3:
                    owners.setdefault(parts[2].replace('_', ' '), set()).add(kit)
        signature_heroes = {name: next(iter(matches)) for name, matches in owners.items() if len(matches) == 1}
        hero_names = {name: kits[key] for name, key in atlas['heroes'].items() if key in kits}
    except (OSError, KeyError, TypeError, ValueError):
        pass
    try:
        catalog = json.loads((icon_root() / 'catalog.json').read_text(encoding='utf-8'))
        names = {int(item): None for item in catalog['items']}
        economy = {**economy, **catalog.get('itemEconomy', {})}
        if lookups is not None:
            for field in ('abilityNames', 'abilityImages'):
                for label, identity in catalog.get(field, {}).items():
                    if str(identity).isdigit() and int(identity) in names:
                        lookups[field, label] = int(identity)
        owners = {}
        for hero, slots in catalog.get('heroSlots', {}).items():
            for ability in slots.values():
                owners.setdefault(str(ability), set()).add(int(hero))
        hero_names.update({label: int(hero) for label, hero in catalog.get('heroNames', {}).items()})
        for name, item in catalog['abilityNames'].items():
            owner = owners.get(str(item), set())
            if len(owner) == 1:
                signature_heroes[name] = next(iter(owner))
            if not isinstance(name, str) or not name or name.startswith(('upgrade_', 'ability_')):
                continue
            key = int(item)
            if key in names and (' ' in name or names[key] is None):
                names[key] = name[:1].upper() + name[1:]
    except (OSError, KeyError, TypeError, ValueError):
        pass
    for key in economy:
        if isinstance(key, str) and key.isascii() and key.isdecimal() and 0 < int(key) <= 0xffffffff:
            names.setdefault(int(key), None)
    return names, economy, signature_heroes, hero_names


def _name(value):
    return unicodedata.normalize('NFC', value.strip()) if isinstance(value, str) else ''


def canonical_selected(snapshot, signature_heroes, hero_names, memory=None):
    # Reuse proof across missing slot labels only within a numbered camera
    # selection and its original match, side and roster identity.
    previous = memory.pop('proof', None) if memory is not None else None
    selected = snapshot.get('selected') or {}
    name = _name(selected.get('player'))
    if not name or not signature_heroes:
        return snapshot
    rows = [(team['side'], p) for team in snapshot.get('teams', ()) for p in team.get('players', ())
            if selected.get('side') in (None, team['side'])]
    truncated = [(side, p) for side, p in rows if _name(p.get('name')) == name + '<']
    if len(truncated) != 1 or any(_name(p.get('name')) == name for _, p in rows):
        return snapshot
    side, player = truncated[0]
    signatures = {signature_heroes[key] for slot in selected.get('abilitySlots') or ()
                  if isinstance(slot, dict) and isinstance(slot.get('name'), str)
                  and (key := aliases(slot['name'])) in signature_heroes}
    label = aliases(player.get('hero') or '')
    catalog_hero = hero_names.get(label) or hero_names.get(label.replace(' ', ''))
    generation = snapshot.get('selection')
    context = (snapshot.get('matchId'), generation, side, name, label, player.get('heroId'))
    clock = _clock(snapshot.get('gameClock'))
    held = (previous and previous[0] == context and
            (clock is None or previous[1] is None or clock >= previous[1]))
    if signatures:
        if not signatures <= {player.get('heroId'), catalog_hero}:
            return snapshot
    elif not held:
        return snapshot
    hero_id = player.get('heroId') or (catalog_hero if type(catalog_hero) is int else None)
    if selected.get('heroId') and hero_id != selected['heroId']:
        return snapshot
    if memory is not None and context[0] and type(generation) is int:
        memory['proof'] = (context, clock)
    return {**snapshot, 'selected': {**selected, 'player': player['name'], 'side': side,
                                     **({'heroId': hero_id} if hero_id else {})}}


def verified_camera_timer(snapshot, signature_heroes=None, hero_names=None):
    """Reject retained signature text before either hero-state merge or timer memory."""
    selected = snapshot.get('selected') or {}
    slots = selected.get('abilitySlots')
    if not isinstance(slots, list):
        return snapshot  # Older producers may supply only a direct observation.
    def fourth(slot):
        return isinstance(slot, dict) and (str(slot.get('key')) == '4' or
                slot.get('index') == 3 and not slot.get('key'))
    candidates = [s for s in slots if fourth(s)]
    if not candidates and not selected.get('ultimate'):
        return snapshot
    slot = candidates[0] if len(candidates) == 1 else {}
    label = _name(slot.get('name'))
    owner = (signature_heroes or {}).get(aliases(label)) if label else None
    focus = _name(selected.get('player'))
    targets = [p for t in snapshot.get('teams', ()) if selected.get('side') in (None, t['side'])
               for p in t['players'] if focus and _name(p.get('name')) == focus]
    player = targets[0] if len(targets) == 1 else {}
    hero = player.get('heroId') or (hero_names or {}).get(aliases(player.get('hero') or ''))
    if (player and label and (owner is None or owner == hero) and RosterObservations._compatible(selected, player) and
            not (snapshot.get('cameraSwitching') or selected.get('dead')) and
            not any(slot.get(k) for k in ('empty','active','channeling','toggled'))):
        return snapshot
    # In a spectator cut the keyboard hint, cooling_down and timer can stay
    # frozen for many seconds after the previous hero's name disappears.
    clean = dict(selected)
    clean.pop('ultimate', None)
    clean['abilitySlots'] = [dict(s, cooldown=None) if fourth(s) else s for s in slots]
    return {**snapshot, 'selected': clean}


def _estimated_investment(items, economy):
    if not isinstance(items, list) or not economy:
        return None
    totals = {'weapon': 0, 'vitality': 0, 'spirit': 0}
    lower = {}
    complete = True
    for item in items:
        definition = economy.get(str(item)) if type(item) is int else None
        if not isinstance(definition, dict):
            complete = False
            continue
        category, cost = definition.get('category'), definition.get('cost')
        if category not in totals or type(cost) is not int or cost < 0:
            complete = False
            continue
        totals[category] += cost
        lower[category] = totals[category]
    return {'estimatedInvestment': totals} if complete else {'estimatedInvestmentLowerBound': lower}


def _timed_events(events, clock, limit=100):
    if not isinstance(events, list):
        return []
    output = []
    for event in events[-limit:]:
        if not isinstance(event, dict):
            continue
        at, identifier = event.get('gameSeconds'), event.get('id')
        if type(at) in (int, float) and 0 <= at <= clock and isinstance(identifier, str) and 0 < len(identifier) <= 128:
            output.append(event)
    return output


def _purchases(replay, clock, item_names):
    result = []
    for row in _timed_events(replay.get('purchaseHistory'), clock):
        item = row.get('itemId')
        if type(item) is not int or item not in item_names:
            continue
        event = {field: row[field] for field in ('itemId', 'id', 'gameSeconds')}
        if item_names[item]:
            event['name'] = item_names[item]
        result.append(event)
    return result


def _kill_person(value):
    if not isinstance(value, dict) or type(value.get('team')) is not int or value['team'] not in (2, 3):
        return None
    name = _name(value.get('name'))
    if not name or len(name) > 256:
        return None
    result = {'name': name, 'side': value['team']}
    hero = value.get('heroId')
    if type(hero) is int and 0 < hero < 2**32:
        result['heroId'] = hero
    return result


def _relay_kills(source, current, snapshot):
    sampled_at = snapshot.get('sampledAt')
    if type(sampled_at) is not int or sampled_at <= 0:
        return []
    result = []
    for row in _timed_events(source.get('events'), current, 12):
        age = current - row['gameSeconds']
        victim = _kill_person(row.get('victim'))
        if row.get('kind') != 'kill' or age > 12 or not victim:
            continue
        event = {'id': row['id'], 'kind': 'kill', 'target': victim['name'],
                 'targetSide': victim['side'], 'at': sampled_at - round(age * 1000),
                 'gameSeconds': row['gameSeconds'], 'source': 'sourcetv'}
        if 'heroId' in victim:
            event['targetHeroId'] = victim['heroId']
        killer = _kill_person(row.get('killer'))
        if killer:
            event.update(actor=killer['name'], actorSide=killer['side'])
            if row.get('firstBlood') is True:
                event['firstBlood']=True
            if 'heroId' in killer:
                event['actorHeroId'] = killer['heroId']
            known = {(killer['side'], killer['name']), (victim['side'], victim['name'])}
            assists = []
            for raw in (row.get('assists') if isinstance(row.get('assists'), list) else [])[:12]:
                person = _kill_person(raw)
                if not person or person['side'] != killer['side'] or (identity := (person['side'], person['name'])) in known:
                    continue
                known.add(identity)
                assists.append(person)
            if assists:
                event['assists'] = assists[:5]
            if type(row.get('souls')) is int and 0 <= row['souls'] <= 1_000_000:
                event['souls'] = row['souls']
        result.append(event)
    return result


def _same_kill(native, relay):
    # Match the two actual names and sides, never only a timestamp or victim.
    if native.get('kind') != 'kill' or native.get('id') == relay.get('id'):
        return False
    for key in ('actor', 'target'):
        if _name(native.get(key)) != _name(relay.get(key)):
            return False
        if _name(native.get(key)) and native.get(key + 'Side') != relay.get(key + 'Side'):
            return False
    clock = native.get('gameSeconds')
    if type(clock) not in (int, float) or not math.isfinite(clock):
        clock = _clock(native.get('gameClock'))
    # Native text uses whole game-clock seconds; SourceTV uses exact fractions.
    # Never merge distinct deaths based on a broad time-only heuristic.
    if clock is not None:
        return abs(clock - relay['gameSeconds']) <= 1.5
    at = native.get('at')
    return type(at) is int and abs(at - relay['at']) <= 1500


def _merge_feed(native, relay, memory=None, now=None):
    """Keep first-visible identity/order; supplement only one-to-one kills."""
    memory = {} if memory is None else memory
    native = native if isinstance(native, list) else []
    native = [row for row in native if isinstance(row, dict)]
    candidates = {i: [j for j, row in enumerate(relay) if _same_kill(event, row)]
                  for i, event in enumerate(native) if event.get('kind') == 'kill'}
    reverse = {j: [i for i, js in candidates.items() if j in js] for j in range(len(relay))}
    fields = ('souls', 'assists', 'actorHeroId', 'targetHeroId', 'gameSeconds', 'firstBlood')

    def remember(event, *other_ids):
        ident = event.get('id')
        if event.get('kind') != 'kill' or not isinstance(ident, str) or not ident:
            return event
        aliases = [ident, *other_ids]
        previous = next((row for key, row in memory.items() if key in aliases), None)
        if previous is not None:
            event = {**event}
            for field in fields:
                if event.get(field) is None and previous.get(field) is not None:
                    event[field] = previous[field]
            event['id'], event['at'] = previous['id'], previous['at']
        for key in [*aliases, event['id']]:
            memory[key] = event
        return event

    merged, used = [], set()
    for i, event in enumerate(native):
        choices = candidates.get(i, [])
        if len(choices) == 1 and len(reverse[choices[0]]) == 1:
            j = choices[0]
            extra = relay[j]
            enriched = {**event}
            for field in fields:
                if enriched.get(field) is None and extra.get(field) is not None:
                    enriched[field] = extra[field]
            merged.append(remember(enriched, extra['id']))
            used.add(j)
        else:
            merged.append(remember(event))
    merged.extend(remember(event) for j, event in enumerate(relay) if j not in used)
    # A previously matched relay may already have the same canonical ID. Do
    # not display its duplicate or let a retransmission renew its lifetime.
    unique = {}
    for event in merged:
        ident = event.get('id')
        if ident and ident not in unique:
            unique[ident] = event
    # A brief relay gap must not remove an already confirmed card early.
    # The original timestamp is never renewed, and the renderer still
    # enforces the same 12-second expiry against its current wall clock.
    if type(now) is int and now > 0:
        for event in memory.values():
            at = event.get('at')
            if type(at) is int and -1500 <= now - at < 12000:
                unique.setdefault(event['id'], event)
    events = list(unique.values())
    if len(events) > 12:
        latest = {event['id'] for event in sorted(events, key=lambda e: e.get('at', 0), reverse=True)[:12]}
        events = [event for event in events if event['id'] in latest]
    while len(memory) > 256:
        memory.pop(next(iter(memory)))
    return events


def _native_feed(snapshot, memory):
    if memory is None:
        return snapshot
    original = snapshot.get('events') or []
    events = _merge_feed(original, [], memory, snapshot.get('sampledAt'))
    return {**snapshot, 'events': events} if events != original else snapshot



def _patron_readings(snapshot, source, combat_side=None):
    relay = source.get('patronHealth')
    if not isinstance(relay, dict):
        return None
    native = snapshot.get('patronHealth')
    result = {**native} if isinstance(native, dict) else {}
    for team in snapshot['teams']:
        side = str(team['side'])
        exact = relay.get(side)
        if not isinstance(exact, dict):
            continue
        phase, hp, maximum = exact.get('phase'), exact.get('current'), exact.get('maximum')
        if (type(phase) is not int or phase not in (0,1) or
                type(hp) is not int or type(maximum) is not int or not 0 < hp <= maximum):
            continue
        structure = team.get('structures')
        if isinstance(structure, dict) and structure.get('base' if phase == 1 else 'titan') is False:
            continue
        reading = result.get(side)
        if isinstance(reading, dict):
            if reading.get('unavailable') is True or reading.get('phase') != phase:
                continue
            percent = reading.get('percent')
            if type(percent) is int and abs(percent - 100*hp/maximum) > 2:
                # Native current-phase bar is more timely than a replay
                # snapshot; display its real percent instead of stale HP.
                continue
        elif phase == 0 and team['side'] != combat_side and (
                hp == maximum or not snapshot.get('matchId') or
                str(snapshot['matchId']) != str(source.get('matchId'))):
            # Normal Patron can exist shielded at full HP from match start.
            # A native active reading or direct participant damage corroborates this phase.
            continue
        result[side] = {'current':hp,'maximum':maximum,'phase':phase}
        if isinstance(reading, dict) and reading.get('patron') in ('king', 'archmother'):
            result[side]['patron'] = reading['patron']
    return result or None

def _engagement(snapshot, source, replay, current, clock_anchor_ms, hit):
    stamp = snapshot.get('sampledAt')
    if not (type(hit) in (float, int) and 0 <= hit <= source['gameSeconds'] and current - hit < 3
            and type(stamp) is int and stamp > 0):
        return {}
    expiry = stamp + round(1000 * (3 - (current - hit)))
    # SourceTV may deliver several upcoming game seconds in one fragment.
    # Expire against the observed playback clock, including when it freezes.
    if clock_anchor_ms is not None:
        expiry = min(expiry, clock_anchor_ms + 3000)
    if expiry <= stamp:
        return {}
    engagement = {'player': snapshot['selected']['player'], 'side': replay['team'], 'expiresAt': expiry}
    if type(replay.get('heroId')) is int and replay['heroId'] > 0:
        engagement['heroId'] = replay['heroId']
    if type(snapshot.get('selection')) is int:
        engagement['selection'] = snapshot['selection']
    return engagement


def _selected_boss_combat(snapshot, source, replay, native_player, current, clock_anchor_ms):
    if (any(snapshot.get(flag) for flag in ('cameraSwitching', 'frameHeld', 'paused'))
            or (snapshot.get('matchId') and str(snapshot['matchId']) != str(source.get('matchId')))):
        return {}
    selected = snapshot['selected']
    if selected.get('side', selected.get('team')) not in (None, replay['team']):
        return {}
    fields = (('heroId', 'heroId'), ('_accountId', 'accountId'), ('accountId', 'accountId'))
    if any(native_player.get(field) not in (None, 0, replay.get(relay_field)) for field, relay_field in fields):
        return {}
    result = {}
    hp = source.get('midBossHealth')
    measured = (isinstance(hp, dict) and type(hp.get('current')) is int and type(hp.get('maximum')) is int
                and 0 < hp['current'] <= hp['maximum'])
    available = snapshot.get('midBossAvailable')
    if available is True or (available is None and measured and not snapshot.get('midBossTimer')
                             and not snapshot.get('midBossRespawnAt')):
        marker = _engagement(snapshot, source, replay, current, clock_anchor_ms, replay.get('midBossHitAt'))
        if marker:
            result['midBossEngagement'] = marker
            result['midBossAvailable'] = True
            if measured:
                result['midBossHealth'] = {'current': hp['current'], 'maximum': hp['maximum']}

    # Exact selected-player structure contact can supplement a missing
    # native health row. Distinct target handles prevent cross-lane reuse.
    hit_structure = replay.get('structureHit')
    if isinstance(hit_structure, dict):
        kind, side, target = (hit_structure.get(k) for k in ('kind','targetSide','target'))
        hp, maximum = (hit_structure.get(k) for k in ('current','maximum'))
        if (kind in ('guardian','walker') and type(side) is int and side in (2,3) and side != replay['team']
                and type(target) is int and target > 0 and type(hp) is int and type(maximum) is int and 0 < hp <= maximum):
            marker = _engagement(snapshot,source,replay,current,clock_anchor_ms,hit_structure.get('seconds'))
            team = next((t for t in snapshot['teams'] if t['side']==side),None)
            # Lane-map icons do not identify the base's additional towers.
            # The exact living entity and its serial-bearing handle are evidence.
            if marker and team:
                result['structureEngagement']={**marker,'kind':kind,'targetSide':side,'target':target}
                result['structureHealth']={'kind':kind,'side':side,'target':target,'current':hp,'maximum':maximum}

    hit = replay.get('patronHit')
    if not isinstance(hit, dict):
        return result
    side, phase = hit.get('targetSide'), hit.get('phase')
    if (type(side) is not int or side not in (2, 3) or side == replay['team']
            or type(phase) is not int or phase not in (0, 1)):
        return result
    marker = _engagement(snapshot, source, replay, current, clock_anchor_ms, hit.get('seconds'))
    if not marker:
        return result
    side_key = str(side)
    relay = source.get('patronHealth')
    exact = relay.get(side_key) if isinstance(relay, dict) else None
    if not isinstance(exact, dict) or exact.get('phase') != phase:
        return result
    team = next((t for t in snapshot['teams'] if t['side'] == side), None)
    if team is None:
        return result
    structures = team.get('structures')
    if isinstance(structures, dict) and structures.get('base' if phase == 1 else 'titan') is False:
        return result
    readings = _patron_readings(snapshot, source, combat_side=side)
    reading = (readings or {}).get(side_key)
    if isinstance(reading, dict) and reading.get('phase') == phase and not reading.get('unavailable'):
        result['patronEngagement'] = {**marker, 'targetSide': side, 'phase': phase}
        result['patronHealth'] = readings
    return result


def _missing_selected_health(selected, replay):
    hp, maximum = replay.get('health'), replay.get('maxHealth')
    if (selected.get('hp') is None and selected.get('maxHp') is None and
            type(hp) is int and type(maximum) is int and 0 <= hp <= maximum and maximum > 0):
        return {'hp': hp, 'maxHp': maximum}
    return {}



def damage_reading(snapshot, source, replay, native, history, current):
    """Match/identity-bound rolling PvP damage using measured cumulative samples.

    Panorama may supply the reading directly. SourceTV only supplements the
    current native frame when its match, clock, and selected player agree.
    Do not derive DPS from health lost, which could include other attackers.
    """
    selected = snapshot.get('selected') or {}
    if isinstance(selected.get('damageReading'),dict):
        return selected['damageReading']
    match = str(snapshot.get('matchId') or '')
    # Relay segments may arrive tens of seconds before the spectator reaches
    # their game clock. Match/identity/game-time alignment is authoritative,
    # not the wall-clock age of an already buffered segment.
    sec, total = source.get('gameSeconds'), replay.get('heroDamage')
    if (not match.isascii() or not match.isdecimal() or match != str(source.get('matchId'))
            or snapshot.get('matchEnded') or snapshot.get('cameraSwitching') or snapshot.get('frameHeld')
            or snapshot.get('paused') or type(total) is not int or total < 0
            or type(sec) not in (int,float) or not 0 <= current-sec <= 7):
        return None
    side = replay.get('team')
    if side not in (2,3) or selected.get('side',selected.get('team')) not in (None,side):
        return None
    for field, incoming in (('heroId','heroId'),('_accountId','accountId'),('accountId','accountId')):
        if native.get(field) not in (None,0,replay.get(incoming)):
            return None
    def historical(row):
        if str(row.get('matchId')) != match:
            return None
        matches = [p for p in row.get('players',[]) if p.get('team')==side
                    and _name(p.get('name'))==_name(replay.get('name'))
                    and all(replay.get(key) in (None,0,p.get(key)) for key in ('accountId','heroId'))]
        if len(matches)!=1:
            return None
        value=matches[0].get('heroDamage')
        return value if type(value) is int and 0 <= value <= total else None
    reading={'gameSeconds':sec,'source':'sourcetv'}
    # Preserve the subsecond observation time of rolling statistics.
    if current != int(current):
        reading['observedGameMillis']=round(current*1000)
    if current-sec>2: reading['lagSeconds']=round(current-sec,1)
    # Choose the closest observed baseline; at typical one-second sampling
    # the tolerance is at most one second, never extrapolate a missing sample.
    for period, field in ((15,'damage15'),(3,'dps')):
        candidates=[]
        for row in history:
            then=row.get('gameSeconds')
            if type(then) not in (int,float) or then >= sec or abs(sec-then-period)>1.0:
                continue
            value=historical(row)
            if value is not None:
                candidates.append((abs(sec-then-period),-then,value))
        if not candidates:
            continue
        _, negative, value=min(candidates)
        duration=sec+negative
        reading[field]=total-value if field=='damage15' else round((total-value)/duration)
        if field=='damage15':
            reading['windowSeconds']=round(duration,2)
    # A relay can supplement cumulative counters, never a HUD hit popup.
    return reading if 'damage15' in reading or 'dps' in reading else None

def _confirmed_patron_sides(snapshot, source):
    # The world readings must still belong to the same current teams even
    # if some player counters are missing. Never infer a team from slot order.
    result = {}
    for team in snapshot['teams']:
        side = team['side']
        reading = source['patronHealth'].get(str(side))
        if not reading:
            continue
        roster = team['players']
        relay = [p for p in source['players'] if p.get('team') == side]
        confirmed = False
        for player in roster:
            name = _name(player.get('name'))
            if not name or sum(_name(p.get('name')) == name for p in roster) != 1:
                continue
            peers = [p for p in relay if _name(p.get('name')) == name]
            if len(peers) != 1:
                continue
            peer = peers[0]
            if not _compatible(player, peer):
                confirmed = False
                break
            if ((player.get('_accountId') or player.get('accountId')) and peer.get('accountId') or
                    player.get('heroId') and peer.get('heroId')):
                confirmed = True
        if confirmed:
            result[str(side)] = reading
    return result


def _partial_roster_combat(snapshot, source, current, clock_anchor_ms, history=()):
    # Objective hits already identify the controller and pawn. A missing KDA
    # value or an unrelated unloaded card needn't suppress a verified POV.
    match = str(snapshot.get('matchId') or '')
    if (not match.isascii() or not match.isdecimal() or match != str(source.get('matchId'))
            or snapshot.get('matchEnded') or not 0 <= current - source['gameSeconds'] <= 7):
        return snapshot
    # A Patron belongs to a team and phase, not the camera player. A
    # missing KDA field used to drop BOTH health bars in free camera.
    if (current - source['gameSeconds'] <= 2 and not snapshot.get('frameHeld')
            and isinstance(source.get('patronHealth'), dict) and source['patronHealth']):
        patrons = _patron_readings(snapshot, {**source, 'patronHealth':_confirmed_patron_sides(snapshot,source)})
        if patrons is not None:
            snapshot = {**snapshot, 'patronHealth': patrons}
    selected = snapshot.get('selected') or {}
    name = _name(selected.get('player'))
    if not name:
        return snapshot
    seen = [(team['side'], p) for team in snapshot.get('teams', ()) for p in team.get('players', ())
            if _name(p.get('name')) == name]
    candidates = [p for p in source['players'] if _name(p.get('name')) == name]
    if len(seen) != 1 or len(candidates) != 1:
        return snapshot
    side, native = seen[0]
    replay = candidates[0]
    if side not in (2, 3) or side != replay.get('team') or selected.get('side', selected.get('team')) not in (None, side):
        return snapshot
    for evidence in (selected, native):
        account = evidence.get('_accountId', evidence.get('accountId'))
        if (account not in (None, 0, replay.get('accountId')) or
                evidence.get('heroId') not in (None, 0, replay.get('heroId'))):
            return snapshot
    combat = (_selected_boss_combat(snapshot, source, replay, native, current, clock_anchor_ms)
              if current - source['gameSeconds'] < 3 else {})
    fallback_hp = _missing_selected_health(selected, replay) if current - source['gameSeconds'] <= 2 else {}
    extras = {}
    if isinstance(replay.get('ownedItems'), list) and all(type(i) is int and 0 < i <= 0xffffffff for i in replay['ownedItems']):
        extras.update(ownedItemIds=replay['ownedItems'], inventoryGameSeconds=source['gameSeconds'])
    if isinstance(replay.get('loadout'), list):
        extras['loadout'] = replay['loadout']
    _supplement_souls(extras, native, snapshot, source, current - source['gameSeconds'],
                      replay.get('netWorth'))
    if number(native.get('heroDamage')) is None and type(replay.get('heroDamage')) is int and replay['heroDamage'] >= 0:
        extras['heroDamage']=replay['heroDamage']
    damage=damage_reading(snapshot,source,replay,native,history,current)
    if damage:
        extras['damageReading']=damage
    if not extras and not fallback_hp and not combat:
        return snapshot
    teams = [{**t, 'players': [{**p, **extras} if p is native else p for p in t['players']]}
             if t['side'] == side else t for t in snapshot['teams']]
    selected = {**selected, **extras, **fallback_hp, 'side':side}
    if type(replay.get('heroId')) is int and replay['heroId'] > 0:
        selected['heroId'] = replay['heroId']
    return {**snapshot, **(combat or {}), 'teams':teams, 'selected':selected}


def _supplement_souls(fields, player, snapshot, source, age, worth):
    # A compact value like "25k" is usable for display only. Do not lose
    # m_iGoldNetWorth or let it replace an exact Panorama reading.
    mid = str(snapshot.get('matchId') or '')
    if (not mid.isascii() or not mid.isdecimal() or mid == '0' or mid != str(source.get('matchId'))
            or not 0 <= age <= 60 or type(worth) is not int or not 0 <= worth <= 1_000_000_000):
        return
    if age > 2:
        # Preserve the actual measurement and its game clock separately.
        # A delayed value must never replace a current label or a final.
        if not (snapshot.get('matchEnded') or snapshot.get('final')) and exact_souls(player) is None:
            fields['lastSeenSouls'] = dict(value=worth, gameSeconds=source['gameSeconds'])
        return
    fields['netWorth'] = worth
    if exact_souls(player) is None:
        fields['souls'] = worth
        fields['statisticsSources'] = {**player.get('statisticsSources', {}),
                                       **fields.get('statisticsSources', {}), 'souls': 'sourcetv'}


def _objective_placeholder(player, replay, snapshot, source):
    return ('objectiveDamage' not in player.get('postgameFields', ())
            and number(player.get('objectiveDamage')) == 0
            and type(replay.get('objectiveDamage')) is int and replay['objectiveDamage'] > 0
            and bool(snapshot.get('matchId')) and str(snapshot['matchId']) == str(source.get('matchId')))


def _delayed_timer(fields, player, replay, snapshot, source, age):
    timer, ult = replay.get('ultimate') or {}, player.get('ultimate') or {}
    remaining = timer.get('cooldown')
    if (2 < age <= 60 and snapshot.get('matchId') and str(source.get('matchId')) == str(snapshot['matchId'])
            and not any(snapshot.get(k) for k in ('paused','frameHeld','matchEnded','final'))
            and ult.get('unlocked') and ult.get('ready') is False and ult.get('cooldown') is None
            and not timer.get('stopped') and type(remaining) in (float, int) and age < remaining <= 3600):
        fields['ultimate'] = {**ult, 'cooldown': remaining - age, 'source': 'gameClock',
                              'observedAt': source['gameSeconds']}


def _native_kill_counts(snapshot, current):
    """Lower bounds from uniquely identified native deaths, never added to relay totals."""
    counts, seen = {}, set()
    for event in snapshot.get('events') or ():
        if not isinstance(event, dict) or event.get('kind') != 'kill':
            continue
        ident = event.get('id')
        at = _clock(event.get('gameClock'))
        side = event.get('actorSide')
        if (not isinstance(ident, str) or ':feed:' not in ident or ident in seen or
                at is None or at > current or side not in (2, 3) or event.get('targetSide') != 5-side):
            continue
        actor, target = _name(event.get('actor')), _name(event.get('target'))
        if not actor or not target:
            continue
        seen.add(ident)
        for key in ((side,actor,'kills'), (5-side,target,'deaths')):
            counts[key] = counts.get(key, 0) + 1
    return counts


def _cumulative_backfill(snapshot, history, current, item_names=None, item_economy=None):
    """Independently fill missing counters from an identified earlier relay frame.

    Do not use delayed relay health, positions, events or other transient state.
    A complete native roster is not required to identify an individual player.
    """
    match_id = snapshot.get('matchId')
    if not match_id:
        return snapshot
    source = next((row for row in reversed(history)
                   if str(row.get('matchId')) == str(match_id)
                   and 0 <= current - row['gameSeconds'] <= 60), None)
    if source is None:
        return snapshot
    age = current - source['gameSeconds']
    native_counts = _native_kill_counts(snapshot, current) if age > 2 and not snapshot.get('matchEnded') else {}
    teams, changed = [], False
    for team in snapshot['teams']:
        players = []
        for player in team['players']:
            name = _name(player.get('name'))
            account = player.get('_accountId', player.get('accountId'))
            def matches(p):
                if p.get('team') != team['side']:
                    return False
                other = p.get('accountId')
                if account and other:
                    return str(account) == str(other)
                return bool(name and _name(p.get('name')) == name)

            candidates = [p for p in source['players'] if matches(p)]
            unique_native = account or sum(_name(p.get('name')) == name for p in team['players']) == 1
            if len(candidates) != 1 or not unique_native:
                players.append(player)
                continue
            replay = candidates[0]
            selected = snapshot.get('selected') or {}
            if _name(selected.get('player')) == name and (
                    selected.get('side', selected.get('team')) not in (None, team['side']) or
                    selected.get('heroId') not in (None, 0, replay.get('heroId')) or
                    selected.get('_accountId', selected.get('accountId')) not in (None, 0, replay.get('accountId'))):
                players.append(player)
                continue
            if (player.get('heroId') and replay.get('heroId') and
                    str(player['heroId']) != str(replay['heroId'])):
                players.append(player)
                continue
            fields = {}
            reset = 'kills' not in player.get('postgameFields', ()) and all(number(player.get(k)) == 0 for k in STATS)
            for field in (*STATS, 'heroDamage', 'heroHealing', 'selfHealing', 'objectiveDamage'):
                value = replay.get(field)
                native = number(player.get(field))
                if type(value) is int and value >= 0 and (native is None or
                        field in STATS and reset and value > 0 or
                        field == 'objectiveDamage' and _objective_placeholder(player,replay,snapshot,source)):
                    fields[field] = value
            if native_counts and sum(_name(p.get('name')) == name for p in team['players']) == 1:
                for field in ('kills', 'deaths'):
                    count = native_counts.get((team['side'], name, field), 0)
                    if (reset or player.get(field) is None) and count > fields.get(field, 0):
                        fields[field] = count
                        fields.setdefault('statisticsSources', {})[field] = 'panorama'
            # A build can change in either direction. A delayed fragment is
            # evidence of earlier totals only, never of the current inventory.
            items = replay.get('ownedItems')
            if (age <= 2 and player.get('ownedItemIds') is None and player.get('ownedItems') is None
                    and isinstance(items,list) and len(items)<=128 and all(type(v) is int and v>0 for v in items)):
                fields.update(ownedItemIds=items, inventoryGameSeconds=source['gameSeconds'])
            if not snapshot.get('matchEnded'):
                # Both views may display recent observations. Never publish an
                # old ownership vector as current or turn it into a new sale.
                if (age > 2 and isinstance(items, list) and 0 < len(items) <= 128 and
                        all(type(i) is int and 0 < i <= 0xffffffff for i in items)):
                    fields['lastSeenInventory'] = dict(gameSeconds=source['gameSeconds'], ids=items)
                _delayed_timer(fields, player, replay, snapshot, source, age)
                if age <= 2 and isinstance(replay.get('loadout'), list) and not player.get('loadout'):
                    fields['loadout'] = replay['loadout']
                if age <= 2 and 'estimatedInvestment' not in player:
                    fields.update(_estimated_investment(fields.get('ownedItemIds', player.get('ownedItemIds')), item_economy) or {})
                if not player.get('purchaseHistory') and (buys := _purchases(replay, current, item_names or {})):
                    fields['purchaseHistory'] = buys
            # A controller identity is stable within a match. Require a
            # unique account, name and side before accepting it from history.
            account_id = replay.get('accountId')
            if (not account and name and name == _name(replay.get('name')) and
                    type(replay.get('heroId')) is int and replay['heroId'] > 0 and
                    (age <= 2 or replay['heroId'] == player.get('heroId')) and
                    type(account_id) is int and 0 < account_id <= 0xffffffff and
                    sum(p.get('accountId') == account_id for p in source['players']) == 1 and
                    not any((p.get('_accountId') or p.get('accountId')) == account_id
                            for t in snapshot['teams'] for p in t['players'])):
                fields['_accountId'] = account_id
            if (age <= 2 or '_accountId' in fields or account and account == account_id) and not player.get('heroId') and type(replay.get('heroId')) is int and replay['heroId'] > 0:
                fields['heroId'] = replay['heroId']
            _supplement_souls(fields, player, snapshot, source, age, replay.get('netWorth'))
            if fields:
                changed = True
                players.append({**player, **fields,
                                'statisticsSources': {**player.get('statisticsSources', {}),
                                                      **dict.fromkeys(fields.keys() - {'statisticsSources','_accountId'}, 'sourcetv'),
                                                      **fields.get('statisticsSources', {})},
                                'sourceTvAgeSeconds': round(current - source['gameSeconds'], 2)})
            else:
                players.append(player)
        kills = [p.get('kills') for p in players]
        team = {**team, 'players': players}
        if len(kills) in (4, 6) and all(type(v) is int for v in kills):
            team['kills'] = sum(kills)
        teams.append(team)
    result = {**snapshot, 'teams': teams, 'kdaSource': 'panorama+sourcetv'} if changed else snapshot
    if not snapshot.get('matchEnded') and age > 7:
        # Recaps consume historical kills on the relay timeline. Never send
        # these to the live feed or timestamp damage at the camera clock.
        kills = [e for e in _timed_events(source.get('events'), source['gameSeconds'])
                 if e.get('kind') == 'kill' and e['id'].startswith(f'{match_id}:kill:')]
        if kills:
            result = {**result, '_fightSource': {'gameSeconds':source['gameSeconds'], 'events':kills}}
    return result

def fill_kda(snapshot, history, item_names=None, item_economy=None, *, feed_memory=None, clock_anchor_ms=None, interpolate_clock=True,
             signature_heroes=None, hero_names=None):
    snapshot = verified_camera_timer(snapshot, signature_heroes, hero_names)
    current = _clock(snapshot.get('gameClock'))
    if current is None:
        return _native_feed(snapshot, feed_memory)
    # Only use a boundary witnessed by the native sampler, not wall-clock
    # time since the relay was received. Otherwise retain integer alignment.
    stamp = snapshot.get('sampledAt')
    if (interpolate_clock and not snapshot.get('paused') and not snapshot.get('frameHeld') and
            type(stamp) is int and type(clock_anchor_ms) is int and
            0 <= stamp-clock_anchor_ms < 1000):
        current += (stamp-clock_anchor_ms)/1000
    source = next((row for row in reversed(history) if 0 <= current - row['gameSeconds'] <= 7
                   and (not snapshot.get('matchId') or str(snapshot['matchId'])==str(row.get('matchId')))), None)
    snapshot = with_hero_state(snapshot, source, current)
    if source is None:
        frame = _cumulative_backfill(snapshot, history, current, item_names, item_economy)
        return _native_feed(frame, feed_memory)
    if source.get('firstBlood') and source.get('matchId'):
        snapshot = {**snapshot, 'firstBlood':source['firstBlood'], 'firstBloodMatchId':str(source['matchId'])}
    if clock_anchor_ms is None:
        clock_anchor_ms = history[-1].get('_receivedMs')
    def partial():
        frame = _cumulative_backfill(snapshot, history, current, item_names, item_economy)
        frame = _partial_roster_combat(frame, source, current, clock_anchor_ms, history)
        # A missing K/D/A label on one card must not suppress all kill events.
        if snapshot.get('matchId') and not snapshot.get('matchEnded'):
            if source.get('events') or any('heroDamage' in p for p in source['players']):
                frame = {**frame, '_fightSource': {'gameSeconds':source['gameSeconds'], 'events':source.get('events') or []}}
            events = _merge_feed(snapshot.get('events'), _relay_kills(source, current, snapshot),
                                 feed_memory, snapshot.get('sampledAt'))
            if events:
                frame = {**frame, 'events': events}
        return frame

    identities = {}
    for player in source['players']:
        name = _name(player.get('name'))
        key = player.get('team'), name
        if not name or key in identities or any(type(player.get(field)) is not int for field in STATS):
            return partial()
        identities[key] = player
    native = [(team['side'], _name(player.get('name'))) for team in snapshot['teams'] for player in team['players']]
    def conflicted(team, player):
        other = identities.get((team['side'], _name(player.get('name'))), {})
        account = player.get('_accountId') or player.get('accountId')
        return (account and other.get('accountId') and str(account) != str(other['accountId']) or
                player.get('heroId') and other.get('heroId') and str(player['heroId']) != str(other['heroId']))

    if (len(native) not in (8, 12) or len(set(native)) != len(native) or set(native) != set(identities)
            or any(conflicted(team, p) for team in snapshot['teams'] for p in team['players'])):
        return partial()

    age = current - source['gameSeconds']
    world_fresh = age <= 2 and snapshot.get('matchEnded') is not True
    changed = False
    enriched = False
    item_names = item_names or {}
    by_player = {}
    loadouts = {}
    teams = []
    for team in snapshot['teams']:
        players = []
        for player in team['players']:
            replay = identities[team['side'], _name(player.get('name'))]
            # Confirmed native counters win, including a genuine zero once
            # there is evidence that the native scoreboard is populated.
            native_populated = ('kills' in player.get('postgameFields', ()) or
                                any(number(player.get(field)) not in (None, 0) for field in STATS))
            stats = {field: (player[field] if type(player.get(field)) is int and
                             (native_populated or player[field] > 0) else replay[field])
                     for field in STATS}
            changed |= any(player.get(field) != stats[field] for field in STATS)
            merged = {**player, **stats}
            profile = {key: replay[key] for key, minimum in PROFILE_STATS.items()
                       if type(replay.get(key)) is int and replay[key] >= minimum}
            for metric in ('heroDamage', 'heroHealing', 'selfHealing', 'objectiveDamage'):
                if number(player.get(metric)) is not None and not (metric == 'objectiveDamage' and
                        _objective_placeholder(player,replay,snapshot,source)):
                    profile.pop(metric, None)
            if 'objectiveDamage' in profile:
                profile['statisticsSources'] = {**player.get('statisticsSources', {}), 'objectiveDamage':'sourcetv'}
            _supplement_souls(profile, player, snapshot, source, age, replay.get('netWorth'))
            _delayed_timer(profile, player, replay, snapshot, source, age)
            if world_fresh and isinstance(replay.get('bridgeBuffs'), list):
                buffs = [{'kind': buff['kind'], 'secondsRemaining': math.ceil(buff['secondsRemaining'] - age)}
                         for buff in replay['bridgeBuffs'] if isinstance(buff, dict)
                         and buff.get('kind') in ('gun', 'movement', 'casting', 'survival')
                         and type(buff.get('secondsRemaining')) is int and buff['secondsRemaining'] > age]
                if buffs:
                    profile['bridgeBuffs'] = buffs
            account = replay.get('accountId')
            if type(account) is int and 0 < account <= 0xffffffff:
                profile['_accountId'] = account
            hp, maximum = replay.get('health'), replay.get('maxHealth')
            if (player.get('hpPercent') is None and type(hp) is int and type(maximum) is int and
                    0 <= hp <= maximum and maximum > 0):
                profile['hpPercent'] = round(100 * hp / maximum)
            loadout = replay.get('loadout')
            extra = {}
            if isinstance(loadout, list):
                extra['loadout'] = loadout
            owned = replay.get('ownedItems')
            if isinstance(owned, list) and all(type(item) is int and 0 < item <= 0xffffffff for item in owned):
                extra['ownedItemIds'] = owned
                extra['inventoryGameSeconds'] = source['gameSeconds']
            investment = _estimated_investment(replay.get('ownedItems'), item_economy)
            if investment:
                extra.update(investment)
            if extra:
                loadouts[team['side'], _name(player.get('name'))] = extra
                profile.update(extra)
            purchases = _purchases(replay, current, item_names)
            if purchases:
                profile['purchaseHistory'] = purchases
                by_player[team['side'], _name(player.get('name'))] = purchases
            merged.update(profile)
            enriched |= bool(profile)
            players.append(merged)
        kills = sum(player['kills'] for player in players)
        changed |= kills != team.get('kills')
        teams.append({**team, 'kills': kills, 'players': players})
    result = {**snapshot, 'teams': teams} if changed or enriched else snapshot
    patrons = _patron_readings(snapshot, source) if world_fresh else None
    if patrons is not None:
        result = {**result,'patronHealth':patrons}
    if changed:
        result['kdaSource'] = 'panorama+sourcetv'
    if source.get('events') or any('heroDamage' in player for player in source['players']):
        result = {**result, '_fightSource': {'gameSeconds': source['gameSeconds'], 'events': source.get('events') or []}}
    native_events = snapshot.get('events') or []
    kills = _relay_kills(source, current, snapshot)
    events = _merge_feed(native_events, kills, feed_memory, snapshot.get('sampledAt'))
    if events != native_events:
        result = {**result, 'events': events}
    selected = snapshot.get('selected') or {}
    selected_name = _name(selected.get('player'))
    selected_side = selected.get('side', selected.get('team'))
    account = selected.get('_accountId', selected.get('accountId'))
    matching = [(key, player) for key, player in identities.items()
                if (player.get('accountId') == account if type(account) is int and account > 0 else key[1] == selected_name)
                and (selected_side not in (2, 3) or key[0] == selected_side)
                and (type(selected.get('heroId')) is not int or selected['heroId'] <= 0 or player.get('heroId') == selected['heroId'])]
    if len(matching) == 1:
        key, replay = matching[0]
        extra = {**loadouts.get(key, {}), 'side': key[0]}
        if world_fresh:
            extra.update(_missing_selected_health(selected, replay))
        if type(replay.get('heroId')) is int and replay['heroId'] > 0:
            extra['heroId'] = replay['heroId']
        if type(replay.get('accountId')) is int and 0 < replay['accountId'] <= 0xffffffff:
            extra['_accountId'] = replay['accountId']
        if type(replay.get('killStreak')) is int and replay['killStreak'] >= 0:
            extra['killStreak'] = replay['killStreak']
        native_member = next((p for t in snapshot['teams'] if t['side']==key[0]
                              for p in t['players'] if _name(p.get('name'))==key[1]), None)
        if native_member is not None:
            damage=damage_reading(snapshot,source,replay,native_member,history,current)
            if damage:
                extra['damageReading']=damage
        # Damage windows expire by the hit itself, independently of the shorter
        # refresh limit for unrelated world readings such as bridge buffs.
        if age < 3 and snapshot.get('matchEnded') is not True and key[1] == selected_name:
            native_row = next(p for t in snapshot['teams'] if t['side'] == key[0]
                              for p in t['players'] if _name(p.get('name')) == selected_name)
            combat = _selected_boss_combat(snapshot, source, replay, native_row, current,
                                           clock_anchor_ms)
            if combat:
                result = {**result, **combat}
        purchases = by_player.get(key)
        if purchases:
            extra['purchaseHistory'] = purchases
            newest = purchases[-1]
            age = current - newest['gameSeconds']
            if age <= 7 and type(snapshot.get('sampledAt')) is int and snapshot['sampledAt'] > 0:
                extra['itemPurchase'] = {**newest, 'at': snapshot['sampledAt'] - round(1000 * age)}
        if extra:
            result = {**result, 'selected': {**selected, **extra}}
    return result


def use_current_team_kills(snapshot):
    teams = []
    for team in snapshot['teams']:
        kills = [player.get('kills') for player in team['players']]
        # The native team label can retain the previous match's result.
        if len(kills) == 6 and all(type(value) is int for value in kills):
            team = {**team, 'kills': sum(kills)}
        teams.append(team)
    return {**snapshot, 'teams': teams}


def objective_status(snapshot, history, connected):
    """Report only playback alignment and selected-participant damage evidence."""
    clock = _clock((snapshot or {}).get('gameClock'))
    latest = history[-1]['gameSeconds'] if history else None
    status = {'nativeSeconds': clock, 'latestRelaySeconds': latest}
    if not connected:
        return {**status, 'reason': 'no-source'}
    if clock is None:
        return {**status, 'reason': 'no-native-clock'}
    if latest is None:
        return {**status, 'reason': 'waiting-for-relay'}
    row = next((r for r in reversed(history) if r['gameSeconds'] <= clock), None)
    if row is None:
        return {**status, 'reason': 'relay-ahead'}
    age = clock - row['gameSeconds']
    status.update(alignedRelaySeconds=row['gameSeconds'], ageSeconds=age)
    if snapshot.get('matchId') and str(snapshot['matchId']) != str(row.get('matchId')):
        return {**status, 'reason': 'different-match'}
    if snapshot.get('matchEnded') or snapshot.get('paused') or snapshot.get('frameHeld') or snapshot.get('cameraSwitching'):
        return {**status, 'reason': 'inactive-camera'}
    if age >= 3:
        return {**status, 'reason': 'relay-behind'}
    status.update(relayMidBossParticipants=sum('midBossHitAt' in p for p in row['players']),
                  relayPatronParticipants=sum('patronHit' in p for p in row['players']))
    selected = snapshot.get('selected') or {}
    candidates = [p for p in row['players'] if _name(p.get('name')) == _name(selected.get('player'))
                  and selected.get('side', selected.get('team')) in (None, p.get('team'))
                  and selected.get('heroId') in (None, 0, p.get('heroId'))
                  and selected.get('_accountId', selected.get('accountId')) in (None, 0, p.get('accountId'))]
    if not selected.get('player') or len(candidates) != 1:
        return {**status, 'reason': 'selected-not-matched'}
    player = candidates[0]
    hits = (player.get('midBossHitAt'), (player.get('patronHit') or {}).get('seconds'))
    for key, value in zip(('selectedMidBossHitSeconds', 'selectedPatronHitSeconds'), hits):
        if type(value) in (float, int):
            status[key] = value
    if snapshot.get('midBossEngagement') or snapshot.get('patronEngagement') or snapshot.get('structureEngagement'):
        reason = 'engaged'
    elif any(type(hit) in (float, int) and 0 <= clock - hit < 3 for hit in hits):
        reason = 'hit-not-presented'
    else:
        reason = 'no-recent-selected-hit'
    return {**status, 'reason': reason}



class StructureMemory:
    """Keep witnessed irreversible lane-objective destruction on forward playback.

    A reattached native TopBar may briefly report its default all-alive icons.
    Never apply observations to another match, lane layout, or rewind.
    """
    def __init__(self):
        self.match = self.clock = None
        self.destroyed = set()

    def project(self, snapshot):
        if not snapshot:
            return snapshot
        match = str(snapshot.get('matchId') or '')
        clock = _clock(snapshot.get('gameClock'))
        if not match.isascii() or not match.isdecimal() or clock is None:
            return snapshot
        if match != self.match or self.clock is not None and clock < self.clock:
            self.destroyed.clear()
        self.match, self.clock = match, clock
        teams = []
        for team in snapshot.get('teams', []):
            structures = team.get('structures')
            if not isinstance(structures, dict):
                teams.append(team)
                continue
            updated = dict(structures)
            for group in ('guardians', 'walkers'):
                values = structures.get(group)
                if not isinstance(values, list) or len(values) not in (3, 4):
                    continue
                result = []
                for i, value in enumerate(values):
                    key = (team.get('side'), group, len(values), i)
                    if value is False:
                        self.destroyed.add(key)
                    result.append(False if key in self.destroyed else value)
                updated[group] = result
            teams.append({**team, 'structures': updated})
        return {**snapshot, 'teams': teams}

class NativeDeaths:
    """Emit a victim only when the live top bar actually enters respawn."""

    def __init__(self):
        self.previous = None
        self.pending = {}
        self.first_kill = None

    def project(self, frame, clock, *, native_teams=None):
        match = str(frame.get('matchId') or '')
        now = frame.get('sampledAt')
        if (not match.isdecimal() or not int(match) or clock is None or type(now) is not int or
                frame.get('matchEnded') or frame.get('final')):
            self.previous = None
            self.pending.clear()
            return frame
        roster = {}
        for team in frame.get('teams', []):
            for p in team.get('players', []):
                key = (team['side'], _name(p.get('name')))
                roster[key] = p if key not in roster else None
        previous = self.previous
        if previous and (previous[0] != match or previous[1] > clock or previous[2] > now):
            self.pending.clear()
            previous = None
        if not frame.get('frameHeld') and not frame.get('paused'):
            self.previous = match, clock, now, roster
            if previous and clock - previous[1] <= 2 and 0 < now - previous[2] <= 2500:
                for key, player in roster.items():
                    old = previous[3].get(key)
                    if (not key[1] or key[0] not in (2,3) or not player or not old or
                            not RosterObservations._compatible(old, player) or
                            old.get('respawn') not in ('0',0) or not (old.get('hpPercent') or 0) > 0 or
                            player.get('hpPercent') != 0):
                        continue
                    respawn = str(player.get('respawn'))
                    if not respawn.isdecimal() or not 4 <= int(respawn) <= 300:
                        continue
                    # A short revive does not prove a kill. Never guess an
                    # attacker from a delayed scoreboard or a multi-kill.
                    ident = f'death:{match}:{key[0]}:{player.get("cameraSlot") or list(roster).index(key)}:{now}'
                    self.pending[ident] = dict(id=ident, at=now, kind='kill', gameSeconds=clock,
                        target=key[1], targetSide=key[0], source='panorama-respawn')
        events = frame.get('events') or []
        if not previous:
            self.first_kill=None
        kills=[e for e in events if e.get('kind')=='kill']
        # The first row after attaching mid-game is not evidence of first blood.
        if not self.first_kill and len(kills)==1 and kills[0].get('actor'):
            teams=native_teams if native_teams is not None else frame.get('teams',[])
            counts=[t.get('kills') for t in teams]
            if len(counts)==2 and all(type(n) is int and n>=0 for n in counts) and sum(counts)==1:
                team=next(t for t in teams if t.get('kills')==1)
                if kills[0].get('actorSide') in (None,team['side']) and any(
                        _name(p.get('name'))==_name(kills[0]['actor']) for p in team['players']):
                    self.first_kill=kills[0].get('id')
        if self.first_kill and any(e.get('id')==self.first_kill for e in kills):
            events=[{**e,'firstBlood':True} if e.get('id')==self.first_kill else e for e in events]
            frame={**frame,'events':events}
        for ident, death in list(self.pending.items()):
            # A matching real event supersedes this fallback, even if the
            # death label was uppercased or appeared a frame later.
            if now - death['at'] >= 12000 or any(
                    e.get('kind') == 'kill' and e.get('targetSide') in (None,death['targetSide'])
                    and _name(e.get('target')).casefold() == death['target'].casefold()
                    and type(e.get('at')) is int and abs(e['at']-death['at']) <= 2500 for e in events):
                del self.pending[ident]
        return {**frame, 'events': [*events, *self.pending.values()]} if self.pending else frame


class RosterObservations:
    """Track confirmed timers and purchases by player, independently of camera selection."""

    def __init__(self):
        self.match = self.clock = None
        self.players = {}

    def restore(self, snapshot):
        """Seed only item history from a previously recorded exact match."""
        if not snapshot or str(snapshot.get('matchId')) != self.match or snapshot.get('matchEnded'):
            return
        saved = _clock(snapshot.get('gameClock'))
        if saved is None or self.clock is None or saved > self.clock:
            return
        for team in snapshot.get('teams', []):
            players = [p for p in team.get('players', []) if isinstance(p, dict)]
            for p in players:
                name = _name(p.get('name'))
                state = self.players.get((team.get('side'), name))
                if (state is None or not self._compatible(state, p) or
                        sum(_name(x.get('name')) == name for x in players) != 1):
                    continue
                prior = p.get('lastSeenInventory') or {}
                stamp = prior.get('gameSeconds')
                if (type(stamp) in (float, int) and 0 <= self.clock - stamp <= 60 and prior.get('ids')
                        and stamp > state.get('relayInventory', {}).get('gameSeconds', -1)):
                    state['relayInventory'] = prior
                ids = p.get('visibleItemIds') or p.get('ownedItemIds')
                if isinstance(ids,list) and ids and all(type(i) is int and i > 0 for i in ids):
                    state.setdefault('lastSeen', dict(ids=ids, partial=True))
                for event in _timed_events(p.get('purchaseHistory'), self.clock):
                    if event.get('itemId'):
                        state.setdefault('history', {}).setdefault(event['id'], event)

    def project(self, frame, clock, names, catalog, economy):
        mid = str(frame.get('matchId') or '')
        if not mid.isdecimal() or not int(mid):
            return frame
        if mid != self.match or (clock is not None and self.clock is not None and clock < self.clock):
            self.players.clear()
            self.clock = None
        self.match = mid
        if frame.get('matchEnded') or frame.get('final'):
            self.players.clear()
            return frame
        if clock is None:
            return frame
        held = frame.get('frameHeld')
        self.clock = clock
        selected = frame.get('selected') or {}
        focus = _name(selected.get('player')) if not frame.get('cameraSwitching') and not held else ''
        targets = [p for t in frame.get('teams', []) if selected.get('side', selected.get('team')) in (None, t['side'])
                   for p in t['players'] if _name(p.get('name')) == focus and focus]
        teams = []
        for team in frame.get('teams', []):
            rows = []
            team_names = [_name(p.get('name')) for p in team['players']]
            for original, name in zip(team['players'], team_names):
                row = dict(original)
                rows.append(row)
                key = (team['side'], name)
                if not name or team_names.count(name) != 1:
                    self.players.pop(key, None)
                    continue
                focused = len(targets) == 1 and original is targets[0] and self._compatible(selected, row)
                state = self.players.setdefault(key, {})
                if held:
                    state = dict(state, history=dict(state.get('history', {})))
                if not self._compatible(state, row):
                    state.clear()
                state.update({k: row[k] for k in ('heroId','hero','_accountId','accountId') if row.get(k)})
                self._timer(row, state, clock, selected if focused and not selected.get('dead') else {})
                ranks = row.pop('cardRanks', None)
                trained = row.pop('cardTrained', None)
                if isinstance(ranks, list):
                    row['abilitySlots'] = [{'index': i, 'level': level} for i, level in enumerate(ranks[:4])
                                           if type(level) is int and 0 <= level <= 3]
                if isinstance(trained, list):
                    by_index = {slot['index']: dict(slot) for slot in row.get('abilitySlots', [])
                                if isinstance(slot, dict) and 'index' in slot}
                    for i, learned in enumerate(trained[:4]):
                        if type(learned) is bool:
                            by_index.setdefault(i, {'index': i})['unlocked'] = learned
                    row['abilitySlots'] = [by_index[i] for i in sorted(by_index)]
                if focused and selected.get('abilitySlots') and not row.get('abilitySlots'):
                    row['abilitySlots'] = selected['abilitySlots']
                if focused and selected.get('nativeInvestment'):
                    row['nativeInvestment'] = {**row.get('nativeInvestment', {}), **selected['nativeInvestment']}
                for field in ('abilitySlots', 'nativeInvestment'):
                    if row.get(field):
                        state[field] = row[field]
                    elif field in state:
                        row[field] = state[field]
                self._inventory(row, selected if focused else {}, state, clock, names, catalog, economy, key)
                if focused:
                    if row.get('ultimate'):
                        selected = {**selected, 'ultimate': row['ultimate']}
                    selected = {**selected, **{k: row[k] for k in (
                        'estimatedInvestment', 'estimatedInvestmentLowerBound', 'nativeInvestment',
                        'ownedItemIds', 'loadout', 'lastSeenInventory', 'visibleItemIds')
                        if k in row and k not in selected}}
                    if row.get('purchaseHistory'):
                        selected['purchaseHistory'] = row['purchaseHistory']
                        explicit = selected.get('itemPurchase') or {}
                        if explicit.get('id'):
                            for event in row['purchaseHistory']:
                                if event.get('confirmedId') == explicit['id']:
                                    selected['itemPurchase'] = {**explicit, 'id':event['id']}
                                    break
            teams.append({**team, 'players': rows})
        return {**frame, 'teams': teams, **({'selected': selected} if selected else {})}

    @staticmethod
    def _compatible(a, b):
        for k in ('heroId', 'hero', 'accountId'):
            left, right = a.get(k) or a.get('_'+k), b.get(k) or b.get('_'+k)
            if k == 'hero' and (a.get('heroId') and b.get('heroId') or
                                str(left).strip().casefold() == str(right).strip().casefold()):
                continue
            if left and right and str(left) != str(right):
                return False
        return True

    @staticmethod
    def _timer(row, state, clock, selected):
        ult = row.get('ultimate') or {}
        seconds = ult.get('cooldown')
        if ult.get('ready') or ult.get('unlocked') is False or ult.get('level') == 0 or seconds == 0:
            state.pop('timer', None)
            state.pop('sweep', None)
            state['clearedAt'] = clock
            return
        slots = [slot for slot in selected.get('abilitySlots') or () if isinstance(slot, dict)
                 and (str(slot.get('key')) == '4' or slot.get('index') == 3 and not slot.get('key'))
                 and not any(slot.get(k) for k in ('empty','active','channeling','toggled'))]
        native = (selected.get('ultimate') or {}).get('cooldown')
        if native is None and len(slots) == 1:
            native = slots[0].get('cooldown')
        # A camera label must never replace a roster measurement or turn
        # an already matched relay reading into a new Panorama observation.
        if ((seconds is None or "observedAt" in ult) and type(native) in (float, int) and 0 < native <= 3600
                and (selected.get('ultimate') or {}).get('source') not in ('gameClock', 'sourcetv')):
            seconds = native
            row['ultimate'] = ult = {**ult, 'cooldown': seconds, 'source': 'panorama'}
            ult.pop('observedAt', None)
        if 'observedAt' in ult and ult['observedAt'] <= max(state.get('timerSeen', -1), state.get('clearedAt', -1)):
            seconds = None
            row['ultimate'] = ult = {k:v for k,v in ult.items() if k not in ('cooldown','observedAt','source')}
        if seconds is not None:
            state['timerSeen'] = ult.get('observedAt', clock)
        if type(seconds) in (float, int) and 0 < seconds <= 3600:
            state.pop('sweep', None)
            if ult.get('stopped'):
                state.pop('timer', None)
            else:
                state['timer'] = clock + seconds
        elif state.get('timer', 0) > clock:
            row['ultimate'] = {**ult, 'cooldown': state['timer'] - clock, 'source': 'gameClock'}
        else:
            state.pop('timer', None)
            # Some top-bar masks advance, others drain. Measure motion in
            # game time; a static ring alone carries no duration information.
            angle = ult.get('sweepDegrees')
            if type(angle) not in (int,float) or not 0 < angle < 360:
                state.pop('sweep', None)
                return
            samples = state.setdefault('sweep', [])
            if samples and clock - samples[-1][0] > 1:
                samples.clear()
            if not samples or clock > samples[-1][0]:
                samples.append((clock,angle))
                del samples[:-6]
            if len(samples) < 5:
                return
            elapsed = samples[-1][0] - samples[0][0]
            if elapsed < 4:
                return
            speed = (samples[-1][1] - samples[0][1]) / elapsed
            if not 360/600 <= abs(speed) <= 360/5:
                return
            if any(abs(a - samples[0][1] - speed*(t-samples[0][0])) > abs(speed)*.25 for t,a in samples):
                return
            left = ((360 if speed > 0 else 0) - angle) / speed
            if 0 < left <= 600:
                row['ultimate'] = {**ult, 'cooldown':left, 'estimated':True, 'source':'panoramaSweep'}

    @staticmethod
    def _inventory(row, selected, state, clock, names, catalog, economy, key):
        icons = row.pop('cardItems', None)
        items = row.get('ownedItemIds', row.get('ownedItems'))
        origin = 'ownership'
        if not items and selected.get('ownedItemIds'):
            items = selected['ownedItemIds']
        if isinstance(icons, list) and icons:
            ids = [catalog.get(('abilityNames', aliases(icon[1:])) if icon.startswith(':') else ('abilityImages', icon))
                   for icon in icons if isinstance(icon, str)]
            if len(ids) == len(icons) and all(ids) and len(ids) == len(set(ids)):
                items = ids
                origin = 'card'
                row['ownedItemIds'] = items
                row['inventoryGameSeconds'] = clock
            elif not items and any(ids):
                items = list(dict.fromkeys(filter(None, ids)))
                row['visibleItemIds'] = items
                origin = 'visible'
        if not items and selected:
            for field in ('itemSlots', 'passiveItemSlots'):
                if selected.get(field):
                    row[field] = selected[field]
            slots = [slot for field in ('itemSlots','passiveItemSlots') for slot in selected.get(field) or []
                     if isinstance(slot, dict) and not slot.get('empty')]
            ids = []
            for slot in slots:
                label = slot.get('name')
                image = slot.get('image')
                name = aliases(label) if isinstance(label, str) else ''
                stem = image.split('/')[-1].split('.')[0].lower() if isinstance(image, str) else ''
                ids.append(slot.get('id') or slot.get('itemId') or catalog.get(('abilityNames', name))
                           or catalog.get(('abilityImages', stem)))
            if slots:
                items = list(dict.fromkeys(i for i in ids if type(i) is int and 0 < i <= 0xffffffff))
                origin = 'visible'
                row['visibleItemIds'] = items
            elif (not items and selected.get('itemSlots') and 'passiveItemSlots' in selected and
                  all(isinstance(s, dict) and s.get('empty') for s in selected['itemSlots'])):
                origin, items = 'visible', []
        if not items and origin == 'ownership':
            # A relay reporting an empty vector while native investment is
            # positive is incomplete. It cannot confirm a sale.
            if any(row.get('nativeInvestment', {}).values()):
                items = None
        if not items and origin != 'ownership' and not row.get('itemSlots') and not row.get('passiveItemSlots'):
            items = None
        if not items and row.get('loadout'):
            known = [s.get('id') for s in row['loadout'] if isinstance(s, dict) and s.get('id') in names]
            if known:
                items, origin = list(dict.fromkeys(known)), 'visible'
                row['visibleItemIds'] = items
        if origin == 'visible':
            row.pop('estimatedInvestment', None)
        if isinstance(items, list) and len(items) <= 128 and all(type(i) is int and i > 0 for i in items):
            estimate = _estimated_investment(items, economy) or {}
            if origin == 'visible':
                lower = estimate.get('estimatedInvestment', estimate.get('estimatedInvestmentLowerBound'))
                if lower:
                    row['estimatedInvestmentLowerBound'] = {k:v for k,v in lower.items() if v}
            else:
                row.update(estimate)
        else:
            items = None
        # Store only item identity. Never replay a previous camera's charges,
        # key bindings or cooldowns as a fresh selected-player measurement.
        past = row.pop('lastSeenInventory', None)
        latest = state.get('lastSeen')
        if past and past.get('ids') and past['gameSeconds'] >= state.get('relayInventory', {}).get('gameSeconds', -1):
            state['relayInventory'] = past
        # The selected active/passive subset must not erase the relay's
        # complete build. Retain the two observations on separate timelines.
        relay = state.get('relayInventory')
        if relay and clock - relay['gameSeconds'] > 60:
            state.pop('relayInventory', None)
            relay = None
        if items is not None:
            stamp = row.get('inventoryGameSeconds', clock) if origin == 'ownership' else clock
            if not latest or stamp >= latest.get('gameSeconds', -1):
                labels = [{k:slot[k] for k in ('id','itemId','name','image','icon','tier') if slot.get(k)}
                          for field in ('itemSlots','passiveItemSlots') for slot in row.get(field) or ()
                          if isinstance(slot, dict) and not slot.get('empty')]
                state['lastSeen'] = dict(gameSeconds=stamp, ids=items, slots=labels, partial=origin == 'visible')
        latest = state.get('lastSeen')
        if relay and (not latest or latest.get('partial') or relay['gameSeconds'] > latest['gameSeconds']):
            row['lastSeenInventory'] = relay
        elif items is None and latest and (latest.get('ids') or latest.get('slots')):
            row['lastSeenInventory'] = latest
        history = state.setdefault('history', {})
        for event in row.get('purchaseHistory') or selected.get('purchaseHistory') or ():
            if not isinstance(event, dict) or not event.get('id') or type(event.get('gameSeconds')) not in (int,float):
                continue
            # A delayed purchase confirms the already announced inventory change.
            match = next((e for e in history.values() if e.get('source') == 'inventory' and
                          e.get('itemId') == event.get('itemId') and abs(e['gameSeconds'] - event['gameSeconds']) <= 7), None)
            if match:
                event = {**event, 'id': match['id'], 'confirmedId': event['id']}
            if not any(e.get('confirmedId') == event['id'] for e in history.values()):
                history[event['id']] = event
        if past:
            previous_relay = state.get('relayBaseline')
            stamp_relay = past['gameSeconds']
            new_ids = set(past['ids'])
            if previous_relay and 0 < stamp_relay - previous_relay[0] <= 2:
                added = new_ids - previous_relay[1]
                if len(added) == 1:
                    item = added.pop()
                    if item in names and not any(e.get('itemId') == item and abs(stamp_relay-e['gameSeconds']) <= 7
                                                 for e in history.values()):
                        identity = f'inventory:{key[0]}:{row.get("cameraSlot") or key[1][:48]}:{stamp_relay}:{item}'
                        history[identity] = dict(id=identity, itemId=item, gameSeconds=stamp_relay, source='inventory',
                                                 **({'name': names[item]} if names[item] else {}))
            state['relayBaseline'] = stamp_relay, new_ids
        previous = state.get('inventory')
        if items is not None:
            if (previous and previous[0] == origin and 0 <= stamp - previous[1] <= 2
                    and not any(i in state.get('removed', {}) for i in set(items) - previous[2])):
                added = set(items) - previous[2]
                if len(added) == 1 and (origin != 'visible' or previous[2].issubset(items)):
                    item = added.pop()
                    if item in names and not any(e.get('itemId') == item and abs(stamp-e['gameSeconds']) <= 7
                                                 for e in history.values()):
                        identity = f'inventory:{key[0]}:{row.get("cameraSlot") or key[1][:48]}:{stamp}:{item}'
                        history[identity] = dict(id=identity, itemId=item, gameSeconds=stamp, source='inventory',
                                                 **({'name': names[item]} if names[item] else {}))
            removed = {i: when for i, when in state.get('removed', {}).items() if stamp - when <= 3}
            if previous:
                removed.update(dict.fromkeys(previous[2] - set(items), stamp))
            state['removed'] = removed
            state['inventory'] = origin, stamp, set(items)
        if history:
            rows = sorted(history.values(), key=lambda event: event['gameSeconds'])[-100:]
            state['history'] = {e['id']: e for e in rows}
            row['purchaseHistory'] = rows


class BroadcastKda(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.source = None
        self._worker_source = None
        self._try_match_id = False
        self._relay_status = 'idle'
        self.process.errorOccurred.connect(self._decoder_error)
        self.process.finished.connect(self._decoder_finished)
        self.objective_status = {'reason': 'no-source'}
        self._retry_at = 0
        self.history = deque(maxlen=600)
        self._signature_heroes, self._hero_names = {}, {}
        self._item_names = {}
        self._item_economy = {}
        self._item_catalog_stamp = None
        self._item_catalog_check = 0
        self._lookups = {}
        self._observations = RosterObservations()
        self._deaths = NativeDeaths()
        self._feed_match = None
        self._restored = None
        self._selection_proof = {}
        self._feed_memory = {}
        self._feed_clock = None
        self._clock_anchor_ms = None
        self._clock_boundary_confirmed = False
        self._structure_memory = StructureMemory()

    def restore_inventory(self, read_snapshot):
        observations = self._observations
        if observations.match and observations.players and observations.match != self._restored:
            observations.restore(read_snapshot())
            self._restored = observations.match

    def _refresh_item_catalog(self, force=False):
        now = monotonic()
        if not force and now < self._item_catalog_check:
            return
        self._item_catalog_check = now + 1
        try:
            stat = (icon_root() / 'catalog.json').stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = None
        if force or stamp != self._item_catalog_stamp or not getattr(self, "_item_economy", None):
            self._item_catalog_stamp = stamp
            self._lookups = {}
            self._item_names, self._item_economy, self._signature_heroes, self._hero_names = _item_catalog(self._lookups)

    def update(self, source, snapshot):
        if source != self.source:
            self.source, self._retry_at = source, 0
            self._try_match_id = False
            self._relay_status = 'idle'
            self.history.clear()
            self._selection_proof.clear()
            self._feed_memory.clear()
            self._feed_clock = None
            self._clock_anchor_ms = None
            self._clock_boundary_confirmed = False
            if source:
                self._refresh_item_catalog(force=True)
            else:
                self._item_names, self._item_economy = {}, {}
                self._item_catalog_stamp = None
            if self.process.state() != QProcess.ProcessState.NotRunning:
                self.process.kill()
        if source and snapshot and self.process.state() == QProcess.ProcessState.NotRunning and monotonic() >= self._retry_at:
            self._retry_at = monotonic() + 12
            node = node_executable()
            if node and (SOURCE_TV / 'node_modules' / '@deademx' / 'deadlock').is_dir():
                self.process.readAllStandardOutput()
                self._worker_source = source
                mid = self._relay_match(source)
                address = mid if self._try_match_id and mid else source
                self._relay_status = 'connecting'
                self.process.start(node, [str(SOURCE_TV / 'reader.mjs'), address, '60'])
            else:
                self._relay_status = 'decoder-unavailable'
        if not snapshot:
            self._selection_proof.clear()
            return None
        self._refresh_item_catalog()
        snapshot = canonical_selected(snapshot, self._signature_heroes, self._hero_names, self._selection_proof)
        # A known native hero name provides an independent identity check
        # before accepting a delayed account from the same match.
        if self.history and self._hero_names and snapshot.get('matchId'):
            def identified(p):
                hero = self._hero_names.get(aliases(p.get('hero') or ''))
                return {**p, 'heroId':hero} if not p.get('heroId') and type(hero) is int and hero > 0 else p
            snapshot = {**snapshot, 'teams':[{**t,'players':[identified(p) for p in t['players']]}
                                             for t in snapshot['teams']]}
        snapshot = use_current_team_kills(snapshot)
        snapshot = self._structure_memory.project(snapshot)
        clock = _clock(snapshot.get('gameClock'))
        if self._feed_match != snapshot.get('matchId'):
            self._feed_memory.clear()
            self._feed_match = snapshot.get('matchId')
            self._feed_clock = self._clock_anchor_ms = None
        if clock is not None:
            if self._feed_clock is not None and clock < self._feed_clock:
                self._feed_memory.clear()
                for row in self.history:
                    for player in row['players']:
                        player.pop('midBossHitAt', None)
                        player.pop('patronHit', None)
            if clock != self._feed_clock or self._clock_anchor_ms is None:
                stamp = snapshot.get('sampledAt')
                self._clock_boundary_confirmed = self._feed_clock is not None and clock == self._feed_clock+1
                self._clock_anchor_ms = stamp if type(stamp) is int and stamp > 0 else None
            self._feed_clock = clock
        result = fill_kda(snapshot, self.history, self._item_names, self._item_economy,
                        feed_memory=self._feed_memory, clock_anchor_ms=self._clock_anchor_ms,
                        interpolate_clock=self._clock_boundary_confirmed,
                        signature_heroes=self._signature_heroes, hero_names=self._hero_names)
        result = self._deaths.project(result, clock, native_teams=snapshot['teams'])
        result = self._observations.project(result, clock, self._item_names, self._lookups, self._item_economy)
        self.objective_status = {**objective_status(result, self.history, bool(source)),
                                 'decoder': self._relay_status}
        return result

    @staticmethod
    def _relay_match(source):
        value = urlsplit(source or '').path.rstrip('/').rsplit('/', 1)[-1].partition('_')[0]
        return value if value.isascii() and value.isdecimal() and int(value) else None

    def _decoder_error(self, _error=None):
        if self.source and self._worker_source == self.source and self._relay_status != 'decoder-error':
            self._relay_status = 'decoder-error'
            # Retry a failed console URL through the existing exact-ID lookup.
            # The operator's connection and the native telemetry remain active.
            self._try_match_id = not self._try_match_id

    def _decoder_finished(self, exit_code, _status):
        if exit_code:
            self._decoder_error()

    def _read(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine())
            if self._worker_source != self.source:
                continue
            try:
                row = json.loads(line)
                if row.get('type') == 'error':
                    self._decoder_error()
                    continue
                seconds = row.get('gameSeconds')
                if (row.get('type') == 'snapshot' and isinstance(row.get('players'), list) and
                        type(seconds) in (float, int) and math.isfinite(seconds) and seconds >= 0):
                    match = self._relay_match(self.source)
                    if match is None or str(row.get('matchId')) != match:
                        continue
                    self._relay_status = 'receiving'
                    row['_receivedMs'] = time_ns() // 1_000_000
                    self.history.append(row)
            except (TypeError, ValueError, AttributeError):
                continue

    def close(self):
        self.source = None
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
