import test from 'node:test';
import assert from 'node:assert/strict';
import { readLoadout, readOwnedItems } from '../observer_assist/source_tv/player_upgrades.mjs';

const entity = fields => ({ getField: name => fields[name] });

test('controller tiers follow ability ID across pawn handle order; locked and unknown states stay unknown', () => {
    const ids = [3733594387, 1336069669, 2221949202, 2604653402];
    const hero = entity({ 'm_CCitadelAbilityComponent.m_vecAbilities': [3, 0, 1, 2, 4] });
    const demo = { getEntityByHandle: i => entity({ m_nSubclassID: ids[i] ?? ids[2], m_eAbilitySlot: i * 2 }) };
    // These successive high-word values were observed in demo 108575009.
    for (const [words, levels] of [
        [[0, 65536, 196608, 458752], [undefined, 0, 1, 2]],
        [[983040, 0x50000, undefined, 0x30004], [3, undefined, undefined, 1]],
    ]) {
        const controller = entity({ 'm_PlayerDataGlobal.m_vecAbilityUpgradeState':
            ids.map((id, i) => ({ m_ItemID: id, m_nUpgradeInfo: words[i] })) });
        const rows = readLoadout(demo, hero, controller);
        assert.deepEqual(rows.map(row => row.slot), [3, 0, 1, 2, 4]);
        for (const row of rows) assert.equal(row.level, row.slot < 4 ? levels[row.slot] : undefined);
    }
});

test('missing or partial owned-upgrade vectors are distinct from an explicitly empty inventory', () => {
    const read = value => readOwnedItems(entity({ 'm_PlayerDataGlobal.m_vecUpgrades': value }));
    assert.equal(read(undefined), null);
    assert.equal(read([12, undefined]), null);
    assert.equal(read([12, , 24]), null);
    assert.deepEqual(read([]), []);
    assert.deepEqual(read([1009965641, 1439347412]), [1009965641, 1439347412]);
});
