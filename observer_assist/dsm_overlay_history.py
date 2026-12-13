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
    return TournamentHistory(data, registrations=local)


def filter_qualified_teams(data, team_ids):
    """Keep real opponents in match context, but include only chosen teams' samples."""
    selected=set(team_ids)&{t['id'] for t in data['teams']}
    matches=[]
    for match in data['matches']:
        sides={side for side,field in ((2,'left'),(3,'right')) if match[field] in selected}
        if sides:
            matches.append({**match,'players':[p for p in match['players'] if p['side'] in sides]})
    return {**data,'analyticsTeamIds':sorted(selected),'matches':matches}


# Fixed, explicit scopes ensure a HUD never follows an operator's changing
# tournament selection on the DSM workstation.
LAN_PREFIX = 'dsm-overlay-'
# A reserved stage-shaped scope keeps older HUD clients' URL validators
# compatible. Older clients only validate the URL and consume the JSON.
ADVANCED_SCOPE = '\x00dsm-advanced-v1:'


def stage_scope_key(stage):
    from hashlib import sha256
    return sha256(stage.encode('utf-8')).hexdigest()


def lan_history_id(tournament_id, *, season=None, day=None, qualified=False, advanced_stage=None):
    from datetime import date
    if type(tournament_id) is not int or not 0<tournament_id<10**18:
        raise ValueError('Choose a tournament.')
    if season is not None and day is not None:
        raise ValueError('Choose one statistics scope.')
    if advanced_stage is not None:
        if qualified or not isinstance(advanced_stage,str):
            raise ValueError('Choose one team selection.')
        if day is not None and type(day) is not date:
            raise ValueError('Choose a valid date.')
        period=('day-'+day.isoformat() if day is not None else
                'stage-'+stage_scope_key(season) if season is not None else 'all')
        compound=ADVANCED_SCOPE+period+':'+stage_scope_key(advanced_stage)
        return LAN_PREFIX+str(tournament_id)+'-stage-'+compound.encode('utf-8').hex()
    if day is not None:
        if type(day) is not date:
            raise ValueError('Choose a valid date.')
        scope='day-'+day.isoformat()
    elif season is not None:
        raw=season.encode('utf-8')
        if len(raw)>256:
            raise ValueError('Tournament stage name is too long.')
        scope='stage-'+(raw.hex() or 'empty')
    else:
        scope='all'
    return LAN_PREFIX+str(tournament_id)+'-'+scope+('-qualified' if qualified else '')


def parse_lan_history_scope(identifier):
    import re
    from datetime import date
    qualified=identifier.endswith('-qualified')
    if qualified:
        identifier=identifier[:-len('-qualified')]
    match=re.fullmatch(r'dsm-overlay-([1-9][0-9]{0,17})-(all|stage-(?:empty|(?:[0-9a-f]{2}){1,256})|day-[0-9]{4}-[0-9]{2}-[0-9]{2})',identifier)
    if not match:
        raise ValueError('Invalid DSM statistics link.')
    tournament_id,scope=match.groups()
    season=day=None
    if scope.startswith('stage-'):
        value=scope[6:]
        season='' if value=='empty' else bytes.fromhex(value).decode('utf-8')
    elif scope.startswith('day-'):
        day=date.fromisoformat(scope[4:])
    return int(tournament_id),season,day,qualified


def parse_lan_history_selection(identifier):
    """Return ordinary period, legacy qualification filter and stage keys.

    Stage keys are stable across database backup/restore and don't put long
    or non-ASCII names into the URL. The two stage choices are independent.
    """
    import re
    from datetime import date
    tid,season,day,qualified=parse_lan_history_scope(identifier)
    if season is None or not season.startswith(ADVANCED_SCOPE):
        return tid,season,day,qualified,None,None
    match=re.fullmatch(r'(all|day-[0-9]{4}-[0-9]{2}-[0-9]{2}|stage-[0-9a-f]{64}):([0-9a-f]{64})',
                       season[len(ADVANCED_SCOPE):])
    if not match or qualified:
        raise ValueError('Invalid DSM team selection.')
    period,cohort_key=match.groups()
    period_key=period[6:] if period.startswith('stage-') else None
    day=date.fromisoformat(period[4:]) if period.startswith('day-') else None
    return tid,None,day,False,cohort_key,period_key


def parse_lan_history_id(identifier):
    return parse_lan_history_scope(identifier)[:3]


def validate_lan_history_url(url):
    from ipaddress import IPv4Address
    from urllib.parse import urlsplit,parse_qs
    from .match_stats import EXPORTS_ROUTE,is_lan_address
    try:
        parts=urlsplit(url.strip())
        address=IPv4Address(parts.hostname)
        if (parts.scheme!='http' or parts.username is not None or parts.password is not None or
                not (address.is_loopback or is_lan_address(address)) or parts.port is None or parts.fragment or
                not parts.path.startswith(EXPORTS_ROUTE+'/') or not parts.path.endswith('.json')):
            raise ValueError
        identifier=parts.path[len(EXPORTS_ROUTE)+1:-5]
        parse_lan_history_selection(identifier)
        query=parse_qs(parts.query,keep_blank_values=True)
        if set(query)!={'token'} or len(query['token'])!=1 or not query['token'][0] or not query['token'][0].isascii():
            raise ValueError
    except (ValueError,TypeError,UnicodeError):
        raise ValueError('Скопируйте полную LAN-ссылку статистики из Stat Manager.') from None
    return parts


def fetch_lan_history(url):
    """Bounded, token-authenticated private HTTP GET; never follow redirects."""
    from http.client import HTTPConnection,HTTPException
    parts=validate_lan_history_url(url)
    connection=HTTPConnection(parts.hostname,parts.port,timeout=4)
    try:
        connection.request('GET',parts.path+'?'+parts.query,headers={'Accept':'application/json'})
        with connection.getresponse() as response:
            if response.status!=200 or response.headers.get_content_type()!='application/json':
                raise ValueError('Stat Manager не вернул сводку. Проверьте LAN-доступ и ссылку.')
            length=response.headers.get('Content-Length')
            if length is None or not length.isdecimal() or not 0<int(length)<=MAX_BYTES:
                raise ValueError('Некорректный размер сводки DSM.')
            body=response.read(MAX_BYTES+1)
            if len(body)!=int(length):
                raise ValueError('Неполная сводка DSM.')
        return decode_history(body)
    except (OSError,HTTPException):
        raise ValueError('Нет связи со Stat Manager. Последняя сводка сохранена.') from None
    finally:
        connection.close()
