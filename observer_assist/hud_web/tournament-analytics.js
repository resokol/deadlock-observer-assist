'use strict';

const node = id => document.getElementById(id);
const query = new URLSearchParams(location.search);
const carousel = query.get('mode') === 'carousel';
const english = document.documentElement.lang === 'en';
document.documentElement.classList.toggle('carousel', carousel);
const tr = (ru, en) => english ? en : ru;
const fmt = new Intl.NumberFormat(english ? "en-US" : "ru-RU", {maximumFractionDigits: 0});
const integer = value => Number.isFinite(value) ? fmt.format(value) : '—';
const percent = value => Number.isFinite(value) ? integer(value * 100) + '%' : '—';
const ratio = new Intl.NumberFormat(english ? "en-US" : "ru-RU", {maximumFractionDigits: 1});
const names = new Intl.DateTimeFormat(english ? "en-US" : "ru-RU", {day: "numeric", month: "short", timeZone: "UTC"});
const matchesText = count => integer(count) + ' ' + tr(count % 10 === 1 && count % 100 !== 11 ? "матч" :
    count % 10 >= 2 && count % 10 <= 4 && !(count % 100 >= 12 && count % 100 <= 14) ? "матча" : "матчей",
    count === 1 ? "match" : "matches");
const winsText = (wins, count) => tr("Победы", "Wins") + ' ' + integer(wins) + '/' + integer(count);
const recordedDate = value => {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T/.test(value)) return '';
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? tr("Сохранён", "Recorded") + ' ' + names.format(date) : '';
};
const clock = value => Number.isFinite(value) ? String(Math.floor(value / 60)) + ':' +
    String(Math.floor(value % 60)).padStart(2, '0') : '—';
const hero = value => value?.heroName || (typeof value?.hero === 'string' &&
    !/^(?:hero[_-]|\d+$)/i.test(value.hero) ? value.hero : tr("Герой", "Hero"));
const token = query.get('token');
const options = token !== null ? new URLSearchParams({token}) : new URLSearchParams(query.get('preview') === '1' ? {preview:'1'} : {});
const metricNames = {
    soulsPerMinute: tr("Лучший фарм", "Best farm"),
    kda: tr("Лучший K/D/A", "Best K/D/A"),
    winRate: tr("Винрейт игрока", "Player win rate"),
    heroDamage: tr("Урон по героям", "Hero damage"),
    heroDps: tr("Средний DPS", "Hero DPS"),
    heroHealing: tr("Лечение героев", "Hero healing"),
    killParticipation: tr("Участие в убийствах", "Kill participation"),
    objectiveDamage: tr("Урон по объектам", "Objective damage"),
    kills: tr("Убийства", "Kills"),
    souls: tr("Души", "Souls"),
    shortestMatch: tr("Самый короткий матч", "Shortest match"),
    longestMatch: tr("Самый длинный матч", "Longest match"),
};
const displayMetric = (name, value) => ['killParticipation', 'winRate'].includes(name) ? percent(value) :
    name === 'kda' ? (Number.isFinite(value) ? ratio.format(value) : '—') :
    ['shortestMatch', 'longestMatch'].includes(name) ? clock(value) : integer(value);
const limit = carousel ? 8 : 4;
let catalog = null, baked = null, latest = null, serialized = null, slideIndex = 0;
let carouselTimer = null, activeSeconds = null;
const validSeconds = value => Number.isInteger(value) && value >= 3 && value <= 60;
const requestedSeconds = Number(query.get('interval'));

function scheduleCarousel(data, reset = false) {
    if (!carousel) return;
    const seconds = validSeconds(requestedSeconds) ? requestedSeconds :
        (validSeconds(data?.carouselSeconds) ? data.carouselSeconds : 6);
    if (!(data?.matches || data?.intermediateMatches) || !data?.tournamentName) {
        clearInterval(carouselTimer);
        carouselTimer = null;
        activeSeconds = null;
        delete node('report').dataset.carouselSeconds;
        return;
    }
    if (carouselTimer !== null && activeSeconds === seconds && !reset) return;
    clearInterval(carouselTimer);
    activeSeconds = seconds;
    node('report').dataset.carouselSeconds = String(seconds);
    carouselTimer = setInterval(() => {
        const size = node('sections').children.length;
        if (size) { slideIndex = (slideIndex + 1) % size; showSlide(); }
    }, seconds * 1000);
}

function element(tag, cls, text) {
    const result = document.createElement(tag);
    if (cls) result.className = cls;
    if (text != null) result.textContent = text;
    return result;
}
function textWithTitle(tag, text) {
    const item = element(tag, '', text);
    item.title = text ?? '';
    return item;
}
function entry(title, detail, metric, context, visual = null, items = null) {
    const row = element('li', items ? 'entry build-entry' : 'entry');
    const identity = element('div', 'identity');
    const copy = element('div', 'identity-copy');
    copy.append(textWithTitle('strong', title));
    if (detail instanceof HTMLElement) copy.append(detail);
    else if (detail) copy.append(textWithTitle('small', detail));
    if (visual) {
        identity.classList.add('with-art');
        identity.append(visual);
    }
    identity.append(copy);
    const value = element('div', 'value');
    value.append(element('strong', '', metric ?? '—'));
    if (context) value.append(element('small', '', context));
    row.append(identity, value);
    if (items) row.append(items);
    return row;
}
function section(key, title, subtitle, entries, rowLimit = limit) {
    const card = element('section', 'section');
    card.dataset.category = key;
    const head = element('header', 'section-head');
    head.append(element('h2', '', title));
    if (subtitle) head.append(element('p', '', subtitle));
    card.append(head);
    if (entries.length) {
        const list = element('ol', 'entries');
        list.append(...entries.slice(0, rowLimit));
        card.append(list);
    } else card.append(element('p', 'missing', tr("Пока нет данных", "No results yet")));
    return card;
}
const normalize = value => String(value ?? '').normalize('NFKC').trim().toLowerCase();
function art(cls, name, tile, atlas) {
    const known = Array.isArray(tile) && tile.length === 2 &&
        tile.every(Number.isFinite) && atlas?.columns > 0 && atlas?.rows > 0;
    const block = element('span', cls);
    block.setAttribute('role', 'img');
    block.setAttribute('aria-label', name);
    block.title = name;
    if (known) {
        block.dataset.art = '';
        block.style.backgroundImage = 'url("' + atlas.uri + '")';
        block.style.backgroundSize = (atlas.columns * 100) + '% ' + (atlas.rows * 100) + '%';
        block.style.backgroundPosition = (tile[0] * 100 / Math.max(1, atlas.columns - 1)) + '% ' +
            (tile[1] * 100 / Math.max(1, atlas.rows - 1)) + '%';
    }
    return block;
}
function portrait(row) {
    if (!row || (row.hero == null && !row.heroName)) return null;
    const name = hero(row);
    const nativeId = catalog?.heroNames?.[normalize(name)] ?? row.hero;
    const native = catalog?.heroIcons?.[nativeId];
    const key = normalize(name).replace(/[^a-z0-9]/g, '');
    const fallback = baked?.positions?.[baked?.heroes?.[key]];
    const picture = art('hero-portrait', name, native ?? fallback, native ? catalog : baked);
    // Do not pretend a letter monogram is a hero portrait.
    return picture.hasAttribute('data-art') ? picture : null;
}
function teamLogo(team) {
    if (typeof team?.logo !== 'string' || team.logo.length > 1573000 ||
            !/^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(team.logo)) return null;
    const picture = element('img', 'team-logo');
    picture.src = team.logo;
    picture.alt = team.name || tr("Логотип команды", "Team logo");
    return picture;
}
function teamOf(data, row) {
    if (row.teamId != null) return data.teams.find(team => team.id === row.teamId);
    const matching = data.teams.filter(team => team.name === row.teamName);
    return matching.length === 1 ? matching[0] : null;
}
const playerArt = (data, row) => portrait(row) ?? portrait(row.portraitHero) ?? teamLogo(teamOf(data, row));
function itemStrip(items) {
    const result = element('div', 'items');
    const knownNames = [];
    for (const item of items.slice(0, 12)) {
        const name = item.name || catalog?.itemNames?.[item.id] || tr("Предмет", "Item");
        const nativeTile = catalog?.abilityIcons?.[item.id];
        const key = 'item-' + normalize(name).replace(/['’]/g, '').replace(/[^a-z0-9]+/g, '_');
        const fallbackTile = baked?.positions?.[key];
        const block = art('item', name, nativeTile ?? fallbackTile, nativeTile ? catalog : baked);
        if (!block.hasAttribute('data-art')) {
            block.classList.add('item-unknown');
            block.textContent = item.name ? name : '—';
        }
        result.append(block);
        knownNames.push(name);
    }
    result.title = knownNames.join(' · ');
    return result;
}
function lanePair(group) {
    const pair = element('span', 'lane-pair');
    for (const row of group) {
        const face = portrait(row);
        if (face) pair.append(face);
    }
    pair.append(textWithTitle('small', group.map(hero).join(' + ')));
    return pair;
}
function laneDetail(row) {
    const match = element('div', 'lane-matchup');
    match.append(lanePair(row.first ?? []), lanePair(row.second ?? []));
    return match;
}
function total(value,label) {
    const block = element('div','total');
    block.append(element('strong','',integer(value)),element('small','',label));
    return block;
}
function cards(data) {
    const rate = row => percent(row.winRate);
    const played = row => matchesText(row.matches);
    const byWinRate = (a, b) => (b.winRate ?? -1) - (a.winRate ?? -1) ||
        (b.matches ?? b.picks ?? 0) - (a.matches ?? a.picks ?? 0);
    const teamRows = [...data.teams].sort(byWinRate);
    const standings = teamRows.map(row => entry(row.name,
        tr("Победы–поражения", "Wins–losses") + ' · ' + integer(row.wins) + '–' + integer(row.losses),
        rate(row), played(row), teamLogo(row)));

    const leaderKeys = carousel ? ['kda', 'heroDamage', 'heroDps','soulsPerMinute', 'heroHealing', 'killParticipation'] :
        ['kda', 'heroDamage', 'heroDps','soulsPerMinute', 'heroHealing'];
    const leaders = leaderKeys.map(metric => {
        const top = data.leaders?.[metric]?.[0];
        return entry(metricNames[metric], top ? [top.name, top.teamName].filter(Boolean).join(' · ') :
            tr("Пока нет данных", "No results yet"), top ? displayMetric(metric, top.value) : '—',
            null, top ? playerArt(data, top) : null);
    });

    const heroes = [...data.heroes].sort(byWinRate).map(row => entry(hero(row), winsText(row.wins, row.picks),
        rate(row), null, portrait(row)));
    const players = [...(data.players ?? [])]
        .map(row => ({...row, winRate: Number.isFinite(row.winRate) ? row.winRate :
            (row.matches > 0 && Number.isFinite(row.wins) ? row.wins / row.matches : null)}))
        .sort(byWinRate).map(row => entry(row.name, row.teamName, rate(row),
            winsText(row.wins, row.matches), playerArt(data, row)));

    const builds = data.builds.map(row => entry(hero(row), winsText(row.wins, row.matches),
        rate(row), null, portrait(row), itemStrip(row.items ?? [])));
    const objectives = data.objectives.map(row => entry(row.name, row.teamName,
        displayMetric('objectiveDamage', row.value), null, playerArt(data, row)));

    const recordKeys = carousel ? ['shortestMatch','longestMatch','heroDamage','heroDps','kda','kills','heroHealing','objectiveDamage','souls'] :
        ['shortestMatch','longestMatch','heroDamage','kda'];
    const records = recordKeys.map(key => {
        const row = data.records?.[key];
        const matchName = row?.leftTeamName && row?.rightTeamName ?
            row.leftTeamName + ' — ' + row.rightTeamName : '';
        const detail = row ? ([row.name, row.teamName].filter(Boolean).join(' · ') || matchName ||
            tr("Турнирный матч", "Tournament match")) : tr("Пока нет данных", "No results yet");
        return entry(metricNames[key], detail, row ? displayMetric(key,row.value) : '—',
            row?.provisional ? tr("Промежуточный результат","Intermediate result") : recordedDate(row?.recordedAt), row ? playerArt(data, row) : null);
    });
    const laneNames = {1: tr("Жёлтая линия","Yellow lane"), 4: tr("Синяя линия","Blue lane"), 6: tr("Зелёная линия","Green lane")};
    const lanes = data.lanes.map(row => entry(laneNames[row.lane] || tr("Линия", "Lane"),
        laneDetail(row), integer(row.firstWins) + '–' + integer(row.secondWins), played(row)));

    return [
        section('teams',tr("Винрейт команд","Team win rates"),tr("Победы и поражения","Wins and losses"),standings),
        section('leaders',tr("Лучшие показатели","Best performance"),tr("Средние за турнир","Tournament averages"),leaders),
        section('heroes',tr("Лучшие герои","Best heroes"),tr("Винрейт на герое","Hero win rates"),heroes),
        section('players',tr("Винрейт игроков","Player win rates"),tr("Победы за турнир","Tournament wins"),players),
        section('builds',tr("Лучшие сборки","Best builds"),tr("Победы с этим набором","Wins with this build"),builds, carousel ? 8 : 3),
        section('objectives',tr("Лучший урон по объектам","Best objective damage"),tr("Средний урон за матч","Average damage per match"),objectives),
        section('records',tr("Рекорды матчей","Match records"),tr("Результаты отдельных матчей","Single-match records"),records),
        section('lanes',tr("Матчапы линий","Lane matchups"),tr("Победы в матчах","Match wins"),lanes, carousel ? 6 : 3),
    ];
}
function showSlide() {
    const children = [...node('sections').children];
    children.forEach((card,index) => {card.hidden = carousel && index !== slideIndex;});
    node('slide').textContent = carousel && children.length ? (slideIndex + 1) + ' / ' + children.length : '';
}
function render(data, disconnected = false) {
    if (data) window.DeadlockPalette.apply(data);
    const tournament = data?.tournamentName;
    const changed = latest?.tournamentId !== data?.tournamentId;
    if (changed) slideIndex = 0;
    latest = data;
    node('eyebrow').textContent = tr("ИТОГИ ТУРНИРА", "TOURNAMENT RESULTS");
    node('title').textContent = tournament || (data ? tr("Турнир не выбран", "No tournament selected") : tr("Данные турнира", "Tournament data"));
    node('title').title = tournament || '';
    node('summary').replaceChildren(total(data?.matches ?? 0, tr("матчи","matches")),
        total(data?.teams?.length ?? 0, tr("команды","teams")),
        total(data?.players?.length ?? 0, tr("игроки","players")));
    node('source').textContent = data?.intermediateMatches ? tr("С промежуточной статистикой","Includes intermediate statistics")+' · '+(data.intermediateGameClock??'') : tr("Результаты завершённых матчей", "Completed match results");
    const empty = !tournament || !(data?.matches || data?.intermediateMatches);
    node('empty').hidden = !empty;
    node('empty').textContent = !data ? (disconnected ?
        tr("Ожидаем данные турнира…", "Waiting for tournament results…") :
        tr("Загрузка результатов…", "Loading results…")) : !tournament ?
        tr("Турнир не выбран", "No tournament selected") :
        tr("Пока нет результатов матчей", "No match results yet");
    node('sections').hidden = empty;
    node('sections').replaceChildren(...(empty ? [] : cards(data)));
    showSlide();
    scheduleCarousel(data, changed);
}

// Warm both available sprite atlases before the first visible report.
window.DeadlockGraphic.track(window.DeadlockGraphic.json('/game-icons/catalog.json').then(async data => {
        if (data && /^icons-[0-9a-f]{16}\.webp$/.test(data.image) && Number.isFinite(data.columns) &&
            Number.isFinite(data.rows) && data.columns > 0 && data.rows > 0) {
            catalog = {...data, uri: '/game-icons/' + data.image};
            await window.DeadlockGraphic.image(catalog.uri);
        }
    }).catch(() => {}));
const standard = '/hud/packages/deadlock-default/';
window.DeadlockGraphic.track(window.DeadlockGraphic.json(standard + 'icons.json').then(async data => {
        if (data?.positions && Number.isFinite(data.columns) && Number.isFinite(data.rows) && data.columns > 0 && data.rows > 0) {
            baked = {...data, uri: standard + 'icons.webp'};
            await window.DeadlockGraphic.image(baked.uri);
        }
    }).catch(() => {}));
window.DeadlockGraphic.subscribe('/api/v1/tournament-analytics/events?' + options, snapshot => {
    const data = JSON.stringify(snapshot);
    if (data === serialized) return;
    serialized = data;
    render(snapshot?.analytics ?? snapshot);
}, () => { serialized = null; /* Confirmed results remain valid while reconnecting. */ });

// A carousel starts from its first slide when the operator activates it,
// not from whichever slide happened to be prepared in the background.
if (query.get('managed') === '1' && carousel && window.parent !== window)
    window.addEventListener('message', event => {
        if (event.origin === location.origin && event.source === window.parent &&
                event.data?.type === 'deadlock-graphic-activate' && latest) {
            slideIndex = 0;
            showSlide();
            scheduleCarousel(latest, true);
        }
    });
