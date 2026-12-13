import { visibleInvestment } from '/hud-inventory.js';
import { BossClock, visibleBossCountdown } from '/hud-match-clock.js';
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
let root, outlook, structures, investment, ownTimer;
let lastStructures, lastInvestment;
let objectiveMeter, defaultNotices, lastWorldMatch, worldInitialized = false;
let lastSpawn = {}, displayed = new Map();
let objectiveContext, lastObjectiveRows = [], objectiveMissingSince;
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
    ownTimer.hidden = true;
    root.append(outlook, structures, ownTimer);
    (node('boss-timer') || ownTimer).setAttribute('role', 'status');
    objectiveMeter = element('aside', 'hud-objective-meters');
    objectiveMeter.hidden = true;
    seal.append(objectiveMeter);
    const score = seal.querySelector('.match-score');
    if (!score) defaultNotices = node('scoreboard')?.querySelector(':scope > .match-notices');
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
    const nativeRaw=selected?.nativeInvestment ?? player?.nativeInvestment;
    const native=categories.map(type=>Number.isInteger(nativeRaw?.[type])&&nativeRaw[type]>=0&&nativeRaw[type]<=10000?nativeRaw[type]:null);
    const hasNative=native.some(v=>v!==null);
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
    const key = JSON.stringify([values, lower, native, language()]);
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
        const percent = hasNative ? (native[index]===null?null:native[index]/100) : complete ? (total ? Math.round(100 * value / total) : 0) : null;
        const minimum = lower?.[type];
        const partial = !hasNative && percent === null && Number.isFinite(minimum) && lowerTotal > 0;
        fill.style.height = (percent ?? (partial ? Math.round(100 * minimum / lowerTotal) : 0)) + '%';
        track.append(fill);
        cell.append(track);
        const label = labels[type] + ': ' + (hasNative ? (percent===null?labels.unknown:Math.round(percent)+'%') : value === null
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
            cell.setAttribute('aria-valuetext', hasNative?Math.round(percent)+'%':num.format(value) + ' ' + labels.souls + ' · ' + percent + '%');
        }
        entries.push(label);
        row.append(cell);
    }
    investment.title = (hasNative?(english()?'Native item progression':'Прогресс вложений · игра'):labels.investment) + ' · ' + entries.join(' · ');
    investment.setAttribute('aria-label', investment.title);
    investment.replaceChildren(row);
}
function paintWorld(state) {
    const t = state?.telemetry, settings = state?.settings;
    const enabled = !!t && !t.matchEnded && settings?.showObjectives !== false;
    const match = t?.matchId;
    const baseline = !worldInitialized || match !== lastWorldMatch || !enabled;
    if (baseline) displayed.clear();
    if (match !== lastWorldMatch) lastSpawn = {};
    if (match !== lastWorldMatch || t?.matchEnded) objectiveActivity.clear();
    if (t?.midBossAvailable === false) objectiveActivity.delete('midboss');
    for (const side of [2,3]) {
        const hp = t?.patronHealth?.[side];
        if (hp?.unavailable || hp?.phase === 2) objectiveActivity.delete(side);
    }
    const stamps = {boss: t?.midBossAvailable && t.midBossSpawnedAt, rift: t?.rift?.phase === 'spawned' && t.rift.spawnedAt};
    const now = Date.now();
    for (const [kind, stamp] of Object.entries(stamps)) {
        const allowed = kind === 'boss' ? settings?.showBossNotices !== false
            : settings?.showRiftTimer !== false || settings?.showRiftNotice === true;
        if (!enabled || !allowed || !stamp) displayed.delete(kind);
        if (Number.isSafeInteger(stamp) && stamp > (lastSpawn[kind] || 0)) {
            lastSpawn[kind] = stamp;
            if (kind === 'boss') objectiveActivity.delete('midboss');
            if (enabled && allowed && now >= stamp && now - stamp < 3000) displayed.set(kind, stamp);
        }
    }
    lastWorldMatch = match;
    worldInitialized = enabled;
}

// The same partial HP may be reported for minutes, across spectator cameras.
// Only compare readings of the same living objective and phase. A native hit
// flag is an edge, not a new hit every time the HUD repaints.
const damageWindowMs = 10000;
const objectiveActivity = new Map();
function damageDeadline(row, reading, now) {
    const key = row.kind === 'midboss' ? 'midboss' : row.side;
    let last = objectiveActivity.get(key);
    if (!last || last.phase !== row.phase) {
        last = {phase:row.phase, until:now + damageWindowMs};
        objectiveActivity.set(key, last);
    }
    // Keep independent baselines. Switching between rounded Panorama
    // percentages and supplementary HP can otherwise resemble a hit.
    const native = row.nativeDamage != null || !reading;
    const points = row.basisPoints;
    let loss = false;
    if (native) {
        if (Number.isFinite(points) && last.points != null) loss = points < last.points;
        else if (last.percent != null) loss = row.percent < last.percent;
        last.points = points;
        last.percent = row.percent;
    }
    if (reading) {
        if (!native && reading.maximum === last.maximum) loss = reading.current < last.current;
        last.current = reading.current;
        last.maximum = reading.maximum;
    }
    // Only a native false-to-true edge is a new hit. A supplementary
    // reading carries no flag and cannot clear or re-arm the native one.
    if (loss || (row.nativeDamage && last.damaged === false)) last.until = now + damageWindowMs;
    if (row.nativeDamage != null) last.damaged = row.nativeDamage;
    return last.until;
}

function paintObjectiveMeters(state, now) {
    const t = state?.telemetry, settings = state?.settings || {};
    const selected = t?.selected;
    const root = document.documentElement;
    root.toggleAttribute('data-health-segments-off', settings.healthSegments === false);
    root.toggleAttribute('data-health-gradient', settings.healthGradient !== false);
    root.toggleAttribute('data-objective-segments-off', settings.objectiveSegments === false);
    root.toggleAttribute('data-objective-gradient', settings.objectiveGradient !== false);
    if (!objectiveMeter) return;
    const context = JSON.stringify([t?.matchId,t?.selection,selected?.player]);
    const eligible = t && !t.matchEnded && settings.showObjectives !== false && settings.showObjectiveHealth !== false;
    const inEye = !t?.cameraSwitching && selected?.player && !selected.dead && selected.hp !== 0;
    if (!eligible || context!==objectiveContext) {
        lastObjectiveRows=[];objectiveMissingSince=undefined;
    }
    objectiveContext=context;
    const valid=eligible && !t.frameHeld;
    const selectionSide=selected?.side ?? selected?.team ?? selectedRosterMember(selected,t?.teams)?.side;
    const records = valid && Array.isArray(t.objectiveBars) &&
        (t.objectiveSelection == null || t.objectiveSelection===t.selection)
        ? t.objectiveBars.filter(r=>r.kind==='patron' ? [2,3].includes(r.side) &&
            (r.damaged || r.percent<100 || r.phase===1 || inEye && r.side===5-selectionSide) :
            r.kind==='shield' ? [2,3].includes(r.side) :
            inEye && (r.kind==='midboss'||r.side===5-selectionSide)).slice(0,6)
            .map(r=>({...r, nativeDamage:r.damaged===true})) : [];
    const exact = value => Number.isFinite(value?.current) && Number.isFinite(value?.maximum) &&
        value.current > 0 && value.current <= value.maximum;
    const sameCamera = marker => inEye && marker?.player === selected.player &&
        marker.side === selectionSide && (marker.selection == null || marker.selection === t.selection);
    const match = marker => sameCamera(marker) && Number.isFinite(marker.expiresAt) && marker.expiresAt > now;
    // A hidden stock panel can report an empty objective frame while a
    // verified, clock-aligned selected-player damage event has exact HP.
    // Supplement only the missing kind/side, never draw the stock strip.
    const supplement = (kind, side, phase, reading, percent, target) => {
        if (records.some(r=>r.kind===kind && r.side===side && r.phase===phase)) {
            const candidates=records.filter(r=>r.kind===kind&&r.side===side&&r.phase===phase);
            const matching=candidates.filter(r=>exact(reading)&&Math.abs(100*reading.current/reading.maximum-r.percent)<=2);
            if (matching.length===1) {
                Object.assign(matching[0],{current:reading.current,maximum:reading.maximum,target});
                return;
            }
            // A team may have several same-type towers; only a confirmed
            // entity handle can identify a different selected target.
            if (target==null) return;

        }
        if (Number.isFinite(percent)&&percent>0&&percent<=100)
            records.push({kind,side,phase,percent,target,damaged:true,...(exact(reading)?{current:reading.current,maximum:reading.maximum}:{})});
    };
    const boss = sameCamera(t?.midBossEngagement) ? t.midBossHealth : null;
    if (valid) {
        // The relay engagement marker can end before the damage window.
        // Never carry its selected-player measurement to another camera.
        if (inEye && t.midBossAvailable!==false && (match(t.midBossEngagement) || objectiveActivity.has('midboss')) &&
                (exact(boss) || Number.isFinite(t.midBossPercent)))
            supplement('midboss',undefined,undefined,boss,t.midBossPercent ?? 100*boss.current/boss.maximum);
        const hit=t.patronEngagement, hp=t.patronHealth?.[hit?.targetSide];
        if (match(hit) && hit.targetSide===5-selectionSide && hp?.phase===hit.phase && !hp.unavailable && (exact(hp) || Number.isFinite(hp.percent)))
            supplement('patron',hit.targetSide,hit.phase,hp,hp.percent ?? 100*hp.current/hp.maximum);
        // Patron readings belong to a team and phase, independent of the
        // current camera. Only targeted objectiveBars require a selection.
        for (const side of [2,3]) {
            const native=t.patronHealth?.[side];
            const percent = native?.percent ?? (exact(native) ? 100*native.current/native.maximum : null);
            if (!native?.unavailable && [0,1].includes(native?.phase) && Number.isFinite(percent) &&
                    percent > 0 && (percent < 100 || native.phase===1 || Number.isFinite(native.percent)) &&
                    !records.some(r=>r.kind==='patron' && r.side===side && r.phase===native.phase))
                supplement('patron',side,native.phase,native,percent);
        }
        const structure=t.structureEngagement, health=t.structureHealth;
        if (match(structure) && structure.targetSide===5-selectionSide && health?.side===structure.targetSide &&
                structure.kind===health.kind && structure.target===health.target && exact(health))
            supplement(health.kind,health.side,undefined,health,100*health.current/health.maximum,health.target);
    }
    const labels = english() ? {midboss:'Mid Boss',patron:'Patron',walker:'Walker',shield:'SHRINE',guardian:'Guardian'} :
        {midboss:'Мид-босс',patron:'Трон',walker:'Ходок',shield:'Святилище',guardian:'Башня'};
    const confirmed = r => r.kind==='midboss' ? match(t?.midBossEngagement) :
        r.kind==='patron' ? match(t?.patronEngagement) && t.patronEngagement.targetSide===r.side &&
        t.patronEngagement.phase===r.phase : match(t?.structureEngagement)&&r.kind===t.structureEngagement.kind&&
        r.side===t.structureEngagement.targetSide&&r.target===t.structureEngagement.target;
    // A Patron is unique per team. Keep both when both bases are under
    // attack, otherwise retain the single-target priority for other types.
    const priority = r => (confirmed(r)?100:0)+(r.damaged?20:0)+
        ({patron:r.phase===1?8:5,midboss:6,walker:3,shield:2,guardian:1}[r.kind]||0);
    const candidates=records.filter(r=>r.kind!=='midboss' || t.midBossAvailable!==false)
        .filter(r=>r.kind!=='patron' || (!t.patronHealth?.[r.side]?.unavailable &&
        (t.patronHealth?.[r.side]?.phase == null || t.patronHealth[r.side].phase===r.phase)))
        .filter(r=>labels[r?.kind] && Number.isFinite(r.percent) && r.percent>0 && r.percent<=100)
        .sort((a,b)=>priority(b)-priority(a));
    // Time the best reading for each objective even while another bar
    // takes priority. A dormant Patron must not suppress a live Shrine.
    const observed = new Set();
    const active = candidates.filter(r => {
        if (r.kind!=='patron' && r.kind!=='midboss') return true;
        const key = r.kind==='midboss' ? 'midboss' : r.side;
        if (observed.has(key)) return false;
        observed.add(key);
        const hp = r.kind==='midboss' ? boss : t.patronHealth?.[r.side];
        const reading = exact(r) ? r : exact(hp) && Math.abs(100*hp.current/hp.maximum-r.percent)<=2 ? hp : null;
        r.until = damageDeadline(r, reading, now);
        return now < r.until;
    });
    const patrons = active.filter(r=>r.kind==='patron').sort((a,b)=>a.side-b.side);
    const shrines = active.filter(r=>r.kind==='shield').sort((a,b)=>a.side-b.side);
    const primary = patrons.length ? patrons : active.slice(0,1).filter(r=>r.kind!=='shield');
    const patronNames = english() ? {king:'Hidden King',archmother:'Archmother'} :
        {king:'Скрытый король',archmother:'Архиматерь'};
    let rows = primary.concat(shrines)
        .map(r=>{
            const reading=exact(r)?r:r.kind==='midboss'? boss : r.kind==='patron'?t.patronHealth?.[r.side]:null;
            const measured=exact(reading) && Math.abs(100*reading.current/reading.maximum-r.percent)<=2;
            const label = r.kind==='patron' ? patronNames[t.patronHealth?.[r.side]?.patron] ?? labels.patron : labels[r.kind];
            return {kind:r.kind, side:r.side, phase:r.phase, target:r.target, until:r.until, label, percent:Number.isInteger(r.basisPoints) && r.basisPoints>0 && r.basisPoints<=10000 ? r.basisPoints/100 : r.percent,
                text:measured ? numbers[language()].format(reading.current)+' / '+numbers[language()].format(reading.maximum)+' HP' : Math.round(r.percent)+'%'};
        });
    // Brief gaps in the same camera's held native frame must not remove
    // and recreate its animation track. No retention across a camera/match
    // change or a confirmed dead target. Never extend the grace on a timer.
    if (rows.length) {
        lastObjectiveRows=rows;objectiveMissingSince=undefined;
    } else if (eligible && (t.objectiveSelection==null||t.objectiveSelection===t.selection) && lastObjectiveRows.length &&
            !lastObjectiveRows.some(row=>!inEye && row.kind!=='patron' || row.kind==='midboss' && t.midBossAvailable===false ||
                row.kind==='patron' && (t.patronHealth?.[row.side]?.unavailable===true ||
                Number.isInteger(t.patronHealth?.[row.side]?.phase) && t.patronHealth[row.side].phase!==row.phase))) {
        objectiveMissingSince ??= now;
        if (now-objectiveMissingSince<=450)
            rows=lastObjectiveRows.filter(row=>row.until==null || now<row.until);
    } else {
        lastObjectiveRows=[];objectiveMissingSince=undefined;
    }
    objectiveMeter.hidden = rows.length===0;
    if (!rows.length) return;
    // Default stacks the full roster under the seal. Place the boss and
    // Shrine rows below those portraits without moving other targets.
    if (defaultNotices) {
        const host = rows.some(r=>['patron','shield','midboss'].includes(r.kind))
            ? defaultNotices : document.querySelector('.match-seal');
        if (host && objectiveMeter.parentElement!==host) host.append(objectiveMeter);
    }
    // Reuse the nodes between samples so the damage edge can ease down.
    rows.forEach((r,i)=>{
        let bar=objectiveMeter.children[i];
        if (!bar) {
            bar=element('div','hud-objective-meter');
            bar.append(element('i','hud-objective-fill'),element('strong','hud-objective-value'));
            objectiveMeter.append(bar);
        }
        const key=[r.kind,r.side,r.phase,r.target].join(':');
        if (bar.dataset.key!==key || bar.dataset.context!==context) {
            bar.dataset.key=key;bar.dataset.context=context;
            bar.firstElementChild.style.transition='none';
            bar.style.setProperty('--objective-hp',r.percent+'%');
            // Commit first width before enabling animation for this identity.
            void bar.firstElementChild.offsetWidth;
            bar.firstElementChild.style.removeProperty('transition');
        }
        bar.style.setProperty('--objective-hp',r.percent+'%');
        bar.style.setProperty('--objective-color',r.kind==='midboss'?'#e46769':teamColor(r.side,settings));
        bar.dataset.kind=r.kind;
        bar.dataset.side=String(r.side ?? '');
        bar.toggleAttribute('data-low',r.percent<=25);
        const stage = r.kind==='patron' && [0,1].includes(r.phase) ? (r.phase+1)+'/2' : '';
        bar.setAttribute('role','meter');bar.setAttribute('aria-label',stage ? r.label+' '+stage : r.label);
        bar.setAttribute('aria-valuemin','0');bar.setAttribute('aria-valuemax','100');bar.setAttribute('aria-valuenow',String(r.percent));
        const text=r.label+' · '+r.text;
        const value = bar.lastElementChild;
        if (stage) {
            if (value.firstElementChild?.textContent!==stage)
                value.replaceChildren(element('span','hud-objective-stage',stage), document.createTextNode(text));
            else if (value.lastChild.data!==text) value.lastChild.data=text;
        } else if (value.textContent!==text || value.firstElementChild) value.textContent=text;
    });
    while(objectiveMeter.children.length>rows.length) objectiveMeter.lastElementChild.remove();
}

function paintSpawn(now) {
    for (const [kind, stamp] of displayed) if (now - stamp >= 3000) displayed.delete(kind);
    // Keep each announcement in the actual countdown node, including its
    // operator-defined layout. The two clocks can reach zero independently.
    const warning = node('rift-warning');
    if (warning && displayed.has('rift')) {
        const message = english() ? 'Rift opened' : 'Рифт открыт';
        if (warning.textContent !== message) warning.textContent = message;
        warning.dataset.spawn = 'rift';
        warning.hidden = false;
    } else if (warning?.hasAttribute('data-spawn')) {
        warning.removeAttribute('data-spawn');
        // renderRiftWarning has already painted a possible new countdown.
        if (latest.telemetry?.rift?.phase !== 'warning') warning.hidden = true;
    }
}
function updateTimer() {
    if (!root || !latest || !styleReady) return;
    const now = Date.now();
    paintObjectiveMeters(latest, now);
    paintSpawn(now);
    const enabled = latest.settings?.showObjectives !== false && latest.settings?.showMidBossTimer !== false;
    const spawned = displayed.has('boss');
    const text = spawned ? (english() ? 'Mid-Boss spawned' : 'Появился Мид-босс') :
        enabled ? visibleBossCountdown(clock.text()) : null;
    const existing = node('boss-time');
    const timer = existing ? node('boss-timer') : ownTimer;
    const label = existing || ownTimer;
    if (spawned) timer.dataset.spawn = 'boss';
    else timer.removeAttribute('data-spawn');
    timer.hidden = !text;
    const value = existing || spawned ? text : wordsFor().boss + ' · ' + text;
    if (text && label.textContent !== value) label.textContent = value;
    const objectives = node('objectives');
    if (objectives) objectives.hidden = [...objectives.children].every(child => child.hidden);
    root.hidden = [outlook, structures, ownTimer].every(e => e.hidden);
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
    paintInvestment(telemetry, state?.settings, catalog, assets);
    updateTimer();
}
