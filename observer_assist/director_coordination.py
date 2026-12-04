"""Volatile, match-scoped shot reservations for authenticated LAN observers."""
from threading import Lock
from time import monotonic
from uuid import uuid4
import re

PATH='/director/claim'
LEASE=4.0


def _shot(value):
    if not isinstance(value,dict) or set(value)!={'target','group'}: raise ValueError('shot')
    target,group=value['target'],value['group']
    if not isinstance(target,str) or not re.fullmatch(r'[23]:.{1,256}',target) or not isinstance(group,list) or not 1<=len(group)<=14:
        raise ValueError('shot')
    if any(not isinstance(k,str) or not 1<=len(k)<=260 for k in group) or target not in group:
        raise ValueError('group')
    return {'target':target,'group':sorted(set(group))}


def validate_request(value):
    if not isinstance(value,dict) or set(value)!={'client','match','current','choices','alternatives','enabled'}: raise ValueError('request')
    if type(value['enabled']) is not bool: raise ValueError('enabled')
    if not isinstance(value['client'],str) or not re.fullmatch('[a-f0-9]{32}',value['client']): raise ValueError('client')
    if not isinstance(value['match'],str) or not re.fullmatch('[1-9][0-9]{0,19}',value['match']): raise ValueError('match')
    if any(not isinstance(value[k],list) or len(value[k])>12 for k in ('choices','alternatives')): raise ValueError('choices')
    return {**value,'current':_shot(value['current']),'choices':[_shot(s) for s in value['choices']], 'alternatives':[_shot(s) for s in value['alternatives']]}


class DirectorReservations:
    def __init__(self, clock=monotonic):
        self.clock=clock; self.lock=Lock(); self.match=None
        self.members={}; self.reserved=None
        self.backup=None; self.session=uuid4().hex; self.recover_until=0

    @staticmethod
    def overlaps(a,b):
        return a and b and bool(set(a['group']) & set(b['group']))

    def claim(self, value, *, main=False, owner=None):
        req=validate_request(value)
        client='main' if main else (owner,req['client'])
        now=self.clock()
        with self.lock:
            self.members={k:v for k,v in self.members.items() if now-v['at']<LEASE}
            if main and (self.match!=req['match'] or 'main' not in self.members):
                if self.match!=req['match']:
                    self.match=req['match']; self.members.clear(); self.reserved=None
                self.recover_until=now+3.0
            def backup_present():
                return self.backup is None or any(isinstance(k,tuple) and k[1]==self.backup for k in self.members)
            def answer(status,target=None):
                others=set()
                for k,member in self.members.items():
                    if k not in ('main',client):
                        others.update(member['current']['group'])
                        if member.get('pending'): others.update(member['pending']['group'])
                main_at=self.members.get('main',{}).get('at',now)
                return {'match':req['match'],'target':target,'status':status,
                        'mainAlive':self.match==req['match'] and (main or 'main' in self.members) and backup_present(),
                        'mainAge':max(0,now-main_at),
                        'backup':self.backup,'session':self.session,'otherSlaves':sorted(others)[:32]}
            if self.match!=req['match'] or not main and 'main' not in self.members:
                return answer('waiting-main')
            if client not in self.members and len(self.members)>=128:
                return answer('full')
            # One sticky standby only. Never re-elect merely because a
            # network partition hides the previous standby; explicit opt-out
            # while connected is the safe way to relinquish the designation.
            if not main:
                if self.backup==req['client'] and not req['enabled']:
                    self.backup=None
                if self.backup is None and req['enabled']:
                    self.backup=req['client']
            old=self.members.get(client,{})
            # Hold the in-flight target until the actual observed player
            # acknowledges it, or until the short lease expires.
            pending=old.get('pending')
            if pending and (pending['target']==req['current']['target'] or now-old.get('pendingAt',now)>=2.5):
                pending=None
            member={'at':now,'current':req['current'],'pending':pending,'pendingAt':old.get('pendingAt',now)}
            self.members[client]=member
            if main:
                self.reserved=req['choices'][0] if req['choices'] else req['current']
            # Fencing: an isolated old Main cannot keep issuing automatic
            # cuts while the designated standby is allowed to take over.
            if not backup_present():
                return answer('waiting-main')
            if pending:
                return answer('pending')
            def busy(shot):
                if not main and self.overlaps(shot,self.reserved): return True
                return any(self.overlaps(shot,other['current']) or self.overlaps(shot,other.get('pending'))
                           for key,other in self.members.items() if key!=client)
            choices=req['choices']
            # Main reserves its desired story even while a slave is leaving;
            # no two automatic camera cuts are granted to overlapping shots.
            if main: choices=choices[:1] if now>=self.recover_until else []
            elif busy(req['current']): choices=choices+req['alternatives']
            for shot in choices:
                if shot['target']!=req['current']['target'] and not busy(shot):
                    member.update(pending=shot,pendingAt=now)
                    return answer('granted',shot['target'])
            status='occupied' if busy(req['current']) or choices else 'holding'
            return answer(status)


class Standby:
    """Only Main-designated backup may take over; role reverts on heartbeat."""
    TIMEOUT=5.0
    def __init__(self,client):
        self.client=client; self.reset()
    def reset(self):
        self.session=None; self.match=None; self.designated=False
        self.last_main=None; self.active=False; self.other_slaves=set()
    def receive(self,result,now,match):
        if not isinstance(result,dict) or result.get('match')!=match: return
        if result.get('mainAlive') is True:
            self.session=result.get('session'); self.match=match
            self.designated=result.get('backup')==self.client
            age=result.get('mainAge',0)
            self.last_main=now-age if type(age) in (int,float) and 0<=age<=LEASE else now
            self.active=False
            peers=result.get('otherSlaves')
            self.other_slaves=set(peers) if isinstance(peers,list) and len(peers)<=32 and all(isinstance(p,str) and len(p)<=260 for p in peers) else set()
        elif self.session is not None and result.get('session')!=self.session:
            # New Main session: old designation cannot compete with a new one.
            self.reset()
    def takeover(self,now,match):
        self.active=bool(self.designated and self.match==match and self.last_main is not None and now-self.last_main>=self.TIMEOUT)
        return self.active
