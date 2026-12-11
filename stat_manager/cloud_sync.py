"""Pinned, opt-in Google Sheets bindings for existing tabular export datasets."""
from dataclasses import dataclass, asdict, replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
from time import monotonic, time
from uuid import uuid4


class CloudSyncError(Exception):
    def __init__(self,message,*,retry_after=0):
        super().__init__(message)
        self.retry_after=retry_after


def spreadsheet_id(link):
    match=re.fullmatch(r'https://docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)(?:[/?#].*)?',str(link).strip())
    if not match:
        raise ValueError('Укажите ссылку Google Sheets.')
    return match[1]


def service_account_email(path):
    try:
        with Path(path).open('rb') as stream:
            raw=stream.read(64*1024+1)
        if len(raw)>64*1024:raise ValueError()
        data=json.loads(raw.decode('utf-8-sig'))
        if (data.get('type')!='service_account' or not data.get('private_key') or not isinstance(data.get('client_email'),str)
                or data.get('token_uri') not in ('https://oauth2.googleapis.com/token','https://accounts.google.com/o/oauth2/token')
                or data.get('universe_domain','googleapis.com')!='googleapis.com'):
            raise ValueError()
        return data['client_email']
    except (OSError,ValueError,TypeError,AttributeError):
        raise ValueError('Выберите действительный JSON-ключ сервисного аккаунта.') from None


def supported_dataset(identifier):
    return isinstance(identifier,str) and bool(re.fullmatch(
        r'(?:graphics-[A-Za-z0-9_-]+|report-[A-Za-z0-9_-]+|match-[A-Za-z0-9_-]+|id-[0-9]+-final-(?:players|teams)|'
        r'hud-[0-9]+-(?:live-players|final-(?:players|teams))|live-current)',identifier))


DEFAULT_INTERVAL = 10
MIN_INTERVAL = 5
MAX_INTERVAL = 3600


def valid_interval(value):
    return type(value) is int and MIN_INTERVAL <= value <= MAX_INTERVAL


@dataclass(frozen=True)
class CloudBinding:
    id: str
    dataset: str
    title: str
    spreadsheet: str
    tab: str
    credentials: str
    enabled: bool = True
    interval_seconds: int = DEFAULT_INTERVAL

    @property
    def target(self):
        return spreadsheet_id(self.spreadsheet),self.tab.casefold()

    @classmethod
    def create(cls,dataset,title,link,tab,credentials,interval_seconds=DEFAULT_INTERVAL):
        if not valid_interval(interval_seconds):raise ValueError("Invalid update interval (5-3600 seconds).")
        if not supported_dataset(dataset):raise ValueError('Выберите табличный набор данных.')
        ident=spreadsheet_id(link)
        tab=tab.strip()
        if not tab or len(tab)>100 or any(ord(c)<32 for c in tab):
            raise ValueError('Укажите корректное название вкладки (до 100 символов).')
        service_account_email(credentials)
        return cls(uuid4().hex,dataset,title,f'https://docs.google.com/spreadsheets/d/{ident}/edit',
                   tab,str(Path(credentials).resolve()),True,interval_seconds)

    @classmethod
    def from_dict(cls,value):
        try:
            binding=cls(**value)
            if not valid_interval(binding.interval_seconds):
                binding=replace(binding,interval_seconds=DEFAULT_INTERVAL)
            if (not re.fullmatch(r'[0-9a-f]{32}',binding.id) or not supported_dataset(binding.dataset)
                    or not isinstance(binding.title,str) or not isinstance(binding.tab,str)
                    or not binding.tab.strip() or len(binding.tab)>100 or any(ord(c)<32 for c in binding.tab)
                    or not isinstance(binding.credentials,str) or type(binding.enabled) is not bool):
                raise ValueError()
            binding.target
            return binding
        except (ValueError,TypeError,AttributeError):
            return None

    def to_dict(self):
        return asdict(self)


def load_bindings(values):
    result=[]
    targets=set()
    ids=set()
    for raw in values:
        binding=CloudBinding.from_dict(raw)
        if binding is not None and binding.target not in targets and binding.id not in ids:
            result.append(binding)
            targets.add(binding.target)
            ids.add(binding.id)
    return tuple(result)


def _retry_after(response):
    value=response.headers.get('Retry-After','')
    try:return max(0,float(value))
    except (ValueError,TypeError):
        try:return max(0,parsedate_to_datetime(value).timestamp()-time())
        except (ValueError,TypeError,OverflowError):return 0


def _response(response):
    if not 200<=response.status_code<300:
        retry=_retry_after(response)
        if response.status_code in (429,503):retry=max(30,retry)
        raise CloudSyncError('Google Sheets: HTTP '+str(response.status_code),retry_after=retry)
    return response.json()


def _cell(value):
    # RAW typed values: player names or other strings never become formulas.
    if value is None:return {}
    if type(value) is bool:raw={'boolValue':value}
    elif type(value) in (int,float) and isfinite(value):raw={'numberValue':value}
    else:raw={'stringValue':str(value)}
    return {'userEnteredValue':raw}


class SheetsTabWriter:
    """Replace values in one explicitly designated tab, atomically.

    The operator authorizes this entire sheet tab as DSM-managed. Other tabs,
    formatting, charts and spreadsheet sharing settings are never changed.
    """
    def __init__(self,binding,session=None):
        self.binding=binding
        if session is None:
            from google.auth.transport.requests import AuthorizedSession
            from google.oauth2.service_account import Credentials
            try:
                service_account_email(binding.credentials)
                credentials=Credentials.from_service_account_file(
                    binding.credentials,scopes=['https://www.googleapis.com/auth/spreadsheets'])
            except (OSError,ValueError,TypeError):
                raise CloudSyncError('Проверьте JSON-ключ сервисного аккаунта.') from None
            session=AuthorizedSession(credentials)
        self.session=session
        self.url='https://sheets.googleapis.com/v4/spreadsheets/'+spreadsheet_id(binding.spreadsheet)

    def close(self):
        self.session.close()

    def write(self,headers,rows):
        values=[tuple(headers),*map(tuple,rows)]
        width=len(headers)
        if not width or any(len(row)!=width for row in values):
            raise CloudSyncError('Некорректная таблица для выгрузки.')
        if len(values)*width>10_000_000:
            raise CloudSyncError('Превышен лимит ячеек Google Sheets.')
        meta=_response(self.session.get(self.url,params={
            'fields':'sheets(properties(sheetId,title,sheetType,gridProperties(rowCount,columnCount)))'
        },timeout=10))
        sheets=[s['properties'] for s in meta.get('sheets',[])]
        sheet=next((s for s in sheets if s['title']==self.binding.tab),None)
        # A differently-cased equivalent is never silently overwritten.
        if sheet is None and any(s['title'].casefold()==self.binding.tab.casefold() for s in sheets):
            raise CloudSyncError('Название вкладки отличается регистром. Укажите точное название.')
        requests=[]
        if sheet is None:
            used={s['sheetId'] for s in sheets}
            sheet_id=next(i for i in range(1,len(used)+2) if i not in used)
            nr,nc=max(100,len(values)),max(10,width)
            requests.append({'addSheet':{'properties':{'sheetId':sheet_id,'title':self.binding.tab,
                                                        'gridProperties':{'rowCount':nr,'columnCount':nc}}}})
        else:
            if sheet.get('sheetType','GRID')!='GRID':
                raise CloudSyncError('Выбранная вкладка не является таблицей.')
            sheet_id=sheet['sheetId']
            grid=sheet['gridProperties']
            nr,nc=max(grid['rowCount'],len(values)),max(grid['columnCount'],width)
            if nr!=grid['rowCount'] or nc!=grid['columnCount']:
                requests.append({'updateSheetProperties':{'properties':{'sheetId':sheet_id,
                    'gridProperties':{'rowCount':nr,'columnCount':nc}},'fields':'gridProperties.rowCount,gridProperties.columnCount'}})
        # Explicit whole-tab range. Unspecified cells in UpdateCellsRequest
        # are cleared only for userEnteredValue, so shortened tables cannot
        # leave old matches behind; styles and all other sheets survive.
        requests.append({'updateCells':{'range':{'sheetId':sheet_id,'startRowIndex':0,'startColumnIndex':0,
                                               'endRowIndex':nr,'endColumnIndex':nc},
            'rows':[{'values':[_cell(value) for value in row]} for row in values],
            'fields':'userEnteredValue'}})
        _response(self.session.post(self.url+':batchUpdate',json={'requests':requests},timeout=15))


@dataclass(frozen=True)
class SyncStatus:
    state: str = 'waiting'
    last_sync: float | None = None
    message: str = ''


class CloudSyncEngine:
    """Bounded single-worker, per-target change detection with honest retry backoff."""
    def __init__(self,writer_factory=SheetsTabWriter,*,clock=monotonic,wall_clock=time):
        self.writer_factory=writer_factory
        self.clock,self.wall_clock=clock,wall_clock
        self.digests={}
        self.due={}
        self.last_check={}
        self.intervals={}
        self.failures={}
        self.writers={}
        self.status={}
        self.cursor=0
        self.global_due=0.

    def _forget(self,ident):
        entry=self.writers.pop(ident,None)
        if entry:
            try:entry[1].close()
            except Exception:pass
        for d in (self.digests,self.due,self.failures,self.status,self.last_check,self.intervals):
            d.pop(ident,None)

    def close(self):
        for ident in list(self.writers):self._forget(ident)

    def step(self,bindings,table_provider):
        current={b.id:b for b in bindings}
        for ident in set(self.status)|set(self.writers)|set(self.due):
            if ident not in current or not current[ident].enabled:
                self._forget(ident)
            elif ident in self.writers and replace(self.writers[ident][0],interval_seconds=current[ident].interval_seconds)!=current[ident]:
                self._forget(ident)
            elif self.intervals.get(ident)!=current[ident].interval_seconds and ident in self.last_check:
                interval=current[ident].interval_seconds
                due=self.last_check[ident]+interval
                self.due[ident]=max(self.due.get(ident,0),due) if ident in self.failures else due
                self.intervals[ident]=interval
        active=[b for b in bindings if b.enabled]
        now=self.clock()
        if not active or now<self.global_due:return dict(self.status)
        start=self.cursor%len(active)
        candidates=active[start:]+active[:start]
        binding=next((b for b in candidates if now>=self.due.get(b.id,0)),None)
        if binding is None:return dict(self.status)
        self.cursor=(active.index(binding)+1)%len(active)
        ident=binding.id
        previous=self.status.get(ident,SyncStatus())
        self.global_due=now+2
        self.last_check[ident]=now
        self.intervals[ident]=binding.interval_seconds
        self.due[ident]=now+binding.interval_seconds
        try:
            table=table_provider(binding.dataset)
            if table is None or not table[0]:
                self.status[ident]=SyncStatus('waiting',previous.last_sync)
                return dict(self.status)
            headers,rows=tuple(table[0]),tuple(tuple(r) for r in table[1])
            digest=sha256(json.dumps((headers,rows),ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')).hexdigest()
            if digest==self.digests.get(ident):
                self.status[ident]=SyncStatus('synced',previous.last_sync)
                return dict(self.status)
            if ident not in self.writers:
                self.writers[ident]=(binding,self.writer_factory(binding))
            self.writers[ident][1].write(headers,rows)
            self.digests[ident]=digest
            self.failures.pop(ident,None)
            self.status[ident]=SyncStatus('synced',self.wall_clock())
        except Exception as error:
            # Avoid logging credential contents, URLs or server error bodies.
            count=self.failures.get(ident,0)+1
            self.failures[ident]=count
            message=str(error) if isinstance(error,CloudSyncError) else type(error).__name__
            retry_after=getattr(error,'retry_after',0)
            self.due[ident]=self.clock()+max(binding.interval_seconds,min(300,15*2**min(count-1,5)),retry_after)
            if retry_after:self.global_due=max(self.global_due,self.clock()+retry_after)
            self.status[ident]=SyncStatus('error',previous.last_sync,message)
        return dict(self.status)
