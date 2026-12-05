"""Bounded, configurable roster import and conservative lineup corroboration."""
import csv
from dataclasses import dataclass
from difflib import SequenceMatcher
from io import StringIO
import re
import unicodedata
from urllib.parse import urlsplit, parse_qs, urlencode
from urllib.request import Request, urlopen

# Input resource limits, not a limit on the number of teams/players.
# A wide sheet may contain hundreds of horizontal team blocks.
MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLS = 18_278
MAX_CELLS = 2_000_000


@dataclass(frozen=True)
class RosterEntry:
    team: str
    name: str
    account: int | None = None
    role: str = ''


def key(name):
    if name is None: return ''
    return unicodedata.normalize('NFKC', str(name)).strip().casefold()


def nickname_key(name):
    return ''.join(c for c in key(name) if c.isalnum())


def account_id(value):
    raw=str(value or '').strip()
    if not raw:
        return None
    if not re.fullmatch(r'[0-9]{1,20}',raw):
        raise ValueError('Steam ID должен быть числом.')
    n=int(raw)
    if n>=76561197960265728:
        n-=76561197960265728
    if not 0<n<2**32:
        raise ValueError('Некорректный Steam ID.')
    return n


def role_kind(value):
    s=key(value).replace('–','-').replace('—','-')
    if re.fullmatch(r'(?:captain|капитан)(?:\s*\d+)?',s):
        return 'captain'
    if re.fullmatch(r'(?:player|игрок|участник)(?:\s*\d+)?',s):
        return 'player'
    if re.fullmatch(r'(?:stand[ -]?in|sub(?:stitute)?|reserve|запасной|замена)(?:\s*\d+)?',s):
        return 'reserve'
    if re.fullmatch(r'(?:coach|manager|trainer|тренер|менеджер)(?:\s*\d+)?',s):
        return 'staff'
    return None


def read_grid(text):
    if not isinstance(text,str) or len(text.encode('utf-8'))>MAX_BYTES:
        raise ValueError('Таблица слишком большая.')
    text=text.lstrip('\ufeff')
    if not text.strip():
        return []
    try:
        dialect=csv.Sniffer().sniff(text[:16384], delimiters='\t,;')
        delimiter=dialect.delimiter
    except csv.Error:
        delimiter='\t' if '\t' in text else ',' if ',' in text else ';'
    rows=[]
    cells=0
    for row in csv.reader(StringIO(text),delimiter=delimiter):
        cells+=len(row)
        if len(rows)>=MAX_ROWS or len(row)>MAX_COLS or cells>MAX_CELLS:
            raise ValueError('Слишком много строк или столбцов.')
        rows.append([v.strip() for v in row])
    return rows


def _label(value, *, team=False):
    value=str(value or '').strip()
    if team:
        value=re.sub(r'^\d+\s*[.)-]\s*','',value).strip()
    if not value or len(value)>(120 if team else 80):
        raise ValueError('Название команды или ник пустой/слишком длинный.')
    return value


def _check(entries):
    unique={}
    accounts={}
    for row in entries:
        ident=key(row.team),key(row.name)
        prev=unique.get(ident)
        if prev and prev.account and row.account and prev.account!=row.account:
            raise ValueError(f'Разные Steam ID для {row.team} / {row.name}.')
        if row.account:
            if row.account in accounts and accounts[row.account]!=ident:
                raise ValueError(f'Один Steam ID у нескольких регистраций: {row.name}.')
            accounts[row.account]=ident
        if not prev or row.account and not prev.account:
            unique[ident]=row
    if not unique:
        raise ValueError('Не найдено игроков. Проверьте формат или выберите столбцы.')
    return list(unique.values())


def block_rosters(rows):
    """Detect each horizontal/vertical team block by the Captain/Player role below its header."""
    entries=[]
    def at(i,j):
        return rows[i][j] if 0<=i<len(rows) and j<len(rows[i]) else ''
    def field_header(i,j):
        return (nickname_key(at(i,j)) in HEADERS['role'] and
                nickname_key(at(i,j+1)) in HEADERS['name'])
    for i,row in enumerate(rows):
        for j,cell in enumerate(row):
            if not cell or role_kind(cell) or field_header(i,j):
                continue
            # A team heading can have an extra Role/Nickname/SteamID64
            # header row. Never interpret that repeated header as a team.
            start=i+1
            if field_header(start,j):
                start+=1
            if role_kind(at(start,j)) not in ('captain','player','reserve'):
                continue
            team=_label(cell,team=True)
            for k in range(start,len(rows)):
                role=role_kind(at(k,j))
                if not role:
                    if not at(k,j) and not at(k,j+1):
                        continue
                    break
                nick=at(k,j+1)
                if role=='staff' or not nick:
                    continue
                # The optional adjacent column may be a Steam ID or blank separator.
                raw=at(k,j+2)
                acc=account_id(raw) if re.fullmatch(r'\d{5,20}',raw) else None
                entries.append(RosterEntry(team,_label(nick),acc,role))
    return _check(entries)


HEADERS={
    'team':{'team','teamname','команда','названиекоманды','название'},
    'name':{'nick','nickname','player','playername','name','ник','никнейм','игрок','имяигрока','турнирныйник'},
    'account':{'steamid','steamid64','steamaccountid','accountid','steam','steamайди','стимайди'},
    'role':{'role','роль','позиция'},
}


def detect_columns(rows):
    for i,row in enumerate(rows[:50]):
        mapping={}
        for j,c in enumerate(row):
            for field,labels in HEADERS.items():
                if nickname_key(c) in labels and field not in mapping:
                    mapping[field]=j
        if 'team' in mapping and 'name' in mapping:
            return i,mapping
    return None


def column_rosters(rows, header, columns):
    if 'team' not in columns or 'name' not in columns or len(set(columns.values()))!=len(columns):
        raise ValueError('Выберите разные столбцы команды и ника.')
    entries=[]
    team=None
    for row in rows[header+1:]:
        get=lambda field: row[columns[field]] if field in columns and columns[field]<len(row) else ''
        raw_team=get('team')
        if raw_team:
            team=_label(raw_team,team=True)
        nick=get('name')
        if not nick:
            continue
        if not team:
            raise ValueError('У игрока нет названия команды.')
        role=role_kind(get('role'))
        if role=='staff':
            continue
        entries.append(RosterEntry(team,_label(nick),account_id(get('account')),role or 'player'))
    return _check(entries)


def parse_rosters(rows):
    found=detect_columns(rows)
    if found:
        return column_rosters(rows,*found)
    return block_rosters(rows)


def google_csv_url(url):
    """Only a normal Google Sheets document URL; never arbitrary network destinations."""
    parts=urlsplit(url.strip())
    match=re.fullmatch(r'/spreadsheets/d/([A-Za-z0-9_-]{20,120})(?:/edit|/view|/export)?/?',parts.path)
    if parts.scheme!='https' or parts.netloc!='docs.google.com' or not match:
        raise ValueError('Укажите ссылку на таблицу Google Sheets.')
    params=parse_qs(parts.query); fragment=parse_qs(parts.fragment)
    gid=(params.get('gid') or fragment.get('gid') or [''])[0]
    if gid and not gid.isdecimal():
        raise ValueError('Некорректный номер листа.')
    query={'format':'csv'}
    if gid:query['gid']=gid
    return 'https://docs.google.com/spreadsheets/d/'+match[1]+'/export?'+urlencode(query)


def fetch_google_csv(url):
    request=Request(google_csv_url(url),headers={'Accept':'text/csv','User-Agent':'DeadlockManager'})
    with urlopen(request,timeout=12) as response:
        if response.headers.get_content_type() not in ('text/csv','application/csv','text/plain'):
            raise ValueError('Таблица не доступна как CSV. Скачайте CSV или вставьте ячейки вручную.')
        body=response.read(MAX_BYTES+1)
    if len(body)>MAX_BYTES:
        raise ValueError('Таблица слишком большая.')
    return body.decode('utf-8-sig')


def nickname_score(a,b):
    """Exact normalized matching; only one small edit for longer names."""
    a,b=nickname_key(a),nickname_key(b)
    if a and a==b:
        return 2
    if min(len(a),len(b))<5 or abs(len(a)-len(b))>1:
        return 0
    if len(a)==len(b):
        differences=[i for i,(x,y) in enumerate(zip(a,b)) if x!=y]
        close=len(differences)==1 or (len(differences)==2 and differences[1]==differences[0]+1
                                      and a[differences[0]]==b[differences[1]] and a[differences[1]]==b[differences[0]])
    else:
        short,long=sorted((a,b),key=len)
        close=any(long[:i]+long[i+1:]==short for i in range(len(long)))
    return 1 if close and SequenceMatcher(None,a,b,autojunk=False).ratio()>=.8 else 0


def suggest_lineup(teams, observed):
    """Identify a side by roster corroboration, not a single similar nickname.

    Return (team id, {observed index: registered player}) or None. Only a
    unique, distinct mapping is eligible. Exact account IDs always win.
    """
    if len(observed)<4 or len(observed)>6:
        return None
    by_account={}
    for team in teams:
        for p in team['players']:
            if p.get('accountId'):
                by_account.setdefault(str(p['accountId']),[]).append(team['id'])
    accounts=[str(p.get('accountId') or p.get('_accountId') or '') for p in observed]
    if len({a for a in accounts if a})!=sum(bool(a) for a in accounts):
        return None
    candidates=[]
    for team in teams:
        if team.get('archived'):
            continue
        matched={}; scores={}; ambiguous=False
        for i,p in enumerate(observed):
            acct=accounts[i]
            if acct and acct in by_account and by_account[acct]!=[team['id']]:
                ambiguous=True; break
            possible=[]
            for registered in team['players']:
                if registered.get('archived'):
                    continue
                saved=registered.get('accountId')
                if acct and saved and str(saved)!=acct:
                    continue
                if acct and saved and str(saved)==acct:
                    score=3
                elif saved:
                    # A name alone cannot assign a different established ID.
                    score=0 if acct else nickname_score(p.get('name',''),registered.get('displayName') or registered['name'])
                else:
                    score=nickname_score(p.get('name',''),registered.get('displayName') or registered['name'])
                if score:
                    possible.append((score,registered))
            if possible:
                best=max(s for s,_ in possible); best_rows=[r for s,r in possible if s==best]
                # A fuzzy candidate competing with another similar name is not evidence.
                if len(best_rows)==1 and (best>1 or len(possible)==1):
                    matched[i]=best_rows[0]; scores[i]=best
        if ambiguous or len({r['id'] for r in matched.values()})!=len(matched):
            continue
        # A full side of six requires at least four matches, at least three
        # exact normalized names or accounts. Fuzzy evidence cannot dominate.
        if len(matched)>=4 and sum(s>=2 for s in scores.values())>=3:
            candidates.append((sum(scores.values()),len(matched),team['id'],matched))
    candidates.sort(key=lambda r:(r[0],r[1]),reverse=True)
    if not candidates or (len(candidates)>1 and candidates[0][0]-candidates[1][0]<3):
        return None
    return candidates[0][2],candidates[0][3]
