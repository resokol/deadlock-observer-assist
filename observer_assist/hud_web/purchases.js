'use strict';

const node = id => document.getElementById(id);
const board = node('board');
const params = new URLSearchParams(location.search);
const token = params.get('token');
const preview = token === null && params.get('preview') === '1';
const builtIn = '/hud/packages/deadlock-default/';
const normalize = text => String(text ?? '').normalize('NFKC').trim().toLowerCase();
const validId = id => Number.isSafeInteger(id) && id > 0;
let latest;
let catalog;
let fallback;
let lastRows;

function element(tag, className, content) {
    const result = document.createElement(tag);
    result.className = className;
    if (content != null) result.textContent = content;
    return result;
}

function history(items) {
    return Array.isArray(items) ? items.filter(item => item &&
        ((typeof item.name === 'string' && item.name.trim()) || validId(item.itemId)) &&
        Number.isFinite(item.gameSeconds) && item.gameSeconds >= 0)
        .sort((a, b) => a.gameSeconds - b.gameSeconds).slice(-12) : [];
}

function purchaseRow(item) {
    const id = item.itemId ?? catalog?.abilityNames?.[normalize(item.name)];
    const caption = item.name || (validId(id) && Object.entries(catalog?.abilityNames ?? {})
        .find(([name, value]) => value === id && !name.startsWith('upgrade_') && !name.startsWith('ability_'))?.[0]) ||
        'Предмет ' + (id ?? '—');
    const nativeTile = catalog?.abilityIcons?.[id];
    const key = normalize(caption).replace(/['’]/g, '').replace(/[^a-z0-9]+/g, '_');
    const tile = nativeTile ?? fallback?.positions?.['item-' + key];
    const atlas = nativeTile ? catalog : fallback;
    const art = element('span', 'art', tile ? '' : caption.slice(0, 2).toUpperCase());
    art.setAttribute('role', 'img');
    art.setAttribute('aria-label', caption);
    if (tile) {
        art.style.backgroundImage = 'url("' + atlas.uri + '")';
        art.style.backgroundSize = (100 * atlas.columns) + '% ' + (100 * atlas.rows) + '%';
        art.style.backgroundPosition = (100 * tile[0] / Math.max(1, atlas.columns - 1)) + '% ' +
                                       (100 * tile[1] / Math.max(1, atlas.rows - 1)) + '%';
    }
    const row = element('li', '');
    const seconds = Math.floor(item.gameSeconds);
    const time = Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
    const details = element('div', 'details');
    details.append(element('time', '', time));
    const tier = catalog?.itemTiers?.[id] ?? item.tier;
    if (Number.isInteger(tier) && tier >= 1 && tier <= 5) {
        const badge = element('span', 'tier', 'T' + tier);
        badge.dataset.tier = String(tier);
        badge.setAttribute('aria-label', 'Тир ' + tier);
        details.append(badge);
    }
    details.append(element('span', 'name', caption));
    row.append(art, details);
    return row;
}

function render(snapshot) {
    window.DeadlockPalette.apply(snapshot);
    latest = snapshot;
    const { selected, teams, status } = snapshot;
    if (status !== 'live' || !selected?.player) {
        board.hidden = true;
        return;
    }
    const candidates = (teams ?? []).flatMap(team => (team.players ?? [])
        .filter(player => player.name === selected.player)
        .map(player => ({ player, side: team.side })));
    const match = candidates.length === 1 ? candidates[0] : null;
    const player = match?.player;
    const direct = history(selected.purchaseHistory);
    const items = direct.length ? direct : history(player?.purchaseHistory);
    node('identity').textContent = [selected.displayName || player?.displayName || selected.player,
        selected.hero || player?.hero].filter(Boolean).join(' · ');
    board.dataset.side = match?.side ?? '';
    const signature = JSON.stringify(items);
    if (signature !== lastRows) {
        lastRows = signature;
        node('history').replaceChildren(...items.map(purchaseRow));
    }
    node('history').hidden = !items.length;
    node('empty').hidden = Boolean(items.length);
    node('preview').hidden = !preview;
    board.hidden = false;
}

function loadAtlas(url, update) {
    return fetch(url, {signal: AbortSignal.timeout(3500)}).then(response => response.ok && response.json()).then(async data => {
        if (!data || !update(data)) return;
        await window.DeadlockGraphic.image(url.endsWith('catalog.json') ? catalog?.uri : fallback?.uri);
        if (latest) {
            lastRows = undefined;
            render(latest);
        }
    }).catch(() => {});
}
window.DeadlockGraphic.track(loadAtlas(builtIn + 'icons.json', data => {
    fallback = { ...data, uri: builtIn + 'icons.webp' };
    return true;
}));
window.DeadlockGraphic.track(loadAtlas('/game-icons/catalog.json', data => {
    if (!/^icons-[0-9a-f]{16}\.webp$/.test(data.image)) return false;
    catalog = { ...data, uri: '/game-icons/' + data.image };
    return true;
}));
const query = token !== null ? '?' + new URLSearchParams({ token }) : (preview ? '?preview=1' : '');
window.DeadlockGraphic.subscribe('/api/v1/stats/events' + query, render, () => { board.hidden = true; });
