"""Collect exact completed games by ID, without running or needing a game HUD."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event, Thread, Lock, RLock
from queue import Empty, SimpleQueue
from contextlib import nullcontext
from time import monotonic, time
from urllib.error import HTTPError
from email.utils import parsedate_to_datetime
from math import isfinite
from sqlite3 import Error as SqliteError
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
    except HTTPError as error:
        if error.code in (429,503):raise
        return {}
    except (OSError,ValueError,TypeError):
        return {}


def final_items(player, duration):
    """Coordinator item lifetimes, excluding sold or consumed components."""
    items=player.get('items')
    if not isinstance(items,list) or not items:
        return None
    owned=[]
    for item in items:
        if not isinstance(item,dict):
            return None
        ident,at,sold=(item.get(k) for k in ('item_id','game_time_s','sold_time_s'))
        if (type(ident) is not int or not 0<ident<2**32 or type(at) is not int or
                at>duration or type(sold) is not int or sold<0 or sold>duration):
            return None
        if not sold and ident not in owned:
            owned.append(ident)
    return owned if len(owned)<=12 else None


def official_final(document,ident,*,names=None,decoder_names=None,awards_only=False):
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
    rates={} if awards_only else _final_shot_rates(document,ident)
    kill_samples={}
    for p in players:
        if not isinstance(p,dict):
            return None
        account,hero,team,slot=[count(p.get(k)) for k in ('account_id','hero_id','team','player_slot')]
        if not account or not hero or team not in (0,1) or slot is None or account in accounts or (team,slot) in slots:
            return None
        accounts.add(account); slots.add((team,slot))
        side=team+2
        decoded=decoder_names.get((str(account),side,str(hero)))
        name=decoded or names.get(str(account))
        known_name=isinstance(name,str) and bool(name.strip())
        row={'accountId':account,'heroId':hero,'name':name if known_name else f'Steam #{account}',
             'nicknameSource':'decoder' if decoded else 'known-account' if known_name else 'account-id'}
        rank = count(p.get('mvp_rank'))
        if rank in (1, 2, 3):
            row['mvpRank'] = rank
        # The coordinator can publish awards before the terminal stat sample.
        # This mode is only for matching against a retained, confirmed roster.
        if awards_only:
            groups[side].append((slot,row))
            continue
        stats=p.get('stats')
        if not isinstance(stats,list):
            return None
        terminal=next((s for s in reversed(stats) if isinstance(s,dict) and s.get('time_stamp_s')==duration),None)
        if terminal is None:
            return None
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
        for sample in stats:
            if not isinstance(sample,dict):continue
            at=count(sample.get('time_stamp_s'))
            kills=count(sample.get('kills'))
            if at is not None and at<=duration and kills is not None:
                kill_samples.setdefault(at,{}).setdefault(account,set()).add(kills)
        items=final_items(p,duration)
        if items is not None:
            row.update(ownedItemIds=items,inventoryGameSeconds=duration)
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
    if len(accounts)==12:
        for at,values in sorted(kill_samples.items()):
            if len(values)!=12 or any(len(v)!=1 for v in values.values()):continue
            if sum(next(iter(v)) for v in values.values())!=1:continue
            killer=next(a for a,k in values.items() if k=={1})
            for side,rows in groups.items():
                for _,p in rows:
                    if p['accountId']==killer:
                        snapshot['firstBlood']={'name':p['name'],'side':side}
            break
    start=info.get('start_time')
    if type(start) is int and 0<start<253402300799:
        snapshot['startedAt']=start
    return snapshot


@dataclass
class Decoder:
    stop:Event
    worker:Thread


@dataclass(frozen=True)
class QueueRefresh:
    """Recheck waiting IDs without overriding a server-directed pause."""


@dataclass(frozen=True)
class FetchOutcome:
    snapshot: dict | None
    state: str = 'waiting'
    cooldown: HTTPError | None = None


def retry_delay(error,wall_now):
    """Retry-After is either a number of seconds or an HTTP-date."""
    fallback=120 if error.code==429 else 60
    raw=error.headers.get('Retry-After') if error.headers is not None else None
    if not raw:return fallback
    try:
        delay=float(raw) if re.fullmatch(r'[0-9]+',raw.strip()) else parsedate_to_datetime(raw).timestamp()-wall_now
        return max(5,delay) if isfinite(delay) else fallback
    except (ValueError,TypeError,OverflowError,OSError):
        return fallback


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
                 fetch=_match_metadata,profiles=public_names,decode=read_records,add_requests=None,intake_pre_registered=False,
                 clock=monotonic,wall_clock=time,cached_fetch=None):
        self.ids=()
        self.add_requests=add_requests
        self.intake_pre_registered=intake_pre_registered
        self.store,self.notify=store,notify
        self.season,self.tournament_provider=season,tournament_provider
        self.fetch,self.profiles,self.decode=fetch,profiles,decode
        # The documented archive-only flag avoids consuming scarce Steam
        # fallback quota just to discover whether a final is already cached.
        self.cached_fetch=cached_fetch if cached_fetch is not None else (
            (lambda mid:_match_metadata(mid,disable_steam=True)) if fetch is _match_metadata else None)
        self.cached_missing=set();self.pending_modes={}
        self.max_decoders=max(0,int(decoders))
        self.pool=ThreadPoolExecutor(max_workers=3,thread_name_prefix='Final metadata')
        self.pending={}; self.due={}; self.attempts={}; self.done=set();self.state={};self.last_checked={}
        self.clock,self.wall_clock=clock,wall_clock
        self.decoders={};self.decoder_due={};self.rosters={};self.lock=Lock()
        self.pause_until,self.pause_status=store.final_api_pause()
        remaining=max(0,self.pause_until-self.wall_clock())
        self.backoff=self.clock()+remaining if remaining else 0.
        self.resume_probe=bool(remaining)
        self.last=None;self.blocked_check={}
        self.refresh_requested=False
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
        self.pending_modes.pop(old,None);self.cached_missing.discard(old)
        if future is not None:future.cancel()
        decoder=self.decoders.get(old)
        if decoder:decoder.stop.set()
        self.done.discard(old)
        for mapping in (self.state,self.due,self.attempts,self.decoder_due,self.blocked_check,self.last_checked):
            mapping.pop(old,None)
        with self.lock:self.rosters.pop(old,None)
        if new and new not in self.ids:
            self.add_ids((new,))
            self.ids=(*self.ids[:position],new,*self.ids[position:-1])

    def _fetch(self,ident,cached_only=False):
        document=(self.cached_fetch if cached_only else self.fetch)(ident)
        snapshot=official_final(document,ident)
        if snapshot is None:
            state='incomplete' if metadata_completed_result(document,ident) is not None else 'waiting'
            return FetchOutcome(None,state)
        # Prefer the actual match nickname from a decoder, then already known
        # exact account names, then one public batch lookup (not 12 requests).
        with self.lock:
            decoder_names=dict(self.rosters.get(ident,{}))
        accounts=[p['accountId'] for t in snapshot['teams'] for p in t['players']
                  if (str(p['accountId']),t['side'],str(p['heroId'])) not in decoder_names]
        known=self.store.known_account_names(accounts)
        remaining=[a for a in accounts if str(a) not in known]
        cooldown=None
        if remaining and self.clock()>=self.backoff:
            try:known.update(self.profiles(remaining))
            except HTTPError as error:
                # Don't drop an otherwise complete final because optional
                # nickname lookup was rate-limited.
                if error.code in (429,503):cooldown=error
            except (OSError,ValueError,TypeError):pass
        return FetchOutcome(official_final(document,ident,names=known,decoder_names=decoder_names),cooldown=cooldown)

    def _pause(self,error,now):
        wall=self.wall_clock()
        retry_at=wall+retry_delay(error,wall)
        if retry_at>=self.pause_until:
            self.pause_until,self.pause_status=retry_at,error.code
        self.backoff=max(self.backoff,now+max(0,self.pause_until-wall))
        self.resume_probe=True
        try:
            self.pause_until,self.pause_status=self.store.remember_final_api_pause(self.pause_until,self.pause_status)
            self.backoff=max(self.backoff,now+max(0,self.pause_until-wall))
        except (OSError,SqliteError,ValueError) as exc:
            self.notify('history_error',str(exc))

    def refresh_pending(self,now,blocked):
        for ident in self.ids:
            if ident in self.done:continue
            if self.store.matches(match_id=ident):
                self.done.add(ident);self.state[ident]='saved'
                future=self.pending.pop(ident,None)
                self.pending_modes.pop(ident,None);self.cached_missing.discard(ident)
                if future is not None:future.cancel()
                decoder=self.decoders.get(ident)
                if decoder:decoder.stop.set()
                continue
            if ident not in blocked and ident not in self.pending:
                # Never lower the server's global pause or hammer a recently
                # checked individual match, even if Refresh is clicked repeatedly.
                earliest=self.last_checked.get(ident,now-30)+30
                self.due[ident]=max(now,earliest)
                self.state[ident]='queued'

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
        now=self.clock() if now is None else now
        blocked=set(blocked)
        if self.add_requests is not None:
            # Bounded drain per tick preserves pending metadata processing.
            for _ in range(64):
                try:
                    additional=self.add_requests.get_nowait()
                except Empty:
                    break
                if isinstance(additional,QueueEdit):self.edit_ids(additional)
                elif isinstance(additional,QueueRefresh):self.refresh_requested=True
                else:self.add_ids(additional)
            else:
                # Don't commit a result while a later queued edit may cancel it.
                return
        if self.refresh_requested:
            self.refresh_requested=False
            self.refresh_pending(now,blocked)
        for ident,decoder in list(self.decoders.items()):
            if ident not in self.ids or ident in blocked or ident in self.done:
                decoder.stop.set()
            if not decoder.worker.is_alive():
                self.decoders.pop(ident)
                if ident in self.ids:self.decoder_due[ident]=now+90
        for ident,future in list(self.pending.items()):
            if not future.done():continue
            del self.pending[ident]
            cached_only=self.pending_modes.pop(ident,False)
            try:
                outcome=future.result()
                result,state=outcome.snapshot,outcome.state
                self.cached_missing.discard(ident)
                if outcome.cooldown is not None:self._pause(outcome.cooldown,now)
            except HTTPError as exc:
                result=None
                if exc.code in (429,503):
                    self._pause(exc,now)
                    state='rate_limited' if exc.code==429 else 'api_unavailable'
                elif exc.code==404:
                    state='not_found'
                    if cached_only:self.cached_missing.add(ident)
                else:state='api_error'
            except (OSError,ValueError,TypeError):
                result=None;state='network_error'
            if self.resume_probe and now>=self.backoff:
                self.resume_probe=False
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
                delay=min(180,30*2**min(3,count-1))
                if ident in self.cached_missing:delay=max(120,delay)
                self.due[ident]=now+delay
                self.state[ident]=state
        # First give every new ID a turn. Earlier failed games cannot occupy
        # all three slots indefinitely while new games remain unexamined.
        if now>=self.backoff:
            eligible=[ident for ident in self.ids if ident not in self.done and ident not in blocked
                      and ident not in self.pending and now>=self.due.get(ident,0)]
            eligible.sort(key=lambda ident:(ident in self.attempts,self.due.get(ident,0)))
            capacity=1 if self.resume_probe else 3
            for ident in eligible[:max(0,capacity-len(self.pending))]:
                cached_only=self.cached_fetch is not None
                if cached_only and ident in self.cached_missing:
                    # The fallback limit is 3/hour/IP on the public API.
                    # Reserve before the request; the reservation survives
                    # restart and is deliberately conservative (21 min).
                    if self.store.reserve_final_steam_lookup(self.wall_clock()):
                        cached_only=False
                self.last_checked[ident]=now
                self.pending_modes[ident]=cached_only
                self.pending[ident]=self.pool.submit(self._fetch,ident,cached_only);self.state[ident]='checking'
        for ident in self.ids:
            if ident in self.done: continue
            if ident in blocked:
                self.state[ident]='hud'
                continue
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
        paused=now<self.backoff and bool(set(self.ids)-self.done)
        report={'matches':[(ident,self.state.get(ident,'queued')) for ident in self.ids],
                'decoders':len(self.decoders),'maximum':self.max_decoders,
                'pause_until':self.pause_until if paused else 0,
                'pause_http':self.pause_status if paused else 0}
        if report!=self.last:
            self.notify('final_queue',report);self.last=report

    def close(self):
        for decoder in self.decoders.values():decoder.stop.set()
        self.pool.shutdown(wait=True,cancel_futures=True)
        for decoder in self.decoders.values():decoder.worker.join()
