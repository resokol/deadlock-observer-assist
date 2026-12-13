'use strict';

const node = id => document.getElementById(id);
const board = node('board');
const params = new URLSearchParams(location.search);
const token = params.get('token');
const preview = token === null && params.get('preview') === '1';
const number = new Intl.NumberFormat('ru-RU');
const builtIn = '/hud/packages/deadlock-default/';
const normalize = text => String(text ?? '').normalize('NFKC').trim().toLowerCase();
const fallbackKey = text => normalize(text).replace(/['’]/g, '').replace(/[^a-z0-9]+/g, '_');
const identity = value => typeof value === 'string' && value.trim() || Number.isSafeInteger(value) && value > 0;
const shown = value => Number.isFinite(value) ? number.format(value) :
    typeof value === 'string' && value.trim() ? value : '—';
const categories = [
    ['weapon', 'Оружие', '#f1b36b'], ['vitality', 'Живучесть', '#a0dab0'], ['spirit', 'Спирит', '#c6a6ef'],
];
let catalog;
let fallback;
let latest;
let lastTeams;
let itemIds = new Set();
let namesById = new Map();

function element(tag, className, content) {
    const result = document.createElement(tag);
    result.className = className;
    if (content != null) result.textContent = content;
    return result;
}

function art(className, label, tile, atlas) {
    const initials = label && !/^\d+$/.test(label) ? label.slice(0, 2).toUpperCase() : '—';
    const result = element('span', className, tile ? '' : initials);
    result.setAttribute('role', 'img');
    result.setAttribute('aria-label', label || 'Нет данных');
    if (tile && atlas) {
        result.style.backgroundImage = 'url("' + atlas.uri + '")';
        result.style.backgroundSize = (100 * atlas.columns) + '% ' + (100 * atlas.rows) + '%';
        result.style.backgroundPosition = (100 * tile[0] / Math.max(1, atlas.columns - 1)) + '% ' +
                                          (100 * tile[1] / Math.max(1, atlas.rows - 1)) + '%';
    }
    return result;
}

function portrait(player) {
    const heroId = player.heroId ?? catalog?.heroNames?.[normalize(player.hero)];
    const native = catalog?.heroIcons?.[heroId];
    const key = normalize(player.hero).replace(/[^a-z0-9]/g, '');
    const tile = native ?? fallback?.positions?.[fallback?.heroes?.[key]];
    return art('portrait', player.hero, tile, native ? catalog : fallback);
}

function idOf(slot) {
    return slot?.id ?? slot?.itemId ?? catalog?.abilityNames?.[normalize(slot?.name)];
}

function slotArtwork(slot, kind) {
    const id = idOf(slot);
    const label = slot.name || namesById.get(String(id)) || (identity(id) ? String(id) : '—');
    const native = catalog?.abilityIcons?.[id];
    const key = kind + '-' + fallbackKey(label);
    const assetKey = typeof slot.icon === 'string' && slot.icon.startsWith(kind + '-') ? slot.icon : key;
    const tile = native ?? fallback?.positions?.[assetKey];
    return art('icon', label, tile, native ? catalog : fallback);
}

function itemList(player, observed) {
    const slots = [];
    const seen = new Set();
    // Prefer real Panorama item identity over a replay slot; replay also includes
    // passive items which do not appear in the selected HUD's active slots.
    const visible = [...(observed?.itemSlots ?? player.itemSlots ?? []), ...(observed?.passiveItemSlots ?? player.passiveItemSlots ?? [])];
    const previous = player.lastSeenInventory;
    const current = [player.ownedItemIds, observed?.ownedItemIds, player.ownedItems]
        .find(Array.isArray);
    const known = [...(player.visibleItemIds ?? []), ...(previous?.ids ?? [])];
    const ownership = current ?? (known.length ? known : undefined);
    if (!current && !visible.some(s => s && !s.empty) && previous?.slots) visible.push(...previous.slots);
    const ids = Array.isArray(ownership) ? new Set(ownership.map(String)) : itemIds;
    const replay = (observed?.loadout ?? player.loadout ?? []).filter(item => ids.has(String(idOf(item))));
    if (Array.isArray(ownership)) replay.push(...ownership.map(id => ({id})));
    for (const item of [...visible, ...replay]) {
        if (!item || item.empty) continue;
        const id = idOf(item);
        const key = id != null ? 'id:' + id : normalize(item.name ?? item.icon);
        if (!key || seen.has(key)) continue;
        seen.add(key);
        slots.push(item);
    }
    return slots.slice(0, 12);
}

function abilityList(player, observed) {
    const slots = new Map();
    const ambiguous = new Set();
    const loadout = observed?.loadout ?? player.loadout ?? [];
    for (const ability of loadout) {
        if (!ability || !Number.isInteger(ability.slot) || ability.slot < 0 || ability.slot > 3 ||
                itemIds.has(String(idOf(ability))) || !identity(idOf(ability))) continue;
        const index = ability.slot;
        if (ambiguous.has(index)) continue;
        const previous = slots.get(index);
        if (previous && String(idOf(previous)) !== String(idOf(ability))) {
            ambiguous.add(index);
            slots.delete(index);
        } else if (previous) {
            slots.set(index, {...previous, level: previous.level === ability.level ? previous.level : undefined});
        } else {
            slots.set(index, ability);
        }
    }
    for (const [index, ability] of (observed?.abilitySlots ?? player.abilitySlots ?? []).entries()) {
        if (!ability) continue;
        const key = String(ability.key ?? '');
        const slot = /^[1-4]$/.test(key) ? Number(key) - 1 : Number.isInteger(ability.index) ? ability.index : index;
        if (slot < 0 || slot > 3) continue;
        const previous = slots.get(slot);
        const known = idOf(ability);
        // Do not transplant a replay upgrade level to a different identity.
        if (previous && known != null && String(known) !== String(idOf(previous))) {
            slots.set(slot, ability);
        } else {
            slots.set(slot, {...previous, ...ability, id: known ?? idOf(previous)});
        }
    }
    // Catalog identities are static hero metadata, not live upgrade/cooldown data.
    // Never replace a conflicting observed slot or imply an unobserved level.
    const heroId = player.heroId ?? catalog?.heroNames?.[normalize(player.hero)];
    const kit = catalog?.heroSlots?.[heroId];
    if (kit) for (let index = 0; index < 4; index++) {
        const id = kit[index + 1];
        if (ambiguous.has(index) || !identity(id) || !catalog?.abilityIcons?.[id]) continue;
        const previous = slots.get(index);
        if (!previous || !identity(idOf(previous))) slots.set(index, {...previous, id, catalogOnly: !previous});
    }
    return [...slots.entries()].sort(([a], [b]) => a - b).map(([index, slot]) => {
        const rank = player.abilitySlots?.find(s => s?.index === index);
        const unlocked = (index === 3 ? player.ultimate?.unlocked : undefined) ?? slot.unlocked ?? rank?.unlocked;
        return {...slot, unlocked};
    });
}

function itemSlot(item) {
    const slot = element('div', 'item-slot');
    slot.append(slotArtwork(item, 'item'));
    const tier = catalog?.itemTiers?.[idOf(item)] ?? item.tier;
    if (Number.isInteger(tier) && tier >= 1 && tier <= 5) {
        slot.dataset.tier = String(tier);
        const badge = element('span', 'tier', 'T' + tier);
        badge.dataset.tier = String(tier);
        badge.setAttribute('aria-label', 'Тир ' + tier);
        slot.append(badge);
    }
    return slot;
}

function abilitySlot(ability) {
    const slot = element('div', 'ability-slot');
    slot.append(slotArtwork(ability, 'ability'));
    slot.toggleAttribute('data-untrained', ability.unlocked === false);
    if (ability.catalogOnly) slot.dataset.catalogOnly = '1';
    const verified = Number.isInteger(ability.level) && ability.level >= 0 && ability.level <= 3;
    const upgrade = element('span', 'upgrade', verified ? null : '—');
    if (verified) {
        slot.dataset.level = String(ability.level);
        upgrade.setAttribute('role', 'img');
        upgrade.setAttribute('aria-label', 'Улучшений: ' + ability.level + ' из 3');
        for (let pip = 0; pip < 3; pip += 1) {
            const marker = element('i', 'pip');
            marker.toggleAttribute('data-lit', pip < ability.level);
            upgrade.append(marker);
        }
    }
    slot.append(upgrade);
    return slot;
}

function loadoutBlock(className, slots, makeSlot) {
    const result = element('div', className);
    if (slots.length) result.append(...slots.map(makeSlot));
    else result.append(element('span', 'unknown', '—'));
    return result;
}

function compact(value) {
    if (!Number.isFinite(value) || Math.abs(value) < 1000) return shown(value);
    const n = value / 1000;
    return n.toFixed(Math.abs(n) < 10 ? 1 : 0).replace(/\.0$/, '') + 'k';
}
function stat(label, value, className, exact = value) {
    const result = element('div', '');
    const display = element('span', className, value);
    display.title = shown(exact);
    result.append(element('b', '', label), display);
    return result;
}
function overviewColumns() {
    const header = element('div', 'column-head');
    const metrics = element('div', 'stats');
    for (const name of ['K/D/A', '\u0414\u0443\u0448\u0438', '\u0423\u0440.', '\u0423\u0440\u043e\u043d', '\u041e\u0431\u044a.', '\u0425\u0438\u043b']) metrics.append(element('span', '', name));
    header.append(element('span', '', '\u0418\u0433\u0440\u043e\u043a / \u0433\u0435\u0440\u043e\u0439'), metrics,
        element('span', '', '\u041f\u0440\u0435\u0434\u043c\u0435\u0442\u044b'), element('span', '', '\u0421\u043f\u043e\u0441\u043e\u0431\u043d\u043e\u0441\u0442\u0438'),
        element('span', '', '\u0412\u043b\u043e\u0436\u0435\u043d\u0438\u044f'));
    return header;
}
function progression(player, observed) {
    const root = element('div', 'progression');
    const estimates = observed?.estimatedInvestment ?? player.estimatedInvestment;
    const known = categories.every(([key]) => Number.isFinite(estimates?.[key]) && estimates[key] >= 0);
    const total = known ? categories.reduce((sum, [key]) => sum + estimates[key], 0) : 0;
    root.setAttribute('aria-label', 'Оценка вложений по предметам');
    const native = observed?.nativeInvestment ?? player.nativeInvestment;
    const lower = observed?.estimatedInvestmentLowerBound ?? player.estimatedInvestmentLowerBound;
    root.title = native ? 'Заполнение шкал в игре' : 'Оценка по текущему инвентарю';
    for (const [key, label, color] of categories) {
        const category = element('div', '');
        category.style.setProperty('--category', color);
        const basis = native?.[key];
        const measured = Number.isInteger(basis) && basis >= 0 && basis <= 10000;
        const value = measured ? (basis === 10000 ? 100 : Math.floor(basis/100)) + '%' :
            known ? compact(estimates[key]) : Number.isFinite(lower?.[key]) ? '≥' + compact(lower[key]) : '—';
        category.append(element('b', '', label), element('span', '', value));
        if (known || measured) {
            const track = element('span', 'progress-track');
            const fill = element('div', 'progress-fill');
            fill.style.width = (measured ? basis/100 : total > 0 ? 100 * estimates[key] / total : 0) + '%';
            track.append(fill);
            category.append(track);
        }
        root.append(category);
    }
    return root;
}

function playerCard(player, observed) {
    const card = element('article', 'player-card');
    card.toggleAttribute('data-observed', Boolean(observed));
    const heading = element('header', 'player-head');
    const title = player.displayName || player.name;
    const label = element('div', 'identity');
    const name = element('h3', '', shown(title));
    name.title = title ?? '';
    label.append(name, element('p', '', shown(player.hero)));
    heading.append(portrait(player), label);
    const stats = element('div', 'stats');
    const kda = ['kills', 'deaths', 'assists'].map(field => shown(player[field])).join(' / ');
    stats.append(stat('K / D / A', kda, 'kda'), stat('ДУШИ', compact(player.souls ?? player.netWorth), 'souls', player.souls ?? player.netWorth),
                 stat('УРОВЕНЬ', shown(player.level), 'level'));
    stats.append(stat('\u0423\u0440\u043e\u043d \u043f\u043e \u0438\u0433\u0440\u043e\u043a\u0430\u043c', compact(player.heroDamage), 'hero-damage', player.heroDamage),
                 stat('\u0423\u0440\u043e\u043d \u043f\u043e \u043e\u0431\u044a\u0435\u043a\u0442\u0430\u043c', compact(player.objectiveDamage), 'objective-damage', player.objectiveDamage),
                 stat('\u041b\u0435\u0447\u0435\u043d\u0438\u0435', compact(player.heroHealing), 'hero-healing', player.heroHealing));
    const summary = element('div', 'row-summary');
    summary.append(heading, stats);
    const group = (kind, title, contents) => {
        const chunk = element('section', 'row-group ' + kind);
        chunk.append(element('p', 'loadout-label', title), contents);
        return chunk;
    };
    const inventory = loadoutBlock('inventory', itemList(player, observed), itemSlot);
    if (Number.isFinite(player.lastSeenInventory?.gameSeconds) && player.lastSeenInventory.gameSeconds >= 0) {
        const seconds = Math.floor(player.lastSeenInventory.gameSeconds);
        inventory.dataset.observedAt = seconds;
        inventory.title = 'Последнее наблюдение · ' + Math.floor(seconds/60) + ':' + String(seconds%60).padStart(2,'0');
    }
    card.append(summary,
        group('row-items', 'Предметы', inventory),
        group('row-skills', 'Способности', loadoutBlock('abilities', abilityList(player, observed), abilitySlot)),
        group('row-investment', 'Оценка вложений по предметам', progression(player, observed)));
    return card;
}

function teamSection(team, side, selected, logo) {
    const section = element('section', 'team');
    section.dataset.side = side;
    const header = element('header', 'team-head');
    // Only bounded inline PNGs are accepted. Team logos are decoded and
    // normalized by the tournament database; never load external URLs.
    if (typeof logo === 'string' && logo.length <= 1572886 &&
            /^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(logo)) {
        const image = element('img', 'team-logo');
        image.alt = '';
        image.setAttribute('aria-hidden', 'true');
        image.addEventListener('error', () => image.remove(), {once: true});
        image.src = logo;
        header.append(image);
    }
    header.append(element('h2', '', window.DeadlockPalette.name(side, team?.name || (side === 2 ? 'Янтарные' : 'Сапфировые'))),
                  element('span', 'worth', 'Души · ' + shown(team?.netWorth)),
                  element('span', 'score', shown(team?.kills)));
    const cards = element('div', 'cards');
    for (const player of (team?.players ?? []).slice(0, 6))
        cards.append(playerCard(player, selected?.player === player.name ? selected : null));
    section.append(header, overviewColumns(), cards);
    return section;
}

function render(snapshot) {
    window.DeadlockPalette.apply(snapshot);
    latest = snapshot;
    const { status, selected } = snapshot;
    const teams = snapshot.teams ?? [];
    board.hidden = status !== 'live';
    if (board.hidden) return;
    node('clock').textContent = shown(snapshot.gameClock);
    node('preview').hidden = !preview;
    const matches = teams.flatMap(team => (team.players ?? []).filter(player => player.name === selected?.player));
    const observed = matches.length === 1 ? selected : null;
    const signature = JSON.stringify([teams, snapshot.teamNames, snapshot.teamLogos, observed?.player, observed?.itemSlots, observed?.abilitySlots,
        observed?.loadout, observed?.nativeInvestment, observed?.estimatedInvestmentLowerBound, observed?.estimatedInvestment, observed?.ownedItemIds, observed?.passiveItemSlots]);
    if (signature === lastTeams) return;
    lastTeams = signature;
    node('teams').replaceChildren(...[2, 3].map(side => teamSection(teams.find(team => team.side === side), side, observed, snapshot.teamLogos?.[side])));
}

function refreshAtlas(url, update) {
    return window.DeadlockGraphic.json(url).then(async data => {
        if (!data || !update(data)) return;
        await window.DeadlockGraphic.image(url.endsWith('catalog.json') ? catalog?.uri : fallback?.uri);
        if (latest) {
            lastTeams = undefined;
            render(latest);
        }
    }).catch(() => {});
}
window.DeadlockGraphic.track(refreshAtlas(builtIn + 'icons.json', data => {
    fallback = {...data, uri: builtIn + 'icons.webp'};
    return true;
}));
function refreshNative() {
    return refreshAtlas('/game-icons/catalog.json', data => {
        if (!/^icons-[0-9a-f]{16}\.webp$/.test(data.image) ||
            JSON.stringify(data) === catalog?.catalogKey) return false;
        catalog = {...data, catalogKey: JSON.stringify(data), uri: '/game-icons/' + data.image};
        itemIds = new Set((data.items ?? []).map(String));
        namesById = new Map();
        for (const [name, id] of Object.entries(data.abilityNames ?? {})) {
            if (name.startsWith('upgrade_') || name.startsWith('ability_')) continue;
            const key = String(id);
            if (!namesById.has(key) || name.includes(' ')) namesById.set(key, name);
        }
        return true;
    });
}
window.DeadlockGraphic.track(refreshNative());
setInterval(refreshNative, 1500);
const query = token !== null ? '?' + new URLSearchParams({token}) : (preview ? '?preview=1' : '');
window.DeadlockGraphic.subscribe('/api/v1/stats/events' + query, render, () => { board.hidden = true; });
