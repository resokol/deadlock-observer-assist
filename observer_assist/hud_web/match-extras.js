import { visibleInvestment } from '/hud-inventory.js';
import { BossClock } from '/hud-match-clock.js';
import { selectedRosterMember } from '/hud/packages/deadlock-default/signals.js';

const clock = new BossClock();
const node = id => document.getElementById(id);
const english = () => /^en(?:-|$)/i.test(document.documentElement.lang);
const numbers = {
    ru: new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 0}),
    en: new Intl.NumberFormat('en-US', {maximumFractionDigits: 0}),
};
const words = {
    ru: {
        extras: 'Прогноз и состояние объектов', prediction: 'Прогноз победы ≈', outlook: 'Приблизительная оценка победы, не обученная модель',
        basis: 'Учитывает', economy: 'экономика', time: 'время', aliveHeroes: 'живые герои', structures: 'строения',
        amber: 'Янтарные', sapphire: 'Сапфировые', guardian: 'Страж', walker: 'Ходок', base: 'База', titan: 'Титан',
        lane: 'линия', alive: 'стоит', destroyed: 'разрушен', unknown: 'нет данных',
        investment: 'Стоимость текущих предметов · оценка', atLeast: 'не менее', weapon: 'Оружие', vitality: 'Живучесть', spirit: 'Спирит',
        souls: 'душ', claims: 'Реювенатор · сферы по порядку захвата', orb: 'сфера', boss: 'Мид-босс', patron: 'Трон',
    },
    en: {
        extras: 'Win estimate and objectives', prediction: 'Win prediction ≈', outlook: 'Approximate win estimate, not a trained model',
        basis: 'Inputs', economy: 'economy', time: 'time', aliveHeroes: 'living heroes', structures: 'structures',
        amber: 'Amber', sapphire: 'Sapphire', guardian: 'Guardian', walker: 'Walker', base: 'Base', titan: 'Titan',
        lane: 'lane', alive: 'standing', destroyed: 'destroyed', unknown: 'no data',
        investment: 'Estimated value of currently owned items', atLeast: 'at least', weapon: 'Weapon', vitality: 'Vitality', spirit: 'Spirit',
        souls: 'souls', claims: 'Rejuvenator · orbs in claim order', orb: 'orb', boss: 'Mid Boss', patron: 'Patron',
    },
};
const language = () => english() ? 'en' : 'ru';
const wordsFor = () => words[language()];
const colors = {2: '#efad45', 3: '#94b8ff'};
let latest = null;
let latestCatalog, latestAssets;
let styleReady = false;
let root, outlook, structures, investment, ownTimer, patrons;
let lastStructures, lastInvestment;
let bossHp, spawnNotice, lastWorldMatch, worldInitialized = false;
let lastSpawn = {}, displayed = new Map();
// Keep the confirmed lane layout for the current match, but never turn
// missing tower state into a live/dead assertion.
let structureMatch, structureSeconds, structureLanes;
let previousInvestment;
const element = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text != null) el.textContent = text;
    return el;
};
function attach() {
    if (root) return;
    const seal = document.querySelector('.match-seal');
    if (!seal) return;
    const css = element('link'); css.rel = 'stylesheet'; css.href = '/hud-match-extras.css';
    root = element('aside', 'hud-live-extras');
    root.hidden = true;
    outlook = element('div', 'hud-outlook');
    structures = element('div', 'hud-structures');
    ownTimer = element('div', 'hud-boss-clock');
    patrons = element('div', 'hud-patron-hp');
    ownTimer.hidden = patrons.hidden = true;
    root.append(outlook, structures, patrons, ownTimer);
    bossHp = element('div', 'hud-boss-hp');
    spawnNotice = element('aside', 'hud-spawn-notice');
    spawnNotice.setAttribute('role', 'status');
    bossHp.hidden = spawnNotice.hidden = true;
    const notices = node('scoreboard')?.querySelector('.match-notices') || node('scoreboard');
    notices?.append(bossHp, spawnNotice);
    const score = seal.querySelector('.match-score');
    if (score) score.after(root);
    else seal.append(root);
    investment = element('aside', 'hud-investment');
    investment.hidden = true;
    // A fixed far-right header slot leaves the level and a long nickname
    // in the identity cluster. The meters never consume another grid row.
    const header = document.querySelector('.player-line');
    if (header) header.append(investment);
    // Do not flash the unstyled markup over the game while the dynamic
    // stylesheet is being loaded, including in the visible live HUD.
    css.addEventListener('load', () => {
        styleReady = true;
        if (latest) renderMatchExtras(latest, latestCatalog, latestAssets);
    });
    document.head.append(css);
    setInterval(updateTimer, 100);
}
function teamColor(side, settings) {
    const value = side === 2 ? settings?.leftColor : settings?.rightColor;
    return /^#[a-f0-9]{6}$/i.test(value ?? '') ? value : colors[side];
}
function teamName(side, settings, labels) {
    return (side === 2 ? settings?.leftName : settings?.rightName) ||
        (side === 2 ? labels.amber : labels.sapphire);
}
function paintOutlook(value, settings) {
    const valid = value?.method === 'heuristic' && Number.isInteger(value.left) && Number.isInteger(value.right) &&
        value.left >= 0 && value.right >= 0 && value.left + value.right === 100;
    outlook.hidden = !valid || settings?.showWinEstimate === false;
    if (outlook.hidden) return;
    const labels = wordsFor();
    const names = [2, 3].map(side => teamName(side, settings, labels));
    const key = JSON.stringify([value, language(), names]);
    if (outlook.dataset.key === key) return;
    outlook.dataset.key = key;
    const row = element('div', 'hud-outlook-row');
    const bar = element('span', 'hud-outlook-bar');
    const left = element('i', 'hud-outlook-left');
    const right = element('i', 'hud-outlook-right');
    left.style.flexBasis = value.left + '%';
    right.style.flexBasis = value.right + '%';
    bar.append(left, right);
    row.append(element('b', 'hud-side-2', value.left + '%'), bar, element('b', 'hud-side-3', value.right + '%'));
    outlook.replaceChildren(element('small', 'hud-outlook-label', labels.prediction), row);
    const basis = {economy: labels.economy, time: labels.time, alive: labels.aliveHeroes, structures: labels.structures};
    const title = labels.outlook + '. ' + names[0] + ': ' + value.left + '%, ' + names[1] + ': ' + value.right + '%. ' +
        labels.basis + ': ' + (value.basis ?? []).map(k => basis[k] ?? k).join(', ');
    outlook.title = title;
    outlook.setAttribute('aria-label', title);
    outlook.setAttribute('role', 'img');
}
function structureMarker(group, value, label) {
    const state = value === true ? 'alive' : value === false ? 'destroyed' : 'unknown';
    const marker = element('i', 'hud-tower ' + group + ' ' + state);
    marker.title = label + ' · ' + wordsFor()[state];
    marker.setAttribute('role', 'img');
    marker.setAttribute('aria-label', marker.title);
    return marker;
}
function paintStructures(telemetry, settings) {
    const teams = telemetry?.teams;
    const hasTeams = Array.isArray(teams) && teams.some(team => [2, 3].includes(team?.side));
    const identity = telemetry?.matchId ?? null;
    const clockParts = /^(\d+):([0-5]\d)$/.exec(telemetry?.gameClock ?? '');
    const seconds = clockParts ? Number(clockParts[1]) * 60 + Number(clockParts[2]) : null;
    if (!hasTeams || identity !== structureMatch ||
            Number.isFinite(seconds) && Number.isFinite(structureSeconds) && seconds < structureSeconds) {
        structureLanes = undefined;
        structureSeconds = undefined;
        lastStructures = undefined;
    }
    structureMatch = identity;
    if (seconds !== null) structureSeconds = seconds;
    else if (!hasTeams) structureSeconds = undefined;
    const data = [2,3].map(side => hasTeams ? teams.find(t => t.side === side)?.structures : undefined);
    const laneSizes = new Set(data.flatMap(t => ['guardians', 'walkers'].map(group => t?.[group])
        .filter(values => Array.isArray(values) && [3, 4].includes(values.length)).map(values => values.length)));
    if (laneSizes.size === 1) structureLanes = [...laneSizes][0];
    const lanes = structureLanes;

    // The native badge is part of the game window, not this transparent HUD
    // HWND. It cannot appear in a Window Capture of just the HUD. Therefore
    // the copied badge is always rendered while match data is available,
    // regardless of whether the game happens to report a native panel.
    structures.hidden = settings?.showStructures === false || !hasTeams;
    structures.removeAttribute('data-native-visible');
    structures.toggleAttribute('data-unknown', !lanes && !structures.hidden);
    if (structures.hidden) return;
    if (!lanes) {
        const key = 'unknown:' + language();
        if (lastStructures !== key) {
            lastStructures = key;
            const label = wordsFor().structures + ' · ' + wordsFor().unknown;
            structures.title = label;
            structures.setAttribute('aria-label', label);
            structures.replaceChildren(element('span', '', '—'));
        }
        return;
    }
    const labels = wordsFor();
    const names = [2, 3].map(side => teamName(side, settings, labels));
    const key = JSON.stringify([lanes, data, language(), names]);
    if (lastStructures === key) return;
    lastStructures = key;
    const map = element('div', 'hud-structure-map');
    map.setAttribute('role', 'group');
    map.setAttribute('aria-label', labels.structures);
    map.style.setProperty('--hud-lanes', lanes);
    map.dataset.lanes = String(lanes);
    // Base bars and Titan square are fixed parts of the diagram. Unknown
    // means no evidence; it must never look like a confirmed alive tower.
    structures.title = labels.structures;
    structures.setAttribute('aria-label', labels.structures);
    // Preserve the reference map orientation: right/side 3 above,
    // left/side 2 below. Color and data remain bound to the actual side.
    for (const side of [3, 2]) {
        const index = side === 2 ? 0 : 1;
        const team = data[index];
        const row = element('div', 'hud-structure-team hud-side-' + side);
        row.dataset.half = side === 3 ? 'top' : 'bottom';
        const columns = element('div', 'hud-structure-lanes');
        for (let lane = 0; lane < lanes; lane++) {
            const column = element('div', 'hud-structure-lane');
            // Walkers are closer to home; guardians face the centre. Each
            // team's lanes mirror vertically around the centre divider.
            for (const [group, label] of [['walkers', labels.walker], ['guardians', labels.guardian]]) {
                const values = team?.[group];
                const value = Array.isArray(values) && values.length === lanes ? values[lane] : null;
                column.append(structureMarker(group, value, names[index] + ' · ' + label + ' · ' + labels.lane + ' ' + (lane + 1)));
            }
            columns.append(column);
        }
        row.append(structureMarker('base', team?.base, names[index] + ' · ' + labels.base));
        row.append(structureMarker('titan', team?.titan, names[index] + ' · ' + labels.titan));
        row.append(columns);
        map.append(row);
    }
    structures.replaceChildren(map);
}
function paintPatrons(telemetry, settings) {
    const labels = wordsFor();
    const sides = [2,3].map(side => {
        const value = telemetry?.patronHealth?.[side];
        const structure = telemetry?.teams?.find(team => team.side === side)?.structures;
        const phase = value?.phase;
        let reading;
        if ([0,1].includes(phase) && value.unavailable !== true &&
            structure?.[phase === 1 ? 'base' : 'titan'] !== false) {
            const exact = Number.isSafeInteger(value.current) && Number.isSafeInteger(value.maximum) &&
                value.current > 0 && value.current <= value.maximum;
            if (exact) reading = {current:value.current,maximum:value.maximum,exact:true};
            else if (Number.isInteger(value.percent) && value.percent > 0 && value.percent <= 100)
                reading = {current:value.percent,maximum:100,exact:false};
        }
        return {side, reading, name:teamName(side,settings,labels)};
    });
    patrons.hidden = !telemetry || telemetry.matchEnded === true || settings?.showObjectives === false ||
        !sides.some(entry => entry.reading);
    if (patrons.hidden) return;
    const signature = JSON.stringify([language(),sides]);
    if (patrons.dataset.reading === signature) return;
    patrons.dataset.reading = signature;
    const row = element('div','hud-patron-pair');
    for (const {side,reading,name} of sides) {
        const cell = element('div','hud-patron-side hud-side-' + side);
        cell.dataset.side = side;
        const formatter = numbers[language()];
        const caption = reading?.exact ? formatter.format(reading.current) + ' / ' + formatter.format(reading.maximum)
            : reading ? reading.current + '%' : '—';
        cell.title = name + ' · ' + labels.patron + ' · ' + (reading ? caption : labels.unknown);
        cell.append(element('b','hud-patron-value',caption));
        const meter = element('span','hud-patron-meter');
        if (reading) {
            meter.setAttribute('role','meter');
            meter.setAttribute('aria-label',name + ' · ' + labels.patron + ' HP');
            meter.setAttribute('aria-valuemin','0');
            meter.setAttribute('aria-valuenow',reading.current);
            meter.setAttribute('aria-valuemax',reading.maximum);
            const fill = element('i');
            fill.style.width = (100*reading.current/reading.maximum) + '%';
            meter.append(fill);
        } else {
            cell.dataset.unknown = 'true';
            meter.setAttribute('aria-label',labels.unknown);
        }
        cell.append(meter);
        row.append(cell);
    }
    patrons.setAttribute('role','group');
    patrons.setAttribute('aria-label',labels.patron + ' HP');
    patrons.replaceChildren(element('small','hud-patron-label',labels.patron + ' HP'),row);
}

function paintInvestment(telemetry, settings, catalog, assets) {
    if (!investment) return;
    const selected = telemetry?.selected;
    const player = selectedRosterMember(selected, telemetry?.teams)?.player;
    const identity = selected?.player ? JSON.stringify([telemetry?.matchId, telemetry?.selection, selected.player]) : null;
    const clockParts = /^(\d+):([0-5]\d)$/.exec(telemetry?.gameClock ?? '');
    const gameSeconds = clockParts ? Number(clockParts[1])*60 + Number(clockParts[2]) : null;
    if (!identity || previousInvestment?.identity !== identity ||
        Number.isFinite(gameSeconds) && Number.isFinite(previousInvestment?.gameSeconds) && gameSeconds < previousInvestment.gameSeconds)
        previousInvestment = undefined;
    let metrics = selected?.estimatedInvestment ?? player?.estimatedInvestment;
    let lower = selected?.estimatedInvestmentLowerBound ?? player?.estimatedInvestmentLowerBound;
    if (metrics || lower) previousInvestment = {identity, gameSeconds, metrics, lower};
    else if (previousInvestment) {
        ({metrics, lower} = previousInvestment);
    }
    investment.hidden = !selected?.player || settings?.showInvestment === false;
    if (investment.hidden) return;
    const categories = ['weapon','vitality','spirit'];
    const nativeLower = visibleInvestment([...(selected.itemSlots ?? []), ...(selected.passiveItemSlots ?? [])], catalog, assets?.itemAliases);
    // Missing replay updates must not claim a stale exact estimate when the
    // current native inventory already proves a higher lower bound.
    if (categories.some(type => Number.isFinite(nativeLower[type]) &&
        (!Number.isFinite(metrics?.[type]) || nativeLower[type] > metrics[type]))) {
        metrics = undefined;
        lower = Object.fromEntries(categories.filter(type => Number.isFinite(nativeLower[type]) || Number.isFinite(lower?.[type]))
            .map(type => [type, Math.max(nativeLower[type] ?? 0, lower?.[type] ?? 0)]));
    }
    const values = categories.map(k => Number.isFinite(metrics?.[k]) && metrics[k] >= 0 ? metrics[k] : null);
    const key = JSON.stringify([values, lower, language()]);
    if (lastInvestment === key) return;
    lastInvestment = key;
    const labels = wordsFor();
    const num = numbers[language()];
    const row = element('div', 'hud-investment-row');
    const complete = values.every(value => value !== null);
    const lowerTotal = categories.reduce((total, type) => total + (Number.isFinite(lower?.[type]) ? lower[type] : 0), 0);
    const total = complete ? values.reduce((a, b) => a + b, 0) : 0;
    const entries = [];
    for (const [index, type] of categories.entries()) {
        const cell = element('div', 'hud-investment-cell ' + type);
        const track = element('div', 'hud-investment-track');
        const fill = element('i');
        const value = values[index];
        const percent = complete ? (total ? Math.round(100 * value / total) : 0) : null;
        const minimum = lower?.[type];
        const partial = percent === null && Number.isFinite(minimum) && lowerTotal > 0;
        fill.style.height = (percent ?? (partial ? Math.round(100 * minimum / lowerTotal) : 0)) + '%';
        track.append(fill);
        cell.append(track);
        const label = labels[type] + ': ' + (value === null
            ? (Number.isFinite(minimum) && minimum >= 0 ? labels.atLeast + ' ' + num.format(minimum) + ' ' + labels.souls : labels.unknown)
            : num.format(value) + ' ' + labels.souls);
        cell.title = label;
        cell.setAttribute('aria-label', label);
        cell.dataset.state = percent === null ? (partial ? 'partial' : 'unknown') : 'known';
        if (percent === null) {
            cell.setAttribute('role', 'img');
        } else {
            cell.setAttribute('role', 'meter');
            cell.setAttribute('aria-valuemin', '0');
            cell.setAttribute('aria-valuemax', '100');
            cell.setAttribute('aria-valuenow', String(percent));
            cell.setAttribute('aria-valuetext', num.format(value) + ' ' + labels.souls + ' · ' + percent + '%');
        }
        entries.push(label);
        row.append(cell);
    }
    investment.title = labels.investment + ' · ' + entries.join(' · ');
    investment.setAttribute('aria-label', investment.title);
    investment.replaceChildren(row);
}
function paintBossHp(state, now = Date.now()) {
    const t = state?.telemetry, settings = state?.settings;
    const selected = t?.selected;
    const engaged = t?.midBossEngagement;
    const member = engaged && selected?.player ? selectedRosterMember(selected,t?.teams ?? []) : null;
    const side = member?.side ?? selected?.side ?? selected?.team;
    const heroId = Number.isSafeInteger(selected?.heroId) && selected.heroId > 0 ? selected.heroId : member?.player?.heroId;
    const knownHero = Number.isSafeInteger(heroId) && heroId > 0 ? heroId : undefined;
    const selection = Number.isSafeInteger(t?.selection) ? t.selection : undefined;
    const eligible = !!selected?.player && engaged?.player === selected.player &&
        [2,3].includes(side) && engaged.side === side &&
        engaged.heroId === knownHero && engaged.selection === selection &&
        Number.isSafeInteger(engaged.expiresAt) && engaged.expiresAt > now;
    const h = t?.midBossHealth;
    const measured = Number.isSafeInteger(h?.current) && Number.isSafeInteger(h?.maximum) &&
        h.current > 0 && h.current <= h.maximum;
    const percent = Number.isInteger(t?.midBossPercent) && t.midBossPercent > 0 && t.midBossPercent <= 100;
    // Mere existence of a boss or a hero's generic HP drop proves nothing.
    // The server's short-lived direct damage evidence must match this camera.
    bossHp.hidden = !t || t.matchEnded || t.paused === true || t.frameHeld === true || t.cameraSwitching === true ||
        settings?.showObjectives === false || !eligible || t.midBossAvailable !== true || (!measured && !percent);
    if (bossHp.hidden) return;
    const value = measured ? h.current : t.midBossPercent, max = measured ? h.maximum : 100;
    const caption = measured ? numbers[language()].format(value) + ' / ' + numbers[language()].format(max) : value + '%';
    const signature = [value,max,measured,language()].join('|');
    if (bossHp.dataset.reading === signature) return;
    bossHp.dataset.reading = signature;
    const meter = element('span', 'hud-boss-meter');
    meter.setAttribute('role','meter');
    meter.setAttribute('aria-label', wordsFor().boss + ' HP');
    meter.setAttribute('aria-valuemin','0');
    meter.setAttribute('aria-valuenow',value);
    meter.setAttribute('aria-valuemax',max);
    const fill = element('i');
    fill.style.width = (100 * value / max) + '%';
    meter.append(fill);
    bossHp.replaceChildren(element('b','',wordsFor().boss), element('span','',caption), meter);
}
function placeBossHp() {
    if (bossHp.hidden) return;
    const seal = document.querySelector('.match-seal');
    const score = node('scoreboard');
    if (!seal || !score || score.hidden) return;
    const reserve = Math.max(seal.getBoundingClientRect().bottom,
        spawnNotice.hidden ? 0 : spawnNotice.getBoundingClientRect().bottom);
    // Centre the boss bar below the actual compact score/objective stack
    // and any brief spawn banner, leaving the gameplay aim centre clear.
    const top = Math.max(innerHeight * .33, reserve + Math.max(8, innerHeight * .009));
    const offset = Math.round(top - score.getBoundingClientRect().top) + 'px';
    if (bossHp.style.top !== offset) bossHp.style.top = offset;
}
function paintWorld(state) {
    const t = state?.telemetry, settings = state?.settings;
    const enabled = !!t && !t.matchEnded && settings?.showObjectives !== false;
    paintBossHp(state);
    const match = t?.matchId;
    const baseline = !worldInitialized || match !== lastWorldMatch || !enabled;
    if (baseline) displayed.clear();
    if (match !== lastWorldMatch) lastSpawn = {};
    const stamps = {boss: t?.midBossAvailable && t.midBossSpawnedAt, rift: t?.rift?.phase === 'spawned' && t.rift.spawnedAt};
    const now = Date.now();
    for (const [kind, stamp] of Object.entries(stamps)) {
        const allowed = kind === 'boss' ? settings?.showBossNotices !== false
            : settings?.showRiftTimer !== false || settings?.showRiftNotice === true;
        if (!enabled || !allowed || !stamp) displayed.delete(kind);
        if (Number.isSafeInteger(stamp) && stamp > (lastSpawn[kind] || 0)) {
            lastSpawn[kind] = stamp;
            if (!baseline && allowed && now >= stamp && now - stamp < 4500) displayed.set(kind, stamp);
        }
    }
    lastWorldMatch = match;
    worldInitialized = enabled;
    paintSpawn(now);
}
function paintSpawn(now) {
    for (const [kind, stamp] of displayed) if (now - stamp >= 4500) displayed.delete(kind);
    spawnNotice.hidden = !displayed.size;
    if (!displayed.size) return;
    const text = [...displayed.keys()].map(kind => kind === 'boss'
        ? (english() ? 'Mid Boss spawned' : 'Появился Мид-босс')
        : (english() ? 'Rift opened' : 'Рифт открыт')).join(' · ');
    if (spawnNotice.textContent !== text) spawnNotice.textContent = text;
}
function updateTimer() {
    if (!root || !latest || !styleReady) return;
    const now = Date.now();
    paintSpawn(now);
    paintBossHp(latest, now);
    placeBossHp();
    const enabled = latest.settings?.showObjectives !== false && latest.settings?.showMidBossTimer !== false;
    const text = enabled ? clock.text() : null;
    const existing = node('boss-time');
    if (existing) {
        node('boss-timer').hidden = !text;
        if (text && existing.textContent !== text) existing.textContent = text;
        const objectives = node('objectives');
        if (objectives) objectives.hidden = [...objectives.children].every(child => child.hidden);
    } else {
        ownTimer.hidden = !text;
        if (text) ownTimer.textContent = wordsFor().boss + ' · ' + text;
    }
    root.hidden = [outlook, structures, patrons, ownTimer].every(e => e.hidden);
}
export function renderMatchExtras(state, catalog, assets) {
    attach();
    if (!root) return;
    latest = state;
    latestCatalog = catalog; latestAssets = assets;
    if (!styleReady) return;
    root.setAttribute('aria-label', wordsFor().extras);
    const telemetry = state?.telemetry;
    clock.observe(telemetry);
    paintWorld(state);
    for (const side of [2,3]) root.style.setProperty('--hud-side-' + side, teamColor(side, state?.settings));
    paintOutlook(telemetry?.winEstimate, state?.settings);
    paintStructures(telemetry, state?.settings);
    paintPatrons(telemetry, state?.settings);
    paintInvestment(telemetry, state?.settings, catalog, assets);
    updateTimer();
}
