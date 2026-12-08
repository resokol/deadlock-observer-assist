const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const script = ['spectator_slots.js','pov_roster.js'].map(name =>
    fs.readFileSync(path.join(__dirname,'../observer_assist/panorama',name),'utf8')).join('\n');

function fixture() {
    let matchId='150779937', spectator=true, finished=false;
    let clock=1_800_000_000_000, next;
    const messages=[];
    const panel=(id,parent,children={})=>({
        id,visible:true,IsValid:()=>true,GetParent:()=>parent,
        FindChildTraverse:name=>children[name]||null,
    });
    const root=panel('Hud',null);
    root.BHasClass=c=>c==='TeamSpectator'&&spectator;
    const cards=[[],[]];
    const top=panel('TopBar',root);
    for (let team=0;team<2;team++) {
        for (let index=0;index<6;index++) {
            const card=panel('TopBarPlayer'+index,top);
            card.paneltype='CitadelHudTopBarPlayer';
            card.FindChildrenWithClassTraverse=c=>c==='PlayerName'?[{text:'Игрок '+(team*6+index+1)}]:[];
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
    end.BHasClass=c=>finished&&['ShowMatchEnd','MatchFinished'].includes(c);
    root.FindChildTraverse=id=>({TopBar:top,MatchEnd:end,
        ClientServerDebugStats:{text:'Match ID '+matchId}})[id]||null;
    vm.runInNewContext(script, {$:{GetContextPanel:()=>root,Schedule:(_,fn)=>next=fn,Msg:s=>messages.push(s)},
        Date:{now:()=>clock},Math});
    const tick=()=>{clock+=750;next();};
    const packets=()=>{
        const parts=messages.filter(m=>m.startsWith('[DOA-POV-ROSTER-PART] ')).map(m=>JSON.parse(m.slice('[DOA-POV-ROSTER-PART] '.length)));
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
