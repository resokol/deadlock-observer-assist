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
