'use strict';

const node = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
if (params.get('observer') === '1') document.documentElement.classList.add('observer-overlay');
const token = params.get('token');
const preview = token === null && params.get('preview') === '1';
const number = new Intl.NumberFormat('ru-RU');
const schema = [
    ['Игрок', 'name', 'identity'],
    ['Герой', 'hero', 'hero'],
    ['K', 'kills', 'kda'],
    ['D', 'deaths', 'kda'],
    ['A', 'assists', 'kda'],
    ['Души', 'souls', 'souls'],
    ['Душ/мин', 'soulsPerMinute', 'status'],
    ['Урон/мин', 'damagePerMinute', 'status'],
    ['Отхил', 'heroHealing', 'healing'],
    ['Урон объектам', 'objectiveDamage', 'objective'],
];
const builtIn = '/hud/packages/deadlock-default/';
let baked, native, latest;
const normal = value => String(value ?? '').normalize('NFKC').trim().toLowerCase();
function heroPortrait(player) {
    const art = document.createElement('span');
    art.className = 'portrait';
    art.setAttribute('aria-hidden', 'true');
    const name = normal(player.hero);
    const inGame = native?.heroIcons?.[player.heroId ?? native?.heroNames?.[name]];
    const tile = inGame ?? baked?.positions?.[baked?.heroes?.[name.replace(/[^a-z0-9]/g, '')]];
    const atlas = inGame ? native : baked;
    if (tile && atlas) {
        art.style.backgroundImage = 'url("' + atlas.uri + '")';
        art.style.backgroundSize = (100 * atlas.columns) + '% ' + (100 * atlas.rows) + '%';
        art.style.backgroundPosition = (100 * tile[0] / Math.max(1, atlas.columns - 1)) + '% ' +
            (100 * tile[1] / Math.max(1, atlas.rows - 1)) + '%';
    } else art.textContent = (player.hero || '—').slice(0, 2).toUpperCase();
    return art;
}
const tables = [
    { side: 2, slug: 'amber', name: 'Янтарные' },
    { side: 3, slug: 'sapphire', name: 'Сапфировые' },
];

function text(cell, value) {
    cell.textContent = typeof value === 'number' ? number.format(value) : (value ?? '—');
}

for (const table of tables) {
    const element = document.createElement('table');
    element.className = 'team ' + table.slug;
    element.setAttribute('aria-label', table.name);
    const group = document.createElement('colgroup');
    const header = element.createTHead().insertRow();
    for (const [heading, , kind] of schema) {
        const col = document.createElement('col');
        col.className = kind;
        group.append(col);
        const th = document.createElement('th');
        th.scope = 'col';
        th.textContent = heading;
        header.append(th);
    }
    element.prepend(group);
    table.body = element.createTBody();
    node('teams').append(element);
}

function render(snapshot) {
    window.DeadlockPalette.apply(snapshot);
    latest = snapshot;
    node('board').hidden = snapshot.status !== 'live';
    if (node('board').hidden) return;
    node('preview').hidden = !preview;
    text(node('clock'), snapshot.gameClock);
    const selected = snapshot.selected?.player;
    const observed = node('observed');
    observed.hidden = typeof snapshot.selected?.hp !== 'number';
    if (!observed.hidden) {
        text(observed, selected + ' · HP ' + number.format(snapshot.selected.hp) +
                       ' / ' + number.format(snapshot.selected.maxHp));
    }
    for (const table of tables) {
        const team = snapshot.teams.find(entry => entry.side === table.side);
        const title = window.DeadlockPalette.name(table.side, team?.name || table.name);
        const heading = node(table.slug + '-name');
        const logo = snapshot.teamLogos?.[table.side] ?? null;
        if (table.logo !== logo || table.title !== title) {
            table.logo = logo;
            table.title = title;
            heading.textContent = title;
            const art = window.DeadlockPalette.logo(table.side);
            if (art) heading.prepend(art);
        }
        table.body.parentElement.setAttribute('aria-label', title);
        text(node(table.slug + '-kills'), team?.kills);
        text(node(table.slug + '-souls'), team?.netWorth);
        const players = team?.players ?? [];
        const key = JSON.stringify([selected, players]);
        if (table.key === key) continue;
        table.key = key;
        table.body.replaceChildren(...players.map(player => {
            const row = document.createElement('tr');
            row.classList.toggle('observed', player.name === selected);
            for (const [, field] of schema) {
                const cell = row.insertCell();
                text(cell, field === 'name' ? player.displayName || player.name : player[field]);
                if (field === 'hero') {
                    const label = document.createElement('span');
                    label.className = 'viewer-hero';
                    label.textContent = cell.textContent;
                    cell.replaceChildren(heroPortrait(player), label);
                    cell.className = 'viewer-hero-cell';
                }
            }
            return row;
        }));
    }
}

function loadArt(url, update) {
    return fetch(url, {signal: AbortSignal.timeout(3500)}).then(response => response.ok ? response.json() : null).then(async data => {
        if (!data || !update(data)) return;
        await window.DeadlockGraphic.image(url.endsWith("catalog.json") ? native?.uri : baked?.uri);
        for (const table of tables) table.key = undefined;
        if (latest) render(latest);
    }).catch(() => {});
}
window.DeadlockGraphic.track(loadArt(builtIn + 'icons.json', data => {
    baked = {...data, uri: builtIn + 'icons.webp'};
    return true;
}));
if (!preview) window.DeadlockGraphic.track(loadArt('/game-icons/catalog.json', data => {
    if (!/^icons-[0-9a-f]{16}\.webp$/.test(data.image)) return false;
    native = {...data, uri: '/game-icons/' + data.image};
    return true;
}));
const endpoint = '/api/v1/stats';
const query = token !== null ? '?' + new URLSearchParams({ token }) : (preview ? '?preview=1' : '');
window.DeadlockGraphic.subscribe(endpoint + '/events' + query, render, () => { node('board').hidden = true; });
