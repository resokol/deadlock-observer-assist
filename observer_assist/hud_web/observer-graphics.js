'use strict';
// Render all operator graphics ahead of time. Managed pages share one local
// EventSource, avoiding limits on HTTP/1.1 streams in OBS/Qt Chromium.
const definitions = [
    ['/overview/', 'stats', '?managed=1'],
    ['/stats/', 'stats', '?observer=1&managed=1'],
    ['/hero-stats/', 'hero-stats', '?observer=1&managed=1'],
    ['/player-card/', 'player-card', '?observer=1&managed=1'],
    ['/fight-recap/', 'fight-recap', '?observer=1&managed=1'],
    ['/tournament-analytics/', 'tournament-analytics', '?managed=1'],
    ['/tournament-analytics/', 'tournament-analytics', '?managed=1&mode=carousel', 'carousel'],
];
const frames = new Map();
let latest = null, selected = null, disconnectTimer, generation = 0;
const waiting = [];
let loading = 0;
function mount(entry) {
    if (entry.mounted) return;
    entry.mounted = entry.mounting = true;
    loading++;
    entry.frame.src = entry.url;
    document.body.append(entry.frame);
    // A failed document must not hold all the remaining preparation hostage.
    entry.mountTimer = setTimeout(() => loaded(entry), 3000);
}
function loaded(entry) {
    if (!entry.mounting) return;
    clearTimeout(entry.mountTimer);
    entry.mounting = false;
    loading--;
    prepareNext();
}
function prepareNext() {
    while (loading < 2 && waiting.length) {
        const next = waiting.shift();
        if (!next.mounted) mount(next);
    }
}
for (const [route, source, query, mode] of definitions) {
    const key = route + (mode || '');
    const frame = document.createElement('iframe');
    frame.title = route;
    frame.dataset.graphic = key;
    // Chromium otherwise synthesizes an opaque frame canvas when the
    // embedded and embedding color schemes differ.
    frame.style.colorScheme = route === '/fight-recap/' || route === '/tournament-analytics/'
        ? 'normal' : 'dark';
    frame.hidden = true;
    const entry = {frame, source, url: route + query, sent: null, ready: false, lastSent: -Infinity};
    frames.set(key, entry);
    waiting.push(entry);

}
function post(entry, message) {
    entry.frame.contentWindow?.postMessage(message, location.origin);
}
function dispatch(entry, force = false) {
    if (!latest || !entry.ready) return;
    const source = latest.frames?.[entry.source];
    if (!source) return;
    const snapshot = {...source, ...latest.context};
    const now = performance.now();
    if (!force && entry.frame.hidden && now - entry.lastSent < 500) return;
    const signature = JSON.stringify(snapshot);
    if (force || signature !== entry.sent) {
        entry.sent = signature;
        entry.lastSent = now;
        post(entry, {type:'deadlock-graphic-frame', snapshot});
    }
}
function choose(key) {
    key = frames.has(key) ? key : null;
    if (key === selected) return;
    selected = key;
    const nextGeneration = ++generation;
    if (key) {
        const entry = frames.get(key);
        mount(entry); // A requested but not yet prepared card takes priority.
        dispatch(entry, true);
        post(entry, {type:'deadlock-graphic-activate'});
        // The warm iframe receives the latest state before it becomes visible.
        requestAnimationFrame(() => {
            if (nextGeneration !== generation) return;
            for (const [name, item] of frames) item.frame.hidden = name !== key;
        });
    } else {
        for (const entry of frames.values()) entry.frame.hidden = true;
    }
}
window.addEventListener('message', event => {
    if (event.origin !== location.origin || event.data?.type !== 'deadlock-graphic-warm') return;
    const entry = [...frames.values()].find(item => item.frame.contentWindow === event.source);
    if (!entry) return;
    entry.ready = true;
    loaded(entry);
    const root = entry.frame.contentDocument?.documentElement;
    if (root) entry.frame.style.colorScheme = entry.frame.contentWindow.getComputedStyle(root).colorScheme;
    dispatch(entry, true);
});
prepareNext();
const stream = new EventSource('/api/v1/observer-graphics/events');
stream.onmessage = ({data}) => {
    try {
        latest = JSON.parse(data);
        clearTimeout(disconnectTimer);
        disconnectTimer = undefined;
        for (const entry of frames.values()) dispatch(entry);
        choose(latest.route === '/tournament-analytics/' && latest.mode === 'carousel'
            ? latest.route + 'carousel' : latest.route);
    } catch {}
};
stream.onerror = () => {
    if (disconnectTimer !== undefined) return;
    disconnectTimer = setTimeout(() => {
        choose(null);
        for (const entry of frames.values()) post(entry, {type:'deadlock-graphic-disconnected'});
        disconnectTimer = undefined;
    }, 5000);
};
