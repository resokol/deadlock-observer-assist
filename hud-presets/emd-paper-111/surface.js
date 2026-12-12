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
    const observer = new MutationObserver(records => {
        for (const {addedNodes} of records) {
            for (const notice of addedNodes) {
                if (!notice.matches?.('.hud-rift-floating, .hud-midboss-floating')) continue;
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

export function installMatchSurface(hud, map) {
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

export function paintMatchSurface(state) {
    const root = document.getElementById('hud');
    for (const key of ['AbilityRanks','Ammo','Buffs','Urn','Streaks','Tournament','EconomyLead',
                       'Stealth','Respawn','ItemTiers','Player']) {
        root.toggleAttribute('data-off-' + key.toLowerCase(), state.settings?.['show' + key] === false);
    }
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
