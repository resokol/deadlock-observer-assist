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
