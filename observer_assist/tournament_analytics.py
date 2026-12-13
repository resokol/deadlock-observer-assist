"""Tournament-only analytics from explicitly confirmed match records.

Every aggregate reports its observed sample count. Missing telemetry is never
converted to zero; player/team comparisons use registered IDs, not names or sides.
"""
from collections import Counter, defaultdict
from math import isfinite
from statistics import mean

from .tournaments import observed_build, validate_team_logo


_METRICS = ('soulsPerMinute', 'heroDamage', 'heroHealing', 'killParticipation',
            'objectiveDamage', 'heroDps', 'kda', 'winRate', 'kills')
_LEADERS = _METRICS[:-1]
_LIMIT = 12


def _metric(value):
    return value if type(value) in (int, float) and isfinite(value) and value >= 0 else None


def _identity(value):
    return type(value) is int and value > 0 or isinstance(value, str) and bool(value.strip())


def _sort_id(value):
    return (0, value) if type(value) is int else (1, str(value).casefold())


def _summary(values):
    return {'value': float(mean(values)) if values else None, 'n': len(values)}


def _record(ranking, key, metric, row, *, minimum=False):
    current = ranking.get(key)
    if metric is None:
        return
    samples = (current['n'] if current else 0) + 1
    if current is None or (metric < current['value'] if minimum else metric > current['value']):
        ranking[key] = {'value': metric, 'n': samples, **row}
    else:
        current['n'] = samples


def tournament_analytics(data):
    """A stable, JSON-serializable analytics view for the selected tournament."""
    report = {
        'schema': 1, 'tournamentId': data['id'] if data else None,
        'tournamentName': data['name'] if data else None,
        'matches': 0, 'playerSamples': 0, 'teams': [], 'players': [],
        'heroes': [], 'playerHeroes': [], 'builds': [], 'buildSamples': 0,
        'leaders': {metric: [] for metric in _LEADERS}, 'objectives': [],
        'records': {key: None for key in ('shortestMatch', 'longestMatch', 'heroDamage', 'heroHealing', 'heroDps',
                                          'kills', 'kda', 'objectiveDamage', 'souls')}, 'lanes': [],
    }
    if not data:
        return report

    teams = {team['id']: {'id': team['id'], 'name': team['name'], 'matches': 0, 'wins': 0}
             for team in data['teams']}
    for team in data['teams']:
        try:
            teams[team['id']]['logo'] = validate_team_logo(team.get('logo'))
        except ValueError:
            teams[team['id']]['logo'] = None
    selected=set(data['analyticsTeamIds']) if 'analyticsTeamIds' in data else None
    people = {p['id']: {'id': p['id'], 'name': p.get('displayName') or p['name'],
                        'teamId': t['id'], 'teamName': t['name']}
              for t in data['teams'] for p in t['players']}
    player_stats = defaultdict(lambda: {'matches': 0, 'wins': 0, 'metrics': defaultdict(list)})
    metric_heroes = defaultdict(lambda: defaultdict(list))
    hero_names, item_names = {}, {}
    hero_stats = defaultdict(lambda: {'picks': 0, 'wins': 0})
    hero_player_stats = defaultdict(lambda: {'matches': 0, 'wins': 0})
    build_samples = Counter()
    builds = Counter()
    build_wins = Counter()
    lanes = defaultdict(lambda: {'matches': 0, 'firstWins': 0, 'secondWins': 0})
    records = {}
    matches = data['matches']
    if selected is not None:
        matches=[m for m in matches if selected.intersection((m['left'],m['right']))]
    report['matches'] = sum(not match.get('provisional') for match in matches)
    # Calendar credits without a matching final affect only the teams and
    # match counter. A full record always supersedes the credit for that ID.
    completed = {m['id'] for m in matches if not m.get('provisional')}
    for mid, pair in data.get('teamOnlyResults', {}).items():
        if mid in completed or (selected is not None and not selected.intersection(pair)):
            continue
        report['matches'] += 1
        for index, team_id in enumerate(pair):
            if selected is None or team_id in selected:
                teams[team_id]['matches'] += 1
                teams[team_id]['wins'] += index == 0
    provisional_matches=[m for m in matches if m.get('provisional')]
    if provisional_matches:
        report['intermediateMatches']=len(provisional_matches)
        report['intermediateGameClock']=max(provisional_matches,key=lambda m:m.get('sampledAt') or 0).get('gameClock')

    for match in matches:
        match_id = match['id']
        provisional=bool(match.get('provisional'))
        duration = _metric(match.get('durationSeconds'))
        match_context = {'matchId': match_id, 'recordedAt': match.get('recordedAt'),
                         'leftTeamId': match['left'], 'leftTeamName': teams[match['left']]['name'],
                         'rightTeamId': match['right'], 'rightTeamName': teams[match['right']]['name']}
        if duration and not provisional:
            _record(records, 'shortestMatch', duration, match_context, minimum=True)
            _record(records, 'longestMatch', duration, match_context)
        for side, key in ((2, 'left'), (3, 'right')):
            team = teams[match[key]]
            if selected is not None and team['id'] not in selected:
                continue
            if provisional:
                team['intermediate']=True
            else:
                team['matches'] += 1
                team['wins'] += match['winner'] == side

        rows = match['players']
        by_side = {side: [p for p in rows if p['side'] == side] for side in (2, 3)}
        team_kills = {}
        for side, side_rows in by_side.items():
            observed = (match.get('teamMetrics') or {}).get(str(side), {})
            kills = _metric(observed.get('kills'))
            # No denominator from incomplete roster telemetry.
            if kills is None and len(side_rows) == 6 and all(_metric(p.get('kills')) is not None for p in side_rows):
                kills = sum(p['kills'] for p in side_rows)
            team_kills[side] = kills

        for p in rows:
            if selected is not None and match['left' if p['side']==2 else 'right'] not in selected:
                continue
            person = people[p['playerId']]
            # DSM can display an explicitly corrected local projection
            # without changing the HUD's canonical roster or raw history.
            if match.get('localCorrection') and isinstance(p.get('localName'), str):
                person = {**person, 'name': p['localName']}
            player_id, hero = person['id'], p.get('hero')
            won = match['winner'] == p['side']
            values = player_stats[player_id]
            if not provisional:
                values['matches'] += 1
                values['wins'] += won
            report['playerSamples'] += 1
            souls = _metric(p.get('souls'))
            if souls is None:
                souls = _metric(p.get('netWorth'))
            kills, assists = _metric(p.get('kills')), _metric(p.get('assists'))
            deaths = _metric(p.get('deaths'))
            kda = (kills + assists) / max(1, deaths) if None not in (kills, assists, deaths) else None
            total_kills = team_kills[p['side']]
            kp = ((kills + assists) / total_kills
                  if kills is not None and assists is not None and total_kills and kills + assists <= total_kills else None)
            dealt=_metric(p.get('heroDamage'))
            measurements = {'heroDps':dealt/duration if dealt is not None and duration and not provisional else None,'soulsPerMinute': (_metric(p.get('soulsPerMinute')) if match.get('localCorrection') else
                                                souls * 60 / duration if souls is not None and duration else None),
                            'heroDamage': _metric(p.get('heroDamage')), 'heroHealing': _metric(p.get('heroHealing')),
                            'objectiveDamage': _metric(p.get('objectiveDamage')),
                            'killParticipation': kp, 'kills': kills, 'kda': kda, 'winRate': None if provisional else int(won)}
            if kda is not None and not provisional:
                sums=values.setdefault('kdaTotals',[0,0,0])
                sums[0]+=kills+assists
                sums[1]+=deaths
                sums[2]+=1
            for field, value in measurements.items():
                if value is not None:
                    values['metrics'][field].append(value)
                    metric_heroes[player_id, field][hero if _identity(hero) else None].append(value)
            historical_team = teams[match['left' if p['side'] == 2 else 'right']]
            record_row = {**person, **match_context, 'teamId': historical_team['id'],
                          'teamName': historical_team['name'], 'hero': hero if _identity(hero) else None,
                          **({'provisional':True} if provisional else {})}
            for field in ('heroDamage', 'heroHealing', 'objectiveDamage', 'heroDps', 'kills'):
                _record(records, field, measurements[field], record_row)
            # Keep the numeric ranking for API consumers. The broadcast shows
            # the three real counters from the winning sample, including D=0.
            if kda is not None:
                _record(records, 'kda', kda, {**record_row, 'kills': kills, 'deaths': deaths, 'assists': assists})
            _record(records, 'souls', souls, record_row)

            if not _identity(hero):
                continue
            hero_names[hero] = p.get('heroName') or hero_names.get(hero) or (hero if isinstance(hero, str) else None)
            if provisional:
                continue
            hero_stats[hero]['picks'] += 1
            hero_stats[hero]['wins'] += won
            hero_player_stats[player_id, hero]['matches'] += 1
            hero_player_stats[player_id, hero]['wins'] += won
            for buy in p.get('purchaseHistory') or ():
                ident = buy.get('itemId', buy.get('id'))
                if _identity(ident) and isinstance(buy.get('name'), str) and buy['name'].strip():
                    item_names[ident] = buy['name']
            # Inventory snapshots may be ordered by slot, not by purchase sequence.
            # Group only exact observed nonempty sets; never infer item ownership
            # from ability loadout or a partial purchase history.
            items = observed_build(p, duration)
            if isinstance(items, list) and all(_identity(i) for i in items):
                build_samples[hero] += 1
                if items:
                    build = hero, tuple(sorted(set(items), key=_sort_id))
                    builds[build] += 1
                    build_wins[build] += won

        if provisional or selected is not None and not {match['left'],match['right']}<=selected:
            continue
        for lane in (1, 4, 6):
            pairs = [tuple(sorted((p['hero'] for p in by_side[side]
                                   if p.get('lane') == lane and _identity(p.get('hero'))), key=_sort_id))
                     for side in (2, 3)]
            if any(len(pair) != 2 for pair in pairs) or pairs[0] == pairs[1]:
                continue
            swapped = tuple(map(_sort_id, pairs[0])) > tuple(map(_sort_id, pairs[1]))
            first, second = reversed(pairs) if swapped else pairs
            count = lanes[lane, first, second]
            count['matches'] += 1
            count['firstWins' if (match['winner'] == 2) != swapped else 'secondWins'] += 1

    def hero_label(ident):
        return {'hero': ident, 'heroName': hero_names.get(ident)}

    def leader_hero(player, metric):
        observed = metric_heroes[player['id'], metric]
        if len(observed) == 1:
            return hero_label(next(iter(observed)))
        # A mixed average does not belong to one hero. Supply separate artwork
        # from contributing maps, independent of the order results arrived in.
        candidates = [h for h in observed if h is not None]
        if not candidates:
            return hero_label(None)
        portrait = min(candidates, key=lambda h: (-len(observed[h]), -sum(observed[h]), _sort_id(h)))
        return {**hero_label(None), 'portraitHero': hero_label(portrait)}

    for entry in records.values():
        if 'hero' in entry:
            entry.update(hero_label(entry['hero']))

    for team in teams.values():
        if team['matches'] or team.get('intermediate'):
            team['losses'] = team['matches'] - team['wins']
            team['winRate'] = team['wins'] / team['matches'] if team['matches'] else None
            report['teams'].append(team)
    if selected is not None:
        report['analyticsTeamIds']=sorted(selected)
    report['teams'].sort(key=lambda t: (-t['wins'], -(t['winRate'] if t['winRate'] is not None else -1), t['id']))
    for pid, stats in player_stats.items():
        metrics={metric:_summary(stats['metrics'][metric]) for metric in _METRICS}
        # DSM uses aggregate KDA across completed games; the native HUD keeps
        # its existing per-match-average convention unless explicitly opted in.
        if data.get('aggregateKda') is True:
            totals=stats.get('kdaTotals',[0,0,0])
            metrics['kda']={'value':totals[0]/max(1,totals[1]) if totals[2] else None,'n':totals[2]}
        report['players'].append({**people[pid], 'matches': stats['matches'], 'wins': stats['wins'],
                                  'winRate': stats['wins'] / stats['matches'] if stats['matches'] else None,
                                  'metrics': metrics})
    report['players'].sort(key=lambda p: (-p['matches'], -p['wins'], p['id']))
    for metric in _LEADERS:
        ordered = sorted((p for p in report['players'] if p['metrics'][metric]['n']),
                         key=lambda p: (-p['metrics'][metric]['value'], -p['metrics'][metric]['n'], p['id']))
        report['leaders'][metric] = [{**people[p['id']], **leader_hero(p, metric), **p['metrics'][metric], 'matches': p['matches']}
                                      for p in ordered[:_LIMIT]]
    report['objectives'] = list(report['leaders']['objectiveDamage'])
    report['records'].update(records)
    report['heroes'] = [{**hero_label(ident), **stats, 'winRate': stats['wins'] / stats['picks']}
                        for ident, stats in sorted(hero_stats.items(), key=lambda r: (-r[1]['wins'] / r[1]['picks'], -r[1]['picks'], _sort_id(r[0])))][:_LIMIT]
    report['playerHeroes'] = [
        {'playerId': pid, 'name': people[pid]['name'], 'teamName': people[pid]['teamName'], **hero_label(hero),
         **stats, 'winRate': stats['wins'] / stats['matches']}
        for (pid, hero), stats in sorted(hero_player_stats.items(),
            key=lambda r: (-r[1]['wins'] / r[1]['matches'], -r[1]['matches'], r[0][0], _sort_id(r[0][1])))
    ][:_LIMIT]
    report['buildSamples'] = sum(build_samples.values())
    report['builds'] = [{**hero_label(hero), 'items': [{'id': i, 'name': item_names.get(i)} for i in items],
                         'matches': matches, 'samples': build_samples[hero], 'wins': build_wins[hero, items],
                         'winRate': build_wins[hero, items] / matches}
                        for (hero, items), matches in sorted(builds.items(),
                            key=lambda r: (-build_wins[r[0]], -build_wins[r[0]] / r[1], -r[1],
                                           _sort_id(r[0][0]), tuple(map(_sort_id, r[0][1]))))][:_LIMIT]
    report['lanes'] = [{'lane': lane, 'first': [hero_label(h) for h in first],
                        'second': [hero_label(h) for h in second], **stats}
                       for (lane, first, second), stats in sorted(lanes.items(),
                           key=lambda r: (-r[1]['matches'], r[0][0], tuple(map(_sort_id, r[0][1])),
                                          tuple(map(_sort_id, r[0][2]))))][:_LIMIT]
    return report


CAROUSEL_DEFAULT_SECONDS = 6
CAROUSEL_MIN_SECONDS = 3
CAROUSEL_MAX_SECONDS = 60


def valid_carousel_seconds(value):
    return type(value) is int and CAROUSEL_MIN_SECONDS <= value <= CAROUSEL_MAX_SECONDS
