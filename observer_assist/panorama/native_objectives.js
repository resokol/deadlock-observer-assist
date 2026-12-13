function doaReadNativeObjectiveRow(row) {
    if (!row?.IsValid() || row.paneltype !== 'CitadelHudInfoFeed') return null;

    let kind;
    if (row.BHasClass('IdolPickedUp')) kind = 'urnPickup';
    else if (row.BHasClass('IdolReturned')) kind = 'urnDelivery';
    else if (['enemyDied', 'teammateDied', 'killedSelf'].some(name => row.BHasClass(name))) kind = 'kill';
    else if (!['bossDied','SoulBagPickup','noKiller'].some(name=>row.BHasClass(name)) &&
             row.FindChildTraverse('KillerImage') && row.FindChildTraverse('VictimImage')) kind = 'duel';
    else return null;

    function text(panel, className) {
        if (!panel?.IsValid()) return null;
        const labels = panel.FindChildrenWithClassTraverse(className).filter(child =>
            child.IsValid() && child.paneltype === 'Label');
        if (labels.length !== 1 || typeof labels[0].text !== 'string') return null;
        const value = labels[0].text.trim();
        return value && !/^\{[^}]+\}$/.test(value) ? value.slice(0, 160) : null;
    }

    function side(panel) {
        if (!panel?.IsValid()) return null;
        const amber = panel.BHasClass('team_1');
        const sapphire = panel.BHasClass('team_2');
        return amber !== sapphire ? (amber ? 2 : 3) : null;
    }

    const killer = row.BHasClass('noKiller') || row.BHasClass('killedSelf')
        ? null : row.FindChildTraverse('KillerContainer');
    const victim = kind === 'kill' || kind === 'duel' ? row.FindChildTraverse('VictimContainer') : null;
    const gold = row.BHasClass('hasGold') ? text(killer, 'gold') : null;
    const souls = gold && /^(?:\d+|\d{1,3}(?:[ ,\u00a0\u202f]\d{3})+)$/.test(gold)
        ? Number(gold.replace(/[ ,\u00a0\u202f]/g, '')) : null;

    function player(panel, label, variable) {
        if (!panel?.IsValid()) return null;
        const name = text(panel, label);
        if (name || typeof $ === 'undefined') return name;
        // A spectator's hidden feed may carry dialog variables before the
        // corresponding persona labels are laid out.
        try {
            const value = $.Localize?.(variable, row)?.trim();
            return value && !/^\{[^}]+\}$/.test(value) ? value.slice(0,160) : null;
        } catch (_) { return null; }
    }
    const actor = player(killer, 'killerInfo', '{s:killer_name}');
    if (kind !== 'kill' && !actor && !row.BHasClass('noKiller')) return null;
    const target = player(victim, 'victimInfo', '{s:victim_name}');
    // A neutral spectator may have no "enemy" or "teammate" class.
    // Require two distinct native teams and both persona labels.
    if (kind === 'duel') {
        if (!actor || !target || !side(killer) || !side(victim) || side(killer) === side(victim)) return null;
        kind = 'kill';
    }
    // The native panel can exist for a layout frame before its labels are
    // populated. A player kill is not a confirmed event without the victim,
    // or without the killer unless the stock row explicitly reports no killer.
    if (kind === 'kill' && (!target ||
            !row.BHasClass('noKiller') && !row.BHasClass('killedSelf') && !actor)) return null;

    return {
        kind,
        actor,
        actorSide: side(killer) ?? (kind!=='kill' ? side(row) : null),
        target,
        targetSide: side(victim),
        souls: Number.isSafeInteger(souls) ? souls : null,
    };
}

// A minimap marker has no player name. Pair it only with a witnessed pickup
// or a spectator selection confirmed on two samples. Discard the association
// on drop, ownership change or replacement of either the map or the marker.
function doaUrnCarrierReader() {
    let lastMap, lastMarker, lastSelected, carrier;
    return function (map, marker, side, pickup, selected) {
        const same = !!marker && map === lastMap && marker === lastMarker;
        if (!same || !side || carrier?.side !== side || pickup) carrier = null;
        if (marker && side && pickup?.side === side) carrier = pickup;
        if (same && selected && selected.side === side && selected.name === lastSelected?.name &&
                selected.side === lastSelected?.side) carrier = selected;
        lastMap = map;
        lastMarker = marker;
        lastSelected = selected;
        return carrier || null;
    };
}

function doaMidBossPercent(hud) {
    // Stock hud_team_objective_health.xml groups all neutral objectives together.
    // The enabled roar threshold is specific to Mid Boss (hud_objective_health.xml).
    const neutral = hud?.FindChildTraverse('objectives_health_friendly')?.FindChildTraverse('team_neutral_container');
    const active = neutral?.FindChildrenWithClassTraverse('objective').filter(p => p.IsValid() &&
        p.visible !== false && p.BHasClass('is_active') && p.BHasClass('show_roar_threshold') && !p.BHasClass('is_dead'));
    if (active?.length !== 1) return null;
    return doaObjectivePercent(active[0]);
}

function doaObjectiveBasisPoints(objective) {
    const bar = objective.FindChildTraverse('healthbar_progress');
    if (!bar?.IsValid() || !['ProgressBarWithMiddle','ProgressBar'].includes(bar.paneltype) || bar.visible === false) return null;
    const min=bar.min, max=bar.max, value=bar.value;
    if ([min,max,value].every(Number.isFinite) && max>min && value>min && value<=max)
        return Math.max(1,Math.round(10000*(value-min)/(max-min)));
    if (min == null && max == null && Number.isFinite(value) && value > 0 && value <= 1)
        return Math.max(1, Math.round(10000 * value));
    const filled = bar.FindChildrenWithClassTraverse('ProgressBarLeft');
    if (!filled.length) {
        const left = bar.FindChildTraverse('ProgressBarLeft');
        if (left?.IsValid()) filled.push(left);
    }
    const width = bar.actuallayoutwidth, current = filled.length === 1 ? filled[0].actuallayoutwidth : null;
    if (!Number.isFinite(width) || !Number.isFinite(current) || width <= 0 || current <= 0 || current > width) return null;
    return Math.max(1, Math.round(10000 * current / width));
}

function doaObjectivePercent(objective) {
    const bp = doaObjectiveBasisPoints(objective);
    return bp === null ? null : Math.max(1,Math.round(bp/100));
}

function doaPatronName(row) {
    const label = row.FindChildTraverse('name')?.text?.trim();
    const name = (label && !label.startsWith('{') ? label :
        typeof doaPlayerVariable === 'function' && doaPlayerVariable(row,'{s:objective_name}') || '').toLowerCase();
    if (['#npc_male_patron','hidden king','the hidden king','скрытый король'].includes(name)) return 'king';
    if (['#npc_female_patron','archmother','the archmother','arch mother','the arch mother','архиматерь'].includes(name)) return 'archmother';
}

function doaObjectiveRoots(hud) {
    // A spectator layout can expose the XML wrapper as a Panel. Require
    // the stock ID plus the stock type or a real team/neutral group.
    return ['objectives_health_friendly','objectives_health_enemy']
        .map(id => hud?.FindChildTraverse(id))
        .filter(p => p?.IsValid() && (p.paneltype === 'TeamObjectiveHealthPanel' ||
            ['team_friendly_container','team_enemy_container','team_neutral_container','team_1_container','team_2_container']
                .some(id => p.FindChildTraverse(id)?.IsValid())));
}

function doaPatronHealth(hud) {
    // Stock TeamObjectiveHealthPanel: TeamSpectator maps Friendly to team1
    // and Enemy to team2. The is_titan marker identifies the Patron, never
    // the walker, shield generator or neutral boss. Read its active HP bar,
    // not the decorative fakeHealthbars or bullet shield.
    const result = {};
    const panels = doaObjectiveRoots(hud);
    for (const [side,relation] of [[2,'friendly'],[3,'enemy']]) {
        const candidates = new Set();
        for (const panel of panels) {
            const group = panel.FindChildTraverse('team_' + relation + '_container') ||
                          panel.FindChildTraverse('team_' + (side-1) + '_container');
            // The empty base_boss_container exists even when the game
            // attaches an active row beside it. Search the whole team.
            for (const p of group?.FindChildrenWithClassTraverse('objective') || []) candidates.add(p);
            for (const p of group?.FindChildrenWithClassTraverse('is_titan') || []) candidates.add(p);
            if (!group) {
                for (const p of panel.FindChildrenWithClassTraverse('objective')) {
                    const one = p.BHasClass('team1'), two = p.BHasClass('team2');
                    if (one !== two && (one ? 2 : 3) === side) candidates.add(p);
                }
            }
        }
        const patrons = [...candidates].filter(p => {
            if (!p.IsValid() || p.BHasClass('is_shield_generator') || p.BHasClass('is_tier2') ||
                    p.BHasClass('is_tier1')) return false;
            const named = doaPatronName(p);
            if (!p.BHasClass('is_titan') && !named) return false;
            return (named && p.visible !== false && !p.BHasClass('out_of_combat')) ||
                p.BHasClass('is_weakened') || p.BHasClass('is_active') || p.BHasClass('on_damaged') || p.BHasClass('is_dead') ||
                p.BHasClass('is_transforming') || p.BHasClass('ObjectiveInvulnerable');
        });
        // A dead phase can coexist with the new active phase during
        // replacement. Two still-active bars are ambiguous.
        const active = patrons.filter(p => p.visible !== false && !p.BHasClass('is_dead'));
        if (active.length > 1 || !active.length && patrons.length !== 1) continue;
        const patron = active[0] || patrons[0];
        const phase = patron.BHasClass('is_transforming') ? 2 : patron.BHasClass('is_weakened') ? 1 : 0;
        if (phase === 2 || patron.BHasClass('is_dead') || patron.BHasClass('ObjectiveInvulnerable')) {
            result[side] = {phase, unavailable: true};
            continue;
        }
        // Stock CSS collapses the out-of-combat Patron unless damaged; a
        // retained layout width is not evidence of current visible HP.
        const visible = patron.visible !== false && !(patron.BHasClass('out_of_combat') && !patron.BHasClass('on_damaged'));
        const percent = visible ? doaObjectivePercent(patron) : null;
        if (!visible && phase === 0) continue;
        result[side] = percent === null ? {phase} : {phase,percent};
        const name = doaPatronName(patron);
        if (name) result[side].patron = name;
    }
    return result;
}

// Preserve readings, not the native painted widget. Only a currently active
// objective with a real progress bar and a known type can be drawn.
function doaVisibleObjectiveBars(hud) {
    const result = [];
    const seen = new Set();
    for (const root of doaObjectiveRoots(hud)) {
        for (const row of root.FindChildrenWithClassTraverse('objective')) {
            if (!row.IsValid() || row.visible === false || (!row.BHasClass('is_active') && !row.BHasClass('on_damaged')) ||
                row.BHasClass('is_dead') || row.BHasClass('is_transforming') ||
                row.BHasClass('ObjectiveInvulnerable') || row.BHasClass('cant_damage') ||
                (row.BHasClass('is_titan') && row.BHasClass('out_of_combat') && !row.BHasClass('on_damaged'))) continue;
            const kind = row.BHasClass('show_roar_threshold') ? 'midboss' :
                row.BHasClass('is_titan') || doaPatronName(row) ? 'patron' :
                row.BHasClass('is_tier2') ? 'walker' :
                row.BHasClass('is_tier1') ? 'guardian' :
                row.BHasClass('is_shield_generator') ? 'shield' : null;
            if (!kind) continue;
            let side = null;
            for (let parent = row; parent && parent !== root; parent = parent.GetParent?.()) {
                if (parent.BHasClass('team1') || parent.BHasClass('Team1') || parent.id === 'team_friendly_container' || parent.id === 'team_1_container') { side=2; break; }
                if (parent.BHasClass('team2') || parent.BHasClass('Team2') || parent.id === 'team_enemy_container' || parent.id === 'team_2_container') { side=3; break; }
            }
            if (kind !== 'midboss' && side === null) continue;
            const basisPoints = doaObjectiveBasisPoints(row);
            if (basisPoints === null) continue;
            const percent = Math.max(1,Math.round(basisPoints/100));
            const phase = kind === 'patron' ? (row.BHasClass('is_weakened') ? 1 : 0) : undefined;
            const key = [kind,side,phase,basisPoints].join(':');
            if (seen.has(key)) continue;
            seen.add(key);
            result.push({kind, ...(side !== null && kind !== 'midboss' ? {side} : {}), percent, basisPoints,
                damaged: row.BHasClass('on_damaged'),
                ...(phase !== undefined ? {phase} : {})});
        }
    }
    return result.slice(0,6);
}
