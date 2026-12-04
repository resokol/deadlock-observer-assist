"""Panorama-first spectator shot selection. No input or networking in the scorer."""
from dataclasses import dataclass
from math import hypot, isfinite
from time import monotonic, time_ns
import re
import unicodedata

KEYS = '1234567890-='
MIN_SHOT = 5
MANUAL_HOLD = 15
ACK_TIMEOUT = 2.5


def number(v):
    return type(v) in (int, float) and isfinite(v) and v >= 0


def clock(v):
    m = re.fullmatch(r'(\d{1,4}):([0-5]\d)', v or '') if isinstance(v,str) else None
    return int(m[1])*60+int(m[2]) if m else None


def ident(side, name):
    return f'{side}:{unicodedata.normalize("NFC", name.strip())}' if side in (2,3) and isinstance(name,str) and name.strip() else None


@dataclass(frozen=True)
class Shot:
    player: str
    slot: int
    score: float
    reason: str
    group: tuple[str, ...]

    def wire(self):
        return {'target': self.player, 'group': list(self.group)}


def roster(frame):
    teams=frame.get('teams')
    if not isinstance(teams,list) or len(teams)!=2 or any(not isinstance(t,dict) for t in teams):
        return {}
    sides={t.get('side'):t.get('players') for t in teams}
    if set(sides)!={2,3} or any(not isinstance(v,list) for v in sides.values()):
        return {}
    complete=len(sides[2])==len(sides[3]) and len(sides[2]) in (4,6)
    if any(len(v)>6 for v in sides.values()): return {}
    all_rows=[p for side in (2,3) for p in sides[side]]
    explicit=bool(all_rows) and all(isinstance(p,dict) and type(p.get('cameraSlot')) is int and 1<=p['cameraSlot']<=12 for p in all_rows)
    if not explicit and (not complete or any(isinstance(p,dict) and "cameraSlot" in p for p in all_rows)): return {}
    if explicit:
        slots=[p['cameraSlot'] for p in all_rows]
        if len(slots)!=len(set(slots)) or any(a>=b for a,b in zip(slots,slots[1:])): return {}
        if not any(all(p['cameraSlot']<=n for p in sides[2]) and all(n<p['cameraSlot']<=2*n for p in sides[3]) for n in (4,6)): return {}
    result={}
    for side in (2,3):
        for p in sides[side]:
            if not isinstance(p,dict): return {}
            key=ident(side,p.get('name'))
            if not key or len(key)>258 or key in result: return {}
            result[key]=(p['cameraSlot'] if explicit else len(result)+1,p)
    return result


def observed(frame, players):
    s=frame.get('selected') or {}
    if not isinstance(s,dict): return None
    matches=[key for key,(_,p) in players.items() if ident(int(key[0]),s.get('player'))==key and
             s.get('side',s.get('team')) in (None,int(key[0])) and
             (p.get('heroId') in (None,0) or s.get('heroId') in (None,0,p.get('heroId')))]
    return matches[0] if len(matches)==1 else None


def live(frame, wall):
    if not isinstance(frame,dict): return False
    stamp=frame.get('sampledAt')
    return (frame.get('nativeMatchLive') is True and frame.get('matchEnded') is False
            and frame.get('paused') is not True and not frame.get('frameHeld') and not frame.get('cameraSwitching')
            and re.fullmatch(r'[1-9]\d{0,19}',str(frame.get('matchId') or '')) is not None
            and clock(frame.get('gameClock')) is not None and type(stamp) is int and -250<=wall-stamp<=1500)


def aligned_relay(frame, relay, wall):
    # Native clock and match are authoritative. A stale/ahead relay cannot
    # nominate anyone; even native fight detection never waits for this feed.
    if not isinstance(relay,dict) or str(relay.get('matchId'))!=str(frame.get('matchId')): return None
    sec,at=relay.get('gameSeconds'),relay.get('_receivedMs')
    if not number(sec) or type(at) is not int or not -250<=wall-at<=3500 or not 0<=clock(frame['gameClock'])-sec<3:
        return None
    return relay


class AutoDirector:
    def __init__(self):
        self.reset()

    def reset(self):
        self.match=None
        self.last_clock=None
        self.current=None
        self.cut_at=float('-inf')
        self.manual_until=0
        self.pending=None
        self.failed=False
        self.samples={}
        self.activity={}
        self.events={}
        self.last_stamp=None
        self.objective_samples={}
        self.objective_activity={}
        self.shots=[]
        self.status='waiting'

    def _decay(self,key,now):
        score,stamp=self.activity.get(key,(0,now))
        return score*max(0,1-(now-stamp)/5)

    def propose(self, frame, relay=None, markers=(), *, objectives=(), now=None, wall=None, hold=MIN_SHOT):
        now=monotonic() if now is None else now
        wall=time_ns()//1_000_000 if wall is None else wall
        if not live(frame,wall):
            self.status='waiting'; self.shots=[]
            # Retain a pending selection through a brief switch, but do not
            # score health deltas across an absent or paused interval.
            self.samples.clear(); self.activity.clear(); self.objective_samples.clear(); self.objective_activity.clear(); self.last_stamp=None
            if self.pending and now-self.pending[1]>ACK_TIMEOUT:
                self.pending=None; self.failed=True
            return None,[]
        match=str(frame['matchId']); sec=clock(frame['gameClock'])
        if match!=self.match or self.last_clock is not None and sec<self.last_clock:
            self.reset(); self.match=match
        self.last_clock=sec
        players=roster(frame); selected=observed(frame,players)
        if not selected:
            self.status='roster'; self.shots=[]; return None,[]
        if self.pending:
            target,when=self.pending
            if selected==target:
                self.pending=None; self.current=selected; self.cut_at=now
            elif selected!=self.current:
                self.pending=None; self.manual_until=now+MANUAL_HOLD; self.current=selected
            elif now-when>ACK_TIMEOUT:
                self.pending=None; self.failed=True
        elif self.current is not None and selected!=self.current:
            self.manual_until=now+MANUAL_HOLD; self.cut_at=now
        self.current=selected
        relay=aligned_relay(frame,relay,wall)
        rp={}
        if relay:
            for p in relay.get('players',[]):
                if not isinstance(p,dict): continue
                key=ident(p.get('team'),p.get('name'))
                if key in rp: rp[key]=None
                else: rp[key]=p
        stamp=frame['sampledAt']
        # Native HP and counters are primary. Relay counters only supplement
        # unobserved metrics, and only on a new aligned relay sample.
        if stamp!=self.last_stamp:
            for key,(_,p) in players.items():
                r=rp.get(key)
                if r and (p.get('heroId') not in (None,0,r.get('heroId')) or
                          p.get('_accountId') not in (None,0,r.get('accountId'))): r=None
                hp=p.get('hpPercent'); kills=p.get('kills'); assists=p.get('assists')
                dmg=r.get('heroDamage') if r else None
                old=self.samples.get(key)
                points=0
                if old and 0<now-old[4]<=3:
                    oh,ok,oa,od,_=old
                    if number(hp) and number(oh) and 0<=hp<=100 and 0<=oh<=100 and oh-hp>=3:
                        points+=min(42,12+(oh-hp)*1.1)
                    if number(kills) and number(ok) and kills>ok: points+=40
                    if number(assists) and number(oa) and assists>oa: points+=22
                    if number(dmg) and number(od) and dmg>od: points+=min(30,8+(dmg-od)/35)
                if points: self.activity[key]=(max(self._decay(key,now),points),now)
                self.samples[key]=(hp,kills,assists,dmg,now)
            self.last_stamp=stamp
        for e in frame.get('events') or []:
            if not isinstance(e,dict) or e.get('kind')!='kill' or e.get('source')=='sourcetv': continue
            event_id=e.get('id'); es=clock(e.get('gameClock'))
            if es is None and type(e.get('at')) is int and 0<=stamp-e['at']<=3000:
                es=sec-(stamp-e['at'])/1000
            if not isinstance(event_id,str) or event_id in self.events or es is None or not 0<=sec-es<=3: continue
            def resolve(side,name):
                key=ident(side,name)
                if key in players: return key
                if side in (2,3): return None
                matches=[k for k in players if ident(int(k[0]),name)==k]
                return matches[0] if len(matches)==1 else None
            actor=resolve(e.get('actorSide'),e.get('actor')); victim=resolve(e.get('targetSide'),e.get('target'))
            if actor in players and victim in players and actor[0]!=victim[0]:
                self.events[event_id]=(now,actor,victim)
                self.activity[actor]=(max(48,self._decay(actor,now)),now)
                self.activity[victim]=(max(25,self._decay(victim,now)),now)
        self.events={k:v for k,v in self.events.items() if now-v[0]<12}
        # Nearby active minimap players identify a fight if native markers
        # have been calibrated; absent markers never mean invented proximity.
        locations={}
        for marker in markers:
            if marker.key in KEYS:
                i=KEYS.index(marker.key)+1
                for key,(slot,_) in players.items():
                    if slot==i and int(key[0])==marker.side+2: locations[key]=marker
        active={key for key in players if self._decay(key,now)>8}
        groups={key:{key} for key in active}
        def link(a,b):
            if a in groups and b in groups:
                both=groups[a]|groups[b]
                for item in both: groups[item]=both
        for _,a,b in self.events.values(): link(a,b)
        for a in active:
            for b in active:
                x,y=locations.get(a),locations.get(b)
                if x and y and x.client_pixels==y.client_pixels and hypot(x.x-y.x,x.y-y.y)<=4*max(x.width,y.width,x.height,y.height):
                    link(a,b)
        # Native objective HP changes plus measured native minimap proximity
        # identify the action immediately, even with no SourceTV. This is a
        # camera recommendation, not a claim that proximity proves a hit.
        readings={}
        if frame.get('midBossAvailable') is True and number(frame.get('midBossPercent')):
            readings['midboss']=(0,frame['midBossPercent'])
        for side,h in (frame.get('patronHealth') or {}).items():
            if side in ('2','3') and isinstance(h,dict) and h.get('phase') in (0,1) and not h.get('unavailable') and number(h.get('percent')):
                readings[f'patron:{side}']=(h['phase'],h['percent'])
        self.objective_samples={k:v for k,v in self.objective_samples.items() if k in readings}
        self.objective_activity={k:v for k,v in self.objective_activity.items() if k in readings and now-v[2]<=3}
        for objective,(phase,pct) in readings.items():
            old=self.objective_samples.get(objective)
            if old and phase==old[0] and 0<=now-old[2]<=3 and pct<old[1]:
                self.objective_activity[objective]=(phase,pct,now)
            self.objective_samples[objective]=(phase,pct,now)
        native_objectives={}
        for obj in objectives:
            if obj.key not in readings: continue
            hit=self.objective_activity.get(obj.key)
            if not hit or hit[0]!=readings[obj.key][0] or now-hit[2]>3: continue
            nearby=[key for key,marker in locations.items() if marker.client_pixels==obj.client_pixels and
                    hypot(marker.x-obj.x,marker.y-obj.y)<=5*max(marker.width,marker.height,obj.width,obj.height)]
            # Only nearby actual observed player markers; no side/name guess.
            for key in nearby:
                phase,pct=readings[obj.key]
                if obj.key=='midboss': score,reason=60+24*(1-pct/100),'midboss'
                else: score,reason=(116 if phase==1 else 74)+25*(1-pct/100),'throne' if phase==1 else 'patron'
                if score>native_objectives.get(key,(0,None,None))[0]:
                    native_objectives[key]=(score,reason,{obj.key,*nearby})
        shots=[]
        for key,(slot,p) in players.items():
            hp=p.get('hpPercent')
            if not number(hp) or not 0<hp<=100 or p.get('respawn') not in (None,'',0,'0'): continue
            score=self._decay(key,now); reason='fight' if score>0 else 'idle'
            group=groups.get(key,{key})
            if len(group)>=3 and len({k[0] for k in group})==2:
                score+=min(50,16+8*len(group)); reason='teamfight'
            native_story=native_objectives.get(key)
            if native_story and native_story[0]>score: score,reason,group=native_story
            r=rp.get(key)
            if r and (p.get('heroId') not in (None,0,r.get('heroId')) or p.get('_accountId') not in (None,0,r.get('accountId'))): r=None
            if r:
                hit=r.get('midBossHitAt'); boss=relay.get('midBossHealth') or {}
                # A hit alone is insufficient if the native HUD shows boss
                # unavailable/respawning. Only a fresh identified participant.
                if (number(hit) and 0<=sec-hit<3 and frame.get('midBossAvailable') is not False
                        and not frame.get('midBossTimer') and number(boss.get('current')) and boss['current']>0
                        and number(boss.get('maximum')) and boss['maximum']>=boss['current']):
                    native_hp=frame.get('midBossPercent')
                    ratio=native_hp/100 if number(native_hp) and native_hp<=100 else boss['current']/boss['maximum']
                    priority=60+24*(1-ratio)
                    if priority>score: score,reason,group=priority,'midboss',{'midboss',key}
                patron=r.get('patronHit') or {}; ts=patron.get('seconds'); side=patron.get('targetSide')
                health=(relay.get('patronHealth') or {}).get(str(side),{})
                native=(frame.get('patronHealth') or {}).get(str(side),{})
                if (side in (2,3) and number(ts) and 0<=sec-ts<3 and patron.get('phase') in (0,1)
                        and (not native or not native.get('unavailable') and native.get('phase')==patron['phase'])
                        and health.get('phase')==patron['phase'] and number(health.get('current')) and health['current']>0
                        and number(health.get('maximum')) and health['maximum']>=health['current']):
                    reading=native if isinstance(native,dict) and native.get('phase')==patron['phase'] and number(native.get('current')) and number(native.get('maximum')) and 0<native['maximum'] and native['current']<=native['maximum'] else health
                    ratio=native['percent']/100 if number(native.get('percent')) and native['percent']<=100 else reading['current']/reading['maximum']
                    priority=(116 if patron['phase']==1 else 74)+25*(1-ratio)
                    if priority>score: score,reason,group=priority,'throne' if patron['phase']==1 else 'patron',{f'patron:{side}',key}
            shots.append(Shot(key,slot,score,reason,tuple(sorted(group))))
        shots.sort(key=lambda s:(-s.score,s.slot))
        current=next((s for s in shots if s.player==selected),None)
        observed_player = players[selected][1]
        dead = (observed_player.get('respawn') not in (None,'',0,'0') or
                observed_player.get('hpPercent') == 0 or (frame.get('selected') or {}).get('hp') == 0
                or (frame.get('selected') or {}).get('dead') is True)
        current=current or Shot(selected,players[selected][0],0,'idle',(selected,))
        self.shots=shots
        if self.failed: self.status='failed'; return current,[]
        if self.pending: self.status='switching'; return current,[]
        if now<self.manual_until: self.status='manual'; return current,[]
        elapsed=now-self.cut_at
        # A dead POV is never a useful shot. Leave immediately, preferring
        # actual fights even if the only living options are currently quiet.
        if dead:
            self.status='active' if shots else 'quiet'
            return current,[s for s in shots if s.player != selected]
        # Cut from travelling/idle POVs to confirmed activity ahead of the
        # normal hold time; keep a short dwell to avoid rapid camera oscillation.
        urgent=bool(shots and elapsed>=2.5 and (
            shots[0].reason=='throne' or (current.score<12 and shots[0].score>=24)))
        if elapsed<hold and not urgent: self.status='hold'; return current,[]
        eligible=[s for s in shots if s.player!=selected and s.score>=24 and (current.score<18 or s.score>=current.score+16)]
        self.status='active' if eligible else 'quiet'
        return current,eligible

    def requested(self, shot, now=None):
        self.pending=(shot.player,monotonic() if now is None else now)
        self.status='switching'
