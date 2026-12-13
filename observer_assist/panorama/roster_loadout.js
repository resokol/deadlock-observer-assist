// The spectator cards have read-only ability and shop panels, independent of
// the current camera. Send only compact keys, never image URLs or panel objects.
function doaCardLoadout(card, ultimate) {
    const result = {};
    try {
        // The small UltimateStatus can retain a bound label even while
        // read-only AbilityButton4 is collapsed. Never unhide the stock HUD.
        const timer = icon => {
            if (!icon?.IsValid() || ['active','toggled_on','channeling','not_trained'].some(c=>icon.BHasClass?.(c))) return;
            const bound = typeof doaPlayerVariable === 'function' && doaPlayerVariable(icon,'{s:cooldown_sec}');
            const values = [bound];
            for (const cls of ['cooldown_timer','cooldownSeconds']) {
                const labels = icon.FindChildrenWithClassTraverse?.(cls);
                if (labels?.length === 1) values.push(labels[0].text?.trim());
            }
            const value = values.find(v=>typeof v==='string' && /^\d{1,3}(?:[.,]\d{1,2})?$/.test(v) && Number(v.replace(',', '.'))>0);
            if (value) result.ultimate = {...ultimate, cooldown: Number(value.replace(',', '.'))};
        };
        if (ultimate?.unlocked && ultimate.ready === false) {
            const status = card.FindChildTraverse('UltimateStatus');
            timer(status?.FindChildTraverse?.('UltimateAbilityIconMini'));
            if (!result.ultimate) timer(status);
        }
        const ranks = [];
        const trained = [];
        for (let i=0; i<4; i++) {
            const icon = card.FindChildTraverse('AbilityButton' + (i+1));
            if (!icon?.IsValid() || icon.BHasClass?.('NoAbility')) continue;
            if (icon.BHasClass?.('not_trained') ||
                (icon.paneltype === 'CitadelHudAbilityButton' || icon.BHasClass?.('canUnlock')) && !icon.BHasClass?.('isUnlocked'))
                trained[i] = false;
            else if (icon.BHasClass?.('trained') || icon.BHasClass?.('isUnlocked')) trained[i] = true;
            const tiers = [0,1,2,3].filter(n => icon.BHasClass?.('Tier'+n));
            const pips = icon.FindChildTraverse?.('ReadOnlyPipsContainer')?.FindChildrenWithClassTraverse?.('readOnlyPip');
            if (tiers.length === 1) ranks[i] = tiers[0];
            else if (!tiers.length && pips?.length === 3 && pips.every(p=>p.IsValid()))
                ranks[i] = pips.filter(p=>p.BHasClass('upgraded')).length;
            if (i !== 3 || ultimate?.unlocked === false || ultimate?.ready ||
                    !(icon.BHasClass?.('cooling_down') || icon.BHasClass?.('inCooldown') ||
                      ultimate?.unlocked && ultimate.ready === false) ||
                    ['active','toggled_on','channeling'].some(c=>icon.BHasClass(c))) continue;
            if (!result.ultimate) timer(icon);
        }
        if (ranks.length) result.cardRanks = ranks;
        if (trained.length) result.cardTrained = trained;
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
    for (const key of ['cardTrained','cardRanks','cardItems']) {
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
