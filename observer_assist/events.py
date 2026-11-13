from dataclasses import dataclass
from math import hypot


@dataclass
class InterestEvent:
    id: int
    kind: str
    x: float
    y: float
    radius: float
    rank: float
    reason: str
    members: frozenset
    first_seen: float
    last_seen: float
    intercept_since: float | None = None


class EventEngine:
    def __init__(self):
        self._next = 1
        self.reset()

    def reset(self):
        self._events = []
        self._last_time = None

    def update(self, tracks, now, profile):
        if self._last_time is not None and not 0 < now-self._last_time <= 1:
            self.reset()
        self._last_time = now
        ts = [t for t in tracks if t.confidence >= .6 and t.age >= .2]
        groups = []
        for i,a in enumerate(ts):
            for j,b in enumerate(ts[i+1:],i+1):
                if a.team == b.team:
                    continue
                dist = hypot(a.x-b.x,a.y-b.y)
                closing = -((a.x-b.x)*(a.vx-b.vx)+(a.y-b.y)*(a.vy-b.vy))/max(dist,1e-6)
                objective = any(hypot(a.x-o.x,a.y-o.y) <= o.radius and
                                hypot(b.x-o.x,b.y-o.y) <= o.radius for o in profile.objectives)
                if not (dist <= profile.contact_radius or
                        dist <= profile.approach_radius and closing > .015 or objective):
                    continue
                merged = {i,j}
                others = []
                for g in groups:
                    if g & merged:
                        merged |= g
                    else:
                        others.append(g)
                groups = others + [merged]
        candidates = []
        used_old_ids = set()
        for g in sorted(groups,key=lambda group:(-len(group),min(group))):
            players = [ts[i] for i in g]
            x,y = sum(t.x for t in players)/len(players),sum(t.y for t in players)/len(players)
            counts = [sum(t.team == team for t in players) for team in (1,2)]
            kind, reason = 'CONTACT', 'Возможный контакт'
            rank = len(players) + 1/(.05+max(hypot(t.x-x,t.y-y) for t in players))
            intercept = False
            if min(counts) == 1 and max(counts) >= 2:
                minority = 1 if counts[0]==1 else 2
                target = next(t for t in players if t.team==minority)
                has_ally = any(t.team==minority and t.id!=target.id
                               and hypot(t.x-target.x,t.y-target.y)<=profile.approach_radius for t in ts)
                approaching = 0
                for t in players:
                    if t.team==minority:
                        continue
                    dx,dy=t.x-target.x,t.y-target.y
                    closing=-(dx*(t.vx-target.vx)+dy*(t.vy-target.vy))/max(hypot(dx,dy),1e-6)
                    approaching += closing>.015
                intercept = not has_ally and approaching>=2
            for o in profile.objectives:
                if all(any(t.team == team and hypot(t.x-o.x,t.y-o.y) <= o.radius
                           for t in players) for team in (1,2)):
                    kind,reason = 'OBJECTIVE',f'Интерес у объекта · {o.name}'
                    rank += 3
                    break
            members = frozenset(t.id for t in players)
            matches = [e for e in self._events if e.id not in used_old_ids
                       and e.members & members and hypot(e.x-x,e.y-y) < .2]
            old = max(matches,key=lambda e: len(e.members & members)) if matches else None
            if old:
                used_old_ids.add(old.id)
            intercept_since = None
            if intercept:
                intercept_since = old.intercept_since if old and old.intercept_since is not None else now
                if kind!='OBJECTIVE' and now-intercept_since>=.25:
                    kind,reason='INTERCEPT',f'Возможный перехват · {counts[0]} на {counts[1]}'
                    rank+=1
            radius = min(.3,max(.045,max(hypot(t.x-x,t.y-y) for t in players)+.025))
            event = InterestEvent(old.id if old else self._next,kind,x,y,radius,rank,reason,members,
                                  old.first_seen if old else now,now,intercept_since)
            if not old:
                self._next += 1
            candidates.append(event)
        # Brief observation gaps keep a marker steady; hard source failures clear
        # the entire engine through AnalysisSession rather than this hysteresis.
        claimed = set().union(*(e.members for e in candidates)) if candidates else set()
        for old in self._events:
            if old.last_seen-old.first_seen>=.25 and now-old.last_seen <= .45 and not old.members & claimed:
                candidates.append(old)
        self._events = candidates
        return sorted([e for e in candidates if e.last_seen-e.first_seen >= .25],
                      key=lambda e:(-e.rank,e.id))[:3]
