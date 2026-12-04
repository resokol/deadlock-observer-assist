"""Explicit, final-only DSM snapshot for HUD statistics (never modifies Gold)."""
import json
from copy import deepcopy
from pathlib import Path

from .tournaments import TournamentHistory, validate_tournament, _account

SCHEMA = 'deadlock-dsm-overlay-history'
MAX_BYTES = 32 * 1024 * 1024


def encode_history(data, *, season=None):
    # The projection can use sparse fields and SQL timestamps. Keep unknown
    # values absent, never turn them into zeroes, and omit non-ISO date labels.
    data = deepcopy(data)
    data.pop('localId', None)
    data['matches'] = [row for row in data['matches'] if not row.get('provisional') and (season is None or row.get('season','')==season)]
    for team in data['teams']:
        for p in team['players']:
            if p.get('accountId'):
                p['accountId'] = _account(p['accountId'])
                p['accountOnly'] = True
            else:
                # Unidentified historical players remain in totals but may not
                # join a live player by name (even when names coincide).
                p['archived'] = True
    for match in data['matches']:
        match.pop('recordedAt', None)
        duration=match.get('durationSeconds')
        if type(duration) is float and duration.is_integer():
            match['durationSeconds']=int(duration)
        match['players'] = [{k:v for k,v in p.items() if v is not None}
                            for p in match['players']]
    data = validate_tournament(data)
    blob = json.dumps({'schema':SCHEMA,'version':1,'tournament':data},
                      ensure_ascii=False,allow_nan=False).encode('utf-8')
    if len(blob)>MAX_BYTES:
        raise ValueError('Tournament snapshot is too large.')
    return blob


def decode_history(blob):
    if len(blob)>MAX_BYTES:
        raise ValueError('Tournament snapshot is too large.')
    doc=json.loads(blob)
    if not isinstance(doc,dict) or doc.get('schema')!=SCHEMA or doc.get('version')!=1:
        raise ValueError('Not a DSM overlay history snapshot.')
    data=validate_tournament(doc.get('tournament'))
    if not data or any(m.get('provisional') for m in data['matches']):
        raise ValueError('Only confirmed match history is supported.')
    # Never resolve DSM imports by nickname, even if a hand-edited file omitted
    # the marker. Unidentified historical players still count in analytics.
    for team in data['teams']:
        for player in team['players']:
            if player.get('accountId'):
                player['accountId']=_account(player['accountId'])
                player['accountOnly']=True
            else:
                player['archived']=True
    return data


def read_history(path):
    with Path(path).open('rb') as stream:
        return decode_history(stream.read(MAX_BYTES+1))


def reporting_history(data, local):
    """Keep local HUD team selection and authority independent of DSM reporting."""
    if data is None:
        return None
    if local and local.data and local.data['name']!=data['name'] and local.data['id']!=data['id']:
        return None
    # Account-only matching across the tournament works even when different
    # matches have different side order, or local team UIDs are unrelated.
    return TournamentHistory(data)
