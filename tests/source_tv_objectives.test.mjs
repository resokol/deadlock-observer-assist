import assert from 'node:assert/strict';
import { test } from 'node:test';
import { patronHealth } from '../observer_assist/source_tv/objectives.mjs';

const titan = (side, current, maximum, phase, life=0) => ({getField: field => ({
    m_iTeamNum:side, m_iHealth:current, m_iMaxHealth:maximum, m_ePhase:phase, m_lifeState:life,
})[field]});
const demo = entities => ({getEntitiesByClassName(name) {
    assert.equal(name,'CNPC_Boss_Tier3');
    return entities;
}});
test('reads only real uniquely owned, living patron health in known stable phases', () => {
    assert.deepEqual(patronHealth(demo([titan(2,12000,12000,0),titan(3,4100,9000,1)])),
        {2:{current:12000,maximum:12000,phase:0},3:{current:4100,maximum:9000,phase:1}});
    assert.deepEqual(patronHealth(demo([
        titan(2,12000,12000,2), titan(3,0,9000,1,2), titan(4,1,1,1),
    ])), {});
    assert.deepEqual(patronHealth(demo([titan(2,6000,9000,1),titan(2,4000,9000,1),titan(3,10000,9000,1)])), {});
    assert.deepEqual(patronHealth(demo([titan(2,4000,9000,99),titan(3,4000,9000,1,null)])),
        {});
});

test('Patron combat belongs to the opposing controlled pawn and the exact living target phase', async () => {
    const {ObjectiveCombat} = await import('../observer_assist/source_tv/objectives.mjs');
    let phase = 0;
    const patron = (side,handle) => ({handle,class:{name:'CNPC_Boss_Tier3'},
        getField:k=>titan(side,6500,10000,phase).getField(k)});
    let target = patron(3,127);
    const ally = patron(2,128), pawn = {handle:220,class:{name:'CCitadelPlayerPawn'}};
    const owner = {handle:11,getField:k=>({m_hHeroPawn:220,m_iTeamNum:2})[k]};
    let patrons = [target,ally];
    const demo = {getEntity:i=>({3:target,2:ally,10:pawn})[i],
        getEntitiesByClassName:k=>k==='CNPC_Boss_Tier3'?patrons:[owner]};
    const combat = new ObjectiveCombat('CNPC_Boss_Tier3');
    const hit = (a,v,d,t) => combat.hit(demo,{entindexAttacker:a,entindexVictim:v,damage:d},t);
    assert.equal(hit(10,2,100,10),false);
    assert.equal(hit(10,3,0,10),false);
    assert.equal(hit(10,3,15,10),true);
    assert.deepEqual(combat.recent(demo,11).get(220),{seconds:10,targetSide:3,phase:0});
    phase = 2;
    assert.equal(combat.recent(demo,11).size,0);
    assert.equal(hit(3,10,15,11),false);
    phase = 1;
    assert.equal(hit(3,10,15,12),true);
    assert.deepEqual(combat.recent(demo,12).get(220),{seconds:12,targetSide:3,phase:1});
    target = patron(3,300); patrons[0] = target;
    assert.equal(combat.recent(demo,12).size,0);
    assert.equal(hit(3,10,15,13),true);
    assert.equal(combat.recent(demo,16).size,0);
    patrons.push(patron(3,400));
    assert.equal(hit(3,10,15,17),false);
});
