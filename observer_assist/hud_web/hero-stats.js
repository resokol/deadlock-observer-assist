'use strict';

const node = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
if (params.get('observer') === '1') document.documentElement.classList.add('observer-overlay');
const token = params.get('token');
const preview = token === null && params.get('preview') === '1';
const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 });
const signed = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0, signDisplay: 'exceptZero' });
const percentage = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 1 });
const format = (value, formatter = number) => Number.isFinite(value) ? formatter.format(value) : '—';
const historyColumns = [
    ['Матчи', 'matches', number], ['Винрейт', 'kdaShare', percentage], ['Урон / матч', 'avgHeroDamage', number],
    ['Души / мин', 'soulsPerMinute', number], ['Хедшоты', 'headshotRate', percentage],
    ['Точность', 'accuracy', percentage],
];
let fallback;
let catalog;
let latest;
let lastRows;
let lastLanes;

function element(tag, className, content) {
    const result = document.createElement(tag);
    if (className) result.className = className;
    if (content != null) result.textContent = content;
    return result;
}

function portrait(player) {
    const art = element('span', 'portrait');
    art.setAttribute('aria-hidden', 'true');
    const key = (player.hero ?? '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const localized = (player.hero ?? '').normalize('NFKC').trim().toLowerCase();
    const native = !preview && catalog?.heroIcons[player.heroId ?? catalog.heroNames[localized]];
    const tile = native || fallback?.positions[fallback.heroes[key]];
    const atlas = native ? catalog : fallback;
    if (tile && atlas) {
        art.style.backgroundImage = 'url("' + atlas.uri + '")';
        art.style.backgroundSize = (atlas.columns * 100) + '% ' + (atlas.rows * 100) + '%';
        art.style.backgroundPosition = (100 * tile[0] / Math.max(1, atlas.columns - 1)) + '% ' +
                                       (100 * tile[1] / Math.max(1, atlas.rows - 1)) + '%';
    } else {
        art.textContent = (player.hero || '—').slice(0, 2).toUpperCase();
    }
    return art;
}

function teamTable(team, title) {
    title = window.DeadlockPalette.name(team?.side, title);
    const section = element('section', 'team');
    const heading = element('h2', '');
    const logo = window.DeadlockPalette.logo(team?.side);
    if (logo) heading.append(logo);
    heading.append(element('span', 'team-title', title));
    heading.append(element('span', 'team-rate', 'Винрейт ' + format(team?.winRate, percentage)));
    section.append(heading);
    const table = element('table');
    table.setAttribute('aria-label', title);
    const sizes = element('colgroup');
    for (const kind of ['identity', ...historyColumns.map(() => '')]) {
        sizes.append(element('col', kind));
    }
    table.append(sizes);
    const head = table.createTHead();
    const first = head.insertRow();
    for (const label of ['Игрок']) {
        const th = element('th', '', label);
        th.scope = 'col';
        th.rowSpan = 2;
        first.append(th);
    }
    const history = element('th', 'history-band', 'В этом турнире');
    history.colSpan = historyColumns.length;
    history.scope = 'colgroup';
    first.append(history);
    const second = head.insertRow();
    for (const [label] of historyColumns) {
        const th = element('th', '', label);
        th.scope = 'col';
        second.append(th);
    }
    const body = table.createTBody();
    for (const player of team?.players ?? []) {
        const row = body.insertRow();
        const identity = element('div', 'identity-cell');
        const label = element('span');
        label.append(element('strong', '', player.displayName || player.name), element('small', '', player.hero ?? ''));
        identity.append(portrait(player), label);
        row.insertCell().append(identity);
        for (const [, field, formatter] of historyColumns) {
            const cell = row.insertCell();
            if (field === 'kdaShare') {
                const stats = player.history?.confirmedStats;
                cell.textContent = format(stats?.kdaShare, formatter);
                cell.title = '(ΣK + ΣA) / (ΣK + ΣD + ΣA)' +
                    (Number.isInteger(stats?.kdaSamples) ? ' · ' + stats.kdaSamples + '/' + player.history.matches : '');
                continue;
            }
            cell.textContent = format(player.history?.[field], formatter);
            if (player.history?.samples || player.history?.matches) {
                const samples = field === 'soulsPerMinute' ? player.history.soulsSamples : player.history.shotSamples?.[field];
                cell.title = Number.isInteger(samples)
                    ? `${document.documentElement.lang === 'en' ? 'Matches with measured data' : 'Матчей с измеренными данными'}: ${samples}/${player.history.samples ?? player.history.matches}`
                    : 'Матчей: ' + number.format(player.history.matches);
            }
        }
    }
    section.append(table);
    return section;
}

function laneCard(lane, names) {
    const card = element('article', 'matchup lane-' + lane.id);
    const duos = element('div', 'duos');
    const heroes = side => lane[side].map(id => names.get(id) ?? '—').join(' + ');
    duos.append(element('span', 'amber', heroes('amber')), element('span', '', '—'),
                element('span', 'sapphire', heroes('sapphire')));
    const values = element('div', 'values');
    values.append(element('b', '', 'Винрейт ' + format(lane.winRate, percentage)),
                  element('b', '', 'Души 15:00 ' + format(lane.soulsDiff15, signed)));
    card.append(element('h3', '', (document.documentElement.lang === 'en' ? ({1: 'Yellow', 4: 'Blue', 6: 'Green'}[lane.id] || lane.name) : lane.name) + ' линия'), duos, values);
    return card;
}

function render(snapshot) {
    window.DeadlockPalette.apply(snapshot);
    latest = snapshot;
    node('board').hidden = snapshot.status !== 'live';
    if (node('board').hidden) return;
    node('clock').textContent = snapshot.gameClock ?? '—';
    node('preview').hidden = !preview;
    const state = snapshot.tournamentName;
    node('history-status').hidden = !state;
    node('history-status').textContent = (state ?? '')+(snapshot.intermediateMatches ? ' · '+(document.documentElement.lang==='en'?'Intermediate':'Промежуточные')+' '+(snapshot.intermediateGameClock??'') : '');
    const rows = JSON.stringify([snapshot.teams, snapshot.teamNames, snapshot.teamLogos]);
    if (rows !== lastRows) {
        lastRows = rows;
        const team = side => snapshot.teams.find(entry => entry.side === side);
        node('teams').replaceChildren(teamTable(team(2), window.DeadlockPalette.name(2, team(2)?.name || 'Янтарные')), teamTable(team(3), window.DeadlockPalette.name(3, team(3)?.name || 'Сапфировые')));
    }
    node('lanes').hidden = !preview || !snapshot.lanes?.length;
    const names = new Map(snapshot.teams.flatMap(team => team.players.map(player => [player.heroId, player.hero])));
    const laneRows = preview ? snapshot.lanes ?? [] : [];
    const lanes = JSON.stringify([laneRows, [...names]]);
    if (lanes !== lastLanes) {
        lastLanes = lanes;
        node('matchups').replaceChildren(...laneRows.map(lane => laneCard(lane, names)));
    }
}

function loadAtlas(url, update) {
    return window.DeadlockGraphic.json(url).then(async data => {
        if (!data || !update(data)) return;
        await window.DeadlockGraphic.image(url.endsWith('catalog.json') ? catalog?.uri : fallback?.uri);
        if (latest) {
            lastRows = undefined;
            render(latest);
        }
    }).catch(() => {});
}
const builtIn = '/hud/packages/deadlock-default/';
window.DeadlockGraphic.track(loadAtlas(builtIn + 'icons.json', data => {
    fallback = { ...data, uri: builtIn + 'icons.webp' };
    return true;
}));
if (!preview) {
    window.DeadlockGraphic.track(loadAtlas('/game-icons/catalog.json', data => {
        if (!/^icons-[0-9a-f]{16}\.webp$/.test(data.image)) return false;
        catalog = { ...data, uri: '/game-icons/' + data.image };
        return true;
    }));
}
const query = token !== null ? '?' + new URLSearchParams({ token }) : (preview ? '?preview=1' : '');
window.DeadlockGraphic.subscribe('/api/v1/hero-stats/events' + query, render, () => { node('board').hidden = true; });
