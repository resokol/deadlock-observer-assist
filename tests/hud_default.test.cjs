const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const signalModule = path.join(__dirname, '../observer_assist/hud_web/default/signals.js');
const signals = () => import('data:text/javascript;base64,' + fs.readFileSync(signalModule).toString('base64'));

test('separates only bound actives, retaining sparse and Cyrillic bindings', async () => {
    const { splitInventory } = await signals();
    const { active, passive } = splitInventory([
        {key: 'я', name: 'Warp Stone'}, null, {name: 'Extra Spirit'},
        {key: 'V', name: 'Ethereal Shift'}, {name: 'Extra Health'},
    ]);
    assert.deepEqual(active.map(item => item?.name), ['Warp Stone', undefined, undefined, 'Ethereal Shift']);
    assert.deepEqual(active.filter(Boolean).map(item => item.key), ['Z', 'V']);
    assert.deepEqual(passive.map(item => item.name), ['Extra Spirit', 'Extra Health']);
});

test('distinguishes unknown health and zero health', async () => {
    const { meter } = await signals();
    assert.equal(meter(null, 100), null);
    assert.equal(meter(10, 0), null);
    assert.deepEqual(meter(0, 100), { value: 0, percent: 0 });
    assert.deepEqual(meter(120, 100), { value: 100, percent: 100 });
});

test('only shows a critical portrait for a living hero at or below 25 percent', async () => {
    const { lowHealth } = await signals();
    assert.equal(lowHealth({hp: 0, maxHp: 100, lowHp: true}), false);
    assert.equal(lowHealth({hp: 101, maxHp: 400}), false);
    assert.equal(lowHealth({hp: 100, maxHp: 400}), true);
    assert.equal(lowHealth({hpPercent: 20}), true);
    assert.equal(lowHealth({lowHp: true}), true);
    assert.equal(lowHealth({}), null);
});

test('uses the spree portrait only while alive and keeps precedence for low health', async () => {
    const { heroPortraitState, activeKillStreak } = await signals();
    const hero = {killStreak: 3, hpPercent: 70};
    assert.equal(heroPortraitState({...hero, killStreak: 2}), 'normal');
    assert.equal(heroPortraitState(hero), 'gloat');
    assert.equal(heroPortraitState({hpPercent: 80}, {killStreak: 4}), 'gloat');
    assert.equal(heroPortraitState(hero, {killStreak: 0}), 'normal');
    assert.equal(heroPortraitState(hero, {hp: 100, maxHp: 400}), 'critical');
    assert.equal(activeKillStreak(hero, {hp: 100, maxHp: 400}), 3);
    assert.equal(heroPortraitState({...hero, respawn: '8'}), 'normal');
    assert.equal(activeKillStreak({...hero, respawn: '8'}), null);
    assert.equal(heroPortraitState(hero, {hp: 0}), 'normal');
    assert.equal(activeKillStreak(hero, {hp: 0}), null);
});

test('uses an English item name from an ID or a known localized alias', async () => {
    const { englishItemName } = await signals();
    const data = {itemNames: {'42': 'Slowing Hex', '55': 'Extra Health'},
        itemAliases: {'spowalniający urok': '42'}};
    assert.equal(englishItemName({itemId: 55, name: 'Spowalniający urok'}, data), 'Extra Health');
    assert.equal(englishItemName({name: ' Spowalniający urok '}, data), 'Slowing Hex');
    assert.equal(englishItemName({name: 'Здоровье'}, data, {abilityNames: {'здоровье': '55'}}), 'Extra Health');
    assert.equal(englishItemName({name: 'Новый предмет'}, data), 'Unknown item');
});

test('fills the Battle Report bag in purchase order without changing active bindings', async () => {
    const { purchaseOrder } = await signals();
    const slots = [null, {id: 3, key: 'X', cooldown: 7}, null, {id: 2, key: 'V'}, {id: 1}, null];
    const history = [{itemId: 2, gameSeconds: 15}, {itemId: 1, gameSeconds: 9}, {itemId: 3, gameSeconds: 22}];
    assert.deepEqual(purchaseOrder(slots, history).map(item => item?.id ?? null), [1, 2, 3, null, null, null]);
    assert.deepEqual(purchaseOrder(slots, []).map(item => item?.id ?? null), [3, 2, 1, null, null, null]);
    assert.equal(purchaseOrder(slots, history)[2].cooldown, 7);
    assert.equal(slots[1].key, 'X');
    assert.deepEqual(purchaseOrder(slots, [...history, {itemId: 1, gameSeconds: 32}]).filter(Boolean).map(item => item.id), [2, 3, 1]);
    const seen = new Set();
    purchaseOrder([null, {id: 3}], [], null, seen);
    assert.deepEqual(purchaseOrder([{id: 1}, {id: 3}], [], null, seen).map(item => item.id), [3, 1]);
    assert.deepEqual(purchaseOrder([{id: 1, name: 'Fleetfoot'}, {id: 3}],
        [{name: 'Paso veloz', gameSeconds: 20}, {itemId: 3, gameSeconds: 10}], {'paso veloz': 1}).map(item => item.id), [3, 1]);
});

test('shows only valid best-of and match-win settings and accepts zero wins', async () => {
    const { seriesScore } = await signals();
    assert.equal(seriesScore({}), null);
    assert.equal(seriesScore({series: {bestOf: 10}}), null);
    assert.deepEqual(seriesScore({series: {bestOf: 3, leftWins: 0, rightWins: 1}}), { bestOf: 3, wins: [0, 1] });
    assert.deepEqual(seriesScore({series: {bestOf: 2, leftWins: 2, rightWins: 0}}), { bestOf: 2, wins: [2, 0] });
    assert.deepEqual(seriesScore({series: {bestOf: 5, leftWins: 1, rightWins: 'wrong'}}),
        {bestOf: 5, wins: null});
});

test('only shows recent native events and sorts confirmed purchase times', async () => {
    const { recentEvents, recentPurchases } = await signals();
    assert.deepEqual(recentEvents([
        {id: 'old', kind: 'kill', at: 1000}, {id: 'no-time', kind: 'kill'},
        {id: 'urn', kind: 'urnPickup', at: 14800}, {id: 'kill', kind: 'kill', at: 15500},
    ], 20000).map(event => event.id), ['kill', 'urn']);
    assert.deepEqual(recentPurchases([
        {name: 'Second', gameSeconds: 105}, {name: 'No timestamp'}, {name: 'First', gameSeconds: 85},
    ]).map(item => item.name), ['First', 'Second']);
});

test('holds the current player’s numeric ammo through brief gaps and infinity flashes', async () => {
    const { createAmmoReading } = await signals();
    const ammo = createAmmoReading();
    const initial = {player: 'Lash', ammo: 8, maxAmmo: 12};
    assert.deepEqual(ammo({...initial, ammoInfinite: true}, 1, 0), {ammo: 8, maxAmmo: 12});
    assert.deepEqual(ammo({player: 'Lash'}, 1, 250), {ammo: 8, maxAmmo: 12});
    const flash = {player: 'Lash', ammoInfinite: true};
    for (const at of [400, 650, 900, 1150, 1400, 1650, 1790]) {
        assert.deepEqual(ammo(flash, 1, at), {ammo: 8, maxAmmo: 12});
    }
    assert.deepEqual(ammo({...initial, ammo: 0}, 1, 1800), {ammo: 0, maxAmmo: 12});
    assert.equal(ammo({player: 'Ivy'}, 2, 1850), null);
    assert.deepEqual(ammo({player: 'Ivy', ammo: 4, maxAmmo: 20}, 2, 2000), {ammo: 4, maxAmmo: 20});
    assert.equal(ammo({player: 'Ivy'}, 2, 2800), null);
});

test('shows infinity only after a continuous indication in the same camera', async () => {
    const { createAmmoReading } = await signals();
    const ammo = createAmmoReading();
    const infinite = {player: 'Dynamo', ammoInfinite: true};
    assert.equal(ammo(infinite, 5, 0), null);
    assert.equal(ammo(infinite, 5, 1600), null);
    for (const at of [1850, 2100, 2350, 2600, 2850]) assert.equal(ammo(infinite, 5, at), null);
    assert.deepEqual(ammo(infinite, 5, 3100), {infinite: true});
    ammo();
    assert.equal(ammo(infinite, 5, 3200), null);
});

test('matches kill-feed portraits by team and uses the broadcast nickname', async () => {
    const { eventParticipant } = await signals();
    const teams = [
        {side: 2, players: [{name: 'Ace', hero: 'Lash', displayName: 'Nova'}]},
        {side: 3, players: [{name: 'Ace', hero: 'Ivy'}, {name: 'Blue', hero: 'Dynamo'}]},
    ];
    assert.equal(eventParticipant(teams, '<b>Ace</b>', 2).name, 'Nova');
    assert.equal(eventParticipant(teams, 'Ace', 3).player.hero, 'Ivy');
    assert.deepEqual(eventParticipant(teams, 'Ace'), {name: 'Ace', side: null});
    assert.equal(eventParticipant(teams, 'Blue').side, 3);
    assert.equal(eventParticipant(teams, null), null);
});

test('keeps separate purchase history for the selected player across camera switches', async () => {
    const { recentPlayerPurchases } = await signals();
    const one = [{id: 'one', gameSeconds: 40, name: 'Ward'}];
    const two = [{id: 'two', gameSeconds: 52, name: 'Stone'}];
    assert.deepEqual(recentPlayerPurchases({player: 'A', purchaseHistory: one}), one);
    assert.deepEqual(recentPlayerPurchases({player: 'B'}, {name: 'B', purchaseHistory: two}), two);
    assert.deepEqual(recentPlayerPurchases({player: 'B'}, {name: 'A', purchaseHistory: one}), []);
    assert.deepEqual(recentPlayerPurchases(null, {name: 'B', purchaseHistory: two}), []);
    assert.deepEqual(recentPlayerPurchases({player: 'A', purchaseHistory: [...one, ...two]}), [...two, ...one]);
});

test('claim window uses a real ten-second deadline, preserves order and clears on rewind', async () => {
    const { createClaimWindow } = await signals();
    const rows = [
        {id:'claim-a',side:2,player:'Ada',at:1000},
        {id:'claim-b',side:3,player:'Ben',at:3000},
        {id:'claim-c',side:2,player:'Cy',at:null},
    ];
    const claims = createClaimWindow();
    const frame = {matchId:'1',gameClock:'12:00',sampledAt:4000,midBoss:{id:'boss',claims:rows}};
    assert.deepEqual(claims(frame,4000).map(c=>c.id), ['claim-a','claim-b','claim-c']);
    assert.equal(claims(frame,12999).length,3);
    assert.deepEqual(claims(frame,13000),[]);
    assert.deepEqual(claims({...frame,sampledAt:14500},14500),[]);
    assert.deepEqual(claims({...frame,gameClock:'11:00',sampledAt:5000},5000),[]);
    assert.deepEqual(claims({...frame,gameClock:'11:01',sampledAt:5500},5500),[]);
    const fresh={id:'claim-d',side:2,player:'Dana',at:6000};
    assert.deepEqual(claims({...frame,gameClock:'11:02',sampledAt:6100,midBoss:{id:'boss',claims:[fresh]}},6100),[fresh]);
    assert.deepEqual(claims({matchId:'2',midBoss:{id:'boss-new',claims:[rows[2]]}},6200),[]);
});

test('selected identity prefers confirmed accounts and refuses ambiguous names', async () => {
    const { selectedRosterMember } = await signals();
    const a={name:'Twin',_accountId:10,heroId:15},b={name:'Twin',_accountId:20,heroId:17};
    const teams=[{side:2,players:[a,{name:'  Éva  '} ]},{side:3,players:[b]}];
    assert.equal(selectedRosterMember({player:'Twin'},teams), null);
    assert.equal(selectedRosterMember({player:'Twin',_accountId:20},teams).player,b);
    assert.equal(selectedRosterMember({player:'Twin',side:2},teams).player,a);
    assert.equal(selectedRosterMember({player:'Twin',heroId:17},teams).player,b);
    assert.equal(selectedRosterMember({player:'E\u0301va'},teams).side,2);
    assert.equal(selectedRosterMember({player:'Twin',_accountId:30},teams),null);
});

test('purchase notices appear on confirmed late arrival and never replay on camera switches or rewind', async () => {
    const { createPurchaseNotice } = await signals();
    const observe = createPurchaseNotice();
    const old={id:'old',itemId:100,gameSeconds:12},newItem={id:'new',itemId:200,gameSeconds:23.5};
    const b={id:'b',itemId:300,gameSeconds:29};
    const frame={matchId:'1',gameClock:'00:28',sampledAt:28000,selected:{player:'A',purchaseHistory:[old]},teams:[{side:2,players:[{name:'A'},{name:'B',purchaseHistory:[b]}]}]};
    assert.equal(observe(frame,28000),null);
    const changed={...frame,gameClock:'00:29',sampledAt:29000,selected:{player:'A',purchaseHistory:[old,newItem]}};
    assert.equal(observe(changed,29000).id,'new');
    assert.equal(observe(changed,29100),null);
    assert.equal(observe({...changed,selected:{player:'B',purchaseHistory:[b]}},29200),null);
    assert.equal(observe(changed,29300),null);
    assert.equal(observe({...changed,gameClock:'00:24',sampledAt:30000},30000),null);
    const next={id:'later',itemId:400,gameSeconds:25.5};
    assert.equal(observe({...changed,gameClock:'00:26',selected:{player:'A',purchaseHistory:[old,newItem,next]}},31000).id,'later');
    assert.equal(observe({...changed,matchId:'2',selected:{player:'A',purchaseHistory:[old,newItem]}},32000),null);
});

test('the same actual spectator selection does not change identity when SourceTV enriches it', async () => {
    const { createPurchaseNotice } = await signals();
    const observe = createPurchaseNotice();
    const base = {matchId:'1',selection:5,gameClock:'00:21',selected:{player:'A'},teams:[{side:2,players:[{name:'A'}]}]};
    assert.equal(observe(base),null);
    const recent = {id:'confirmed',itemId:12,gameSeconds:19};
    assert.equal(observe({...base,gameClock:'00:22',selected:{...base.selected,side:2,heroId:45,purchaseHistory:[recent]},
        teams:[{side:2,players:[{name:'A',heroId:45,_accountId:11}]}]}).id,'confirmed');
});

test('retains the current observed entity resource through partial frames, never across camera or match reset', async () => {
    const { createObservedReading } = await signals();
    const read = createObservedReading();
    assert.equal(read(15, 'match:camera1', 100), 15);
    assert.equal(read(undefined, 'match:camera1', 101), 15);
    assert.equal(read(0, 'match:camera1', 102), 0);
    assert.equal(read(null, 'match:camera1', 103), 0);
    assert.equal(read(undefined, 'match:camera2', 103), undefined);
    assert.equal(read(50, 'match:camera2', 105), 50);
    assert.equal(read(undefined, 'match:camera2', 90), undefined);
    assert.equal(read(undefined, 'other-match:camera2', 100), undefined);
});

test('rift warning starts no earlier than 15 seconds and never invents countdown', async () => {
    const { riftWarningState } = await signals();
    assert.equal(riftWarningState({phase:'warning',secondsUntil:16}), null);
    assert.deepEqual(riftWarningState({phase:'warning',secondsUntil:15,estimated:true}), {phase:'warning',seconds:15,estimated:true,location:undefined});
    assert.equal(riftWarningState({phase:'warning'}).seconds, undefined);
    assert.equal(riftWarningState({phase:'spawned'}), null); // The shared large spawn notice owns the open state.
    assert.equal(riftWarningState({phase:'warning',secondsUntil:5}, {showRiftTimer:false}), null);
});


test('kill feed chronology is independent of packet permutations, duplicate IDs and relay clock jitter', async () => {
    const { recentEvents, createEventChronology } = await signals();
    const a = {id:'native:feed:9', kind:'kill', at: 20000, gameClock:'12:00'};
    const b = {id:'native:feed:10', kind:'kill', at: 20000, gameClock:'12:00'};
    const relay = {id:'relay:kill:200:0', kind:'kill', at: 19800, gameSeconds:720.5};
    const late = {id:'relay:kill:199:0', kind:'kill', at: 18000, gameSeconds:719.5};
    const group = {id:'claim:11', kind:'rejuvenatorClaimed', at: 20200, gameClock:'12:01'};
    assert.deepEqual(recentEvents([a,b,a], 21000).map(e=>e.id), [b.id,a.id]);
    assert.deepEqual(recentEvents([b,a,b], 21000).map(e=>e.id), [b.id,a.id]);
    const chronology = createEventChronology();
    const frame = {matchId:'M1', gameClock:'12:01', sampledAt:21000};
    const order = events => chronology(frame, events, 21000).map(e=>e.id);
    assert.deepEqual(order([a,b,relay]), [relay.id,b.id,a.id]);
    assert.deepEqual(order([b,{...relay,at:20600},a,relay]), [relay.id,b.id,a.id]);
    assert.deepEqual(order([a,late,relay,b,group]), [group.id,relay.id,b.id,a.id,late.id]);
    assert.deepEqual(order([group,b,relay,a,late]), [group.id,relay.id,b.id,a.id,late.id]);
    const unknown = {id:'unknown:1',kind:'urnPickup',at:19900};
    // A roster-only packet lacks sampledAt; it cannot flip known event order
    // back to the contradictory wall estimates when an unknown event appears.
    const mixed = chronology({matchId:'M1',gameClock:'12:01'},[a,unknown,relay,b],21000);
    assert.deepEqual(mixed.filter(e=>e.id!==unknown.id).map(e=>e.id),[relay.id,b.id,a.id]);
    const drift = chronology({...frame, gameClock:'12:05',sampledAt:25000},[{...relay,at:25000}],33000);
    assert.deepEqual(drift, [], 'repeated mutable relay timestamps cannot renew an expired event');
    assert.deepEqual(chronology({...frame, matchId:'M2'},[{...relay,at:21000}],21000).map(e=>e.id),[relay.id]);
});

test('rejuvenator chips preserve chronological capture order for shuffled and duplicate claims', async () => {
    const {createClaimWindow} = await signals();
    const claims = createClaimWindow();
    const a = {id:'claim:9',side:2,player:'A',at:1000};
    const b = {id:'claim:10',side:3,player:'B',at:1000};
    const c = {id:'claim:11',side:2,player:'C',at:1200};
    const frame = rows=>({matchId:'1',gameClock:'12:00',sampledAt:1500,midBoss:{id:'boss',claims:rows}});
    for (const rows of [[c,b,a,b],[a,c,b,a],[b,a,c]]) {
        assert.deepEqual(claims(frame(rows),1500).map(e=>e.id),[a.id,b.id,c.id]);
    }
});

test('short purchase follows a stable camera through a missing player packet without the Alt+5 list', async () => {
    const {createPurchaseNotice} = await signals();
    const item = {id:'153717662:purchase:108166:0',gameSeconds:1560.015625,itemId:2519598785};
    const base = {matchId:'153717662',selection:149,gameClock:'25:57',
        selected:{player:'kapten'},teams:[{side:2,players:[{name:'kapten'}]}]};
    const returning = {...base, gameClock:'26:01', selected:{...base.selected,purchaseHistory:[item]}};
    for (const selection of [149, undefined]) {
        const observe = createPurchaseNotice();
        assert.equal(observe(base, 0), null);
        const missing = {...base, selection, selected:undefined, gameClock:'26:00',
            teams:[{side:2,players:[{name:'kapten',purchaseHistory:[item]}]}]};
        assert.equal(observe(missing, 1900), null);
        assert.equal(observe(returning, 2900).id, item.id);
        assert.equal(observe({...missing,gameClock:'26:01'},3100), null);
        assert.deepEqual(observe({...returning,gameClock:'26:02'},3500), {...item,noticeMs:3400});
        assert.equal(observe(returning, 3600), null); // rewind
        assert.equal(observe({...returning,gameClock:'26:02'},3700), null);
    }
    const fractional = createPurchaseNotice();
    fractional(base, 0);
    assert.equal(fractional({...returning,gameClock:'26:00'},2000),null);
    assert.equal(fractional(returning,2900).id,item.id);
    assert.equal(fractional(returning,3000),null);
    for (const override of [{selection:150},{matchId:'153717663'},{cameraSwitching:true},
           {selected:{player:'B',purchaseHistory:[item]}},{matchEnded:true},{gameClock:'27:24'}]) {
        const observe = createPurchaseNotice();
        observe(base,0);
        observe(returning,900);
        observe({...returning,selected:undefined},1100);
        assert.equal(observe({...returning,...override},1300),null);
        assert.equal(observe(returning,1500),null);
    }
    const expired = createPurchaseNotice();
    expired(base,0);
    expired({...base,selected:undefined},1000);
    assert.equal(expired({...returning,selected:{...returning.selected,itemPurchase:item}},4100),null);
});
