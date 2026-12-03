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
