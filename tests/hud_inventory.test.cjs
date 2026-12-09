const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const script = fs.readFileSync(path.join(__dirname, '../observer_assist/hud_web/inventory.js'));
const modulePromise = import('data:text/javascript;base64,' + script.toString('base64'));

test('keeps twelve slots from the start and preserves sparse Panorama key positions', async () => {
    const { inventory } = await modulePromise;
    assert.deepEqual(inventory(), Array(12).fill(null));
    const slots = inventory([{ key: 'V', name: 'Dispel Magic', cooldown: 8 }]);
    assert.equal(slots.length, 12);
    assert.equal(slots[0], null);
    assert.equal(slots[3].cooldown, 8);
    assert.equal(slots[3].name, 'Dispel Magic');
});

test('keeps current cooldowns, distinct passive items and up to twelve purchases', async () => {
    const { inventory } = await modulePromise;
    const owned = [
        { slot: 4, id: 200 },
        { slot: 6, id: 300 },
        { slot: 23, id: 300 },
        { slot: 23, id: 600 },
        { slot: 23, id: 600 },
        { slot: 23, id: 777 },
    ];
    const catalog = { itemIds: new Set(['200', '300', '600']), abilityNames: { 'current': 301 } };
    const slots = inventory([{ key: 'C', name: 'Current', cooldown: 4 }], owned, catalog);
    assert.equal(slots.length, 12);
    assert.equal(String(slots[0].id), '200');
    assert.equal(slots[2].id, 301);
    assert.equal(slots[2].cooldown, 4);
    assert.deepEqual(slots.slice(4).filter(Boolean).map(item => item.id), [300, 600]);
    const passives = Array.from({ length: 12 }, (_, index) => ({ slot: 23, id: 100 + index }));
    const withOverflow = inventory([], passives, { itemIds: new Set(passives.map(item => String(item.id))) });
    assert.equal(withOverflow.filter(Boolean).length, 12);
});

test('ignores unidentified cooldown placeholders from older Panorama packs', async () => {
    const { inventory } = await modulePromise;
    const reported = ['Z', 'X', 'C', 'V'].map((key, index) => ({ key, cooldown: [89, 61, 12, 28][index] }));
    const owned = Array.from({ length: 11 }, (_, index) => ({ slot: 23, id: 100 + index }));
    const slots = inventory(reported, owned, { itemIds: new Set(owned.map(item => String(item.id))) });
    assert.deepEqual(slots.filter(Boolean).map(item => item.id).sort(), owned.map(item => item.id));
    assert.equal(slots.length, 12);
    assert.ok(slots.every(item => !item?.cooldown));
    const active = inventory(reported, [{ slot: 5, id: 100 }], { itemIds: new Set(['100']) });
    assert.equal(active[1].cooldown, 61);
    assert.equal(active.filter(Boolean).length, 1);
});

test('keeps the live binding and cooldown when SourceTV lists the item in its previous slot', async () => {
    const { inventory } = await modulePromise;
    const slots = inventory([{ key: 'C', id: 100, cooldown: 9 }], [{ slot: 4, id: 100 }],
        { itemIds: new Set(['100']) });
    assert.equal(slots[0], null);
    assert.equal(slots[2].cooldown, 9);
});

test('preserves confirmed identity across alternating partial snapshots, never across selection or confirmed clearing', async () => {
    const { createInventoryTracker } = await modulePromise;
    const track = createInventoryTracker();
    const catalog = { itemIds: new Set(['100','101']), abilityNames: {'known item': '100'}, abilityImages: {'new_item': '101'} };
    const read = (sample, options={}) => track(sample, null, catalog, {context: 'match:playerA', seconds: 100, ...options});
    assert.equal(String(read([{key:'Z', name:'Known Item'}])[0].id), '100');
    for (const cooldown of [39,38,37]) {
        assert.equal(String(read([{key:'Z', name:'Unknown item', cooldown}])[0].id), '100');
        assert.equal(read([{key:'Z', cooldown}])[0].cooldown, cooldown);
    }
    assert.equal(String(read([{key:'Z', image:'s2r://panorama/images/items/new_item_png_abcdef12.vtex'}])[0].id), '101');
    assert.equal(read([{key:'Z', empty:true}])[0], null);
    assert.equal(read([{key:'Z', cooldown:12}])[0], null);
    read([{key:'Z', name:'Known Item'}]);
    assert.equal(read([{key:'Z', cooldown:12}], {context:'match:playerB'})[0], null);
    read([{key:'Z', id:100}]);
    assert.equal(read([{key:'Z', cooldown:12}], {seconds:105, ownedIds:[], sourceSeconds:105})[0], null);
});

test('display a stable item ID even during catalog extraction, reconcile confirmed active sale and replacement', async () => {
    const { inventory } = await modulePromise;
    assert.equal(String(inventory([{key:'Z', cooldown:39}], [{slot:4,id:100}], null,
        {ownedIds:[100]})[0].id), '100');
    assert.equal(inventory([{key:'Z', empty:true}], [{slot:4,id:100}],
        {itemIds:new Set(['100'])})[0], null);
    const replacement = inventory([{key:'Z', id:101}], [{slot:4,id:100}], null, {ownedIds:[100]});
    assert.equal(String(replacement[0].id), '101');
});

test('confirmed owned IDs render immediately even before their entity slot appears', async () => {
    const { inventory } = await modulePromise;
    const owned = inventory([{key:'Z',id:100}], [{slot:4,id:100}], null, {ownedIds:[100,200,300]});
    assert.deepEqual(owned.filter(Boolean).map(item => String(item.id)), ['100','200','300']);
    assert.equal(owned[0].key,'Z');
    const next = inventory([{key:'Z',id:100}], [{slot:4,id:100}], null, {ownedIds:[100,300]});
    assert.deepEqual(next.filter(Boolean).map(item => String(item.id)), ['100','300']);
});

test('native visible item valuations are conservative deduplicated lower bounds', async () => {
    const { visibleInvestment } = await modulePromise;
    const catalog = {abilityNames:{alpha:100}, itemEconomy:{100:{category:'weapon',cost:800},200:{category:'spirit',cost:1600}}};
    assert.deepEqual(visibleInvestment([{name:'Alpha'},{id:100},{id:200},{id:999}], catalog), {weapon:800,spirit:1600});
    assert.deepEqual(visibleInvestment([{key:'Z',cooldown:30},{id:999}], catalog), {});
});


test('verified active positions keep canonical Z X C V even if native keyboard labels are null', async () => {
    const {inventory} = await modulePromise;
    const rows = [0,1,2,3].map(index => ({index,key:null,id:100+index,cooldown:index}));
    rows.push({id:200,index:-1,key:null});
    const slots=inventory(rows);
    assert.deepEqual(slots.slice(0,4).map(x=>[x.key,x.id]),[['Z',100],['X',101],['C',102],['V',103]]);
    assert.equal(slots[4].id,200);
    assert.equal(slots[4].key,null);
});
