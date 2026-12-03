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
const count = n => 'n=' + integer(n);
const clock = value => Number.isFinite(value) ? String(Math.floor(value / 60)) + ':' +
    String(value % 60).padStart(2, '0') : '—';
const hero = value => value.heroName || (value.hero == null ? '—' :
    typeof value.hero === 'number' ? tr("Герой #", "Hero #") + value.hero : value.hero);
const token = query.get('token');
const options = token !== null ? new URLSearchParams({token}) : new URLSearchParams(query.get('preview') === '1' ? {preview:'1'} : {});
const metricNames = {
    soulsPerMinute: tr("Души/мин", "Souls/min"),
    heroDamage: tr("Урон по героям", "Hero damage"),
    heroHealing: tr("Лечение героев", "Hero healing"),
    killParticipation: tr("Участие в убийствах", "Kill participation"),
    objectiveDamage: tr("Урон объектам", "Objective damage"),
    kills: tr("Убийства", "Kills"),
    souls: tr("Души", "Souls"),
    shortestMatch: tr("Самый короткий", "Shortest match"),
    longestMatch: tr("Самый длинный", "Longest match"),
};
const displayMetric = (name, value) => name === 'killParticipation' ? percent(value) :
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
    if (!data?.matches || !data?.tournamentName) {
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
function entry(title, detail, metric, sample) {
    const row = element('li', 'entry');
    const identity = element('div','identity');
    identity.append(textWithTitle('strong', title));
    if (detail instanceof HTMLElement) identity.append(detail);
    else if (detail != null) identity.append(textWithTitle('small', detail));
    const value = element('div','value');
    value.append(element('strong','', metric ?? '—'));
    if (sample != null) value.append(element('small','',sample));
    row.append(identity, value);
    return row;
}
function section(title, subtitle, entries) {
    const card = element('section','section');
    const head = element('header','section-head');
    head.append(element('h2','',title), element('p','',subtitle));
    card.append(head);
    if (entries.length) {
        const list = element('ol','entries');
        list.append(...entries.slice(0, limit));
        card.append(list);
    } else card.append(element('p', 'missing', tr("Нет подтверждённых данных", "No confirmed data")));
    return card;
}
function itemStrip(items) {
    const result = element('div','items');
    for (const item of items.slice(0,12)) {
        const name = item.name || '#' + item.id;
        const nativeTile = catalog?.abilityIcons?.[item.id];
        const key = 'item-' + name.normalize('NFKC').toLowerCase().replace(/['’]/g,'').replace(/[^a-z0-9]+/g,'_');
        const tile = nativeTile ?? baked?.positions?.[key];
        const atlas = nativeTile ? catalog : baked;
        const block = element('span', tile ? 'item' : 'item-label', tile ? '' : name);
        block.setAttribute('role','img');
        block.setAttribute('aria-label', name);
        block.title = name;
        if (Array.isArray(tile) && tile.length === 2 && Number.isFinite(tile[0]) && Number.isFinite(tile[1])) {
            block.style.backgroundImage = 'url("' + atlas.uri + '")';
            block.style.backgroundSize = (atlas.columns * 100) + '% ' + (atlas.rows * 100) + '%';
            block.style.backgroundPosition = (tile[0] * 100 / Math.max(1,atlas.columns - 1)) + '% ' +
                (tile[1] * 100 / Math.max(1,atlas.rows - 1)) + '%';
        }
        result.append(block);
    }
    if (items.length > 12) result.append(element('small', '', '+' + (items.length - 12)));
    result.title = items.map(item => item.name || '#' + item.id).join(' · ');
    return result;
}
function total(value,label) {
    const block = element('div','total');
    block.append(element('strong','',integer(value)),element('small','',label));
    return block;
}
function cards(data) {
    const rate = row => percent(row.winRate);
    const standings = data.teams.map(row => entry(row.name,
        tr("Победы–поражения", "Wins–losses") + ' · ' + row.wins + '–' + row.losses,
        rate(row), count(row.matches)));
    const leaders = Object.keys(metricNames).slice(0,4).map(metric => {
        const top = data.leaders[metric]?.[0];
        return entry(metricNames[metric], top ? top.name + ' · ' + top.teamName :
            tr("Нет данных", "No data"), top ? displayMetric(metric, top.value) : '—', count(top?.n ?? 0));
    });
    const heroes = data.heroes.map(row => entry(hero(row), tr("Победы", "Wins") + ' · ' + row.wins,
        rate(row), count(row.picks)));
    const playerHeroes = data.playerHeroes.map(row => entry(row.name + ' · ' + hero(row),
        row.teamName, rate(row), count(row.matches)));
    const builds = data.builds.map(row => entry(hero(row), itemStrip(row.items),
        integer(row.matches) + '/' + integer(row.samples), count(row.samples)));
    const objectives = data.objectives.map(row => entry(row.name, row.teamName,
        displayMetric('objectiveDamage',row.value), count(row.n)));
    const recordKeys = carousel ? ['shortestMatch','longestMatch','heroDamage','kills','heroHealing','objectiveDamage','souls'] :
        ['shortestMatch','longestMatch','heroDamage','kills'];
    const records = recordKeys.map(key => {
        const row = data.records[key];
        return entry(metricNames[key], row ? (row.name ? row.name + ' · ' : '') + '#' + row.matchId :
            tr("Нет данных", "No data"), row ? displayMetric(key,row.value) : '—', count(row?.n ?? 0));
    });
    const laneNames = {1: tr("Жёлтая","Yellow"), 4: tr("Синяя","Blue"), 6: tr("Зелёная","Green")};
    const lanes = data.lanes.map(row => entry((laneNames[row.lane] || String(row.lane)) + ' · ' +
        row.first.map(hero).join(' + '), row.second.map(hero).join(' + '), row.firstWins + '–' + row.secondWins,
        count(row.matches)));
    return [
        section(tr("Команды","Standings"),tr("Результаты подтверждённых матчей","Confirmed match results"),standings),
        section(tr("Лидеры по категориям","Category leaders"),tr("Средние показатели · не общий MVP","Observed averages · not a composite MVP"),leaders),
        section(tr("Выбор героев","Hero picks"),tr("Доля побед · число выборов","Win rate · observed picks"),heroes),
        section(tr("Игроки и герои","Player heroes"),tr("Доля побед · сыгранные матчи","Win rate · matches played"),playerHeroes),
        section(tr("Наблюдаемые сборки","Observed builds"),tr("Совпадения инвентаря / замеры героя","Matching inventories / hero samples"),builds),
        section(tr("Объекты","Objectives"),tr("Средний урон · захваты не записаны","Mean damage · captures unavailable"),objectives),
        section(tr("Рекорды","Records"),tr("В одном подтверждённом матче","In a single confirmed match"),records),
        section(tr("Матчапы линий","Lane matchups"),tr("Победы в матчах, не победы линий","Match wins, not lane wins"),lanes),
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
    node('eyebrow').textContent = tr("АНАЛИТИКА ТУРНИРА", "TOURNAMENT ANALYTICS");
    node('title').textContent = tournament || (data ? tr("Турнир не выбран", "No tournament selected") : tr("Данные турнира", "Tournament data"));
    node('title').title = tournament || '';
    node('summary').replaceChildren(total(data?.matches ?? 0, tr("матчи","matches")),
        total(data?.playerSamples ?? 0, tr("игровые замеры","player samples")));
    node('source').textContent = tr("Только подтверждённые матчи · n — число замеров · — нет данных",
        "Confirmed matches only · n = sample count · — unavailable");
    const empty = !tournament || !data?.matches;
    node('empty').hidden = !empty;
    node('empty').textContent = !data ? (disconnected ?
        tr("Связь с HUD Manager потеряна. Повторное подключение…", "HUD Manager disconnected. Reconnecting…") :
        tr("Загрузка данных…", "Loading data…")) : !tournament ?
        tr("Выберите активный турнир в HUD Manager.", "Select the active tournament in HUD Manager.") :
        tr("Пока нет подтверждённых матчей.", "No confirmed matches yet.");
    node('sections').hidden = empty;
    node('sections').replaceChildren(...(empty ? [] : cards(data)));
    showSlide();
    scheduleCarousel(data, changed);
}

render(null);
const events = new EventSource('/api/v1/tournament-analytics/events?' + options);
events.onmessage = ({data}) => {
    if (data === serialized) return;
    try {
        const snapshot = JSON.parse(data);
        serialized = data;
        render(snapshot?.analytics ?? snapshot);
    } catch {}
};
events.onerror = () => { serialized = null; render(null, true); };

fetch('/game-icons/catalog.json').then(response => response.ok ? response.json() : null).then(data => {
    if (data && /^icons-[0-9a-f]{16}\.webp$/.test(data.image) && Number.isFinite(data.columns) &&
        Number.isFinite(data.rows) && data.columns > 0 && data.rows > 0) {
        catalog = {...data, uri: '/game-icons/' + data.image};
        if (latest) render(latest);
    }
}).catch(() => {});

const standard = '/hud/packages/deadlock-default/';
fetch(standard + 'icons.json').then(response => response.ok ? response.json() : null).then(data => {
    if (data?.positions && Number.isFinite(data.columns) && Number.isFinite(data.rows) && data.columns > 0 && data.rows > 0) {
        baked = {...data, uri: standard + 'icons.webp'};
        if (latest) render(latest);
    }
}).catch(() => {});
