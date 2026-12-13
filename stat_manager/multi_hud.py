"""Bounded, independent LAN observation. One elected collector per Match ID."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from hashlib import sha256
from time import monotonic
from urllib.parse import urlsplit
from threading import Event, Thread
from queue import SimpleQueue
import re
import json
import gzip
from io import BytesIO
from urllib.request import Request, build_opener, ProxyHandler

from .stat_manager import (MatchState, panorama_endpoints, tournament_sync_endpoint, normalize_hud_source, final_matches_endpoint,
    intermediate_matches_endpoint, get_final_matches_page, get_tournament_sync, _NoRedirect,
    BroadcastTemplate, ExportTable, export_updates, write_csv, sheets_writer)
from .hud_feed import HudReader
from .history_capture import HistoryCapture, roster_slots
from .export_profiles import DEFAULT_PROFILE, render_export
from .snapshot_archive import append_snapshot, compress_segment
from .win_probability import win_probability
from observer_assist.match_lifecycle import bound_final

MATCH_ID = re.compile(r'[1-9][0-9]{0,19}')
OWNER_INTERVAL = 1.0
STANDBY_INTERVAL = 3.0
FRESH_SECONDS = 6.0


def hud_urls(primary, additional):
    """Explicit locally authenticated HUD URLs only; no LAN discovery scans."""
    urls = [primary, *additional.splitlines()]
    result, seen = [], set()
    for url in urls:
        url = url.strip()
        if not url:
            continue
        url=normalize_hud_source(url)
        if tournament_sync_endpoint(url) is None:
            raise ValueError('Для нескольких HUD вставьте локальные URL JSON целиком, по одному на строку.')
        address = urlsplit(url)
        key = (address.scheme, address.hostname, address.port)
        if key in seen:
            continue
        seen.add(key)
        result.append(url)
    return tuple(result)


def source_key(url):
    # Same endpoint identity as hud_urls. Token rotation must not redirect
    # tournament assignments or duplicate credential material in settings.
    try:
        address=urlsplit(normalize_hud_source(url))
        identity=(address.scheme,address.hostname,address.port)
    except ValueError:
        identity=('',None,None)
    return sha256(repr(identity).encode()).hexdigest()


def lan_json(url):
    request = Request(url, headers={'Accept':'application/json','Accept-Encoding':'gzip'})
    with build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=4) as response:
        raw = response.read(16*1024*1024+1)
        if len(raw)>16*1024*1024:
            raise ValueError('HUD response too large')
        if response.headers.get('Content-Encoding')=='gzip':
            with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
                raw=stream.read(16*1024*1024+1)
            if len(raw)>16*1024*1024:
                raise ValueError('HUD response too large')
    return json.loads(raw)


def frame_id(frame):
    if not isinstance(frame,dict):
        return None
    raw=str(frame.get('matchId') or '')
    return raw if MATCH_ID.fullmatch(raw) else None


def terminal(frame):
    return frame.get('final') is True or frame.get('matchEnded') is True


def valid_frame(frame, previous=None):
    mid=frame_id(frame)
    if not mid or frame.get('terminalUnverified') is True:
        return None
    teams=frame.get('teams')
    if not isinstance(teams,list) or len(teams)>2:
        return None
    sides=set()
    for team in teams:
        if not isinstance(team,dict) or team.get('side') not in (2,3) or team['side'] in sides:
            return None
        sides.add(team['side'])
        players=team.get('players')
        if not isinstance(players,list) or len(players)>6 or any(
                p is not None and (not isinstance(p,dict) or not isinstance(p.get('name'),str))
                for p in players):
            return None
    roster=roster_slots(frame)
    if terminal(frame):
        return mid if (roster or previous==mid) else None
    if (not roster or MatchState.observation_seconds(frame) is None or
            frame.get('nativeMatchLive') is False or
            frame.get('nativeMatchLive') is not True and frame.get('status')!='live'):
        return None
    return mid


def identity(frame):
    return {(side,p['name'].casefold()):p for (side,_),p in roster_slots(frame).items()}


def compatible_rosters(a,b):
    x,y=identity(a),identity(b)
    if not x or not y:
        return not y and terminal(b)
    if len(x)!=len(roster_slots(a)) or len(y)!=len(roster_slots(b)):
        # Unresolved duplicate nicknames are insufficient for cross-PC handover.
        return False
    if not (x.keys()<=y.keys() or y.keys()<=x.keys()):
        return False
    for key in x.keys()&y.keys():
        p,q=x[key],y[key]
        for field,other in (('accountId','_accountId'),('heroId','heroId')):
            left,right=p.get(field) or p.get(other),q.get(field) or q.get(other)
            if left and right and str(left)!=str(right):
                return False
    return True


def clock(frame):
    return MatchState.observation_seconds(frame or {})


def comparable(a,b):
    x,y=clock(a),clock(b)
    return x is not None and y is not None and abs(x-y)<=1


def mismatch(a,b):
    if not comparable(a,b):
        return False
    if not compatible_rosters(a,b) or identity(a).keys()!=identity(b).keys():
        return True
    def kda(frame):
        return {(side,p['name'].casefold()):tuple(p.get(k) for k in ('kills','deaths','assists'))
                for (side,_),p in roster_slots(frame).items()}
    left,right=kda(a),kda(b)
    return any(all(v is not None for v in left[name]+other) and left[name]!=other
               for name,other in right.items() if name in left)


@dataclass
class Source:
    number:int
    url:str
    mid:str|None=None
    frame:dict|None=None
    fresh:float=float('-inf')
    online:bool=False
    probed:bool=False
    retired:dict=field(default_factory=dict)
    reader:HudReader=field(default_factory=HudReader)

    def observe(self, frame, now, *, pending=False):
        self.probed=True
        self.online=isinstance(frame,dict)
        mid=frame_id(frame) if pending else valid_frame(frame,self.mid)
        if mid is None or pending and (mid == self.mid or mid in self.retired):
            return False
        if mid in self.retired:
            old=self.retired[mid]
            stamp=frame.get('sampledAt')
            if (frame.get('nativeMatchLive') is not True or type(stamp) is not int or
                    type(old.get('sampledAt')) is not int or stamp<=old['sampledAt'] or
                    clock(frame) is None or clock(old) is not None and clock(frame)<clock(old)):
                return False
            self.retired.pop(mid)
        if self.mid==mid and self.frame and not terminal(frame):
            before,after=clock(self.frame),clock(frame)
            if before is not None and (after is None or after<before):
                return False
        if self.mid and self.mid!=mid:
            if terminal(frame) and type(frame.get('sampledAt')) is int and type((self.frame or {}).get('sampledAt')) is int and frame['sampledAt']<self.frame['sampledAt']:
                return False
            self.retired[self.mid]={k:(self.frame or {}).get(k) for k in ('sampledAt','gameClock')}
        # A frozen timestamp is not evidence of a healthy progressing stream.
        if mid!=self.mid or frame!=self.frame or terminal(frame):
            self.fresh=now
        if frame != self.frame:
            self.frame = frame
        self.mid = mid
        return True


@dataclass
class Match:
    capture:HistoryCapture
    owner:int|None=None
    context:tuple|None=None
    raw:dict|None=None
    snapshots:dict=field(default_factory=dict)
    last_archive:float=float('-inf')
    last_archived:dict|None=None
    handoff:bool=False
    last_attempt:object=None
    live_table:tuple|None=None


class MultiState:
    def __init__(self, urls, store, *, season='', tournament_provider=lambda:0, source_contexts=None, season_provider=None):
        self.sources={i:Source(i,url) for i,url in enumerate(urls,1)}
        self.store=store
        self.season=season
        self.season_provider=season_provider or (lambda: self.season)
        self.tournament_provider=tournament_provider
        self.source_contexts=source_contexts or {}
        self.matches={}
        self.archive_owner={}
        self.slot_ids={}
        self.selected=None
        self.selected_mid=None
        self.changed=False
        self.history_changed=False
        self.history_final=False

    def observe(self, slot, value, now, kind='match'):
        source=self.sources[slot]
        previous_atomic = source.reader.atomic
        pending = False
        if isinstance(value, dict):
            frame = source.reader.read(kind, value)
            if frame is None:
                # A suppressed short packet proves transport only. Its duplicate
                # timestamp must not extend the lifetime of the live observation.
                source.probed = source.online = True
                return
            value = frame
            pending = kind == 'hud' and frame.get('status') == 'waiting' and not frame['teams']
        if source.observe(value,now,pending=pending):
            if self.slot_ids.get(slot)!=source.mid:
                self.slot_ids[slot]=source.mid
                self.store.observe_broadcast_source(slot,source.mid)
                self.changed=True
        elif kind == 'hud':
            source.reader.atomic = previous_atomic
        # Role changes are rendered at the bounded heartbeat below.

    def source_context(self, source):
        return tuple(self.source_contexts.get(source_key(source.url), (self.tournament_provider(),self.season_provider())))

    def reconcile(self,now):
        groups={}
        for source in self.sources.values():
            if source.mid:
                groups.setdefault(source.mid,[]).append(source)
        for mid,sources in groups.items():
            match=self.matches.get(mid)
            if match is None:
                match=Match(HistoryCapture(self.store,season=self.season,tournament_provider=self.tournament_provider,
                                           minimum_interval=2,track_broadcast=False))
                self.matches[mid]=match
            live=[s for s in sources if s.online and now-s.fresh<=FRESH_SECONDS and valid_frame(s.frame,s.mid)]
            owner=next((s for s in live if s.number==match.owner),None)
            if owner is None:
                # On handover demand non-regressing game time and matching identities.
                # A terminal reset is accepted only with exact native terminal binding.
                def eligible(s):
                    if not match.raw:
                        return True
                    a,b=clock(match.raw),clock(s.frame)
                    if terminal(s.frame) and bound_final(s.frame):
                        b=MatchState.observation_seconds({'gameClock':s.frame.get('terminalGameClock')}) or b
                    return (a is None or b is not None and b>=a) and compatible_rosters(match.raw,s.frame)
                owner=next((s for s in sorted(live,key=lambda s:s.number) if eligible(s)),None)
            if owner is None:
                continue
            if match.context is None:
                match.context = self.store.capture_context(mid,self.source_context(owner))
                tournament, stage = match.context
                match.capture.tournament_provider = lambda tid=tournament: tid
                match.capture.season = stage
            if match.owner!=owner.number:
                match.handoff=match.owner is not None
                match.owner=owner.number
                self.archive_owner[mid]=owner.number
                match.snapshots={k:v for k,v in match.snapshots.items() if k in ('match','prediction')}
                match.capture.sources.clear()
                self.changed=True
            # The leader's clock is authoritative. PC wall clocks can differ;
            # after handover don't compare wall timestamps from different PCs.
            if match.capture.pending and now-match.capture.last_write>=2:
                if match.capture.flush():
                    self.history_changed=True
                    self.history_final |= match.capture.state.final
            if owner.frame is match.last_attempt:
                continue
            match.last_attempt=owner.frame
            frame=owner.frame
            if match.raw and terminal(frame) and terminal(match.raw) and all(
                    frame.get(k)==match.raw.get(k) for k in frame.keys()|match.raw.keys() if k!='sampledAt'):
                continue
            if match.handoff and match.capture.state.sampled_at is not None and type(frame.get('sampledAt')) is int and frame['sampledAt']<match.capture.state.sampled_at:
                frame={k:v for k,v in frame.items() if k!='sampledAt'}
            if match.capture.receive_match(frame):
                if match.capture.record():
                    self.history_changed=True
                    self.history_final |= match.capture.state.final
                match.live_table=None
                match.raw=owner.frame
                presented=match.capture.state.snapshot(frame, match.snapshots.get('match'))
                match.snapshots['match']=presented
                match.snapshots['prediction']=win_probability(presented)
                self.changed=True
        # Retain one state per currently assigned match, not the whole tournament.
        for mid in list(self.matches):
            if mid not in groups:
                previous=self.matches.pop(mid)
                if previous.capture.flush():
                    self.history_changed=True
                    self.history_final |= previous.capture.state.final
                self.changed=True

    def select(self,slot):
        source=self.sources.get(slot)
        mid=source.mid if source else None
        if slot!=self.selected or mid!=self.selected_mid:
            explicit=slot!=self.selected
            self.selected,self.selected_mid=slot,mid
            if mid:
                self.store.observe_broadcast_match(mid,force=explicit)
            self.changed=True

    def primary(self,slot):
        source=self.sources[slot]
        match=self.matches.get(source.mid)
        return match is not None and match.owner==slot

    def matches_for_archive(self,slot,records):
        return [r for r in records if self.archive_owner.setdefault(r['snapshot']['matchId'],slot)==slot]

    def auxiliary(self,slot,mid,kind,value,now=None):
        source = self.sources[slot]
        if source.mid!=mid or not self.primary(slot) or not isinstance(value,dict):
            return
        if kind=='hud':
            # The request was scheduled while this slot belonged to mid. The
            # full document can already prove a new match on the same HUD.
            observed_at = source.fresh if now is None else now
            self.observe(slot, value, observed_at, 'hud')
            self.reconcile(observed_at)
            mid = source.mid
            if (not self.primary(slot) or frame_id(value) != mid or
                    frame_id(source.reader.atomic) != mid):
                return
        match=self.matches[mid]
        if kind=='pov':
            if str(value.get('panorama_match_id') or '')!=mid:
                return
            if match.capture.observe('pov',value):
                self.history_changed=True
                self.history_final |= match.capture.state.final
            match.snapshots['pov']=value
        elif kind=='heroes':
            if frame_id(value) != mid:
                return
            match.snapshots['heroes'] = value
            if match.capture.observe('heroes', value):
                self.history_changed = True
            if 'match' in match.snapshots:
                match.snapshots['match'] = match.capture.state.snapshot(match.snapshots['match'])
        elif kind=='hud':
            match.snapshots['hud']=value
            for key,target in (('heroes','heroes'),('fightRecap','recap'),('telemetry','panorama')):
                data=value.get(key)
                if isinstance(data,dict) and frame_id(data) in (None, mid):
                    match.snapshots[target]=data
        elif kind=='overlays':
            if frame_id(value.get('stats'))!=mid:
                return
            match.snapshots[kind]=value
        match.live_table=None
        self.changed=True

    def publication(self,now):
        rows=[]
        tables={}
        rendered={}
        for slot,source in self.sources.items():
            match=self.matches.get(source.mid)
            lead=match.owner if match else None
            fresh=source.online and now-source.fresh<=FRESH_SECONDS
            state=('offline' if source.mid and not fresh else 'waiting'
                   if not valid_frame(source.frame, source.mid) else 'primary' if lead==slot else 'standby')
            conflict=bool(match and match.raw and source.frame and lead!=slot and fresh and mismatch(match.raw,source.frame))
            rows.append({'slot':slot,'matchId':source.mid,'role':state,'primary':lead,
                         'clock':(source.frame or {}).get('gameClock'),'conflict':conflict,
                         'context':match.context if match else self.source_context(source),
                         'context_conflict':bool(match and match.context is not None and source_key(source.url) in self.source_contexts and self.source_context(source)!=match.context),
                         'final':bool(match and match.capture.state.final)})
            if match and match.capture.state.players:
                if source.mid not in rendered:
                    m=match.capture.state
                    if match.live_table is None:
                        headers,values=render_export(match.snapshots,DEFAULT_PROFILE,m.player_slots(),m.match_id,m.player_rows())
                        match.live_table=(tuple(headers),tuple(tuple(r) for r in values))
                    rendered[source.mid]=match.live_table
                tables[f'hud-{slot}-live-players']=rendered[source.mid]
            else:
                tables[f'hud-{slot}-live-players']=(DEFAULT_PROFILE._headers(),())
        match=self.matches.get(self.selected_mid)
        if match:
            state=match.capture.state
            snapshots=dict(match.snapshots)
            owner=self.sources.get(match.owner)
            active=bool(owner and owner.online and now-owner.fresh<=FRESH_SECONDS and owner.mid==self.selected_mid)
            if not active and not state.final:
                snapshots['prediction']=win_probability(None)
            mvp=state.mvp()
            if state.match_id is None and (selected := self.sources.get(self.selected)) is not None and selected.frame:
                snapshots['match'] = selected.frame
            result={'snapshots':snapshots,'slots':state.player_slots(),'match_id':self.selected_mid,
                    'mvp':('MVP матча' if state.final and state.winner else 'MVP (предварительно)',mvp[1]['name'] if mvp else ''),
                    'active':active}
        else:
            result={'snapshots':{'prediction':win_probability(None)},'slots':[],'match_id':None,'mvp':None,'active':False}
        live_frames=[dict(m.snapshots['match']) for m in self.matches.values() if m.raw and not m.capture.state.final
                     and m.owner is not None and self.sources[m.owner].online and now-self.sources[m.owner].fresh<=FRESH_SECONDS
                     and self.sources[m.owner].mid==m.capture.state.match_id]
        return {**result,'sources':rows,'tables':tables,'selected':self.selected,'live_frames':live_frames}


def run_parallel(args,store,stop,observe,*,selection,tournament_provider,season,final_queue=None,fetch=lan_json):
    """All network I/O is bounded; coordinator alone mutates capture/archives."""
    state=MultiState(args.hud_sources,store,season=season,tournament_provider=tournament_provider,
                     source_contexts=getattr(args,"source_contexts",None),
                     season_provider=getattr(args,"season_provider",None))
    urls={slot:panorama_endpoints(source.url) for slot,source in state.sources.items()}
    probe_pool=ThreadPoolExecutor(max_workers=min(8,max(1,len(urls))),thread_name_prefix='HUD probe')
    aux_pool=ThreadPoolExecutor(max_workers=4,thread_name_prefix='HUD details')
    pending={}; due={}; archive_cursor={}; documents={}; last_publish=0.; compression=None; started=monotonic()
    template=BroadcastTemplate(args.template,args.hidden_king_side) if args.template else None
    write=(sheets_writer(args.sheet,args.tab,args.credentials) if args.sheet else
           (lambda rows:write_csv(args.csv,rows)) if args.csv else None)
    updates=SimpleQueue()
    writer=Thread(target=export_updates,args=(updates,write,stop,lambda msg:observe('status',msg)),
                  kwargs={'interval':1.2 if args.sheet else 0},daemon=True) if write else None
    if writer: writer.start()
    last_table=None
    def probe(slot, previous_mid, awaiting):
        try:
            short = fetch(urls[slot]['match'])
        except (OSError, ValueError):
            short = None
        if not valid_frame(short,previous_mid) or awaiting and frame_id(short) != previous_mid:
            # When the short route cannot identify the current game, recover
            # its identity from the full envelope even after a match switch.
            # A healthy standby still needs only the short route.
            try:
                full = fetch(urls[slot]['hud'])
            except (OSError, ValueError):
                full = None
            if frame_id(full):
                return 'hud', full
        return 'match', short

    def schedule(key,pool,fn,interval,now):
        if key not in pending and now>=due.get(key,0):
            pending[key]=pool.submit(fn)
            due[key]=now+interval
    try:
        while not stop.is_set():
            now=monotonic()
            for key,future in list(pending.items()):
                if key[0] != 'match' or not future.done():
                    continue
                del pending[key]
                try: source_kind, value = future.result()
                except Exception: source_kind, value = 'match', None
                state.observe(key[1],value,now,source_kind)
            state.reconcile(now)
            for key,future in list(pending.items()):
                if key[0] == 'match':
                    continue
                if not future.done(): continue
                del pending[key]
                kind,slot,mid=key
                try: value=future.result()
                except (OSError,ValueError): value=None
                except Exception: value=None
                if kind=='match':
                    state.observe(slot,value,now)
                elif kind in ('final','intermediate'):
                    if value is None: continue
                    archive_id,cursor=archive_cursor.get(key,(None,0))
                    if archive_id is not None and archive_id!=value['archiveId']:
                        archive_cursor[key]=(value['archiveId'],0);due[key]=now;continue
                    records=state.matches_for_archive(slot,value['records'])
                    try:
                        if records:
                            (store.ingest_game_final_matches if kind=='final' else store.ingest_intermediate_matches)(records)
                            if kind == 'final':
                                for record in records:
                                    match = state.matches.get(record['snapshot']['matchId'])
                                    if match:
                                        match.capture.state.apply_final_awards(record['snapshot'])
                            observe('history','final' if kind=='final' else None)
                        archive_cursor[key]=(value['archiveId'],value['nextCursor'])
                        if value['records']: due[key]=now
                    except (OSError,ValueError): pass
                elif kind=='sync':
                    if value is not None and documents.get(slot)!=value:
                        if observe('tournament_sync',value) is not False:
                            documents[slot]=value
                else:
                    state.auxiliary(slot,mid,kind,value,now)
            state.reconcile(now)
            state.select(selection())
            if state.history_changed:
                observe('history','final' if state.history_final else None)
                state.history_changed=state.history_final=False
            if final_queue is not None and (all(s.probed for s in state.sources.values()) or now-started>=8):
                final_queue.step(now, blocked={mid for mid,m in state.matches.items() if m.owner is not None and state.sources[m.owner].mid==mid and state.sources[m.owner].online and now-state.sources[m.owner].fresh<=FRESH_SECONDS})
            for slot,source in state.sources.items():
                active=state.primary(slot)
                awaiting = bool(source.mid and not valid_frame(source.frame, source.mid))
                schedule(('match',slot,None),probe_pool,lambda n=slot,mid=source.mid,w=awaiting:probe(n,mid,w),
                         OWNER_INTERVAL if active else STANDBY_INTERVAL,now)
                # Unknown/idle endpoints may contain finals missed while disconnected.
                if active or source.mid is None and source.probed and source.online:
                    for kind,endpoint,interval in [('final',final_matches_endpoint(source.url),6),
                                                   ('intermediate',intermediate_matches_endpoint(source.url),15)]:
                        if endpoint:
                            key=(kind,slot,None)
                            cursor=archive_cursor.get(key,(None,0))[1]
                            schedule(key,aux_pool,lambda u=endpoint,c=cursor,k=kind:
                                     get_final_matches_page(u,c,intermediate=k=='intermediate'),interval,now)
                    if args.tournament_sync:
                        endpoint=tournament_sync_endpoint(source.url)
                        if endpoint:
                            schedule(('sync',slot,None),aux_pool,lambda u=endpoint:get_tournament_sync(u),10,now)
                if not active: continue
                mid=source.mid
                schedule(('pov',slot,mid),aux_pool,lambda u=urls[slot]['pov']:fetch(u),5,now)
                schedule(('hud',slot,mid),aux_pool,lambda u=urls[slot]['hud']:fetch(u),2,now)
                if mid==state.selected_mid:
                    schedule(('overlays',slot,mid),aux_pool,lambda u=urls[slot]['overlays']:fetch(u),2,now)
                if source.reader.atomic is None or frame_id(source.reader.atomic) != mid:
                    schedule(('heroes',slot,mid),aux_pool,lambda u=urls[slot]['heroes']:fetch(u),2,now)
            for match in state.matches.values():
                if match.raw is not None and match.raw!=match.last_archived and (
                        terminal(match.raw) or now-match.last_archive>=args.archive_interval):
                    path=args.archive.with_name('snapshots-'+match.capture.state.match_id+'.jsonl')
                    rotated=append_snapshot(path,'match',match.raw,max_bytes=args.archive_limit)
                    if rotated and args.archive_compress and (compression is None or not compression.is_alive()):
                        compression=Thread(target=compress_segment,args=(rotated,),daemon=True);compression.start()
                    match.last_archived=match.raw;match.last_archive=now
            if state.changed or now-last_publish>=2:
                publication=state.publication(now)
                selected=state.matches.get(state.selected_mid)
                if selected:
                    m=selected.capture.state
                    table=(template.render(m) if template else
                           (lambda h,r:[h,*r])(*render_export(publication['snapshots'],args.profile_provider(),m.player_slots(),m.match_id,m.player_rows())))
                    publication['template_table']=table if template else []
                    if write and table!=last_table:
                        updates.put(ExportTable(table));last_table=table
                elif write and args.hud_sources:
                    empty=template.render(MatchState()) if template else [args.profile_provider()._headers()]
                    publication['template_table']=empty if template else []
                    if empty!=last_table:
                        updates.put(ExportTable(empty));last_table=empty
                observe('multi_state',publication)
                state.changed=False;last_publish=now
            stop.wait(.1)
    finally:
        stop.set()
        for match in state.matches.values(): match.capture.flush()
        probe_pool.shutdown(wait=True,cancel_futures=True)
        aux_pool.shutdown(wait=True,cancel_futures=True)
        if final_queue is not None: final_queue.close()
        if writer: writer.join()
