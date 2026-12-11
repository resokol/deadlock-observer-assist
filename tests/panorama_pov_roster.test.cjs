const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const script = ['spectator_slots.js','pov_roster.js'].map(name =>
    fs.readFileSync(path.join(__dirname,'../observer_assist/panorama',name),'utf8')).join('\n');

function fixture({standalone=false, intermediateIdentity=false, staleTop=false, duplicateLabels=false} = {}) {
    let matchId='150779937', spectator=true, finished=false;
    let clock=1_800_000_000_000, next;
    const messages=[];
    const panel=(id,parent,children={})=>({
        id,visible:true,IsValid:()=>true,GetParent:()=>parent,
        FindChildTraverse:name=>children[name]||null,
    });
    const outer=panel('Outer',null);
    const common=panel('Common',outer);
    const root=panel('Hud',common);
    if (intermediateIdentity) common.GetAttributeString=()=>matchId;
    root.BHasClass=c=>c==='TeamSpectator'&&spectator;
    const cards=[[],[]];
    const top=panel('TopBar',root);
    const minimap=panel('minimap_persp',root);
    const obsolete=panel('TopBar',root);
    if (staleTop) {
        root.GetChildCount=()=>2;
        root.GetChild=i=>[minimap,top][i];
    }
    for (let team=0;team<2;team++) {
        for (let index=0;index<6;index++) {
            const card=panel('TopBarPlayer'+index,top);
            card.paneltype='CitadelHudTopBarPlayer';
            card.FindChildrenWithClassTraverse=c=>c==='PlayerName'?[{text:'Игрок '+(team*6+index+1)}]:[];
            if (duplicateLabels) {
                const original=card.FindChildrenWithClassTraverse;
                card.FindChildrenWithClassTraverse=c=>{
                    const labels=original(c);
                    return labels.length ? [...labels,{text:labels[0].text}] : labels;
                };
            }
            card.BHasClass=c=>c==='SpectatorTarget'&&team===1&&index===2;
            // A mod may hide coordinates. The verified native card slot is enough.
            card.GetPositionWithinWindow=()=>({x:0});
            cards[team].push(card);
        }
    }
    const containers=cards.map(rows=>({GetChildCount:()=>rows.length,GetChild:i=>rows[i]}));
    top.FindChildTraverse=id=>id==='TeamFriendly'?{FindChildTraverse:()=>containers[0]}:
        id==='TeamEnemy'?{FindChildTraverse:()=>containers[1]}:null;
    const end=panel('MatchEnd',root);
    end.paneltype='CitadelHudMatchEnd';
    end.BHasClass=c=>finished&&['ShowMatchEnd','MatchFinished',finished].includes(c);
    root.FindChildTraverse=id=>({TopBar:staleTop?obsolete:top, minimap_persp:staleTop?minimap:null, MatchEnd:end,
        ClientServerDebugStats:intermediateIdentity?null:{text:'Match ID '+matchId}})[id]||null;
    vm.runInNewContext(standalone ? script.replace('const useHudMatchId = false;', 'const useHudMatchId = true;') : script, {$:{GetContextPanel:()=>root,Localize:(token,p)=>p.dialog?.[token] ?? token,Schedule:(_,fn)=>next=fn,Msg:s=>messages.push(s)},
        Date:{now:()=>clock},Math});
    const tick=()=>{clock+=750;next();};
    const packets=(marker='[DOA-POV-ROSTER-PART] ')=>{
        const parts=messages.filter(m=>m.startsWith(marker)).map(m=>JSON.parse(m.slice(marker.length)));
        return Array.from(new Set(parts.map(p=>p.sequence))).map(seq=>JSON.parse(parts.filter(p=>p.sequence===seq)
            .sort((a,b)=>a.index-b.index).map(p=>p.part).join('')));
    };
    return {tick,packets,messages,cards,setMatch:id=>matchId=id,setSpectator:v=>spectator=v,setFinished:v=>finished=v};
}

test('independent native positions need no health, clock, stats or minimap',()=>{
    const f=fixture();
    f.tick();assert.equal(f.packets().length,0);
    f.tick();const [data]=f.packets();
    assert.equal(data.matchId,'150779937');
    assert.equal(data.teams.flatMap(t=>t.players).length,12);
    assert.deepEqual(data.teams.flatMap(t=>t.players.map(p=>p.cameraSlot)),Array.from({length:12},(_,i)=>i+1));
    assert.equal(data.selected.player,'Игрок 9');
    assert.equal(data.gameClock,undefined);
});

test('missing cards, spectator exit and match transition are not guessed',()=>{
    const f=fixture();
    f.tick();f.tick();assert.equal(f.packets().length,1);
    f.setMatch('150779938');f.tick();assert.equal(f.packets().length,1);
    f.tick();assert.equal(f.packets()[1].matchId,'150779938');
    f.cards[1].pop();f.tick();assert.equal(f.packets().length,2);
    f.setSpectator(false);f.tick();assert.equal(f.packets().length,2);
    assert.ok(f.messages.some(m=>m.includes('incomplete_roster')));
    assert.ok(f.messages.some(m=>m.includes('not_spectator')));
});

test('terminal screen stops new position packets',()=>{
    const f=fixture();f.tick();f.tick();
    f.setFinished(true);f.tick();
    assert.equal(f.packets().length,1);
    assert.ok(f.messages.some(m=>m.includes('match_ended')));
});

test('exact live identity on shared ancestor and repeated native label text permit complete positions',()=>{
    const f=fixture({intermediateIdentity:true, duplicateLabels:true});
    f.tick();f.tick();
    const [data]=f.packets();
    assert.equal(data.matchId,'150779937');
    assert.equal(data.teams.flatMap(t=>t.players).length,12);
});

test('native minimap sibling wins over obsolete topbar returned by traversal',()=>{
    const f=fixture({staleTop:true});
    f.tick();f.tick();
    const [data]=f.packets();
    assert.equal(data.teams.flatMap(t=>t.players).length,12);
});
test('reads an ID-only name or a single hidden nickname on a confirmed card',()=>{
    const f=fixture();
    const card=f.cards[0][0];
    card.FindChildrenWithClassTraverse=()=>[];
    card.FindChildTraverse=id=>id==='PlayerName'?{text:'Player by ID',visible:false}:null;
    f.tick();f.tick();
    assert.equal(f.packets()[0].teams[0].players[0].name,'Player by ID');
});

test('standalone end uses the last live match and waits for a native winner',()=>{
    for (const [id, victory, side] of [['', 'Team1Victory', 2], ['150779937', 'Team2Victory', 3]]) {
        const f=fixture({standalone:true});
        f.setMatch(id);
        const finals=()=>f.packets('[DOA-TELEMETRY-PART] ').filter(row=>row.kind==='match-end');
        f.setFinished(victory);f.tick();assert.equal(finals().length,0);
        f.setFinished(false);f.tick();f.tick();
        f.setSpectator(false);f.setFinished(true);f.tick();
        assert.equal(finals()[0].finalEvidence,'native-visible-match-end');
        assert.equal(finals()[0].winningSide,undefined);
        f.setFinished(victory);f.tick();
        assert.equal(finals()[1].winningSide,side);
        assert.equal(finals()[1].matchId,id || undefined);
        f.setMatch('150779938');f.tick();
        assert.equal(finals().length,2);
    }
});

test('objective total comes only from the numeric label of this portrait', () => {
    const helpers = fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/spectator_slots.js'), 'utf8');
    const read = vm.runInNewContext(helpers+';doaObjectiveDamage');
    const card = values => ({FindChildrenWithClassTraverse: cls => cls === 'objDamageLabel' ? values : []});
    const label = text => ({text,BHasClass:()=>false});
    assert.equal(read(card([{text:'123',BHasClass:()=>true},label('12\u00a0345')])), 12345);
    assert.equal(read(card([label('0')])), 0);
    assert.equal(read(card([label('{i:objective_damage}')])), undefined);
    assert.equal(read(card([label('1'),label('2')])), undefined);
});

test('a destroyed objective label cannot suppress the spectator lineup', () => {
    const f = fixture({standalone: true});
    const card = f.cards[0][0];
    const original = card.FindChildrenWithClassTraverse;
    card.FindChildrenWithClassTraverse = key => key === 'objDamageLabel'
        ? [{BHasClass() { throw new Error('Panorama panel has been deleted'); }}]
        : original(key);
    f.tick();
    f.tick();
    const [frame] = f.packets('[DOA-TELEMETRY-PART] ');
    assert.ok(frame, 'no roster was emitted');
    assert.equal(frame.teams.flatMap(team => team.players).length, 12);
    assert.equal(frame.teams[0].players[0].objectiveDamage, undefined);
    assert.equal(f.packets()[0].teams[1].players[5].cameraSlot, 12);
});

test('standalone can read bound scoreboard values before labels are constructed', () => {
    const f = fixture({standalone: true});
    f.cards[0][0].dialog = {'{s:player_name}': 'Reserve', '{s:hero_name}': 'Ivy',
        '{i:kills}':'3', '{i:deaths}':'0', '{i:assists}':'5', '{s:gold}':'2.0<span>k</span>'};
    f.cards[0][0].FindChildrenWithClassTraverse = () => [];
    f.tick(); f.tick();
    const [frame] = f.packets('[DOA-TELEMETRY-PART] ');
    assert.ok(frame);
    const p = frame.teams[0].players[0];
    assert.deepEqual([p.name,p.cameraSlot,p.kills,p.deaths,p.assists,p.hero,p.souls], ['Reserve',1,3,0,5,'Ivy','2.0k']);
    assert.equal(p.objectiveDamage, undefined);
});

test('objective total uses a positive native binding when visible label is zero, and reads grouped integers', () => {
    const helpers = fs.readFileSync(path.join(__dirname, '../observer_assist/panorama/spectator_slots.js'), 'utf8');
    const read = vm.runInNewContext(helpers+';doaObjectiveDamage', {$:{Localize:(_, card)=>card.bound}});
    const card = (bound, ...labels) => ({bound,FindChildrenWithClassTraverse:()=>labels.map(text=>({text,BHasClass:()=>false}))});
    assert.equal(read(card('4,906','0')),4906);
    assert.equal(read(card('0','2\u202f602')),2602);
    assert.equal(read(card('0','0')),0);
    assert.equal(read(card('0','1.2k')),0);
    assert.equal(read(card('{i:objective_damage}','1.2k')),undefined);
    assert.equal(read(card('5','4')),undefined);
});
