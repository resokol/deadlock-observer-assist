// The spectator cards have read-only ability and shop panels, independent of
// the current camera. Send only compact keys, never image URLs or panel objects.
function doaCardLoadout(card, ultimate) {
    const result = {};
    try {
        const ranks = [];
        for (let i=0; i<4; i++) {
            const icon = card.FindChildTraverse('AbilityButton' + (i+1));
            if (!icon?.IsValid() || icon.BHasClass?.('NoAbility')) continue;
            const tiers = [0,1,2,3].filter(n => icon.BHasClass?.('Tier'+n));
            const pips = icon.FindChildTraverse?.('ReadOnlyPipsContainer')?.FindChildrenWithClassTraverse?.('readOnlyPip');
            if (tiers.length === 1) ranks[i] = tiers[0];
            else if (!tiers.length && pips?.length === 3 && pips.every(p=>p.IsValid()))
                ranks[i] = pips.filter(p=>p.BHasClass('upgraded')).length;
            if (i !== 3 || ultimate?.unlocked === false || ultimate?.ready ||
                    !(icon.BHasClass?.('cooling_down') || ultimate?.unlocked && ultimate.ready === false) ||
                    ['active','toggled_on','channeling'].some(c=>icon.BHasClass(c))) continue;
            const labels = icon.FindChildrenWithClassTraverse?.('cooldown_timer');
            const bound = typeof doaPlayerVariable === 'function' && doaPlayerVariable(icon,'{s:cooldown_sec}');
            const value = bound || (icon.BHasClass?.('cooling_down') && labels?.length === 1 ? labels[0].text?.trim() : '');
            if (/^\d{1,3}(?:[.,]\d{1,2})?$/.test(value)) {
                const cooldown = Number(value.replace(',', '.'));
                if (cooldown > 0) result.ultimate = {...ultimate, cooldown};
            }
        }
        if (ranks.length) result.cardRanks = ranks;
        const mods = card.FindChildTraverse('mod_universal')?.FindChildTraverse?.('ModIconsContainer');
        const cells = mods?.FindChildrenWithClassTraverse?.('mod_icon_single_container');
        if (cells?.length && cells.length <= 12) {
            const keys = [];
            for (const cell of cells) {
                if (!cell.IsValid()) continue;
                const image = cell.FindChildTraverse('ModIconImage');
                const owner = cell.GetParent?.();
                const path = image?.GetImage?.() || image?.src || image?.GetAttributeString?.('src','');
                if (!path && typeof doaPlayerVariable === 'function' && owner?.IsValid()) {
                    const name = doaPlayerVariable(owner, '{s:ability_name}') || doaPlayerVariable(owner,'{s:item_name}');
                    if (name && name.length <= 64) keys.push(':'+name);
                    continue;
                }
                const key = typeof path === 'string' && path.split('/').pop().split('.')[0].toLowerCase()
                    .replace(/_[a-f0-9]{8}$/,'').replace(/_(png|psd|vsvg|tga|jpg)$/,'');
                if (!key || !/^[a-z0-9_-]{1,64}$/.test(key)) continue;
                keys.push(key);
            }
            if (keys.length) result.cardItems = keys;
        }
    } catch (_) {} // Optional panels can be destroyed between frames.
    return result;
}

function doaRosterPacket(encode, limit, value) {
    let payload = encode(value);
    if (payload.length <= limit || !value.teams) return payload;
    for (const key of ['cardRanks','cardItems']) {
        const teams = value.teams.map(t=>({...t, players:t.players.map(p=>{
            const copy = {...p};
            delete copy[key];
            return copy;
        })}));
        value = {...value, teams};
        payload = encode(value);
        if (payload.length <= limit) break;
    }
    return payload;
}
