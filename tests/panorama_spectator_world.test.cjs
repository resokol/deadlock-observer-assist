const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const source = ['spectator_slots.js', 'native_hud_elements.js', 'native_objectives.js', 'health_sampler.js']
    .map(name => fs.readFileSync(path.join(__dirname, '../observer_assist/panorama', name), 'utf8')).join('\n');

function panel(id, type, tags = [], children = []) {
    const classes = new Set(tags);
    const p = {
        id, paneltype: type, classes, style: {}, children, IsValid: () => true,
        BHasClass: name => classes.has(name), GetParent: () => p.parent,
        GetChildCount: () => children.length, GetChild: i => children[i],
        FindChildTraverse: name => children.map(c => c.id === name ? c : c.FindChildTraverse(name)).find(Boolean),
        FindChildrenWithClassTraverse: name => children.flatMap(c =>
            [...(c.classes.has(name) ? [c] : []), ...c.FindChildrenWithClassTraverse(name)]),
    };
    for (const child of children) child.parent = p;
    return p;
}

test('reads the live native three-lane objective map and actual pause state; tints only owned lane icons', () => {
    const amber = panel('Team1Tier1_1', 'Panel', ['Icon', 'Team1', 'Tier1','Alive']);
    const removed = panel('Team1Tier1_3', 'Panel', ['Icon','Team1','Tier1']);
    const fourth = panel('Team2Tier2_4', 'Panel', ['Icon','Team2','Tier2','Alive']);
    const unused = panel('Team2Tier1_2', 'Panel', ['Icon','Team2','Tier1','Alive']);
    const objectives = panel('ObjectivesMap','CitadelObjectivesMap',['ThreeLane'],[amber,removed,fourth,unused]);
    const time = panel('GameTime','Label'); time.text='10:00';
    const top = panel('TopBar','CitadelHudTopBar',[],[objectives,time]);
    const label = panel('PausedLabel','Label');
    const pause = panel('PausedInfo','CitadelPaused',[],[panel('PausedGameContainer','Panel',[],[label])]);
    const icon = panel('BossHealth','Panel',['boss_image']);
    const guardian = panel('A','Panel',['map_button','boss','boss_icon_t1','team1'],[icon]);
    const neutral = panel('BossHealth','Panel',['boss_image']);
    const midBoss = panel('M','Panel',['map_button','boss','mid_boss'],[neutral]);
    const canvas = panel('canvas','UICanvas');
    const minimap = panel('minimap_persp','Panel',['TeamSpectator'],[guardian,midBoss,canvas]);
    const root = panel('Hud','Panel',[],[top,minimap,pause]);
    let tick, now=2000;
    const chunks = new Map(), packets = [];
    const configured = source.replace('const nativeHudOptions = null;', 'const nativeHudOptions = {minimapTeamColors:{left:"#aa2211",right:"#3344ff"}};')
        .replace('const wantsMinimapOnly = false;', 'const wantsMinimapOnly = true;');
    vm.runInNewContext(configured,{Date:{now:()=>now},$:{
        GetContextPanel:()=>root, Schedule:(_,fn)=>{tick=fn;},
        Msg(text) {
            const prefix = '[DOA-TELEMETRY-PART] ';
            if (!text.startsWith(prefix)) return;
            const part = JSON.parse(text.slice(prefix.length));
            if (!chunks.has(part.sequence)) chunks.set(part.sequence,[]);
            const parts=chunks.get(part.sequence); parts[part.index]=part.part;
            if (parts.filter(Boolean).length===part.total) packets.push(JSON.parse(parts.join('')));
        },
    }});
    const snapshot=()=>{now+=1000;tick();return packets.filter(p=>p.kind==='roster').at(-1);};
    let packet=snapshot();
    assert.deepEqual(packet.teams[0].structures.guardians,[true,false,null]);
    assert.deepEqual(packet.teams[1].structures.walkers,[null,null,true]);
    assert.equal(packet.paused,false);
    assert.equal(icon.style.washColor,'#aa2211');
    assert.equal(neutral.style.washColor,undefined);
    assert.equal(canvas.style.washColor,undefined);
    pause.classes.add('gameIsPaused');
    guardian.classes.delete('team1');guardian.classes.add('team2');
    assert.equal(snapshot().paused,true);
    assert.equal(icon.style.washColor,'#3344ff');
    amber.classes.delete('Alive');fourth.classes.delete('Alive');
    assert.equal(snapshot().teams[0].structures,undefined,'an uninitialized map is not an all-destroyed result');
    objectives.classes.delete('ThreeLane');objectives.classes.add('FourLane');
    assert.deepEqual(snapshot().teams[1].structures.guardians,[null,true,null,null]);
});
