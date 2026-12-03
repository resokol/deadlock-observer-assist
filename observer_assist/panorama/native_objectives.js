function doaReadNativeObjectiveRow(row) {
    if (!row?.IsValid() || row.visible === false || row.paneltype !== 'CitadelHudInfoFeed') return null;

    let kind;
    if (row.BHasClass('IdolPickedUp')) kind = 'urnPickup';
    else if (row.BHasClass('IdolReturned')) kind = 'urnDelivery';
    else if (['enemyDied', 'teammateDied', 'killedSelf'].some(name => row.BHasClass(name))) kind = 'kill';
    else return null;

    function text(panel, className) {
        if (!panel?.IsValid()) return null;
        const labels = panel.FindChildrenWithClassTraverse(className).filter(child =>
            child.IsValid() && child.visible !== false && child.paneltype === 'Label');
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
    const victim = kind === 'kill' ? row.FindChildTraverse('VictimContainer') : null;
    const gold = row.BHasClass('hasGold') ? text(killer, 'gold') : null;
    const souls = gold && /^(?:\d+|\d{1,3}(?:[ ,\u00a0\u202f]\d{3})+)$/.test(gold)
        ? Number(gold.replace(/[ ,\u00a0\u202f]/g, '')) : null;

    return {
        kind,
        actor: text(killer, 'killerInfo'),
        actorSide: side(killer),
        target: text(victim, 'victimInfo'),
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
