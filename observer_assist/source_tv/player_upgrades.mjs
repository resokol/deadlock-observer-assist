const uintId = value => Number.isInteger(value) && value > 0 && value <= 0xffffffff;
const tiers = new Map([[1, 0], [3, 1], [7, 2], [15, 3]]);

export function readOwnedItems(controller) {
    // The global controller vector holds current upgrade IDs, including passives.
    // It avoids counting upgrades or sales twice when the worker joins mid-match.
    const items = controller.getField('m_PlayerDataGlobal.m_vecUpgrades');
    if (!Array.isArray(items) || items.length > 128 || !Array.from(items).every(uintId)) return null;
    return items;
}

export function readLoadout(demo, hero, controller) {
    const handles = hero?.getField('m_CCitadelAbilityComponent.m_vecAbilities');
    if (!Array.isArray(handles)) return null;
    const upgrades = controller.getField('m_PlayerDataGlobal.m_vecAbilityUpgradeState');
    const levels = new Map();
    for (const entry of Array.isArray(upgrades) ? upgrades : []) {
        const packed = entry?.m_nUpgradeInfo;
        if (!uintId(entry?.m_ItemID) || !Number.isInteger(packed) || packed < 0 || packed > 0xffffffff) continue;
        // The high word is 1 on unlock, then 3, 7 and 15 at each signature upgrade.
        // Leave locked or unrecognized states without a tier.
        const level = tiers.get(packed >>> 16);
        if (level !== undefined) levels.set(entry.m_ItemID, level);
    }
    return handles.flatMap(handle => {
        const ability = Number.isInteger(handle) ? demo.getEntityByHandle(handle) : null;
        const id = ability?.getField('m_nSubclassID');
        const raw = ability?.getField('m_eAbilitySlot');
        if (!uintId(id) || !Number.isInteger(raw) || raw < 0) return [];
        // @deademx/deadlock 5.0.0 exposes this signed varint as an unsigned value.
        const slot = (raw >>> 1) ^ -(raw & 1);
        const row = { id, slot };
        if (slot >= 0 && slot < 4 && levels.has(id)) row.level = levels.get(id);
        return [row];
    });
}
