import { BossClock } from '/hud-match-clock.js';
import { createClaimWindow, selectedRosterMember } from '/hud/packages/deadlock-default/signals.js';

const clock = new BossClock();
const claimWindow = createClaimWindow();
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
        amber: 'Янтарные', sapphire: 'Сапфировые', guardian: 'Страж', walker: 'Ходок', base: 'База',
        lane: 'линия', alive: 'стоит', destroyed: 'разрушен', unknown: 'нет данных',
        investment: 'Стоимость текущих предметов · оценка', atLeast: 'не менее', weapon: 'Оружие', vitality: 'Живучесть', spirit: 'Спирит',
        souls: 'душ', claims: 'Реювенатор · сферы по порядку захвата', orb: 'сфера', boss: 'Мид-босс',
    },
    en: {
        extras: 'Win estimate and objectives', prediction: 'Win prediction ≈', outlook: 'Approximate win estimate, not a trained model',
        basis: 'Inputs', economy: 'economy', time: 'time', aliveHeroes: 'living heroes', structures: 'structures',
        amber: 'Amber', sapphire: 'Sapphire', guardian: 'Guardian', walker: 'Walker', base: 'Base',
        lane: 'lane', alive: 'standing', destroyed: 'destroyed', unknown: 'no data',
        investment: 'Estimated value of currently owned items', atLeast: 'at least', weapon: 'Weapon', vitality: 'Vitality', spirit: 'Spirit',
        souls: 'souls', claims: 'Rejuvenator · orbs in claim order', orb: 'orb', boss: 'Mid Boss',
    },
};
const language = () => english() ? 'en' : 'ru';
const wordsFor = () => words[language()];
const colors = {2: '#efad45', 3: '#94b8ff'};
let latest = null;
let styleReady = false;
let root, outlook, structures, claims, investment, ownTimer;
let lastStructures, lastClaims, lastInvestment;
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
    claims = element('div', 'hud-claims');
    claims.hidden = true;
    ownTimer = element('div', 'hud-boss-clock');
    ownTimer.hidden = true;
    root.append(structures, outlook, claims, ownTimer);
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
        if (latest) renderMatchExtras(latest);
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
function paintStructures(teams, settings) {
    const data = [2,3].map(side => teams?.find(t => t.side === side)?.structures);
    const laneSizes = new Set(data.flatMap(t => ['guardians', 'walkers'].map(group => t?.[group])
        .filter(values => Array.isArray(values) && [3, 4].includes(values.length)).map(values => values.length)));
    const lanes = laneSizes.size === 1 ? [...laneSizes][0] : null;
    structures.hidden = !lanes || settings?.showStructures === false;
    if (structures.hidden) return;
    const labels = wordsFor();
    const names = [2, 3].map(side => teamName(side, settings, labels));
    const key = JSON.stringify([data, language(), names]);
    if (lastStructures === key) return;
    lastStructures = key;
    const map = element('div', 'hud-structure-map');
    map.setAttribute('role', 'group');
    map.setAttribute('aria-label', labels.structures);
    map.style.setProperty('--hud-lanes', lanes);
    // Base state is not inferred from the lane towers. Include it only
    // when at least one team actually reports a confirmed base state.
    const showBase = data.some(team => typeof team?.base === 'boolean');
    for (const [index, side] of [2,3].entries()) {
        const team = data[index];
        const row = element('div', 'hud-structure-team hud-side-' + side);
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
        if (showBase) row.append(structureMarker('base', team?.base, names[index] + ' · ' + labels.base));
        row.append(columns);
        map.append(row);
    }
    structures.replaceChildren(map);
}
function paintClaims(telemetry, settings) {
    const rows = claimWindow(telemetry);
    claims.hidden = !rows.length || (settings?.showRejuvenators === false || settings?.showRejuvenatorClaims === false);
    if (claims.hidden) return;
    const names = rows.map(claim => {
        const player = selectedRosterMember({player: claim.player, side: claim.side}, telemetry?.teams)?.player;
        return player?.displayName || claim.player || '—';
    });
    const key = JSON.stringify([rows, names, language()]);
    if (key === lastClaims) return;
    lastClaims = key;
    const labels = wordsFor();
    claims.setAttribute('role', 'group');
    claims.setAttribute('aria-label', labels.claims);
    claims.title = labels.claims;
    const list = element('div', 'hud-claim-list');
    for (const [i, claim] of rows.entries()) {
        const label = names[i];
        const chip = element('span', 'hud-claim hud-side-' + claim.side);
        chip.append(element('i', '', String(i+1)), element('b', '', label));
        chip.title = label + ' · ' + labels.orb + ' ' + (i+1);
        list.append(chip);
    }
    claims.replaceChildren(list);
}
function paintInvestment(telemetry, settings) {
    if (!investment) return;
    const selected = telemetry?.selected;
    const player = selectedRosterMember(selected, telemetry?.teams)?.player;
    const metrics = selected?.estimatedInvestment ?? player?.estimatedInvestment;
    const lower = !metrics && (selected?.estimatedInvestmentLowerBound ?? player?.estimatedInvestmentLowerBound);
    investment.hidden = !selected?.player || settings?.showInvestment === false;
    if (investment.hidden) return;
    const categories = ['weapon','vitality','spirit'];
    const values = categories.map(k => Number.isFinite(metrics?.[k]) && metrics[k] >= 0 ? metrics[k] : null);
    const key = JSON.stringify([values, lower, language()]);
    if (lastInvestment === key) return;
    lastInvestment = key;
    const labels = wordsFor();
    const num = numbers[language()];
    const row = element('div', 'hud-investment-row');
    const complete = values.every(value => value !== null);
    const total = complete ? values.reduce((a, b) => a + b, 0) : 0;
    const entries = [];
    for (const [index, type] of categories.entries()) {
        const cell = element('div', 'hud-investment-cell ' + type);
        const track = element('div', 'hud-investment-track');
        const fill = element('i');
        const value = values[index];
        const percent = complete ? (total ? Math.round(100 * value / total) : 0) : null;
        fill.style.height = (percent ?? 0) + '%';
        track.append(fill);
        cell.append(track);
        const minimum = lower?.[type];
        const label = labels[type] + ': ' + (value === null
            ? (Number.isFinite(minimum) && minimum >= 0 ? labels.atLeast + ' ' + num.format(minimum) + ' ' + labels.souls : labels.unknown)
            : num.format(value) + ' ' + labels.souls);
        cell.title = label;
        cell.setAttribute('aria-label', label);
        cell.dataset.state = percent === null ? 'unknown' : 'known';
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
function updateTimer() {
    if (!root || !latest || !styleReady) return;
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
    paintClaims(latest.telemetry, latest.settings);
    root.hidden = [outlook, structures, claims, ownTimer].every(e => e.hidden);
}
export function renderMatchExtras(state) {
    attach();
    if (!root) return;
    latest = state;
    if (!styleReady) return;
    root.setAttribute('aria-label', wordsFor().extras);
    const telemetry = state?.telemetry;
    clock.observe(telemetry);
    for (const side of [2,3]) root.style.setProperty('--hud-side-' + side, teamColor(side, state?.settings));
    paintOutlook(telemetry?.winEstimate, state?.settings);
    paintStructures(telemetry?.teams, state?.settings);
    paintInvestment(telemetry, state?.settings);
    updateTimer();
}
