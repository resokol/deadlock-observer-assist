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

// Read exact integer totals, including native locale thousands separators.
// Do not turn abbreviated/ambiguous decimal text into a fabricated total.
function doaObjectiveInteger(value) {
    if (typeof value !== 'string') return undefined;
    const text = value.trim();
    if (/^\d{1,9}$/.test(text)) return Number(text);
    if (/^\d{1,3}(?:[,\. \u00a0\u202f]\d{3}){1,2}$/.test(text))
        return Number(text.replace(/[,\. \u00a0\u202f]/g, ''));
    return undefined;
}

// The stock label can be initialized to zero while its binding already
// contains the measured total. Read both; an unambiguous positive cumulative
// reading is stronger than a zero placeholder, not a second measurement.
function doaObjectiveDamage(card) {
    const values = new Set();
    try {
        for (const label of card.FindChildrenWithClassTraverse?.('objDamageLabel') || []) {
            if (!label || label.IsValid?.() === false || label.BHasClass?.('objDamageTitle')) continue;
            const value = doaObjectiveInteger(label.text);
            if (value !== undefined) values.add(value);
        }
    } catch (_) {
        // A scoreboard label can be destroyed during the read. The bound
        // variable, when available, is independently readable.
        values.clear();
    }
    const native = doaObjectiveInteger(doaPlayerVariable(card, '{i:objective_damage}'));
    if (native !== undefined) values.add(native);
    const positive = [...values].filter(value => value > 0);
    if (positive.length === 1) return positive[0];
    if (positive.length > 1) return undefined;
    return values.has(0) ? 0 : undefined;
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
// Only this panel holds the wallet. Its sibling has the same label ID
// for item value, and must never be used for a missing balance.
function doaSpendableSouls(gold) {
    try {
        const wallet = gold?.FindChildTraverse('CurrentGoldAmount');
        if (!wallet?.IsValid()) return;
        return doaObjectiveInteger(doaPanelField(wallet, 'hudCurGoldLabel')?.replace(/<[^>]+>/g, '')) ??
            doaObjectiveInteger(doaPlayerVariable(wallet, '{i:hud_cur_gold}'));
    } catch (_) { return undefined; }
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
        let text = doaPanelField(card,label);
        if (!text || text === '0') {
            const bound = doaPlayerVariable(card, '{i:' + (key === 'level' ? 'player_level' : key) + '}');
            if (/^\d{1,7}$/.test(bound)) text = bound;
        }
        if (/^\d{1,7}$/.test(text)) result[key] = Number(text);
    }
    return result;
}
