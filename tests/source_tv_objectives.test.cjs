const assert = require('node:assert/strict');
const test = require('node:test');

test('reads HP only from one living Mid Boss with a coherent measured maximum', async () => {
    const {midBossHealth} = await import('../observer_assist/source_tv/objectives.mjs');
    const boss = (hp, max) => ({getField: k => ({m_iHealth:hp, m_iMaxHealth:max})[k]});
    let bosses = [boss(6154,13000)];
    const demo = {getEntitiesByClassName(k) { assert.equal(k,'CNPC_MidBoss'); return bosses; }};
    assert.deepEqual(midBossHealth(demo), {current:6154,maximum:13000});
    for (bosses of [[],[boss(0,13000)],[boss(15000,13000)],[boss(10,0)],[boss(10,90),boss(9,80)]])
        assert.equal(midBossHealth(demo), null);
});

test('uses active pawn handles and recorded expiry, filtering removal, unknown clocks and expired effects', async () => {
    const {bridgeEffects} = await import('../observer_assist/source_tv/objectives.mjs');
    const modifier = {entryType:1, parent:111, serialNumber:457, modifierSubclass:1166470543,
        duration:160, lastAppliedTime:356.1875};
    let entries = [modifier, {...modifier,parent:112,modifierSubclass:2161948557},
        {...modifier,modifierSubclass:201785745}, {...modifier,parent:113},
        {...modifier,serialNumber:500,entryType:2}];
    const fields = values => ({getField:key => values[key]});
    let paused = 640;
    const demo = {
        stringTableContainer: {getByName: () => ({getEntries: () => entries.map(value=>({value}))})},
        getEntitiesByClassName(name) {return name === 'CCitadelPlayerController'
            ? [111,112,113,114].map((h,i) => fields({m_hHeroPawn:h,m_iTeamNum:i<2?2:1,m_nTickBase:i<2?64*410:64*800}))
            : [fields({'m_pGameRules.m_nTotalPausedTicks':paused})];},
        getEntityByHandle:h=>h===114?null:{handle:h}
    };
    assert.deepEqual(bridgeEffects(demo,64).get(111),[{kind:'movement',secondsRemaining:117}]);
    assert.deepEqual(bridgeEffects(demo,64).get(112),[{kind:'gun',secondsRemaining:117}]);
    assert.equal(bridgeEffects(demo,64).has(113),false);
    paused = undefined;
    assert.equal(bridgeEffects(demo,64).size,0);
    paused = 0;
    entries = [{...modifier,lastAppliedTime:20}];
    assert.equal(bridgeEffects(demo,64).size,0);
});

test('only direct positive damage between a controller pawn and this living Mid Boss opens a three-second window', async () => {
    const {ObjectiveCombat} = await import('../observer_assist/source_tv/objectives.mjs');
    const entity = (handle, name) => ({handle, class:{name}, getField:key=>({m_iHealth:800,m_iMaxHealth:1000})[key]});
    // SourceTV match 108575009, ticks 121126 and 151540: the same pawn takes 12 and deals 53.
    const boss = entity(8719526,'CNPC_MidBoss'), hero = entity(11599949,'CCitadelPlayerPawn');
    const creep = entity(8503,'CNPC_Trooper');
    const entities = {4:boss, 2:hero, 3:creep};
    let controllerHandle = 201;
    const demo = {getEntity:i=>entities[i], getEntitiesByClassName:name=>name === 'CNPC_MidBoss' ? [entities[4]] :
        [{handle:controllerHandle,getField:key=>({m_iTeamNum:2,m_hHeroPawn:hero.handle})[key]}]};
    const combat = new ObjectiveCombat('CNPC_MidBoss');
    const hit = (attacker,victim,damage,seconds) => combat.hit(demo,{entindexAttacker:attacker,entindexVictim:victim,damage},seconds);
    assert.equal(hit(2,3,33,10),false);
    assert.equal(hit(3,4,33,10),false);
    assert.equal(hit(2,4,0,10),false);
    assert.equal(hit(2,4,53,10),true);
    assert.equal(combat.recent(demo,12.9).get(hero.handle),10);
    assert.equal(combat.recent(demo,13).size,0);
    assert.equal(hit(4,2,12,16),true);
    assert.equal(combat.recent(demo,16).get(hero.handle),16);
    assert.equal(combat.recent(demo,15).size,0);
    assert.equal(hit(4,2,24,17),true);
    controllerHandle++;
    assert.equal(combat.recent(demo,17).size,0);
    assert.equal(hit(4,2,24,17),true);
    entities[4] = entity(12004,'CNPC_MidBoss');
    assert.equal(combat.recent(demo,17).size,0);
});
