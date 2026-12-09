const HOTKEYS = ['Z', 'X', 'C', 'V'];
export const ITEM_SLOTS = 12;

function binding(slot, fallback) {
    const key = String(slot?.key ?? '').trim().toUpperCase();
    const index = Math.max(HOTKEYS.indexOf(key), ['Я', 'Ч', 'С', 'М'].indexOf(key));
    return index >= 0 ? index : Number.isInteger(slot?.index) ? slot.index : fallback;
}

const labelKey = text => String(text ?? '').normalize('NFKC').trim().toLowerCase();
const validLabel = text => text && !/^(unknown(?: item)?|item|\?|—|-|none|null|undefined)$/i.test(labelKey(text));
const imageKey = image => labelKey(image).split('/').at(-1)?.split('.')[0]?.replace(/_[a-f0-9]{8}$/, '')?.replace(/_(?:png|psd|vsvg|tga|jpg)$/, '');
const validImage = image => Boolean(image) && !/(?:^|[_/])(?:empty|unknown|placeholder|default|missing|error)(?:[_/.]|$)/i.test(image);
export function itemId(item, catalog, aliases) {
    if (!item) return undefined;
    const name = labelKey(item.name);
    const id = item.id ?? item.itemId;
    return (/^[1-9]\d*$/.test(String(id)) ? id : undefined) ?? catalog?.abilityNames?.[name] ??
        aliases?.[name] ?? catalog?.abilityImages?.[imageKey(item.image)];
}

function hasIdentity(item, catalog, aliases) {
    return !item?.empty && Boolean(itemId(item, catalog, aliases) || validLabel(item?.name) ||
        validImage(item?.image) || validLabel(item?.icon));
}

export function inventory(reported = [], equipped, catalog, {ownedIds, aliases, itemNames} = {}) {
    const slots = Array(ITEM_SLOTS).fill(null);
    const known = new Set();
    const reportedIds = new Set();
    const loose = [];
    const live = new Map();
    const ownership = Array.isArray(ownedIds) ? new Set(ownedIds.map(String)) : null;
    for (const [index, item] of (reported ?? []).entries()) {
        const identified = hasIdentity(item, catalog, aliases);
        if (!identified && !item?.empty && !(item?.key || Number.isInteger(item?.index) || item?.cooldown > 0)) continue;
        const id = itemId(item, catalog, aliases);
        if (identified && id != null) reportedIds.add(String(id));
        const where = binding(item, reported.length === HOTKEYS.length ? index : -1);
        if (where >= 0 && where < ITEM_SLOTS && !live.has(where)) live.set(where, item);
        else if (identified) loose.push(item);
    }
    const owned = (equipped ?? []).filter(item => ownership ? ownership.has(String(item.id)) :
        catalog?.itemIds?.has(String(item.id)) || itemNames?.[item.id]);
    const active = new Map();
    for (const item of owned) {
        const where = item.slot - 4;
        if (where < 0 || where >= HOTKEYS.length) continue;
        if (!active.has(where)) active.set(where, new Set());
        active.get(where).add(String(item.id));
    }
    function place(index, item) {
        const id = itemId(item, catalog, aliases);
        const identity = id == null ? null : String(id);
        if (identity && known.has(identity)) return;
        if (identity) known.add(identity);
        slots[index] = id == null ? item : { ...item, id };
    }
    for (let index = 0; index < ITEM_SLOTS; index += 1) {
        const visible = live.get(index);
        if (visible?.empty) continue;
        const ids = active.get(index);
        const id = ids?.size === 1 ? ids.values().next().value : undefined;
        // Prefer Panorama's identity when the replay is behind a purchase or a reassignment.
        const identified = hasIdentity(visible, catalog, aliases);
        const liveId = identified ? itemId(visible, catalog, aliases) : undefined;
        const fallbackId = identified || reportedIds.has(id) ? undefined : id;
        if (!identified && fallbackId == null) continue;
        place(index, { ...visible, ...(index < HOTKEYS.length && { key: HOTKEYS[index], index }), id: liveId ?? fallbackId });
    }
    const passive = owned.filter(item => item.slot < 4 || item.slot >= 8);
    // The complete SourceTV ownership vector arrives before some corresponding
    // ability entities. Render its confirmed unbound items in the bag now;
    // never invent a keyboard binding while waiting for the entity's slot.
    const represented = new Set(owned.map(item => String(item.id)));
    for (const id of ownership ?? []) {
        if (/^[1-9]\d*$/.test(id) && !represented.has(id) && !reportedIds.has(id)) passive.push({id});
    }
    for (const item of [...loose, ...passive]) {
        const index = slots.findIndex((slot, i) => slot === null && i >= HOTKEYS.length);
        const free = index >= 0 ? index : slots.indexOf(null);
        if (free < 0) break;
        place(free, item);
    }
    return slots;
}

// Panorama can keep updating a slot's key/cooldown while its identity/artwork
// temporarily disappears. Only carry confirmed identity within the same camera
// selection; explicit empty slots and newer complete ownership clear it.
export function createInventoryTracker() {
    let context, seconds;
    const previous = new Map();
    const cleared = new Map();
    return (reported, equipped, catalog, options = {}) => {
        const now = options.seconds;
        if (options.context !== context || Number.isFinite(now) && Number.isFinite(seconds) && now < seconds) {
            previous.clear();
            cleared.clear();
        }
        context = options.context;
        seconds = now;
        const ownership = Array.isArray(options.ownedIds) ? new Set(options.ownedIds.map(String)) : null;
        const rows = [...(reported ?? [])];
        const seen = new Set(rows.map((item,index) => binding(item, rows.length === HOTKEYS.length ? index : -1)));
        // A whole frame can arrive before Panorama has repopulated the menu.
        for (const where of new Set([...previous.keys(), ...cleared.keys()])) {
            if (!seen.has(where)) rows.push({index: where, key: HOTKEYS[where]});
        }
        const snapshot = rows.map((item, index) => {
            if (!item) return item;
            const where = binding(item, reported?.length === HOTKEYS.length && index < reported.length ? index : -1);
            if (where < 0 || where >= HOTKEYS.length) return item;
            const old = previous.get(where);
            if (item.empty) {
                previous.delete(where);
                cleared.set(where, now);
                return item;
            }
            if (hasIdentity(item, catalog, options.aliases)) {
                cleared.delete(where);
                return item;
            }
            // Do not let a lagged relay resurrect a natively confirmed empty slot.
            if (cleared.has(where)) {
                const at = cleared.get(where);
                if (!Number.isFinite(options.sourceSeconds) || !Number.isFinite(at) || options.sourceSeconds <= at)
                    return {...item, empty: true};
                cleared.delete(where);
            }
            const id = itemId(old?.item, catalog, options.aliases);
            const newerOwnership = ownership && Number.isFinite(options.sourceSeconds) &&
                Number.isFinite(old?.at) && options.sourceSeconds >= old.at;
            if (id != null && newerOwnership && !ownership.has(String(id))) {
                previous.delete(where);
                cleared.set(where, now);
                return {...item, empty: true};
            }
            const replacement = newerOwnership && equipped?.find(entry => entry.slot === where + 4 &&
                ownership.has(String(entry.id)) && String(entry.id) !== String(id));
            if (replacement) {
                previous.delete(where);
                return item;
            }
            const elsewhere = id != null && (reported ?? []).some((entry, i, native) =>
                binding(entry, native.length === HOTKEYS.length ? i : -1) !== where &&
                hasIdentity(entry, catalog, options.aliases) && String(itemId(entry, catalog, options.aliases)) === String(id));
            if (elsewhere) {
                previous.delete(where);
                return {...item, empty: true};
            }
            return old ? {...old.item, key: item.key ?? old.item.key, index: where, cooldown: item.cooldown} : item;
        });
        const slots = inventory(snapshot, equipped, catalog, options);
        for (let index = 0; index < HOTKEYS.length; index++) {
            const item = slots[index], old = previous.get(index);
            if (!item) continue;
            const native = (reported ?? []).find((entry, i, rows) => binding(entry, rows.length === HOTKEYS.length ? i : -1) === index);
            const confirmed = hasIdentity(native, catalog, options.aliases);
            if (confirmed || String(itemId(item, catalog, options.aliases)) !== String(itemId(old?.item, catalog, options.aliases)))
                previous.set(index, {item, at: confirmed ? now : options.sourceSeconds ?? now});
            else if (!old) previous.set(index, {item, at: options.sourceSeconds ?? now});
        }
        return slots;
    };
}

// Native visible items are evidence only for a conservative investment lower
// bound, not a complete inventory. Never count one reported ID twice.
export function visibleInvestment(items, catalog, aliases) {
    const totals = {};
    const seen = new Set();
    for (const item of items ?? []) {
        if (!item || item.empty) continue;
        const id = String(itemId(item, catalog, aliases) ?? '');
        if (!id || seen.has(id)) continue;
        seen.add(id);
        const definition = catalog?.itemEconomy?.[id];
        if (['weapon', 'vitality', 'spirit'].includes(definition?.category) &&
            Number.isFinite(definition.cost) && definition.cost >= 0)
            totals[definition.category] = (totals[definition.category] ?? 0) + definition.cost;
    }
    return totals;
}
