const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const read = row => {
    const filename = path.join(__dirname, '../observer_assist/panorama/native_objectives.js');
    return JSON.parse(vm.runInNewContext(fs.readFileSync(filename, 'utf8') +
        '\nJSON.stringify(doaReadNativeObjectiveRow(row))', { row }));
};

function panel(paneltype, classes, children = [], props = {}) {
    return {
        paneltype,
        IsValid: () => true,
        BHasClass: name => classes.includes(name),
        descendants: () => children.flatMap(child => [child, ...child.descendants()]),
        FindChildrenWithClassTraverse(name) {
            return this.descendants().filter(child => child.BHasClass(name));
        },
        FindChildTraverse(id) { return this.descendants().find(child => child.id === id); },
        ...props,
    };
}

function feedRow(classes, { actor, target, gold, victimGold, paneltype = 'CitadelHudInfoFeed' } = {}) {
    function section(id, info, player, value) {
        const labels = [panel('Label', [info, 'personaName'], [], { text: player?.name })];
        if (value !== undefined) {
            labels.push(panel('Panel', ['gold'], [panel('Label', ['gold'], [], { text: value })]));
        }
        return panel('Panel', player?.classes ?? [], labels, { id });
    }
    return panel(paneltype, classes, [
        section('KillerContainer', 'killerInfo', actor, gold),
        section('VictimContainer', 'victimInfo', target, victimGold),
    ]);
}

test('reads exact displayed souls only from the killer award on a player kill', () => {
    const actor = { name: ' Amber observer ', classes: ['team_1'] };
    const target = { name: 'Sapphire observer', classes: ['team_2'] };
    const row = feedRow(['enemyDied', 'hasGold'], { actor, target, gold: '1\u202f245', victimGold: '999' });
    assert.deepEqual(read(row), {
        kind: 'kill', actor: 'Amber observer', actorSide: 2,
        target: 'Sapphire observer', targetSide: 3, souls: 1245,
    });

    assert.equal(read(feedRow(['enemyDied'], { actor, target, gold: '42' })).souls, null);
    assert.equal(read(feedRow(['enemyDied', 'hasGold'], { actor, target, gold: '1.2k' })).souls, null);
    assert.equal(read(feedRow(['enemyDied', 'hasGold'], { actor, target, victimGold: '82' })).souls, null);
});

test('reads Urn rows with and without an explicitly reported actor', () => {
    const actor = { name: 'Проводник', classes: ['team_2'] };
    const pickup = feedRow(['IdolPickedUp'], { actor, target: { name: 'Spirit Urn' } });
    const delivery = feedRow(['IdolReturned', 'hasGold'], { actor, gold: '0' });
    const teamDelivery = feedRow(['IdolReturned', 'noKiller', 'hasGold'], {
        actor, gold: '500', target: { name: 'Amber delivered the Spirit Urn', classes: ['team_1'] },
    });

    assert.deepEqual(read(pickup), {
        kind: 'urnPickup', actor: 'Проводник', actorSide: 3, target: null, targetSide: null, souls: null,
    });
    assert.deepEqual(read(delivery), {
        kind: 'urnDelivery', actor: 'Проводник', actorSide: 3, target: null, targetSide: null, souls: 0,
    });
    assert.deepEqual(read(teamDelivery), {
        kind: 'urnDelivery', actor: null, actorSide: null, target: null, targetSide: null, souls: null,
    });
});

test('excludes non-player rows and keeps unreported actor and team unknown', () => {
    assert.equal(read(feedRow(['bossDied', 'hasGold'], { gold: '500' })), null);
    assert.equal(read(feedRow(['SoulBagPickup', 'hasGold'], { gold: '500' })), null);
    assert.equal(read(feedRow(['enemyDied'], { paneltype: 'CitadelHudBossKilled' })), null);
    const worldKill = feedRow(['teammateDied', 'noKiller'], {
        actor: { name: '{s:killer_name}', classes: ['team_1'] },
        target: { name: 'Confirmed player', classes: ['team_1', 'team_2'] },
    });
    assert.deepEqual(read(worldKill), {
        kind: 'kill', actor: null, actorSide: null, target: 'Confirmed player', targetSide: null, souls: null,
    });
});

test('urn carrier requires a unique held player marker and a matching new pickup or stable spectator selection', () => {
    const source = fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/native_objectives.js'), 'utf8');
    const readCarrier = vm.runInNewContext(source + '\n;doaUrnCarrierReader()');
    const a = {}, b = {}, map = {}, otherMap = {};
    const pickup = {name:'A', side:2};
    assert.equal(readCarrier(map, a, 2, null, null), null); // unowned observation after reconnect
    assert.equal(readCarrier(map, a, 2, pickup, null).name, 'A');
    assert.equal(readCarrier(map, a, 2, null, null).name, 'A');
    assert.equal(readCarrier(map, b, 2, null, null), null); // same team, different marker
    assert.equal(readCarrier(map, b, 2, {name:'Other', side:3}, null), null);
    assert.equal(readCarrier(map, b, 2, null, pickup), null);
    assert.equal(readCarrier(map, b, 2, null, pickup).name, 'A');
    assert.equal(readCarrier(map, null, null, null, null), null); // drop
    assert.equal(readCarrier(map, b, 2, null, null), null);
    assert.equal(readCarrier(map, b, 2, pickup, null).name, 'A');
    assert.equal(readCarrier(otherMap, b, 2, null, null), null);
});

test('awaits a confirmed player identity instead of logging an incomplete kill', () => {
    const actor = {name:'A', classes:['team_1']}, target = {name:'B', classes:['team_2']};
    assert.equal(read(feedRow(['enemyDied'], {actor})), null);
    assert.equal(read(feedRow(['enemyDied'], {target})), null);
    assert.equal(read(feedRow(['enemyDied'], {actor:{name:'{s:killer_name}'}, target})), null);
    assert.equal(read(feedRow(['killedSelf'], {target})).target, 'B');
});

test('reads HP only from the active neutral roar-threshold health bar and not its shield or damage animation', () => {
    const file = path.join(__dirname, '../observer_assist/panorama/native_objectives.js');
    const read = vm.runInNewContext(fs.readFileSync(file, 'utf8') + '\ndoaMidBossPercent');
    const fill = panel('Panel',['ProgressBarLeft'],[],{actuallayoutwidth:96});
    const progress = panel('ProgressBarWithMiddle',[],[fill,panel('Panel',['ProgressBarMiddle'])],
        {id:'healthbar_progress',actuallayoutwidth:240});
    const tags = ['objective','is_active','show_roar_threshold'];
    const objective = panel('Panel', tags, [progress]);
    const hud = panel('Hud',[],[panel('TeamObjectiveHealthPanel',[],[panel('Panel',['neutral'],[objective],
        {id:'team_neutral_container'})],{id:'objectives_health_friendly'})]);
    assert.equal(read(hud),40);
    fill.actuallayoutwidth=250; assert.equal(read(hud),null);
    fill.actuallayoutwidth=96; tags.pop(); assert.equal(read(hud),null);
});

test('native objective progress retains subpercent movement before the next roster refresh', () => {
    const source = fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/native_objectives.js'), 'utf8');
    const read = vm.runInNewContext(source+'\n;doaObjectiveBasisPoints');
    const bar = panel('ProgressBarWithMiddle',[],[],{id:'healthbar_progress', min:0,max:13000,value:12818});
    const objective = panel('Panel', ['objective','is_active','show_roar_threshold'], [bar]);
    assert.equal(read(objective),9860);
    bar.value=12807;
    assert.equal(read(objective),9852);
});

test('spectator feed can read a kill from populated dialog variables before persona labels render', () => {
    const source = fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/native_objectives.js'), 'utf8');
    const row = feedRow(['enemyDied'],{actor:{name:'{s:killer_name}',classes:['team_1']},
                                      target:{name:'{s:victim_name}',classes:['team_2']}});
    const names = {'{s:killer_name}':'Alice','{s:victim_name}':'Bob'};
    const event=vm.runInNewContext(source+'\ndoaReadNativeObjectiveRow(row)',{row,$:{Localize:key=>names[key]}});
    assert.equal(event.actor,'Alice');
    assert.equal(event.target,'Bob');
});

test('read-only spectator skills and item images remain independent of selected player', () => {
    const source=fs.readFileSync(path.join(__dirname,'../observer_assist/panorama/roster_loadout.js'),'utf8');
    const skills=[0,1,2,3].map(i=>panel('CitadelAbilityIcon',['Tier'+i,'cooling_down'],
        [panel('Label',['cooldown_timer'],[],{text:'53'})],{id:'AbilityButton'+(i+1)}));
    const mods=panel('Panel',[],[panel('Panel',[],[panel('Panel',['mod_icon_single_container'],[
        panel('Image',[],[],{id:'ModIconImage',src:'s2r://panorama/images/shop/test_item_png.vtex'})])],
        {id:'ModIconsContainer'})],{id:'mod_universal'});
    const card=panel('Panel',[],[mods,...skills]);
    const read=vm.runInNewContext(source+'\ndoaCardLoadout');
    const value=read(card,{unlocked:true,ready:false});
    assert.equal(value.ultimate.cooldown,53);
    assert.deepEqual([...value.cardRanks],[0,1,2,3]);
    assert.deepEqual([...value.cardItems],['test_item']);
    assert.equal(read(card,{unlocked:false}).ultimate,undefined);
    assert.equal(read(card,{ready:true}).ultimate,undefined);
});

test('neutral spectator death requires a player label and team on both sides', () => {
    const row = feedRow([], {actor:{name:'A',classes:['team_1']},target:{name:'B',classes:['team_2']}});
    assert.equal(read(row),null);
    const lookup=row.FindChildTraverse.bind(row);
    row.FindChildTraverse=id=>['KillerImage','VictimImage'].includes(id)?panel('Image',[]):lookup(id);
    assert.equal(read(row).kind,'kill');
    assert.equal(read(row).target,'B');
    lookup('VictimContainer').BHasClass=name=>name==='team_1';
    assert.equal(read(row),null);
});

test('both damaged base Patrons support a named spectator bar with no titan class', () => {
    const source=fs.readFileSync(path.join(__dirname,'../observer_assist/panorama/native_objectives.js'),'utf8');
    const read=vm.runInNewContext(source+'\ndoaPatronHealth');
    const names=[];
    const teams=['friendly','enemy'].map((team,i)=>{
        const name=panel('Label',[],[],{id:'name',text:['Hidden King','Архиматерь'][i]});
        names.push(name);
        const hp=panel('ProgressBar',[],[],{id:'healthbar_progress',value:[0.6,0.45][i]});
        const row=panel('Panel',['objective','on_damaged'],[name,hp]);
        return panel('Panel',[],[panel('Panel',[],[row],{id:'base_boss_container'})],{id:'team_'+team+'_container'});
    });
    const hud=panel('Hud',[],[panel('TeamObjectiveHealthPanel',[],teams,{id:'objectives_health_friendly'})]);
    assert.equal(read(hud)[2].percent,60);
    assert.equal(read(hud)[3].percent,45);
    assert.equal(read(hud)[2].patron,'king');
    assert.equal(read(hud)[3].patron,'archmother');
    names[0].text='Walker';
    assert.equal(read(hud)[2],undefined);
});

test('untrained is distinct from an unlocked zero-tier skill and the mini timer needs no camera', () => {
    const source=fs.readFileSync(path.join(__dirname,'../observer_assist/panorama/roster_loadout.js'),'utf8');
    const read=vm.runInNewContext(source+'\ndoaCardLoadout');
    const status=panel('Panel',[],[panel('Label',['cooldown_timer'],[],{text:'53,5'})],{id:'UltimateStatus'});
    const card=panel('Panel',[],[status,...['trained','not_trained'].map((cls,i)=>
        panel('CitadelAbilityIcon',['Tier0',cls],[],{id:'AbilityButton'+(i+1)}))]);
    const data=read(card,{unlocked:true,ready:false});
    assert.deepEqual([...data.cardTrained],[true,false]);
    assert.deepEqual([...data.cardRanks],[0,0]);
    assert.equal(data.ultimate.cooldown,53.5);
    assert.equal(read(card,{unlocked:true,ready:true}).ultimate,undefined);
    assert.equal(read(card,{unlocked:false,ready:false}).ultimate,undefined);
});

test('all twelve fourth slots resolve localized and dialog timers without selecting a player', () => {
    const source=fs.readFileSync(path.join(__dirname,'../observer_assist/panorama/roster_loadout.js'),'utf8');
    const read=vm.runInNewContext(source+'\ndoaCardLoadout',{doaPlayerVariable:p=>p.bound});
    for (let i=0;i<12;i++) {
        const value = 60+i;
        const props = [{text:'1:'+String(i).padStart(2,'0')},{text:value+'s'},{text:value+' с'},{bound:String(value)}][i%4];
        const labels = ['cooldown_timer','cooldownSeconds'].map(cls=>panel('Label',[cls],[],props));
        const icon=panel('CitadelAbilityIcon',[],labels,{id:'AbilityButton4'});
        const card=panel('Panel',[],[icon]);
        assert.equal(read(card,{unlocked:true,ready:false}).ultimate.cooldown,value);
        labels[1].text='10';
        assert.equal(read(card,{unlocked:true,ready:false}).ultimate,undefined);
    }
});

test('mini-icon reads its own ability binding or radial mask without selecting the hero',()=>{
    const source=fs.readFileSync(path.join(__dirname,'../observer_assist/panorama/roster_loadout.js'),'utf8');
    const read=vm.runInNewContext(source+'\ndoaCardLoadout',{doaPlayerVariable:(p,k)=>p[k]});
    const mask=panel('Panel',[],[],{id:'cooldown_mask',style:{clip:'radial(50% 50%, 0deg, -187.25deg)'}});
    const ability=panel('CitadelAbilityIcon',['cooling_down'],[mask],{'{d:cooldown_sec}':'52'});
    mask.GetParent=()=>ability;
    const card=panel('Panel',[],[panel('Panel',[],[panel('Panel',[],[ability],{id:'UltimateAbilityIconMini'})],{id:'UltimateStatus'})]);
    const flags={unlocked:true,ready:false};
    assert.equal(read(card,flags).ultimate.cooldown,52);
    delete ability['{d:cooldown_sec}'];
    assert.equal(read(card,flags).ultimate.sweepDegrees,187.25);
    assert.equal(read(card,{...flags,ready:true}).ultimate,undefined);
    mask.style.clip='none';
    assert.equal(read(card,flags).ultimate,undefined);
});

test('spectator wrapper and a collapsed empty boss container do not lose active team HP', () => {
    const source=fs.readFileSync(path.join(__dirname,'../observer_assist/panorama/native_objectives.js'),'utf8');
    const read=vm.runInNewContext(source+'\ndoaPatronHealth');
    const team=(id, text, value, classes=[]) => {
        const name = panel('Label',[],[],{id:'name',text});
        const hp = panel('ProgressBarWithMiddle',[],[],{id:'healthbar_progress',min:0,max:10000,value});
        const row = panel('Panel',['objective','is_titan','is_active',...classes],[name,hp]);
        const placeholder = panel('Panel',['group_container'],[],{id:'base_boss_container',visible:false});
        const retired = panel('Panel',['objective','is_titan','is_dead'],[],{visible:false});
        return panel('Panel',['team_container'],[placeholder,retired,row],{id});
    };
    const teams=[team('team_friendly_container','The Archmother',7020),
                 team('team_enemy_container','The Hidden King',1850,['is_weakened'])];
    const hud=panel('Hud',[],[panel('Panel',[],teams,{id:'objectives_health_friendly'})]);
    assert.deepEqual(JSON.parse(JSON.stringify(read(hud))),{
        2:{phase:0,percent:70,patron:'archmother'},3:{phase:1,percent:19,patron:'king'}});
    const numbered=panel('Hud',[],[panel('Panel',[],[team('team_1_container','The Hidden King',4100),
        team('team_2_container','The Archmother',10000)],{id:'objectives_health_friendly'})]);
    assert.deepEqual(JSON.parse(JSON.stringify(read(numbered))),{
        2:{phase:0,percent:41,patron:'king'},3:{phase:0,percent:100,patron:'archmother'}});
    const fixture=team('team_friendly_container','The Archmother',8800,['out_of_combat']);
    const hidden=panel('Hud',[],[panel('Panel',[],[fixture],{id:'objectives_health_friendly'})]);
    assert.equal(read(hidden)[2]?.percent, undefined);
});
