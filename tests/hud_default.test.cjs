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
