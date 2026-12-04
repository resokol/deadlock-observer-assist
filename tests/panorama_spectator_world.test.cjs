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
    const core = panel('Team1Core', 'Panel', ['Icon','Team1','Core','Alive']);
    const titan = panel('Team1Titan', 'Panel', ['Icon','Team1','Titan']);
    const objectives = panel('ObjectivesMap','CitadelObjectivesMap',['ThreeLane'],[amber,removed,fourth,unused,core,titan]);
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
    const fill=panel('','Panel',['ProgressBarLeft']);fill.actuallayoutwidth=145;
    const bar=panel('healthbar_progress','ProgressBarWithMiddle',[],[fill]);bar.actuallayoutwidth=200;
    const throne=panel('','Panel',['objective','is_active','is_titan','is_weakened'],[bar]);
    const hpPanel=panel('objectives_health_friendly','TeamObjectiveHealthPanel',[],[
        panel('team_enemy_container','Panel',[],[panel('base_boss_container','Panel',[],[throne])]),
    ]);
    const unrelated=panel('UnrelatedHud','Panel');
    const hpEnemy=panel('objectives_health_enemy','TeamObjectiveHealthPanel');
    const objectiveBranch=panel('ObjectiveHealthWrapper','Panel',[],[hpPanel,hpEnemy,unrelated]);
    hpPanel.style.opacity='0.82';
    hpEnemy.visible=false; // native combat visibility remains game-controlled
    const root = panel('Hud','Panel',[],[top,minimap,pause,objectiveBranch]);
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
    assert.equal(packet.teams[0].structures.base,true);
    assert.equal(packet.teams[0].structures.titan,false);
    assert.equal(packet.teams[1].structures.base,undefined);
    assert.equal(packet.teams[1].structures.titan,undefined);
    assert.equal(packet.paused,false);
    assert.deepEqual(packet.patronHealth,{3:{phase:1,percent:73}});
    assert.equal(hpPanel.style.opacity,'0.0','never render a stock objective strip, even without selection');
    assert.equal(packet.nativeObjectiveHealthFallback,undefined);
    assert.equal(packet.objectiveBars[0].kind,'patron');
    assert.equal(packet.objectiveBars[0].percent,73);
    // Missing/returning readings never cause the stock strip to flash.
    fill.actuallayoutwidth=0;
    assert.equal(snapshot().objectiveBars.length,0);
    assert.equal(hpPanel.style.opacity,'0.0');
    fill.actuallayoutwidth=145;
    assert.equal(snapshot().objectiveBars[0].percent,73);
    assert.equal(hpPanel.style.opacity,'0.0');
    assert.equal(objectiveBranch.style.opacity,'0.0','native objective wrapper need not be rendered');
    assert.equal(hpEnemy.style.opacity,'0.0');
    assert.equal(unrelated.style.opacity,undefined,'unrelated siblings remain hidden by their wrapper');
    assert.equal(hpEnemy.visible,false,'native visibility is never forced');
    assert.equal(icon.style.washColor,'#aa2211');
    assert.equal(neutral.style.washColor,undefined);
    assert.equal(canvas.style.washColor,undefined);
    pause.classes.add('gameIsPaused');
    guardian.classes.delete('team1');guardian.classes.add('team2');
    assert.equal(snapshot().paused,true);
    assert.equal(icon.style.washColor,'#3344ff');
    amber.classes.delete('Alive');fourth.classes.delete('Alive');core.classes.delete('Alive');
    assert.equal(snapshot().teams[0].structures,undefined,'an uninitialized map is not an all-destroyed result');
    objectives.classes.delete('ThreeLane');objectives.classes.add('FourLane');
    assert.deepEqual(snapshot().teams[1].structures.guardians,[null,true,null,null]);
});


test('native minimap colors preserve all marker and canvas colors despite custom broadcast palette', () => {
    const icon = panel('BossHealth', 'Panel', ['boss_image']);
    icon.style.washColor = '#ffff00';
    const guardian = panel('A', 'Panel', ['map_button','boss','boss_icon_t1','team1'], [icon]);
    const background = panel('BackgroundImage', 'Panel');
    background.style.backgroundColor = '#eeee00';
    const hero = panel('B', 'Panel', ['map_button','player','team1'], [background]);
    const canvas = panel('canvas','UICanvas');
    const oldCanvasColor = '#ffffee';
    canvas.style.washColor = oldCanvasColor;
    const minimap = panel('minimap_persp','Panel',['TeamSpectator'],[guardian,hero,canvas]);
    const root = panel('Hud','Panel',[],[minimap]);
    let tick, now=2000;
    const configured = source.replace('const nativeHudOptions = null;',
        'const nativeHudOptions = {nativeMinimapColors:true,minimapTeamColors:{left:"#aa2211",right:"#3344ff"}};')
        .replace('const wantsMinimapOnly = false;', 'const wantsMinimapOnly = true;');
    vm.runInNewContext(configured,{Date:{now:()=>now},$:{
        GetContextPanel:()=>root, Schedule:(_,fn)=>{tick=fn;}, Msg() {},
    }});
    for (let i = 0; i < 3; i += 1) {
        now += 500; tick();
        assert.equal(icon.style.washColor, '#ffff00');
        assert.equal(background.style.backgroundColor, '#eeee00');
        assert.equal(canvas.style.washColor, oldCanvasColor);
    }
});

test('retains the existing native ObjectivesMap and its container in selective HUD mode only', () => {
    const icon = panel('Team1Tier1_1','Panel',['Icon','Team1','Tier1','Alive']);
    const destroyed = panel('Team2Tier1_3','Panel',['Icon','Team2','Tier1']);
    const objectiveCtn = panel('','Panel',['ObjectiveCtn'], [panel('','Panel',['IconCtn'],[icon,destroyed])]);
    objectiveCtn.style.visibility = 'collapse';
    const objectives = panel('ObjectivesMap','CitadelObjectivesMap',['ThreeLane','LiveGame'],[objectiveCtn]);
    objectives.style.visibility = 'collapse';
    const time = panel('GameTime','Label'); time.text = '10:00';
    const teams = panel('TeamsContainer','Panel');
    const top = panel('TopBar','CitadelHudTopBar',[],[objectives,time,teams]);
    const minimap = panel('minimap_persp','Panel',['TeamSpectator']);
    const root = panel('Hud','Panel',[],[top,minimap]);
    let tick, now=2000;
    const chunks = new Map(), packets = [];
    const configured = source.replace('const nativeHudOptions = null;', 'const nativeHudOptions = {nativeObjectives:true,nativeMinimapColors:true,minimapTeamColors:{left:"#aa2211",right:"#3344ff"}};')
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
    assert.equal(snapshot().nativeObjectivesVisible,true);
    assert.equal(objectives.style.visibility,'visible');
    assert.equal(objectiveCtn.style.visibility,'visible');
    assert.notEqual(top.style.opacity,'0.0');
    assert.equal(teams.style.opacity,'0.0');
    assert.equal(time.style.opacity,'0.0');
    assert.equal(icon.style.backgroundColor,'#aa2211');
    assert.equal(destroyed.style.backgroundColor,undefined);
    icon.classes.delete('Alive'); destroyed.classes.add('Alive');
    snapshot();
    assert.equal(icon.style.backgroundColor,'');
    assert.equal(destroyed.style.backgroundColor,'#3344ff');
    minimap.classes.delete('TeamSpectator');
    snapshot();
    assert.equal(objectives.style.visibility,'collapse');
    assert.equal(objectiveCtn.style.visibility,'collapse');
    assert.notEqual(teams.style.opacity,'0.0');
    assert.equal(destroyed.style.backgroundColor,'');

    // Reconnect while the old Hud remains in the root tree. Keep only the
    // fresh native objective widget and return no stale team-1 overrides.
    top.visible = false;
    minimap.visible = false;
    const nextIcon = panel('Team1Core','Panel',['Icon','Team1','Core','Alive']);
    const nextContainer = panel('','Panel',['ObjectiveCtn'],[nextIcon]);
    const nextObjectives = panel('ObjectivesMap','CitadelObjectivesMap',['FourLane','LiveGame'],[nextContainer]);
    const nextTime = panel('GameTime','Label'); nextTime.text = '03:00';
    const nextTop = panel('TopBar','CitadelHudTopBar',[],[nextObjectives,nextTime]);
    const nextMap = panel('minimap_persp','Panel',['TeamSpectator']);
    const nextHud = panel('Hud','Panel',[],[nextTop,nextMap]);
    root.children.push(nextHud); nextHud.parent = root;
    assert.equal(snapshot().nativeObjectivesVisible,true);
    assert.equal(nextObjectives.style.visibility,'visible');
    assert.equal(nextContainer.style.visibility,'visible');
    assert.equal(nextTime.style.opacity,'0.0');
    assert.equal(nextIcon.style.backgroundColor,'#aa2211');
    assert.equal(objectives.style.visibility,'collapse');
});

test('native kill is forwarded without the roster interval and later souls enrich the same event', () => {
    const time = panel('GameTime','Label'); time.text = '12:00';
    const top = panel('TopBar','CitadelHudTopBar',[],[time]);
    const minimap = panel('minimap_persp','Panel',['TeamSpectator']);
    const feed = panel('EventFeed','Panel');
    const root = panel('Hud','Panel',[],[top,minimap,panel('DataFeed','Panel',[],[feed])]);
    const killerName = panel('','Label',['killerInfo']); killerName.text = 'A';
    const gold = panel('','Label',['gold']); gold.text = '—';
    const victimName = panel('','Label',['victimInfo']); victimName.text = '{s:victim}';
    const row = panel('kill','CitadelHudInfoFeed',['enemyDied','hasGold'],[
        panel('KillerContainer','Panel',['team_1'],[killerName,gold]),
        panel('VictimContainer','Panel',['team_2'],[victimName]),
    ]);
    let tick, now=2000;
    const chunks = new Map(), packets = [];
    vm.runInNewContext(source,{Date:{now:()=>now},$:{
        GetContextPanel:()=>root, Schedule:(_,fn)=>{tick=fn;},
        Msg(text) {
            const prefix='[DOA-TELEMETRY-PART] ';
            if (!text.startsWith(prefix)) return;
            const p=JSON.parse(text.slice(prefix.length));
            if (!chunks.has(p.sequence)) chunks.set(p.sequence,[]);
            const parts=chunks.get(p.sequence); parts[p.index]=p.part;
            if (parts.filter(Boolean).length===p.total) packets.push(JSON.parse(parts.join('')));
        },
    }});
    const advance = ms => {now+=ms; tick();};
    const deltas = () => packets.filter(p=>p.kind==='world-feed-delta');
    tick(); // Empty active feed, not an old reconnect row.
    feed.children.push(row); row.parent=feed;
    advance(25);
    assert.equal(deltas().length, 0);
    victimName.text='B';
    advance(25);
    assert.equal(deltas().length, 1, 'confirmed kill emitted in <=50 ms');
    const first = deltas()[0].events[0];
    assert.equal(first.actor,'A');
    assert.equal(first.target,'B');
    assert.equal(first.at,now);
    assert.equal(packets.filter(p=>p.kind==='roster').length,1,'does not wait for or force full roster');
    gold.text = '125';
    advance(50);
    assert.equal(deltas().length,2);
    const enriched=deltas()[1].events[0];
    assert.equal(enriched.id,first.id);
    assert.equal(enriched.at,first.at);
    assert.equal(enriched.souls,125);
    row.visible=false;
    advance(50);
    row.visible=true;
    advance(50);
    assert.equal(deltas().length,2,'transient visibility never adds duplicate or renews expiry');
    const second = panel('kill2','CitadelHudInfoFeed',['enemyDied'],[
        panel('KillerContainer','Panel',['team_1'],[killerName]),
        panel('VictimContainer','Panel',['team_2'],[victimName]),
    ]);
    feed.children.push(second);second.parent=feed;
    advance(50);
    assert.equal(deltas().length,3);
    assert.notEqual(deltas()[2].events[0].id,first.id,'distinct native row remains a distinct event');
});

test('native world feed follows the current spectator HUD and clears old events on replay seek', () => {
    const row = (actor,target) => {
        const a=panel('','Label',['killerInfo']); a.text=actor;
        const b=panel('','Label',['victimInfo']); b.text=target;
        return panel('kill','CitadelHudInfoFeed',['enemyDied'],[
            panel('KillerContainer','Panel',['team_1'],[a]),
            panel('VictimContainer','Panel',['team_2'],[b]),
        ]);
    };
    const make = () => {
        const time=panel('GameTime','Label'); time.text='12:00';
        const feed=panel('EventFeed','Panel');
        const minimap=panel('minimap_persp','Panel',['TeamSpectator']);
        const hud=panel('Hud','Panel',[],[panel('TopBar','Panel',[],[time]),minimap,panel('DataFeed','Panel',[],[feed])]);
        return {hud,feed,time};
    };
    const old=make(), fresh=make();
    const root=panel('Base','Panel',[],[old.hud]);
    let tick, now=2000;
    const chunks=new Map(), packets=[];
    vm.runInNewContext(source,{Date:{now:()=>now},$:{
        GetContextPanel:()=>root,Schedule:(_,fn)=>{tick=fn;},
        Msg(text) {
            const prefix='[DOA-TELEMETRY-PART] ';
            if (!text.startsWith(prefix)) return;
            const p=JSON.parse(text.slice(prefix.length));
            if (!chunks.has(p.sequence)) chunks.set(p.sequence,[]);
            const parts=chunks.get(p.sequence);parts[p.index]=p.part;
            if (parts.filter(Boolean).length===p.total) packets.push(JSON.parse(parts.join('')));
        },
    }});
    const add=(feed,entry)=>{feed.children.push(entry);entry.parent=feed;};
    const advance=ms=>{now+=ms;tick();};
    const deltas=()=>packets.filter(p=>p.kind==='world-feed-delta');
    tick();
    add(old.feed,row('Old','Old target'));advance(50);
    assert.equal(deltas().length,1);
    old.hud.visible=false;
    // Old stock row from the new HUD initial state must never acquire a fresh timestamp.
    add(fresh.feed,row('Already rendered','Target'));
    root.children.push(fresh.hud);fresh.hud.parent=root;
    advance(200);
    assert.equal(packets.findLast(p=>p.kind==='world-feed').events.length,0);
    assert.equal(deltas().length,1);
    add(old.feed,row('Ignored','Other'));add(fresh.feed,row('Live','Target'));
    advance(50);
    assert.equal(deltas().length,2);
    assert.equal(deltas()[1].events[0].actor,'Live');
    fresh.time.text='11:00';advance(50);
    assert.equal(packets.findLast(p=>p.kind==='world-feed').events.length,0);
    assert.equal(deltas().length,2);
    add(fresh.feed,row('After seek','Target'));advance(50);
    assert.equal(deltas().length,3);
    assert.equal(deltas()[2].events[0].actor,'After seek');
});

test('measures active native Patron bars in their confirmed spectator team and stage only', () => {
    const make = (classes,width,filledWidth) => {
        const fill=panel('','Panel',['ProgressBarLeft']);fill.actuallayoutwidth=filledWidth;
        const bar=panel('healthbar_progress','ProgressBarWithMiddle',[],[fill]);bar.actuallayoutwidth=width;
        return {objective:panel('','Panel',['objective','is_titan','is_active',...classes],[bar]),bar,fill};
    };
    const a=make([],200,130), b=make(['is_weakened'],100,30);
    const left=panel('base_boss_container','Panel',[],[a.objective]);
    const right=panel('base_boss_container','Panel',[],[b.objective]);
    const groups=panel('objectives_health_friendly','TeamObjectiveHealthPanel',[],[
        panel('team_friendly_container','Panel',[],[left]),
        panel('team_enemy_container','Panel',[],[right]),
    ]);
    const hud=panel('Hud','Panel',[],[groups]);
    const native=fs.readFileSync(path.join(__dirname,'../observer_assist/panorama/native_objectives.js'),'utf8');
    const read=()=>JSON.parse(vm.runInNewContext(native+'\nJSON.stringify(doaPatronHealth(hud))',{hud}));
    assert.deepEqual(read(),{2:{phase:0,percent:65},3:{phase:1,percent:30}});
    a.objective.classes.add('ObjectiveInvulnerable'); b.objective.classes.add('is_transforming');
    assert.deepEqual(read(),{2:{phase:0,unavailable:true},3:{phase:2,unavailable:true}});
    a.objective.classes.delete('ObjectiveInvulnerable'); a.fill.actuallayoutwidth=210;
    b.objective.classes.delete('is_transforming'); b.objective.classes.add('is_dead');
    assert.deepEqual(read(),{2:{phase:0},3:{phase:1,unavailable:true}});
    a.objective.classes.add('out_of_combat');
    assert.deepEqual(read(),{3:{phase:1,unavailable:true}});
    a.objective.classes.delete('out_of_combat');a.fill.actuallayoutwidth=100;
    const duplicate=make([],100,50).objective;duplicate.parent=left;left.children.push(duplicate);
    assert.deepEqual(read(),{3:{phase:1,unavailable:true}});
});

test('retains only the verified native minimap during the bounded pre-end cinematic and reports actual loss', () => {
    const time=panel('GameTime','Label');time.text='31:00';
    const core=panel('Team1Core','Panel',['Icon','Team1','Core','Alive']);
    const guardian=panel('Team2Tier1_1','Panel',['Icon','Team2','Tier1','Alive']);
    const objectives=panel('ObjectivesMap','CitadelObjectivesMap',['ThreeLane'],[core,guardian]);
    const top=panel('TopBar','CitadelHudTopBar',[],[time,objectives]);
    const native=panel('hud_minimap','Panel');
    const container=panel('minimap_container','Panel',[],[native]);
    const map=panel('minimap_persp','Panel',['TeamSpectator'],[container]);
    const end=panel('MatchEnd','CitadelHudMatchEnd');
    const root=panel('Hud','Panel',[],[top,map,end]);
    let mapValid=true;map.IsValid=()=>mapValid;
    map.visible=container.visible=native.visible=true;
    map.actuallayoutwidth=container.actuallayoutwidth=native.actuallayoutwidth=240;
    map.actuallayoutheight=container.actuallayoutheight=native.actuallayoutheight=240;
    let tick,now=1000;
    const chunks=new Map(),packets=[];
    const configured=source.replace('const nativeHudOptions = null;','const nativeHudOptions = {elements:{minimap:true},minimapBackground:true};')
        .replace('const wantsMinimapOnly = false;','const wantsMinimapOnly = true;');
    vm.runInNewContext(configured,{Date:{now:()=>now},$:{
        GetContextPanel:()=>root,Schedule:(_,fn)=>{tick=fn;},
        Msg(text) {
            const prefix='[DOA-TELEMETRY-PART] ';
            if (!text.startsWith(prefix)) return;
            const p=JSON.parse(text.slice(prefix.length));
            if (!chunks.has(p.sequence)) chunks.set(p.sequence,[]);
            const parts=chunks.get(p.sequence);parts[p.index]=p.part;
            if (parts.filter(Boolean).length===p.total) packets.push(JSON.parse(parts.join('')));
        },
    }});
    const advance=ms=>{now+=ms;tick();return packets.filter(p=>p.kind==='minimap-state').at(-1);};
    const live=advance(250);
    assert.equal(live.visible,true);
    assert.equal(live.terminalUntil,undefined);
    // Verified Core falls and the engine hides the existing map before final screen.
    core.classes.delete('Alive');map.visible=false;
    const cinematic=advance(250);
    assert.equal(cinematic.generation,live.generation);
    assert(cinematic.terminalUntil>now);
    assert.equal(map.visible,true,'the same known panel is retained before official end');
    mapValid=false;
    const lost=advance(250);
    assert.equal(lost.visible,false);
    assert.equal(lost.terminalUntil,cinematic.terminalUntil,'genuine destruction permits only the original bounded snapshot');
    end.classes.add('MatchFinished');
    end.classes.add('ShowMatchEnd');
    const finished=advance(250);
    assert.equal(finished.ended,true);
    assert.equal(finished.terminalUntil,undefined);
});

test('minimap-only mode hides stock kill/assist impact popup without touching full HUD mode', () => {
    for (const only of [true,false]) {
        const minimap=panel('minimap_persp','Panel',['TeamSpectator']);
        const impact=panel('damage_impact','CitadelDamageImpact');
        const root=panel('Hud','Panel',[],[minimap,impact]);
        let tick,now=2000;
        const configured=source.replace('const wantsMinimapOnly = false;', 'const wantsMinimapOnly = '+only+';')
            .replace('const nativeHudOptions = null;', 'const nativeHudOptions = {};');
        vm.runInNewContext(configured,{Date:{now:()=>now},$:{GetContextPanel:()=>root,Schedule:(_,fn)=>{tick=fn;},Msg(){}}});
        now+=1000;tick();
        assert.equal(impact.style.opacity,only?'0.0':undefined);
    }
});

test('selective HUD preserves verified in-world HP but not unrelated panels or kill reward', () => {
    const minimap=panel('minimap_persp','Panel',['TeamSpectator']);
    const bar=panel('UnitHealthbar','Panel',['UnitHealthbarContainer']);
    const status=panel('UnitStatus','Panel',[],[panel('InfoHealthContainer','Panel',[],[
        panel('UnitHealthbarsContainer','Panel',[],[bar])])]);
    const unrelated=panel('other','Panel');
    const overhead=panel('World','Panel',['WindowRoot'],[status,unrelated]);
    const impact=panel('damage_impact','CitadelDamageImpact');
    const root=panel('Hud','Panel',[],[minimap,overhead,impact]);
    let tick,now=2000;
    const configured=source.replace('const wantsMinimapOnly = false;', 'const wantsMinimapOnly = true;')
        .replace('const nativeHudOptions = null;', 'const nativeHudOptions = {};');
    vm.runInNewContext(configured,{Date:{now:()=>now},$:{GetContextPanel:()=>root,Schedule:(_,fn)=>{tick=fn;},Msg(){}}});
    now+=1000;tick();
    assert.equal(overhead.style.opacity,undefined);
    assert.equal(status.style.opacity,undefined);
    assert.equal(bar.style.opacity,undefined);
    assert.equal(unrelated.style.opacity,'0.0');
    assert.equal(impact.style.opacity,'0.0');
});


test('preserves the actual native critical indicator without KILL/ASSIST portrait or reward',()=>{
    const minimap=panel('minimap_persp','Panel',['TeamSpectator']);
    const crit=panel('','Label',['criticalLabel']);
    const reward=panel('KillAssistContainer','Panel');
    const art=panel('heroBadge','CitadelHeroBadge');
    const row=panel('','Panel',['damageImpactInstance','Critical'],[art,crit,reward]);
    const dead=panel('','Panel',['damageImpactInstance','killed'],[panel('KillAssistContainer','Panel')]);
    const impact=panel('damage_impact','CitadelDamageImpact',[],[panel('damageImpactInfo','Panel',[],[row,dead])]);
    const root=panel('Hud','Panel',[],[minimap,impact]);
    let tick,now=2000;
    const configured=source.replace('const wantsMinimapOnly = false;', 'const wantsMinimapOnly = true;')
        .replace('const nativeHudOptions = null;', 'const nativeHudOptions = {};');
    vm.runInNewContext(configured,{Date:{now:()=>now},$:{GetContextPanel:()=>root,Schedule:(_,fn)=>{tick=fn;},Msg(){}}});
    now+=1000;tick();
    assert.equal(impact.style.opacity,undefined);
    assert.equal(crit.style.opacity,undefined);
    assert.equal(reward.style.opacity,'0.0');
    assert.equal(art.style.opacity,'0.0');
    assert.equal(dead.style.opacity,'0.0');
});

test('reads native investment immediately, independent of SourceTV items',()=>{
    const make=(id,min,max,value)=>{const b=panel('ProgressBar','ProgressBar');Object.assign(b,{min,max,value});return panel(id,'CitadelHudSingleItemBarGraph',[],[b]);};
    const graph=panel('ItemBarGraph','CitadelHudItemBarGraph',[],[make('WeaponBarContainer',0,100,37),
        make('ArmorBarContainer',0,100,0),make('TechBarContainer',0,100,91)]);
    const row=panel('Player','CitadelHudTopBarPlayer',[],[graph]);
    const root=panel('Hud','Panel');
    const sandbox={Date:{now:()=>2000},$:{GetContextPanel:()=>root,Schedule(){},Msg(){}}};
    const exposed=source.replace(/    \$\.Schedule\(sampleInterval, sample\);\r?\n\}\)\(\);/,'    globalThis.readInvestment=nativeInvestment;\n    $.Schedule(sampleInterval, sample);\n})();');
    vm.runInNewContext(exposed,sandbox);
    assert.deepEqual(JSON.parse(JSON.stringify(sandbox.readInvestment(row))),{weapon:3700,vitality:0,spirit:9100});
});
