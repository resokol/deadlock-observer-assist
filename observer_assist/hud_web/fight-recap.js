'use strict';

const node = id => document.getElementById(id);
const query = new URLSearchParams(location.search);
if (query.get('observer') === '1') document.documentElement.classList.add('observer-overlay');
const token = query.get('token');
const preview = token === null && query.get('preview') === '1';
const integer = new Intl.NumberFormat('ru-RU');
const count = value => Number.isFinite(value) ? integer.format(value) : '—';
const clock = seconds => Math.floor(seconds / 60) + ':' + String(Math.floor(seconds) % 60).padStart(2, '0');
const playerName = player => player.displayName ?? player.name;
const standard = '/hud/packages/deadlock-default/';
let baked, native, latest;

function element(tag, className, content) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (content != null) item.textContent = content;
    return item;
}

function portrait(player) {
    const art = element('span', 'portrait');
    art.setAttribute('aria-hidden', 'true');
    const name = String(player.hero ?? '');
    const localized = name.normalize('NFKC').trim().toLowerCase();
    const inGame = native?.heroIcons?.[player.heroId ?? native?.heroNames?.[localized]];
    const tile = inGame ?? baked?.positions?.[baked?.heroes?.[localized.replace(/[^a-z0-9]/g, '')]];
    const atlas = inGame ? native : baked;
    if (tile) {
        const [x, y] = tile;
        art.style.backgroundImage = `url("${atlas.uri}")`;
        art.style.backgroundSize = `${atlas.columns * 100}% ${atlas.rows * 100}%`;
        art.style.backgroundPosition = `${x * 100 / Math.max(1, atlas.columns - 1)}% ${y * 100 / Math.max(1, atlas.rows - 1)}%`;
    } else art.textContent = (name || player.name).slice(0, 2).toUpperCase();
    return art;
}

function label(player, full = false) {
    const result = element('span', full ? 'identity' : 'label');
    result.dataset.side = player.side;
    const words = element('span');
    words.append(element('strong', '', playerName(player)));
    if (full && player.hero) words.append(element('small', '', player.hero));
    result.title = [playerName(player), player.hero].filter(Boolean).join(' · ');
    result.append(portrait(player), words);
    return result;
}

function teamBlock(team) {
    const block = element('section', 'team');
    block.dataset.side = team.side;
    const head = element('header', 'team-head');
    const name = element('div', 'team-name');
    const teamName = window.DeadlockPalette.name(team.side, team.name);
    name.title = teamName;
    name.append(element('h2', '', teamName));
    if (team.soulsFromKills !== null) name.append(element('small', '', `${count(team.soulsFromKills)} душ за убийства`));
    const score = element('strong', 'score', count(team.kills));
    score.setAttribute('aria-label', `${team.kills} убийств`);
    const logo = window.DeadlockPalette.logo(team.side);
    // Mirror the teams: names at the outer ends, logos beside them,
    // and kill scores closest to the shared centre.
    head.append(...(team.side === 2 ? [name, logo, score] : [score, logo, name]).filter(Boolean));
    const table = element('table');
    table.setAttribute('aria-label', window.DeadlockPalette.name(team.side, team.name));
    const cols = element('colgroup');
    for (const kind of ['identity-col', 'kills-col', 'assists-col', '']) cols.append(element('col', kind));
    table.append(cols);
    const titles = table.createTHead().insertRow();
    for (const title of ['Участники', 'Уб.', 'Асс.', 'Урон']) {
        const th = element('th', '', title);
        th.scope = 'col';
        if (title === 'Уб.') { th.title = 'Убийства'; th.setAttribute('aria-label', 'Убийства'); }
        if (title === 'Асс.') { th.title = 'Ассисты'; th.setAttribute('aria-label', 'Ассисты'); }
        if (title === 'Урон') th.title = 'Прирост урона по героям за окно драки';
        titles.append(th);
    }
    const people = table.createTBody();
    for (const player of team.players) {
        const row = people.insertRow();
        row.insertCell().append(label(player, true));
        row.insertCell().textContent = count(player.kills);
        const assists = row.insertCell();
        assists.textContent = count(player.assists) + (player.assistsComplete === false && player.assists > 0 ? '+' : '');
        if (assists.textContent.endsWith('+')) assists.title = 'Подтверждённый минимум ассистов';
        row.insertCell().textContent = count(player.heroDamage);
    }
    block.append(head, table);
    return block;
}

const maxTimelineRows = 24;
const eventColumns = node('event-columns');
for (const title of ['Время', 'Убийца', 'Ассисты', 'Души', '', 'Жертва']) {
    const cell = element('span', '', title);
    eventColumns.append(cell);
}

function timelineKill(event) {
    const row = element('li');
    row.dataset.eventId = event.id;
    const arrow = element('span', 'arrow', '→');
    arrow.setAttribute('aria-label', 'убивает');
    const earned = Number.isFinite(event.souls);
    const award = element('span', 'award', earned ? '+' + count(event.souls) : '—');
    if (earned) award.dataset.side = event.actor.side;
    award.title = 'Души за убийство';
    const helpers = Array.isArray(event.assists) ? event.assists : null;
    const assist = element('span', 'assist');
    if (helpers?.length) {
        // Keep assistants on the killer's side of the arrow. Show actual
        // helper portraits and the confirmed count; a title retains every
        // helper's broadcast name even when more than two participated.
        assist.dataset.side = event.actor.side;
        assist.append(...helpers.slice(0, 2).map(helper => portrait(helper)),
            element('b', '', count(helpers.length) + (event.assistsComplete === false ? '+' : '')));
        assist.title = 'Ассисты: ' + helpers.map(playerName).join(', ');
        assist.setAttribute('aria-label', assist.title);
    } else {
        assist.textContent = helpers && event.assistsComplete !== false ? '0' : '—';
    }
    row.append(element('time', '', clock(event.gameSeconds)), label(event.actor), assist, award,
        arrow, label(event.target));
    return row;
}

function fitTimeline(events) {
    const list = node('events');
    const range = node('timeline-range');
    // Keep only the newest bounded slice when an unusually long engagement
    // exceeds the broadcast safe zone. Preserve chronological order, including
    // the source's observed order for distinct events in one game second.
    const ordered = [...events].sort((a,b) => a.gameSeconds - b.gameSeconds);
    const visible = ordered.slice(-maxTimelineRows);
    list.replaceChildren(...visible.map(timelineKill));
    const board = node('board');
    // The heading includes the count without introducing an extra row.
    // Clamp to the actual available height, not a fixed four-kill limit.
    const first = list.firstElementChild;
    if (first && board.scrollHeight > board.clientHeight + 1) {
        // Every row is a single fixed-height line led by equal-size hero
        // portraits. Remove the measured overflow in one DOM batch instead
        // of forcing layout once per omitted kill.
        const rowHeight = first.getBoundingClientRect().height;
        const overflow = board.scrollHeight - board.clientHeight;
        const remove = Math.min(list.childElementCount-1, Math.floor(overflow/Math.max(1,rowHeight)));
        for (let index=0; index<remove; index++) list.firstElementChild.remove();
        // Account for the final border and subpixel rounding.
        while (list.childElementCount > 1 && board.scrollHeight > board.clientHeight + 1)
            list.firstElementChild.remove();
    }
    range.hidden = list.childElementCount === ordered.length;
    range.textContent = range.hidden ? '' : `Последние ${list.childElementCount} из ${ordered.length}`;
}

function render(snapshot) {
    window.DeadlockPalette.apply(snapshot);
    latest = snapshot;
    const fight = snapshot?.recap;
    const waiting = !fight && snapshot?.status === 'live' && query.get('managed') === '1';
    node('board').hidden = !fight && !waiting;
    node('teams').hidden = !fight;
    document.querySelector('.timeline').hidden = !fight;
    if (!fight) {
        node('interval').textContent = '';
        node('outcome').textContent = 'Пока нет данных о драке';
        return;
    }
    const leader = fight.teams.find(team => team.side === fight.winnerSide);
    const name = leader && window.DeadlockPalette.name(leader.side, leader.name);
    node('outcome').textContent = fight.phase === 'provisional'
        ? (name ? `${name} лидируют · бой продолжается` : 'Бой продолжается · равный счёт')
        : (name ? `${name} выиграли по убийствам` : 'Ничья по убийствам');
    node('interval').textContent = clock(fight.firstKillSeconds) + '–' + clock(fight.lastKillSeconds);
    node('preview').hidden = !preview;
    node('teams').replaceChildren(...fight.teams.map(teamBlock));
    fitTimeline(fight.events ?? []);
}

async function loadArt(url, setArt) {
    try {
        const data = await window.DeadlockGraphic.json(url);
        if (!data) return;
        setArt(data);
        await window.DeadlockGraphic.image(url.endsWith('catalog.json') ? native?.uri : baked?.uri);
        if (latest?.recap) render(latest);
    } catch {}
}

window.addEventListener('resize', () => { if (latest?.recap) fitTimeline(latest.recap.events ?? []); });
document.fonts?.ready.then(() => { if (latest?.recap) fitTimeline(latest.recap.events ?? []); });

window.DeadlockGraphic.track(loadArt(standard + 'icons.json', data => { baked = { ...data, uri: standard + 'icons.webp' }; }));
if (!preview) window.DeadlockGraphic.track(loadArt('/game-icons/catalog.json', data => {
    if (/^icons-[0-9a-f]{16}\.webp$/.test(data.image)) native = { ...data, uri: '/game-icons/' + data.image };
}));
const options = token !== null ? new URLSearchParams({ token }) : new URLSearchParams(preview ? { preview: '1' } : {});
window.DeadlockGraphic.subscribe('/api/v1/fight-recap/events?' + options, render, () => render(null));
