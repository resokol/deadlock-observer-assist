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

function doaPlayerVariable(card, token) {
    try {
        const value = $.Localize?.(token, card);
        if (typeof value !== 'string') return undefined;
        const text = value.trim();
        return text && text.length <= 160 && text !== token && !/^\{[^}]+\}$/.test(text) ? text : undefined;
    } catch (_) {
        return undefined;
    }
}

// Valve's top bar puts a localized heading and the measured value in the
// same class. Only an unambiguous integer on this player's card is a total.
function doaObjectiveDamage(card) {
    const values = new Set();
    try {
        for (const label of card.FindChildrenWithClassTraverse?.('objDamageLabel') || []) {
            if (!label || label.IsValid?.() === false || label.BHasClass?.('objDamageTitle')) continue;
            const raw = label.text;
            if (typeof raw !== 'string') continue;
            const text = raw.trim().replace(/[\s\u00a0\u202f]/g, '');
            if (/^\d{1,9}$/.test(text)) values.add(Number(text));
        }
    } catch (_) {
        // Panorama may delete an optional scoreboard label between the lookup
        // and the read. The other measurements and camera slots are still valid.
        return undefined;
    }
    if (values.size) return values.size === 1 ? [...values][0] : undefined;
    const native = doaPlayerVariable(card, '{i:objective_damage}');
    return /^\d{1,9}$/.test(native) ? Number(native) : undefined;
}

function doaPlayerName(card) {
    const labels = [...(card.FindChildrenWithClassTraverse?.('PlayerName') || [])];
    const byId = card.FindChildTraverse?.('PlayerName');
    if (byId) labels.push(byId);
    const texts = items => new Set(items.map(label => label?.text?.trim?.())
        .filter(name => name && name.length <= 160 && !/^\{[^}]+\}$/.test(name)));
    const shown = texts(labels.filter(label => label && label.visible !== false));
    const names = shown.size ? shown : texts(labels);
    return names.size ? (names.size === 1 ? [...names][0] : '') : doaPlayerVariable(card, '{s:player_name}');
}
function doaPanelField(panel, key) {
    try {
        const direct = panel?.FindChildTraverse?.(key);
        const labels = panel?.FindChildrenWithClassTraverse?.(key) || [];
        const values = new Set([direct, ...labels].map(p => p?.text?.trim?.())
            .filter(value => value && value.length <= 160 && !/^\{[^}]+\}$/.test(value)));
        return values.size === 1 ? [...values][0] : undefined;
    } catch (_) {
        return undefined;
    }
}
function doaCardStats(card, live = true) {
    const result = {};
    const objective = live ? doaObjectiveDamage(card) : undefined;
    if (objective !== undefined) result.objectiveDamage = objective;
    const hero = doaPanelField(card, 'HeroName') || doaPlayerVariable(card, '{s:hero_name}');
    if (hero) result.hero = hero;
    const heroId = doaPlayerVariable(card, '{i:hero_id}');
    if (/^[1-9]\d{0,6}$/.test(heroId)) result.heroId = Number(heroId);
    const souls = (doaPanelField(card, 'SoulsValue') || doaPlayerVariable(card, '{s:gold}'))?.replace(/<[^>]+>/g, '');
    if (souls) {
        const compact = souls.replace(/[\s\u00a0\u202f]/g, '');
        if (/^\d{1,3}(?:,\d{3})+$/.test(compact)) result.souls = compact.replace(/,/g, '');
        else if (/^(?:\d{1,9}|\d{1,6}(?:[.,]\d{1,3})?[kKmMкКмМ])$/.test(compact)) result.souls = compact;
    }
    for (const [key,label] of [['level','HeroLevelLabel'], ['kills','kills'], ['deaths','deaths'], ['assists','assists']]) {
        if (!live && key !== 'level') continue;
        const text = doaPanelField(card,label) ?? doaPlayerVariable(card, '{i:' + (key === 'level' ? 'player_level' : key) + '}');
        if (/^\d{1,7}$/.test(text)) result[key] = Number(text);
    }
    return result;
}
