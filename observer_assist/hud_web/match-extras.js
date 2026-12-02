import { BossClock } from '/hud-match-clock.js';

const clock = new BossClock();
const node = id => document.getElementById(id);
const num = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 0});
const colors = {2: '#efad45', 3: '#94b8ff'};
let latest = null;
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
    const css = element('link'); css.rel = 'stylesheet'; css.href = '/hud-match-extras.css'; document.head.append(css);
    root = element('aside', 'hud-live-extras'); root.setAttribute('aria-label', 'Прогноз и состояние объектов');
    outlook = element('div', 'hud-outlook');
    structures = element('div', 'hud-structures');
    claims = element('div', 'hud-claims');
    ownTimer = element('div', 'hud-boss-clock');
    ownTimer.hidden = true;
    root.append(outlook, structures, claims, ownTimer);
    seal.append(root);
    investment = element('aside', 'hud-investment');
    const holder = node('player-details') || node('player');
    const inventory = node('items');
    if (holder && inventory?.parentElement === holder) holder.insertBefore(investment, inventory);
    else holder?.append(investment);
    setInterval(updateTimer, 100);
}
function teamColor(side, settings) {
    const value = side === 2 ? settings?.leftColor : settings?.rightColor;
    return /^#[a-f0-9]{6}$/i.test(value ?? '') ? value : colors[side];
}
function paintOutlook(value, settings) {
    const valid = value?.method === 'heuristic' && Number.isInteger(value.left) && value.left + value.right === 100;
    outlook.hidden = !valid || settings?.showWinEstimate === false;
    if (outlook.hidden) return;
    const key = JSON.stringify(value);
    if (outlook.dataset.key === key) return;
    outlook.dataset.key = key;
    const title = element('small', '', 'Прогноз победы ≈');
    const row = element('div', 'hud-outlook-row');
    const left = element('b', 'hud-side-2', value.left + '%');
    const right = element('b', 'hud-side-3', value.right + '%');
    const bar = element('div', 'hud-outlook-bar');
    const fill = element('i', 'hud-outlook-left'); fill.style.width = value.left + '%'; bar.append(fill);
    row.append(left, bar, right); outlook.replaceChildren(title, row);
    const names = {economy:'экономика', time:'время', alive:'живые герои', structures:'строения'};
    outlook.title = 'Приблизительная оценка, не обученная модель. Учитывает: ' + (value.basis ?? []).map(k => names[k] ?? k).join(', ');
}
function paintStructures(teams, settings) {
    const data = [2,3].map(side => teams?.find(t => t.side === side)?.structures);
    const valid = data.every(t => Array.isArray(t?.guardians) && Array.isArray(t?.walkers) && [3,4].includes(t.guardians.length) && t.walkers.length === t.guardians.length);
    structures.hidden = !valid || settings?.showStructures === false;
    if (structures.hidden) return;
    const key = JSON.stringify(data);
    if (lastStructures === key) return;
    lastStructures = key;
    const map = element('div', 'hud-structure-map');
    const title = element('small', '', 'Строения');
    for (const [index, side] of [2,3].entries()) {
        const team = data[index];
        const row = element('div', 'hud-structure-team hud-side-' + side);
        for (let lane = 0; lane < team.guardians.length; lane++) {
            const column = element('div', 'hud-structure-lane');
            for (const [group, label] of [['guardians','Страж'],['walkers','Ходок']]) {
                const value = team[group][lane];
                const icon = element('i', 'hud-tower ' + group + ' ' + (value === true ? 'alive' : value === false ? 'destroyed' : 'unknown'));
                icon.title = `${label} · линия ${lane + 1} · ${value === true ? 'стоит' : value === false ? 'разрушен' : 'нет данных'}`;
                column.append(icon);
            }
            row.append(column);
        }
        map.append(row);
    }
    structures.replaceChildren(title, map);
}
function paintClaims(telemetry, settings) {
    const rows = (telemetry?.midBoss?.claims ?? []).filter(c => c && (c.side === 2 || c.side === 3));
    claims.hidden = !rows.length || (settings?.showRejuvenators === false || settings?.showRejuvenatorClaims === false);
    if (claims.hidden) return;
    const key = JSON.stringify(rows);
    if (key === lastClaims) return;
    lastClaims = key;
    const title = element('small', '', 'Реювенатор · сферы по порядку захвата');
    const list = element('div', 'hud-claim-list');
    for (const [i, claim] of rows.entries()) {
        const matched = telemetry.teams?.find(t => t.side === claim.side)?.players?.find(p => p.name === claim.player);
        const label = matched?.displayName || claim.player || '—';
        const chip = element('span', 'hud-claim hud-side-' + claim.side);
        chip.append(element('i', '', String(i+1)), element('b', '', label));
        chip.title = label + ' · сфера ' + (i+1);
        list.append(chip);
    }
    claims.replaceChildren(title, list);
}
function paintInvestment(telemetry, settings) {
    if (!investment) return;
    const selected = telemetry?.selected;
    const player = telemetry?.teams?.flatMap(t => t.players ?? []).find(p => p.name === selected?.player);
    const metrics = selected?.estimatedInvestment ?? player?.estimatedInvestment;
    investment.hidden = !selected?.player || settings?.showInvestment === false;
    if (investment.hidden) return;
    const values = ['weapon','vitality','spirit'].map(k => Number.isFinite(metrics?.[k]) && metrics[k]>=0 ? metrics[k] : null);
    const key = JSON.stringify(values);
    if (lastInvestment === key) return;
    lastInvestment = key;
    const label = element('small', '', 'Стоимость предметов · оценка');
    const row = element('div', 'hud-investment-row');
    const total = values.reduce((a,b)=>a+(b??0),0);
    for (const [index, type] of ['weapon','vitality','spirit'].entries()) {
        const cell = element('div', 'hud-investment-cell ' + type);
        const track = element('div', 'hud-investment-track');
        const fill = element('i'); fill.style.height = (values[index] != null && total ? Math.round(100*values[index]/total) : 0) + '%';
        track.append(fill); cell.append(track, element('b','', values[index] == null ? '—' : num.format(values[index])));
        cell.title = ['Оружие','Живучесть','Спирит'][index]; row.append(cell);
    }
    investment.replaceChildren(label,row);
}
function updateTimer() {
    if (!root || !latest) return;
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
        if (text) ownTimer.textContent = 'Мид-босс · ' + text;
    }
    root.hidden = [outlook, structures, claims, ownTimer].every(e => e.hidden);
}
export function renderMatchExtras(state) {
    attach();
    if (!root) return;
    latest = state;
    const telemetry = state?.telemetry;
    clock.observe(telemetry);
    for (const side of [2,3]) root.style.setProperty('--hud-side-' + side, teamColor(side, state?.settings));
    paintOutlook(telemetry?.winEstimate, state?.settings);
    paintStructures(telemetry?.teams, state?.settings);
    paintClaims(telemetry, state?.settings);
    paintInvestment(telemetry, state?.settings);
    updateTimer();
}
