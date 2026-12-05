"""Collect exact completed games by ID, without running or needing a game HUD."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event, Thread, Lock, RLock
from queue import Empty, SimpleQueue
from contextlib import nullcontext
from time import monotonic, time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlencode
import json
import re

from observer_assist.hero_stats import _match_metadata, _final_shot_rates
from observer_assist.final_winner import metadata_completed_result
from .source_tv import validate_match_id, read_records
from .history import _account


def match_ids(text):
    result=[]
    for raw in re.split(r'[\s,;]+',text.strip()):
        if raw:
            ident=validate_match_id(raw)
            if ident not in result:
                result.append(ident)
    return tuple(result)


def public_names(accounts):
    if not accounts:
        return {}
    query=urlencode({'account_ids':','.join(map(str,accounts))})
    request=Request('https://api.deadlock-api.com/v1/players/steam?'+query,
                    headers={'Accept':'application/json','User-Agent':'DeadlockStatManager'})
    try:
        with urlopen(request,timeout=5) as stream:
            raw=stream.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:
            return {}
        rows=json.loads(raw)
        allowed=set(map(str,accounts))
        return {str(row['account_id']):row['personaname'] for row in rows if isinstance(row,dict)
                and str(row.get('account_id')) in allowed and isinstance(row.get('personaname'),str)
                and 0<len(row['personaname'])<=256} if isinstance(rows,list) else {}
    except (OSError,ValueError,TypeError):
        return {}


def official_final(document,ident,*,names=None,decoder_names=None):
    """Exact coordinator result plus official terminal player counters, not EOF."""
    result=metadata_completed_result(document,ident)
    if result is None:
        return None
    duration,winner=result
    info=document['match_info']
    players=info.get('players')
    if not isinstance(players,list) or not 2<=len(players)<=12:
        return None
    groups={2:[],3:[]}
    accounts=set(); slots=set()
    names=names or {}; decoder_names=decoder_names or {}
    def count(n):
        return n if type(n) is int and 0<=n<=0xffffffff else None
    rates=_final_shot_rates(document,ident)
    for p in players:
        if not isinstance(p,dict):
            return None
        account,hero,team,slot=[count(p.get(k)) for k in ('account_id','hero_id','team','player_slot')]
        if not account or not hero or team not in (0,1) or slot is None or account in accounts or (team,slot) in slots:
            return None
        accounts.add(account); slots.add((team,slot))
        stats=p.get('stats')
        if not isinstance(stats,list):
            return None
        terminal=next((s for s in reversed(stats) if isinstance(s,dict) and s.get('time_stamp_s')==duration),None)
        # Metadata can precede publication of the terminal player sample.
        if terminal is None:
            return None
        side=team+2
        decoded=decoder_names.get((str(account),side,str(hero)))
        name=decoded or names.get(str(account))
        known_name=isinstance(name,str) and bool(name.strip())
        row={'accountId':account,'heroId':hero,'name':name if known_name else f'Steam #{account}',
             'nicknameSource':'decoder' if decoded else 'known-account' if known_name else 'account-id'}
        for key,fields in {
            'kills':('kills',),'deaths':('deaths',),'assists':('assists',),'souls':('net_worth',),
            'heroDamage':('player_damage',),'objectiveDamage':('boss_damage',),
            'heroHealing':('player_healing',),'selfHealing':('self_healing',)
        }.items():
            field=fields[0]
            value=count(terminal.get(field))
            if value is None and key in ('kills','deaths','assists','souls'):
                value=count(p.get(field))
            if value is not None:
                row[key]=value
        row.update(rates.get((account,hero,side),{}))
        groups[side].append((slot,row))
    if not all(groups.values()) or any(len(x)>6 for x in groups.values()):
        return None
    gameclock=f'{duration//60:02d}:{duration%60:02d}'
    snapshot={'matchId':ident,'final':True,'matchEnded':True,'winningSide':winner,
              'finalEvidence':'official-completed-match','matchBinding':'official-match-metadata',
              'durationSeconds':duration,'gameClock':gameclock,'terminalGameClock':gameclock,
              'teams':[{'side':side,'players':[p for _,p in sorted(rows,key=lambda x:x[0])]}
                       for side,rows in groups.items()]}
    start=info.get('start_time')
    if type(start) is int and 0<start<253402300799:
        snapshot['startedAt']=start
    return snapshot


@dataclass
class Decoder:
    stop:Event
    worker:Thread


@dataclass(frozen=True)
class QueueEdit:
    old: str
    new: str | None = None


class FinalQueueRequests:
    """Serialize operator edits with collector commits, never with network IO."""
    def __init__(self):
        self.lock=RLock()
        self.queue=SimpleQueue()

    def put(self,request):
        with self.lock:self.queue.put(request)

    def get_nowait(self):
        return self.queue.get_nowait()


class FinalMatchQueue:
    """Unlimited queued IDs; bounded metadata traffic and operator-set decoder concurrency."""
    def __init__(self,ids,store,notify,*,season='',tournament_provider=lambda:0,decoders=0,
                 fetch=_match_metadata,profiles=public_names,decode=read_records,add_requests=None,intake_pre_registered=False):
        self.ids=()
        self.add_requests=add_requests
        self.intake_pre_registered=intake_pre_registered
        self.store,self.notify=store,notify
        self.season,self.tournament_provider=season,tournament_provider
        self.fetch,self.profiles,self.decode=fetch,profiles,decode
        self.max_decoders=max(0,int(decoders))
        self.pool=ThreadPoolExecutor(max_workers=3,thread_name_prefix='Final metadata')
        self.pending={}; self.due={}; self.attempts={}; self.done=set();self.state={}
        self.decoders={};self.decoder_due={};self.rosters={};self.lock=Lock()
        self.backoff=0.;self.last=None;self.blocked_check={}
        # Avoid asking the external API again for existing confirmed archive results.
        self.add_ids(ids)

    def add_ids(self, ids):
        """Coordinator-thread only; add rounds without interrupting active work."""
        known=set(self.ids)
        new=tuple(dict.fromkeys(i for i in ids if i not in known))
        if not self.intake_pre_registered:
            self.store.register_match_intake(new,self.tournament_provider(),self.season)
        self.ids+=new
        for ident in new:
            if self.store.matches(match_id=ident):
                self.done.add(ident);self.state[ident]='saved'

    def edit_ids(self,edit):
        """Cancel pending work for one ID; existing durable finals stay intact."""
        old,new=edit.old,edit.new
        if old not in self.ids or new==old:return
        position=self.ids.index(old)
        self.ids=tuple(i for i in self.ids if i!=old)
        future=self.pending.pop(old,None)
        if future is not None:future.cancel()
        decoder=self.decoders.get(old)
        if decoder:decoder.stop.set()
        self.done.discard(old)
        for mapping in (self.state,self.due,self.attempts,self.decoder_due,self.blocked_check):
            mapping.pop(old,None)
        with self.lock:self.rosters.pop(old,None)
        if new and new not in self.ids:
            self.add_ids((new,))
            self.ids=(*self.ids[:position],new,*self.ids[position:-1])

    def _fetch(self,ident):
        document=self.fetch(ident)
        snapshot=official_final(document,ident)
        if snapshot is None:
            return None
        # Prefer the actual match nickname from a decoder, then already known
        # exact account names, then one public batch lookup (not 12 requests).
        with self.lock:
            decoder_names=dict(self.rosters.get(ident,{}))
        accounts=[p['accountId'] for t in snapshot['teams'] for p in t['players']
                  if (str(p['accountId']),t['side'],str(p['heroId'])) not in decoder_names]
        known=self.store.known_account_names(accounts)
        remaining=[a for a in accounts if str(a) not in known]
        known.update(self.profiles(remaining))
        return official_final(document,ident,names=known,decoder_names=decoder_names)

    def _decode(self,ident,stop):
        def receive(record):
            if stop.is_set() or record.get('type')!='snapshot' or str(record.get('matchId'))!=ident:
                return
            names={}
            for p in record.get('players',[]):
                if not isinstance(p,dict): continue
                account=_account(p)
                name=p.get('name')
                if account and p.get('team') in (2,3) and p.get('heroId') and isinstance(name,str) and name.strip():
                    names[(str(account),p['team'],str(p['heroId']))]=name
            with self.lock:
                if not stop.is_set():self.rosters.setdefault(ident,{}).update(names)
        try:
            self.decode(ident,receive,stop)
        except (OSError,ValueError):
            pass

    def step(self,now=None,*,blocked=()):
        # A GUI edit that has returned cannot race a subsequent final commit.
        # External API fetches remain in the pool, outside this gate.
        gate=getattr(self.add_requests,'lock',None)
        with gate if gate is not None else nullcontext():
            self._step(now,blocked=blocked)

    def _step(self,now=None,*,blocked=()):
        now=monotonic() if now is None else now
        blocked=set(blocked)
        if self.add_requests is not None:
            # Bounded drain per tick preserves pending metadata processing.
            for _ in range(64):
                try:
                    additional=self.add_requests.get_nowait()
                except Empty:
                    break
                if isinstance(additional,QueueEdit):self.edit_ids(additional)
                else:self.add_ids(additional)
            else:
                # Don't commit a result while a later queued edit may cancel it.
                return
        for ident,decoder in list(self.decoders.items()):
            if ident not in self.ids or ident in blocked or ident in self.done:
                decoder.stop.set()
            if not decoder.worker.is_alive():
                self.decoders.pop(ident)
                if ident in self.ids:self.decoder_due[ident]=now+90
        for ident,future in list(self.pending.items()):
            if not future.done():continue
            del self.pending[ident]
            try:
                result=future.result()
            except HTTPError as exc:
                result=None
                if exc.code==429:self.backoff=max(self.backoff,now+120)
            except (OSError,ValueError,TypeError):
                result=None
            if ident in blocked:
                self.state[ident]='hud';self.due[ident]=now+30;continue
            if result is not None:
                # Do not replace a confirmed HUD result or an operator's result.
                if not self.store.matches(match_id=ident):
                    self.store.record_match(result,season=self.season,tournament_id=self.tournament_provider())
                    if self.store.matches(match_id=ident):
                        self.store.save_final_matches([{'revision':1,'observedAt':time(),'snapshot':result}])
                        self.notify('history','final')
                self.done.add(ident)
                self.state[ident]='saved' if self.store.matches(match_id=ident) else 'protected'
                decoder=self.decoders.get(ident)
                if decoder:decoder.stop.set()
            else:
                count=self.attempts.get(ident,0)+1;self.attempts[ident]=count
                self.due[ident]=now+min(180,30*2**min(3,count-1))
                self.state[ident]='waiting'
        # Fairly queue all requested IDs, with no hard list limit.
        for ident in self.ids:
            if ident in self.done: continue
            if ident in blocked:
                self.state[ident]='hud'
                continue
            if ident not in self.pending and now>=self.due.get(ident,0) and now>=self.backoff and len(self.pending)<3:
                self.pending[ident]=self.pool.submit(self._fetch,ident);self.state[ident]='checking'
            if (ident in self.attempts and ident not in self.decoders and len(self.decoders)<self.max_decoders
                    and now>=self.decoder_due.get(ident,0)):
                stop=Event()
                worker=Thread(target=self._decode,args=(ident,stop),daemon=True)
                try:
                    worker.start()
                except RuntimeError:
                    # The list has no artificial cap; respect the real OS limit.
                    self.decoder_due[ident]=now+90
                else:
                    self.decoders[ident]=Decoder(stop,worker)
        # Only inspect DB for HUD-covered IDs, not all queued IDs every tick.
        for ident in blocked.intersection(self.ids)-self.done:
            if now>=self.blocked_check.get(ident,0):
                self.blocked_check[ident]=now+3
                if self.store.matches(match_id=ident):
                    self.done.add(ident);self.state[ident]='saved'
        report={'matches':[(ident,self.state.get(ident,'queued')) for ident in self.ids],
                'decoders':len(self.decoders),'maximum':self.max_decoders}
        if report!=self.last:
            self.notify('final_queue',report);self.last=report

    def close(self):
        for decoder in self.decoders.values():decoder.stop.set()
        self.pool.shutdown(wait=True,cancel_futures=True)
        for decoder in self.decoders.values():decoder.worker.join()
