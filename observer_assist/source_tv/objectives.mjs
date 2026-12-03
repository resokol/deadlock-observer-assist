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
export function patronHealth(demo) {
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
        result[side] = {current,maximum,phase};
    }
    return result;
}
