const parentRoute = new URL(document.referrer || location.href);
const editorMap = parentRoute.searchParams.get('editorMinimap') === '1';
const desktop = parentRoute.searchParams.get('desktop') === '1';
let mapPanel;
let mapExample;
let mapCanvas;
let mapContext;
let mapEnabled = false;
let mapLoading = false;
let mapTimer;
let mapMatch;
let mapGeneration = 0;

const noticeLabels = new Map([
    ['Рифт появился', 'Rift spawned'], ['Добивание', 'Last hit'],
    ['Перехват награды', 'Stolen reward'], ['Захват награды', 'Reward claimed'],
    ['Убит', 'Killed'], ['Получен', 'Claimed'],
]);

function localizeNotices() {
    // All objective messages follow the score, including when it is moved.
    const seal = document.querySelector('.match-seal');
    const stack = document.createElement('div');
    stack.className = 'paper-objectives';
    for (const selector of ['#objectives', '#rift-warning', '.hud-objective-meters', '.hud-spawn-notice']) {
        const part = document.querySelector(selector);
        if (part) stack.append(part);
    }
    seal.append(stack);
    const observer = new MutationObserver(records => {
        for (const {addedNodes} of records) {
            for (const notice of addedNodes) {
                if (!notice.matches?.('.hud-rift-floating, .hud-midboss-floating')) continue;
                stack.append(notice);
                const update = () => {
                    for (const label of notice.querySelectorAll('strong, small')) {
                        const original = label.textContent;
                        let translated = noticeLabels.get(original) ?? original.replace(/^Мид-босс · /, 'Mid Boss · ');
                        if (label.closest('.hud-midboss-card')?.dataset.team === '') {
                            translated = translated.replace(/ · (Убит|Получен)$/, (_, word) => ' · ' + noticeLabels.get(word));
                        }
                        if (original !== translated) label.textContent = translated;
                    }
                };
                new MutationObserver(update).observe(notice, {childList:true, characterData:true, subtree:true});
                update();
            }
        }
    });
    observer.observe(document.body, {childList:true});
}

// A single deterministic cut shared by labels and the newsprint masks.
// Broad curves carry the tear. Small fibres stay below one pixel at 1080p.
function installParchment(hud) {
    const sheet = new Image();
    sheet.onload = () => {
        const canvas = document.createElement('canvas');
        const w = canvas.width = 864, h = canvas.height = 168;
        const ctx = canvas.getContext('2d');
        let seed = 193;
        function offset() {
            seed = (seed * 16807) % 2147483647;
            return seed / 2147483647 - 0.5;
        }
        function edge(length, x, y, dx, dy) {
            for (let i = 0; i < length; i += 2) {
                const d = 3.2 * Math.sin(i / 42 + x) + 1.8 * Math.cos(i / 16 + y)
                    + 0.9 * Math.sin(i / 6) + 2.4 * offset();
                ctx.lineTo(x + dx * i - dy * d, y + dy * i + dx * d);
            }
        }
        ctx.beginPath();
        edge(w - 16, 8, 8, 1, 0);
        edge(h - 16, w - 8, 8, 0, 1);
        edge(w - 16, w - 8, h - 8, -1, 0);
        edge(h - 16, 8, h - 8, 0, -1);
        ctx.closePath();
        ctx.clip();
        ctx.drawImage(sheet, 28, 26, w - 56, h - 52, 0, 0, w, h);
        ctx.strokeStyle = '#ad886b45';
        ctx.lineWidth = 4;
        ctx.stroke();
        hud.style.setProperty('--paper-texture', 'url("' + canvas.toDataURL() + '")');
    };
    sheet.src = './parchment.png';
}

export function installMatchSurface(hud, map) {
    installParchment(hud);
    localizeNotices();
    if (!map) return;
    mapPanel = map;
    mapExample = map.firstElementChild;
    mapCanvas = document.createElement('canvas');
    mapCanvas.hidden = true;
    mapContext = mapCanvas.getContext('2d');
    mapPanel.append(mapCanvas);
}

async function fetchMap() {
    if (!mapEnabled || mapLoading) return;
    mapLoading = true;
    const generation = mapGeneration;
    try {
        const response = await fetch('/hud-minimap.png', {
            cache: 'no-store', signal: AbortSignal.timeout(1600),
        });
        if (!response.ok) throw new Error('Minimap unavailable');
        const bitmap = await createImageBitmap(await response.blob());
        try {
            if (generation !== mapGeneration || !mapEnabled) return;
            if (mapCanvas.width !== bitmap.width || mapCanvas.height !== bitmap.height) {
                mapCanvas.width = bitmap.width;
                mapCanvas.height = bitmap.height;
            }
            mapContext.clearRect(0, 0, mapCanvas.width, mapCanvas.height);
            mapContext.drawImage(bitmap, 0, 0);
            mapCanvas.hidden = false;
            mapPanel.hidden = false;
        } finally {
            bitmap.close();
        }
    } catch {
        if (generation === mapGeneration && mapEnabled) {
            mapCanvas.hidden = true;
            mapPanel.hidden = true;
        }
    } finally {
        mapLoading = false;
        if (mapEnabled) mapTimer = setTimeout(fetchMap, mapCanvas.hidden ? 600 : 150);
    }
}

const walletFormat = new Intl.NumberFormat('en-US');
export function paintMatchSurface(state) {
    const frame = state.telemetry;
    const wallet = frame?.selected?.spendableSouls;
    const available = document.getElementById('available-souls');
    const known = !frame?.cameraSwitching && !frame?.frameHeld && Number.isSafeInteger(wallet) && wallet >= 0;
    available.textContent = known ? walletFormat.format(wallet) : '—';
    const root = document.getElementById('hud');
    for (const key of ['AbilityRanks','Ammo','Buffs','Urn','Streaks','Tournament','EconomyLead',
                       'Stealth','Respawn','ItemTiers','Player']) {
        root.toggleAttribute('data-off-' + key.toLowerCase(), state.settings?.['show' + key] === false);
    }
    root.toggleAttribute('data-recap', state.settings?.reserveFightRecap === true);
    const inversion = state.settings?.teamLogoInversion ?? 0;
    root.toggleAttribute('data-invert-left', !!(inversion & 1));
    root.toggleAttribute('data-invert-right', !!(inversion & 2));
    root.toggleAttribute('data-ticks', state.settings?.healthSegments !== false);
    root.toggleAttribute('data-gradient', state.settings?.healthGradient !== false);
    if (!mapPanel) return;
    const {preview, settings, telemetry} = state;
    const show = settings?.showPaperMinimap !== false;
    const showExample = show && preview && !editorMap;
    mapExample.hidden = !showExample;
    if (showExample && !mapExample.hasAttribute('src')) mapExample.src = '/hud-minimap.png?preview=1';
    const match = telemetry?.matchId ?? null;
    const liveMap = show && !preview && !desktop && !!mapContext &&
        Array.isArray(telemetry?.teams) && telemetry.teams.length > 0;
    if (liveMap !== mapEnabled || match !== mapMatch) {
        mapMatch = match;
        mapGeneration += 1;
        mapEnabled = liveMap;
        clearTimeout(mapTimer);
        mapCanvas.hidden = true;
        if (mapEnabled) void fetchMap();
    }
    mapPanel.toggleAttribute('data-preview-map', showExample);
    mapPanel.hidden = !showExample && mapCanvas.hidden;
}

// SVG bends the individual glyphs along the same circle used by the HP canvas.
// Keep the original meter and text for accessibility and the flat HUD variants.
export function installArcReadout(canvas, cx, cy, radius, start, end) {
    const svg = (tag, attrs = {}) => {
        const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
        return node;
    };
    const point = (r, a) => [cx + r * Math.cos(a), cy + r * Math.sin(a)].join(' ');
    const readout = svg('svg', {class:'arc-readout', viewBox:'0 0 480 124', 'aria-hidden':'true'});
    function arcLabel(id, baseline, anchor, offset) {
        const r = radius - baseline;
        const path = svg('path', {id, fill:'none', stroke:'none',
            d:'M ' + point(r,start) + ' A ' + r + ' ' + r + ' 0 0 1 ' + point(r,end)});
        const text = svg('text', {'text-anchor':anchor});
        const label = svg('textPath', {href:'#'+id, startOffset:offset});
        text.append(label);
        readout.append(path, text);
        return label;
    }
    const hp = arcLabel('paper-hp-path', 10, 'middle', '50%');
    const current = svg('tspan', {class:'hp-current'});
    const scale = svg('tspan', {class:'hp-scale'});
    hp.append(current,scale);
    const regen = arcLabel('paper-regen-path', 5, 'end', '97%');
    regen.setAttribute('class','hp-regen');
    canvas.after(readout);
    const sync = (target, value) => {
        if (target.textContent !== value) target.textContent = value;
    };
    const source = document.getElementById('health-value');
    const rate = document.getElementById('regen');
    return () => {
        sync(current, source.firstElementChild?.textContent ?? source.textContent);
        sync(scale, source.lastElementChild !== source.firstElementChild ? source.lastElementChild.textContent : '');
        sync(regen, rate.textContent);
    };
}
