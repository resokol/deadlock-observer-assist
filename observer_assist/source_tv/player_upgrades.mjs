const uintId = value => Number.isInteger(value) && value > 0 && value <= 0xffffffff;
const tiers = new Map([[1, 0], [3, 1], [7, 2], [15, 3]]);

export function readOwnedItems(controller) {
    // The global controller vector holds current upgrade IDs, including passives.
    // It avoids counting upgrades or sales twice when the worker joins mid-match.
    const items = controller.getField('m_PlayerDataGlobal.m_vecUpgrades');
    if (!Array.isArray(items) || items.length > 128 || !Array.from(items).every(uintId)) return null;
    return items;
}

// heroes.vdata m_eAbilityResourceType. Never substitute stamina or guess
// a named resource from the hero portrait. Zero is a valid current value.
const resourceKinds = new Map([[19,'rage'], [64,'rage'], [78,'heat'], [86,'ink'], [87,'blood']]);

export function heroResource(hero, heroId) {
    if (!hero || hero.active === false) return undefined;
    const prefix = 'm_CCitadelAbilityComponent.m_ResourceAbility.';
    const current = hero.getField(prefix + 'm_flCurrentValue');
    const maximum = hero.getField(prefix + 'm_flMaxValue');
    if (!Number.isFinite(current) || !Number.isFinite(maximum) || maximum <= 0 ||
            current < 0 || current > maximum) return undefined;
    return {kind: resourceKinds.get(heroId) ?? 'ability', current, maximum};
}

function ultimateTimer(ability, now) {
    const stopped = ability.getField('m_flStoppedCooldownRemaining');
    if (Number.isFinite(stopped) && stopped > 0 && stopped <= 3600)
        return {cooldown: stopped, stopped: true};
    const end = ability.getField('m_flCooldownEnd');
    if (!Number.isFinite(now) || !Number.isFinite(end) || end <= now || end - now > 3600 ||
            ability.getField('m_bIsCoolingDownInternal') === false ||
            ability.getField('m_bChanneling') || ability.getField('m_bInCastDelay') ||
            ability.getField('m_flCooldownStart') > now) return undefined;
    return {cooldown: end - now};
}

export function readLoadout(demo, hero, controller) {
    return readAbilities(demo, hero, controller, null).loadout;
}

export function readAbilities(demo, hero, controller, now) {
    // PlayerDataGlobal is replicated for every player even when SourceTV
    // omits the pawn's signature entities outside the spectator's view.
    const global = key => controller.getField('m_PlayerDataGlobal.' + key);
    const trained = global('m_bUltimateTrained');
    let timer;
    if (trained === true) {
        const stopped = global('m_flUltimateStoppedCooldownRemaining');
        const start = global('m_flUltimateCooldownStart');
        const end = global('m_flUltimateCooldownEnd');
        if (Number.isFinite(stopped) && stopped > 0 && stopped <= 3600)
            timer = {cooldown: stopped, stopped: true};
        else if (Number.isFinite(now) && Number.isFinite(end) && end > now &&
                end - now <= 3600 && !(start > now))
            timer = {cooldown: end - now};
    }
    const handles = hero?.getField('m_CCitadelAbilityComponent.m_vecAbilities');
    if (!Array.isArray(handles) || hero.active === false) return {loadout:null, ultimate:timer};
    const ultimates = [];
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
    const loadout = handles.flatMap(handle => {
        const ability = Number.isInteger(handle) ? demo.getEntityByHandle(handle) : null;
        if (ability?.active === false) return [];
        const id = ability?.getField('m_nSubclassID');
        const raw = ability?.getField('m_eAbilitySlot');
        if (!uintId(id) || !Number.isInteger(raw) || raw < 0) return [];
        // @deademx/deadlock 5.0.0 exposes this signed varint as an unsigned value.
        const slot = (raw >>> 1) ^ -(raw & 1);
        const row = { id, slot };
        if (slot >= 0 && slot < 4 && levels.has(id)) row.level = levels.get(id);
        if (slot === 3) ultimates.push(ability);
        return [row];
    });
    const ultimate = timer ?? (trained !== false && ultimates.length === 1 ? ultimateTimer(ultimates[0], now) : undefined);
    return {loadout, ultimate};
}
