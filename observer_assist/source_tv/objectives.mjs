// Confirmed in the ActiveModifiers table of a recorded Deadlock match. The
// runtime token is the qualified VData name, e.g. gun_powerup_pickup/gun_powerup_pickup.
const bridgeSubclasses = new Map([
    [1166470543, 'movement'], [2161948557, 'gun'], [2661205816, 'survival'], [323340124, 'casting'],
]);

export function bridgeEffects(demo, tickRate) {
    const result = new Map();
    const table = demo.stringTableContainer.getByName('ActiveModifiers');
    const rules = demo.getEntitiesByClassName('CCitadelGameRulesProxy')[0];
    const paused = rules?.getField('m_pGameRules.m_nTotalPausedTicks');
    if (!table || !Number.isInteger(paused) || paused < 0 || !Number.isFinite(tickRate) || tickRate <= 0) return result;
    const owners = new Set();
    let tickBase = 0;
    for (const p of demo.getEntitiesByClassName('CCitadelPlayerController')) {
        const handle = p.getField('m_hHeroPawn'), tick = p.getField('m_nTickBase');
        if (![2,3].includes(p.getField('m_iTeamNum')) || !Number.isInteger(handle) || !demo.getEntityByHandle(handle)) continue;
        owners.add(handle);
        if (Number.isSafeInteger(tick)) tickBase = Math.max(tickBase, tick);
    }
    if (!tickBase || tickBase < paused) return result;
    // GameTime_t is pawn simulation time with accumulated pauses removed.
    // The scoreboard clock uses a different origin.
    const now = (tickBase - paused) / tickRate;
    for (const row of table.getEntries()) {
        const entry = row.value;
        const kind = bridgeSubclasses.get(entry?.modifierSubclass);
        if (!kind || entry.entryType !== 1 || !owners.has(entry.parent) ||
            !Number.isFinite(entry.lastAppliedTime) || entry.lastAppliedTime > now ||
            !Number.isFinite(entry.duration) || entry.duration <= 0) continue;
        const secondsRemaining = Math.ceil(entry.lastAppliedTime + entry.duration - now);
        if (secondsRemaining <= 0) continue;
        if (!result.has(entry.parent)) result.set(entry.parent, []);
        const buffs = result.get(entry.parent);
        const existing = buffs.find(buff => buff.kind === kind);
        if (existing) existing.secondsRemaining = Math.max(existing.secondsRemaining, secondsRemaining);
        else buffs.push({kind, secondsRemaining});
    }
    return result;
}

export function midBossHealth(demo) {
    const bosses = demo.getEntitiesByClassName('CNPC_MidBoss');
    if (bosses.length !== 1) return null;
    const current = bosses[0].getField('m_iHealth'), maximum = bosses[0].getField('m_iMaxHealth');
    return Number.isSafeInteger(current) && Number.isSafeInteger(maximum) && current > 0 && current <= maximum
        ? {current, maximum} : null;
}

// Verified CNPC_Boss_Tier3 in real SourceTV snapshots, with distinct team
// ownership and the same HP netvars as Mid Boss. Phase 2 is transforming;
// unrecognized phases, dead entities and ambiguous duplicate owners are
// not a stable HP reading. Phase 0 requires native visibility corroboration
// downstream; phase 1 is the documented final, killable phase.
function patronTargets(demo) {
    const result = {};
    const seen = new Set();
    for (const entity of demo.getEntitiesByClassName('CNPC_Boss_Tier3')) {
        const side = entity.getField('m_iTeamNum');
        if (![2,3].includes(side)) continue;
        if (seen.has(side)) { delete result[side]; continue; }
        seen.add(side);
        const current = entity.getField('m_iHealth'), maximum = entity.getField('m_iMaxHealth');
        const phase = entity.getField('m_ePhase'), life = entity.getField('m_lifeState');
        if (life !== 0 || ![0,1].includes(phase) ||
            !Number.isSafeInteger(current) || !Number.isSafeInteger(maximum) ||
            current <= 0 || current > maximum) continue;
        result[side] = {handle:entity.handle, current,maximum,phase};
    }
    return result;
}

export function patronHealth(demo) {
    return Object.fromEntries(Object.entries(patronTargets(demo)).map(([side, {current,maximum,phase}]) =>
        [side,{current,maximum,phase}]));
}

// Damage messages carry entity indices. Resolve them at the event tick and keep
// serial-bearing handles so a respawn or recycled entity slot cannot inherit combat.
function combatant(controller) {
    return [controller.handle, controller.getField('m_hHeroPawn'), controller.getField('m_iTeamNum'),
            controller.getField('m_PlayerDataGlobal.m_nHeroID'), controller.getField('m_unEconAccountID')].join(':');
}

export class ObjectiveCombat {
    #hits = new Map();
    #clock = null;

    constructor(className) {
        this.className = className;
    }

    targets(demo) {
        if (this.className === 'CNPC_Boss_Tier3') return patronTargets(demo);
        const bosses = demo.getEntitiesByClassName(this.className);
        return bosses.length === 1 && bosses[0].getField('m_iHealth') > 0
            ? {neutral:{handle:bosses[0].handle}} : {};
    }

    recent(demo, seconds, targets) {
        if (!Number.isFinite(seconds) || seconds < this.#clock) this.#hits.clear();
        this.#clock = seconds;
        const active = new Map();
        if (this.#hits.size) {
            targets ??= this.targets(demo);
            const owners = new Set(demo.getEntitiesByClassName('CCitadelPlayerController').map(combatant));
            for (const [handle, hit] of this.#hits) {
                const target = targets[hit.side];
                if (!target || target.handle !== hit.target || target.phase !== hit.phase ||
                    seconds - hit.seconds >= 3 || !owners.has(hit.owner)) this.#hits.delete(handle);
                else active.set(handle, hit.side === 'neutral' ? hit.seconds :
                    {seconds:hit.seconds, targetSide:hit.side, phase:hit.phase});
            }
        }
        return active;
    }

    hit(demo, data, clock) {
        this.lastConfirmedHit = false;
        if (!Number.isSafeInteger(data.damage) || data.damage <= 0 ||
            ![data.entindexAttacker, data.entindexVictim].every(i => Number.isSafeInteger(i) && i > 0)) return false;
        const attacker = demo.getEntity(data.entindexAttacker), victim = demo.getEntity(data.entindexVictim);
        if (!attacker || !victim || attacker === victim) return false;
        const boss = attacker.class.name === this.className ? attacker : victim.class.name === this.className ? victim : null;
        if (!boss) return false;
        const pawn = boss === attacker ? victim : attacker;
        if (pawn.class.name !== 'CCitadelPlayerPawn' || pawn.active === false) return false;
        const owners = demo.getEntitiesByClassName('CCitadelPlayerController').filter(p =>
            [2,3].includes(p.getField('m_iTeamNum')) && p.getField('m_hHeroPawn') === pawn.handle);
        if (owners.length !== 1) return false;
        const seconds = typeof clock === 'function' ? clock() : clock;
        const side = this.className === 'CNPC_Boss_Tier3' ? boss.getField('m_iTeamNum') : 'neutral';
        const targets = this.targets(demo), target = targets[side];
        const hits = this.recent(demo, seconds, targets);
        if (!Number.isFinite(seconds) || seconds < 0 || !target || target.handle !== boss.handle ||
            side === owners[0].getField('m_iTeamNum')) return false;
        const firstHit = !hits.has(pawn.handle);
        this.lastConfirmedHit = true;
        this.#hits.set(pawn.handle, {seconds, owner: combatant(owners[0]), target:boss.handle, phase:target.phase, side});
        return firstHit;
    }
}

// Structure combat is keyed by the full entity handle, not just its team:
// several guardians/walkers may be alive simultaneously on one side.
const structureKinds = new Map([
    ['CNPC_Boss_Tier1','guardian'],
    ['CNPC_Boss_Tier2','walker'],
]);
function structureReading(entity) {
    const kind=structureKinds.get(entity?.class?.name);
    if (!kind || entity.active===false || !Number.isSafeInteger(entity.handle)) return null;
    const side=entity.getField('m_iTeamNum'),current=entity.getField('m_iHealth'),
        maximum=entity.getField('m_iMaxHealth'),life=entity.getField('m_lifeState');
    if (![2,3].includes(side)||life!==0||!Number.isSafeInteger(current)||!Number.isSafeInteger(maximum)
            ||current<=0||current>maximum) return null;
    return {kind,targetSide:side,target:entity.handle,current,maximum};
}
export class StructureCombat {
    #hits=new Map();
    #clock=null;
    recent(demo,seconds) {
        if (!Number.isFinite(seconds)||this.#clock!==null&&seconds<this.#clock) this.#hits.clear();
        this.#clock=seconds;
        const active=new Map();
        if (!this.#hits.size) return active;
        const owners=new Set(demo.getEntitiesByClassName('CCitadelPlayerController').map(combatant));
        for (const [pawn,hit] of this.#hits) {
            const reading=structureReading(demo.getEntityByHandle(hit.target));
            if (!reading||reading.kind!==hit.kind||reading.targetSide!==hit.targetSide||
                    !owners.has(hit.owner)||seconds-hit.seconds>=3||seconds<hit.seconds) this.#hits.delete(pawn);
            else active.set(pawn,{...reading,seconds:hit.seconds});
        }
        return active;
    }
    hit(demo,data,clock) {
        if (!Number.isSafeInteger(data.damage)||data.damage<=0||
            ![data.entindexAttacker,data.entindexVictim].every(i=>Number.isSafeInteger(i)&&i>0))return false;
        const a=demo.getEntity(data.entindexAttacker),v=demo.getEntity(data.entindexVictim);
        if(!a||!v||a===v)return false;
        const target=structureReading(a)||structureReading(v);
        if(!target)return false;
        const pawn=a.handle===target.target?v:a;
        if(pawn.class?.name!=='CCitadelPlayerPawn'||pawn.active===false)return false;
        const owners=demo.getEntitiesByClassName('CCitadelPlayerController').filter(p=>
            [2,3].includes(p.getField('m_iTeamNum'))&&p.getField('m_hHeroPawn')===pawn.handle);
        const seconds=typeof clock==='function'?clock():clock;
        if(owners.length!==1||owners[0].getField('m_iTeamNum')===target.targetSide||
            !Number.isFinite(seconds)||seconds<0)return false;
        this.recent(demo,seconds);
        this.#hits.set(pawn.handle,{...target,owner:combatant(owners[0]),seconds});
        return true;
    }
}

// A short exact hero-vs-hero hit journal. No damage is inferred from HP
// loss, and a recycled pawn cannot inherit another player's last hit.
export class HeroDamageHits {
    #rows=new Map();
    #last=null;
    #sequence=0;
    hit(demo,data,clock) {
        if (!Number.isSafeInteger(data.damage)||data.damage<=0||
            ![data.entindexAttacker,data.entindexVictim].every(i=>Number.isSafeInteger(i)&&i>0)) return false;
        const a=demo.getEntity(data.entindexAttacker),v=demo.getEntity(data.entindexVictim);
        if (!a||!v||a===v||a.class.name!=='CCitadelPlayerPawn'||v.class.name!=='CCitadelPlayerPawn') return false;
        const owners=demo.getEntitiesByClassName('CCitadelPlayerController');
        const attacker=owners.filter(p=>p.getField('m_hHeroPawn')===a.handle && [2,3].includes(p.getField('m_iTeamNum')));
        const victim=owners.filter(p=>p.getField('m_hHeroPawn')===v.handle && [2,3].includes(p.getField('m_iTeamNum')));
        if(attacker.length!==1||victim.length!==1||attacker[0].getField('m_iTeamNum')===victim[0].getField('m_iTeamNum'))return false;
        const sec=typeof clock==='function'?clock():clock;
        if(!Number.isFinite(sec)||sec<0)return false;
        if(this.#last!==null&&sec<this.#last){this.#rows.clear();}
        this.#last=sec;
        const key=combatant(attacker[0]),rows=this.#rows.get(key)||[];
        const crit=Number.isFinite(data.critDamage)&&data.critDamage>0;
        rows.push({id:++this.#sequence,gameSeconds:sec,amount:data.damage,...(crit?{critical:true}: {})});
        this.#rows.set(key,rows.filter(r=>sec-r.gameSeconds<=3).slice(-12));
        return true;
    }
    recent(controller,seconds) {
        return (this.#rows.get(combatant(controller))||[]).filter(r=>0<=seconds-r.gameSeconds&&seconds-r.gameSeconds<=2).slice(-4);
    }
}
