import { installEngraving } from './engraving.js';

const get = id => document.getElementById(id);
const canvasWidth = 480;
const canvasHeight = 110;
const designWidth = 2048;
const designHeight = 1152;
let fullLayout = false;
let scoreboardVisible = false;
let playerVisible = false;
let map;
let arc;
let tournament;
let tournamentMatch;
let attachedTitle = '';
let nextTitleRead = 0;
let readingTitle = false;

function scaleStage() {
    const scale = Math.min(innerWidth / designWidth, innerHeight / designHeight);
    get('hud').style.setProperty('--stage-scale', String(scale));
}

export function installPaperTheme(variant) {
    fullLayout = !variant || variant === 'center-vitals';
    scoreboardVisible = variant !== 'player';
    playerVisible = variant !== 'scoreboard';
    const hud = get('hud');
    hud.classList.add('emd-paper');
    hud.classList.toggle('paper-full', fullLayout);
    installEngraving(hud);
    get('hero-name').after(get('player-level'));
    get('insecure-value').closest('dd').previousElementSibling.textContent = 'Незащ. души';
    scaleStage();
    addEventListener('resize', scaleStage);
    if (fullLayout) {
        map = document.createElement('div');
        map.className = 'paper-map';
        map.setAttribute('aria-hidden', 'true');
        map.hidden = true;
        const sample = document.createElement('img');
        sample.alt = '';
        sample.hidden = true;
        map.append(sample);
        hud.prepend(map);
        arc = document.createElement('canvas');
        arc.width = canvasWidth * 2;
        arc.height = canvasHeight * 2;
        arc.className = 'paper-arc';
        arc.setAttribute('aria-hidden', 'true');
        get('health-bar').prepend(arc);
        tournament = document.createElement('aside');
        tournament.className = 'paper-tournament';
        tournament.hidden = true;
        hud.append(tournament);
    }
    const lead = document.createElement('span');
    lead.id = 'paper-economy-lead';
    lead.hidden = true;
    get('left-worth').after(lead);
}

const demo = [
    [
        ['bars', 'Haze', 2, 0, 5, '6.3k', 20],
        ['spayss', 'Apollo', 4, 0, 2, '8.0k', 93],
        ['sai', 'Solomon', 2, 0, 5, '6.8k', 64],
        ['MikaelS', 'Silver', 3, 0, 3, '6.9k', 71],
        ['Crow', 'Mo & Krill', 0, 1, 0, '6.0k', 48],
        ['goVnOZhui', 'Pocket', 2, 2, 1, '7.1k', 55],
    ],
    [
        ['yasinzeinab', 'Bebop', 0, 4, 0, '4.7k', 60],
        ['Xyr0', 'Calico', 0, 3, 0, '4.4k', 0],
        ['p1rantel', 'Sinclair', 0, 1, 0, '5.1k', 66],
        ['fendam', 'Warden', 0, 4, 0, '7.8k', 0],
        ['empty dreams', 'Ivy', 2, 0, 1, '7.8k', 73],
        ['CokE', 'Graves', 1, 1, 1, '4.6k', 33],
    ],
];

export function paperPreview(state) {
    if (!state.preview || !state.telemetry?.selected) return state;
    const teams = demo.map((lineup, index) => {
        const side = index + 2;
        const old = state.telemetry.teams.find(team => team.side === side);
        return {
            ...old,
            side,
            netWorth: index === 0 ? '41k' : '31k',
            structures: {
                base: true, titan: true,
                guardians: [true, true, true], walkers: [true, true, true],
            },
            players: lineup.map(([name, hero, kills, deaths, assists, souls, hpPercent], slot) => ({
                name, hero, kills, deaths, assists, souls, hpPercent, level: slot ? 9 : 10,
                ultimate: { unlocked: true, ready: (index === 0 ? [1, 2, 4] : [1, 3]).includes(slot) },
                ...(index === 0 && slot === 1 ? {killStreak: 4} : {}),
                ...(index === 0 && slot === 3 ? {killStreak: 3} : {}),
                ...(index === 1 && slot === 1 ? {respawn: 5} : {}),
            })),
        };
    });
    const sample = state.telemetry.selected;
    const abilityNames = ['Sleep Dagger', 'Smoke Bomb', 'Fixation', 'Bullet Dance'];
    const abilitySlots = abilityNames.map((name, index) => ({
        name, key: String(index + 1), index,
        cooldown: [12, 0, 23, 21][index], level: 1,
    }));
    return {
        ...state,
        settings: {...state.settings, series: state.settings.series ?? {bestOf: 3, leftWins: 2, rightWins: 0}},
        telemetry: {...state.telemetry, teams, gameClock: '7:54', matchId: 'emd-paper-preview',
            rift: null, midBoss: null, midBossTimer: null, midBossRespawnAt: null,
            winEstimate: {method:'heuristic', left:81, right:19, basis:['economy', 'time']},
            selected: {...sample, player:'bars', displayName:'bars', hero:'Haze', heroId: undefined, side:2, level:10,
                hp:214, maxHp:1202, hpPercent:18, regen:'4.50/s', lowHp:true, insecureSouls:318,
                killStreak:0, bulletShield:[], techShield:[], inventoryGameSeconds:undefined, ownedItemIds:undefined, purchaseHistory:[],
                nativeInvestment: {weapon:7200, vitality:4800, spirit:5700},
                itemSlots: [], passiveItemSlots: [
                    {name:'Extra Regen'}, {name:'Extra Spirit'}, {name:'Battle Vest'}, {name:'Swift Striker'},
                ],
                abilitySlots},
            events:[{id:'emd-paper-preview-kill', kind:'kill', actor:'MikaelS', actorSide:2,
                target:'Xyr0', targetSide:3, souls:499, gameSeconds:474, gameClock:'7:54', at:Date.now()}]},
    };
}

function teamSouls(value) {
    if (typeof value === 'number' && Number.isFinite(value)) return value;
    if (typeof value !== 'string') return null;
    const match = /^(\d+(?:[.,]\d+)?)\s*(k|тыс\.?)?$/i.exec(value.trim().replace(/\u202f|\xa0/g, ' '));
    if (!match) return null;
    return Number(match[1].replace(',', '.')) * (match[2] ? 1000 : 1);
}

function showEconomyLead(telemetry, settings) {
    const indicator = get('paper-economy-lead');
    const left = teamSouls(telemetry?.teams?.find(team => team.side === 2)?.netWorth);
    const right = teamSouls(telemetry?.teams?.find(team => team.side === 3)?.netWorth);
    if (!scoreboardVisible || settings.showTeamSouls === false || left === null || right === null || left === right) {
        indicator.hidden = true;
        return;
    }
    const difference = Math.abs(left - right);
    indicator.dataset.side = left > right ? '2' : '3';
    indicator.textContent = '+' + (difference >= 1000
        ? new Intl.NumberFormat('en', {maximumFractionDigits: 1}).format(difference / 1000) + 'k'
        : String(difference));
    indicator.hidden = false;
}

function drawHealth(health) {
    if (!arc || get('health').hidden) return;
    const current = health?.hp, maximum = health?.maxHp;
    const percent = Number.isFinite(current) && Number.isFinite(maximum) && maximum > 0
        ? current / maximum : Number.isFinite(health?.hpPercent) ? health.hpPercent / 100 : 0;
    const progress = Math.max(0, Math.min(1, percent));
    const context = arc.getContext('2d');
    context.setTransform(2, 0, 0, 2, 0, 0);
    context.clearRect(0, 0, canvasWidth, canvasHeight);
    const left = -2.166, right = -0.976, centerX = 240, centerY = 430;
    function trace(radius, start, end) {
        context.beginPath();
        context.arc(centerX, centerY, radius, start, end);
    }
    trace(398, left, right);
    context.lineWidth = 35;
    context.strokeStyle = '#0d2226';
    context.stroke();
    if (progress > 0) {
        trace(398, left, left + (right - left) * progress);
        context.lineWidth = 33;
        context.strokeStyle = progress <= .25 ? '#ea6572' : '#9fe5ca';
        context.stroke();
    }
    context.lineWidth = 1.4;
    for (const [radius, color] of [[420, '#b39b74'], [415.5, '#d7c098'], [380.5, '#d7c098'], [376, '#8a775a']]) {
        trace(radius, left, right);
        context.strokeStyle = color;
        context.stroke();
    }
    for (const angle of [left, right]) {
        const point = (radius, offset = 0) => [
            centerX + Math.cos(angle + offset) * radius, centerY + Math.sin(angle + offset) * radius,
        ];
        context.beginPath();
        context.moveTo(...point(376));
        context.lineTo(...point(398, angle === left ? -.024 : .024));
        context.lineTo(...point(421));
        context.strokeStyle = '#c9ae80';
        context.stroke();
    }
    context.beginPath();
    context.moveTo(228, 15);
    context.lineTo(240, 4);
    context.lineTo(252, 15);
    context.moveTo(229, 49);
    context.lineTo(240, 60);
    context.lineTo(251, 49);
    context.stroke();
}

function showTitle(title) {
    tournament.textContent = title;
    tournament.hidden = !title;
}

async function paintTitle(state) {
    if (!tournament || !state.telemetry) return;
    const match = String(state.telemetry.matchId ?? '');
    if (match !== tournamentMatch) {
        tournamentMatch = match;
        attachedTitle = '';
        nextTitleRead = 0;
    }
    const explicit = state.settings?.tournamentCaption?.trim();
    if (explicit || state.preview || state.telemetry.tournamentName) {
        showTitle(explicit || state.telemetry.tournamentName || 'EMD.ONE CUP 2026');
        return;
    }
    showTitle(attachedTitle);
    if (!match || readingTitle || Date.now() < nextTitleRead) return;
    readingTitle = true;
    nextTitleRead = Date.now() + 5000;
    try {
        const response = await fetch('/api/v1/stats', {cache:'no-store', signal:AbortSignal.timeout(2000)});
        if (!response.ok) return;
        const stats = await response.json();
        if (match === tournamentMatch && String(stats.matchId) === match) {
            attachedTitle = typeof stats.tournamentName === 'string' ? stats.tournamentName : '';
        }
    } catch (error) {
        if (error.name !== 'TimeoutError' && error.name !== 'TypeError') console.warn(error);
    } finally {
        readingTitle = false;
    }
}

function labelAbilities(selected) {
    get('ability-slots').querySelectorAll('li').forEach((slot, index) => {
        const binding = selected?.abilitySlots?.[index]?.key?.trim();
        let label = slot.querySelector('.paper-key');
        if (!binding) {
            label?.remove();
            return;
        }
        if (!label) {
            label = document.createElement('span');
            label.className = 'paper-key';
            label.setAttribute('aria-hidden', 'true');
            slot.prepend(label);
        }
        if (label.textContent !== binding) label.textContent = binding;
    });
}

export function paintPaperTheme(state) {
    if (!state.telemetry) return;
    if (playerVisible) labelAbilities(state.telemetry.selected);
    showEconomyLead(state.telemetry, state.settings ?? {});
    if (!fullLayout) return;
    drawHealth(state.telemetry.selected);
    paintTitle(state);
    map.hidden = state.settings?.showPaperMinimap === false;
    const editorOwnsMap = document.referrer &&
        new URL(document.referrer).searchParams.get('editorMinimap') === '1';
    const sample = map.firstElementChild;
    sample.hidden = !state.preview || editorOwnsMap;
    map.toggleAttribute('data-preview-map', !sample.hidden);
    if (!sample.hidden && !sample.hasAttribute('src')) sample.src = 'map-preview.png';
    if (sample.hidden) sample.removeAttribute('src');
}
