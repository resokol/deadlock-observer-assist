"""Combine current spectator panels with short-lived SourceTV observations."""
import math
import unicodedata


def _key(side, name):
    return side, unicodedata.normalize('NFC', name.strip()) if isinstance(name, str) else ''


def _compatible(row, other):
    for field in ('heroId', 'accountId'):
        a, b = row.get(field) or row.get('_' + field), other.get(field) or other.get('_' + field)
        if a and b and str(a) != str(b):
            return False
    return True


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def _merge(row, readings, age):
    """Preserve native ready/locked flags, zero readings and simultaneous effects."""
    changes = {}
    relay = age is not None
    source = 'sourcetv' if relay else 'panorama'
    ultimate = row.get('ultimate') or {}
    timer = readings.get('ultimate') or {}
    if isinstance(ultimate, dict) and isinstance(timer, dict) and ultimate.get('ready') is not True and (
            ultimate.get('unlocked') is not False and ultimate.get('cooldown') is None):
        cooldown = timer.get('cooldown')
        if _finite(cooldown) and 0 < cooldown <= 3600:
            stopped = timer.get('stopped') is True
            left = cooldown if stopped or not relay else cooldown - age
            if left > 0:
                changes['ultimate'] = {**ultimate, 'cooldown': left, 'source': timer.get('source', source),
                                       **({'stopped': True} if stopped else {})}
    resource = readings.get('heroResource')
    if isinstance(resource, dict) and not row.get('heroResource'):
        value, maximum = resource.get('current'), resource.get('maximum')
        if (resource.get('kind') in ('rage', 'heat', 'ink', 'blood', 'ability')
                and _finite(value) and value >= 0 and
                (maximum is None or _finite(maximum) and maximum > 0 and value <= maximum)):
            changes['heroResource'] = {**resource, 'source': resource.get('source', source)}
    effects = []
    if isinstance(readings.get('controlEffects'), list) and 'controlEffects' not in row:
        for effect in readings['controlEffects']:
            if not isinstance(effect, dict) or not isinstance(effect.get('kind'), str) or not effect['kind']:
                continue
            entry = {'kind': effect['kind'], 'source': effect.get('source', source)}
            if 'secondsRemaining' in effect or 'duration' in effect:
                left, duration = effect.get('secondsRemaining'), effect.get('duration')
                if not (_finite(left) and _finite(duration) and (age or 0) < left <= duration <= 300):
                    continue
                entry.update(secondsRemaining=left - (age or 0), duration=duration)
            effects.append(entry)
    if effects:
        changes['controlEffects'] = effects
    return {**row, **changes} if changes else row


def with_hero_state(frame, source, current):
    if frame.get('matchEnded') or frame.get('final') or frame.get('frameHeld'):
        return frame
    mid = str(frame.get('matchId') or '')
    age = current - source['gameSeconds'] if source else None
    relay = (age is not None and 0 <= age <= 2 and mid.isdecimal() and int(mid) > 0
             and mid == str(source.get('matchId')))
    original = selected = frame.get('selected') or {}
    focus = _key(selected.get('side', selected.get('team')), selected.get('player'))
    if not relay and not (focus[1] and any(k in selected for k in ('heroResource', 'ultimate', 'controlEffects'))):
        return frame
    native = [(t['side'], p) for t in frame['teams'] for p in t['players']]
    keys = [_key(side, p.get('name')) for side, p in native]
    if focus[0] is None:
        candidates = [k for k in keys if k[1] == focus[1]]
        focus = candidates[0] if len(candidates) == 1 else None
    if frame.get('cameraSwitching') or selected.get('dead'):
        focus = None
    others = {}
    for p in source['players'] if relay else ():
        key = _key(p.get('team'), p.get('name'))
        others[key] = p if key not in others else None
    updates = {}
    for (_, player), key in zip(native, keys):
        if not key[1] or keys.count(key) != 1:
            continue
        row = player
        other = others.get(key)
        focused = key == focus and _compatible(player, selected)
        if focused:
            row = _merge(row, selected, None)
        if (other and _compatible(player, other) and (not focused or _compatible(selected, other))
                and not (frame.get('paused') and age > 0)):
            row = _merge(row, other, age)
        if focused:
            selected = _merge(selected, row, None)
        if row is not player:
            updates[key] = row
    if not updates and selected is original:
        return frame
    result = dict(frame)
    if updates:
        result['teams'] = [{**t, 'players': [updates.get(_key(t['side'], p.get('name')), p)
                                             for p in t['players']]} for t in frame['teams']]
    if selected is not original:
        result['selected'] = selected
    return result
