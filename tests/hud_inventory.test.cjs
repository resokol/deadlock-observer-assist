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
