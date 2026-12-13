import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import vm from 'node:vm';
import {playerEffects} from '../observer_assist/source_tv/objectives.mjs';
import {readAbilities, heroResource} from '../observer_assist/source_tv/player_upgrades.mjs';
import {controlKinds} from '../observer_assist/source_tv/control_catalog.mjs';

const entity = fields => ({getField: key => fields[key]});
const prefix = 'm_CCitadelAbilityComponent.';

test('12 independent signature timers use simulation time and zero is a measured resource', () => {
    const pawns = new Map(), controllers = [];
    for (let i=1; i<=12; i++) {
        const handle = i+100;
        const controller = entity({m_iTeamNum:i<=6?2:3, m_nTickBase:6400, m_hHeroPawn:i});
        controllers.push(controller);
        pawns.set(i, entity({[prefix+'m_vecAbilities']:[handle], [prefix+'m_ResourceAbility.m_flCurrentValue']:0,
                            [prefix+'m_ResourceAbility.m_flMaxValue']:100}));
        pawns.set(handle, entity({m_nSubclassID:50+i, m_eAbilitySlot:6, m_flCooldownEnd:95+i}));
    }
    const demo = {getEntitiesByClassName: name => name === 'CCitadelPlayerController' ? controllers :
        [entity({'m_pGameRules.m_nTotalPausedTicks':320})], getEntityByHandle:h=>pawns.get(h),
        stringTableContainer:{getByName:()=>null}};
    const {now} = playerEffects(demo,64);
    assert.equal(now,95);
    for(let i=1;i<=12;i++) assert.deepEqual(readAbilities(demo,pawns.get(i),controllers[i-1],now).ultimate,{cooldown:i});
    for(const [id,kind] of [[19,'rage'],[64,'rage'],[78,'heat'],[86,'ink'],[87,'blood']])
        assert.deepEqual(heroResource(pawns.get(1),id),{kind,current:0,maximum:100});
    assert.equal(heroResource(entity({}),19),undefined);
    for(const fields of [{m_flCooldownEnd:95},{m_flCooldownEnd:110,m_bChanneling:true},
        {m_flCooldownEnd:120,m_bIsCoolingDownInternal:false},{}]) {
        pawns.set(101,entity({m_nSubclassID:51,m_eAbilitySlot:6,...fields}));
        assert.equal(readAbilities(demo,pawns.get(1),controllers[0],now).ultimate,undefined);
    }
    pawns.set(101,entity({m_nSubclassID:51,m_eAbilitySlot:6,m_flStoppedCooldownRemaining:9}));
    assert.deepEqual(readAbilities(demo,pawns.get(1),controllers[0],now).ultimate,{cooldown:9,stopped:true});
});

test('overlapping timed modifiers, untimed states, removal, invalid clocks and parents', () => {
    assert.equal(controlKinds.size,210);
    const entry = {entryType:1,parent:7,modifierSubclass:1398909042,lastAppliedTime:99.25,duration:1};
    const values=[entry,{...entry,modifierSubclass:678601943,duration:4},{...entry,entryType:2},
        {...entry,parent:9},{...entry,modifierSubclass:1234},{...entry,duration:0.25},{...entry,lastAppliedTime:101}];
    const hero=entity({'m_pModifierProp.m_bvEnabledStateMask':[(1<<20)|(1<<8)|(1<<14)],
                       'm_pModifierProp.m_bvDisabledStateMask':[1<<14]});
    const demo = {getEntitiesByClassName: name=>name==='CCitadelPlayerController'?
        [entity({m_iTeamNum:2,m_hHeroPawn:7,m_nTickBase:6400})]:[entity({'m_pGameRules.m_nTotalPausedTicks':0})],
        getEntityByHandle:()=>hero,stringTableContainer:{getByName:()=>({getEntries:()=>values.map(value=>({value}))})}};
    const data=playerEffects(demo,64);
    assert.equal(data.controls.size,1);
    assert.deepEqual(data.controls.get(7),[{kind:'stun',duration:1,secondsRemaining:0.25},
        {kind:'sleep',duration:4,secondsRemaining:3.25},{kind:'blind'}]);
    assert.deepEqual(playerEffects(demo,0).controls.get(7),[{kind:'blind'},{kind:'stun'}]);
});

test('native hero panels preserve localized decimals, empty slots, zero and blood without a maximum', () => {
    const code=fs.readFileSync(new URL('../observer_assist/panorama/hero_state.js',import.meta.url),'utf8');
    const read=vm.runInNewContext(code+'\ndoaHeroReadings');
    let kind='rage', text='0 / 100',active=false;
    const box={IsValid:()=>true,BHasClass:c=>kind===c,FindChildTraverse:()=>({text})};
    const ult={IsValid:()=>true,BHasClass:c=>c==='cooling_down'||active&&c==='active',
        FindChildrenWithClassTraverse:()=>[{text:'7,4'}]};
    const slots=[{},null,{},ult];
    const hud={FindChildTraverse:id=>({IsValid:()=>true,FindChildrenWithClassTraverse:()=>id==='ability_resource'?[box]:slots})};
    const value=()=>JSON.parse(JSON.stringify(read(hud)));
    assert.deepEqual(value(),{heroResource:{kind,current:0,maximum:100},ultimate:{cooldown:7.4}});
    kind='blood';text='42';active=true;
    assert.deepEqual(value(),{heroResource:{kind,current:42}});
    slots.shift();active=false;text='{d:ability_resource_int}';
    assert.deepEqual(value(),{});
});

test('controller timer survives missing ability entities in spectator broadcasts', () => {
    const read = fields => readAbilities({getEntityByHandle:()=>null}, entity({[prefix+'m_vecAbilities']:[33]}),
        {getField:k=>fields[k.replace('m_PlayerDataGlobal.','')]}, 708.3125).ultimate;
    const globals = {m_bUltimateTrained:true,m_flUltimateCooldownStart:690.296875,
        m_flUltimateCooldownEnd:860.296875,m_flUltimateStoppedCooldownRemaining:0};
    assert.deepEqual(read(globals),{cooldown:151.984375});
    assert.equal(read({...globals,m_bUltimateTrained:false}),undefined);
    assert.equal(read({...globals,m_flUltimateCooldownEnd:701}),undefined);
    assert.equal(read({...globals,m_flUltimateCooldownStart:709}),undefined);
    assert.deepEqual(read({...globals,m_flUltimateStoppedCooldownRemaining:17}),{cooldown:17,stopped:true});
});
