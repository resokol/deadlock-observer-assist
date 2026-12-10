function doaSpectatorCards(team) {
    const container = team && team.FindChildTraverse('PlayersContainer');
    if (!container) return [];
    const cards = [];
    // The game uses the container's slots for camera keys. Layout and traversal can reorder the portraits.
    for (let index = 0; index < container.GetChildCount(); index += 1) {
        const card = container.GetChild(index);
        if (card.paneltype === 'CitadelHudTopBarPlayer' && /^TopBarPlayer\d+$/.test(card.id)) cards.push(card);
    }
    return cards;
}

// Valve's top bar puts a localized heading and the measured value in the
// same class. Only an unambiguous integer on this player's card is a total.
function doaObjectiveDamage(card) {
    const values = new Set();
    for (const label of card.FindChildrenWithClassTraverse?.('objDamageLabel') || []) {
        if (label.BHasClass?.('objDamageTitle') || typeof label.text !== 'string') continue;
        const text = label.text.trim().replace(/[\s\u00a0\u202f]/g, '');
        if (/^\d{1,9}$/.test(text)) values.add(Number(text));
    }
    return values.size === 1 ? [...values][0] : undefined;
}
