// The spectator cards have read-only ability and shop panels, independent of
// the current camera. Send only compact keys, never image URLs or panel objects.
function doaCardLoadout(card, ultimate) {
    const result = {};
    // Read the ultimate before optional inventory/rank panels. A hidden panel
    // may still have the bound dialog variable even when label.text is empty.
    const readSeconds = raw => {
        if (typeof raw !== 'string') return;
        const text = raw.replace(/<[^>]+>/g, '').trim();
        const clock = /^(\d{1,2}):([0-5]\d)$/.exec(text);
        if (clock) {
            const seconds = Number(clock[1]) * 60 + Number(clock[2]);
            return seconds > 0 && seconds <= 3600 ? seconds : undefined;
        }
        const match = /^(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:s|с|сек\.?)?$/i.exec(text);
        if (match) return Number(match[1].replace(',', '.')) || undefined;
    };
    const timer = icon => {
        try {
            if (!icon?.IsValid() || ['active','toggled_on','channeling','not_trained','NoAbility'].some(c=>icon.BHasClass?.(c))) return;
            const bound = p => {
                if (!p?.IsValid()) return;
                const value = readSeconds(p.GetAttributeString?.('cooldown_sec',''));
                if (value) return value;
                if (typeof doaPlayerVariable !== 'function') return;
                for (const token of ['{s:cooldown_sec}','{d:cooldown_sec}','{i:cooldown_sec}']) {
                    const seconds = readSeconds(doaPlayerVariable(p,token));
                    if (seconds) return seconds;
                }
            };
            const direct = bound(icon);
            if (direct) return direct;
            const values = new Set();
            for (const cls of ['cooldown_timer','cooldownSeconds']) {
                for (const label of icon.FindChildrenWithClassTraverse?.(cls) ?? []) {
                    if (!label.IsValid()) continue;
                    const seconds = readSeconds(label.text) ?? bound(label);
                    if (seconds) values.add(seconds);
                }
            }
            if (values.size === 1) return [...values][0];
            if (values.size) return;
            // Collapsed timer labels may have no text. The actual dialog
            // variable belongs to the ability inside the mini-icon host.
            const mask = icon.FindChildTraverse?.('cooldown_mask');
            if (mask?.IsValid()) {
                for (let p = mask, depth = 0; depth < 6 && p?.IsValid() && p !== icon; depth++, p = p.GetParent?.()) {
                    const seconds = bound(p);
                    if (seconds) return seconds;
                    if (p === card || p.paneltype === 'CitadelAbilityIcon') break;
                }
            }
        } catch (_) {} // Optional panel destroyed mid-frame.
    };
    let fourth;
    try {
        fourth = card.FindChildTraverse('AbilityButton4');
        if (ultimate?.unlocked !== false && !ultimate?.ready && (ultimate?.unlocked && ultimate.ready === false ||
                fourth?.BHasClass?.('cooling_down') || fourth?.BHasClass?.('inCooldown'))) {
            const status = card.FindChildTraverse('UltimateStatus');
            const mini = status?.FindChildTraverse?.('UltimateAbilityIconMini');
            const cooldown = timer(mini) ?? timer(fourth) ?? timer(status);
            if (cooldown) result.ultimate = {...ultimate, cooldown};
            else for (const host of [mini, fourth, status]) {
                if (!host?.IsValid() || ['not_trained','active','toggled_on','channeling'].some(c=>host.BHasClass?.(c))) continue;
                const mask = host.FindChildTraverse?.('cooldown_mask') ?? host.FindChildTraverse?.('CooldownAbilityImage');
                // The angular sweep is dimensionless. Never read degrees as seconds.
                const clip = mask?.style?.clip;
                const sweep = typeof clip === 'string' && /radial\([^()]*,\s*(-?\d+(?:\.\d+)?)deg\s*\)/i.exec(clip);
                const degrees = sweep && Math.abs(Number(sweep[1]));
                if (degrees > 0 && degrees < 360) {
                    result.ultimate = {...ultimate, sweepDegrees:Math.round(degrees*1000)/1000};
                    break;
                }
            }
        }
    } catch (_) {}
    try {
        const ranks = [];
        const trained = [];
        for (let i=0; i<4; i++) {
            const icon = i === 3 ? fourth : card.FindChildTraverse('AbilityButton' + (i+1));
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
