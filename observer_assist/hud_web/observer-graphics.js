'use strict';
import { fadeVisibility } from '/hud-observer-fade.js';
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
let latest = null, selected = null, displayed = null, disconnectTimer, selectionTimer;
const waiting = [];
let loading = 0;
function mount(entry) {
    if (entry.mounted) return;
    entry.mounted = entry.mounting = true;
    loading++;
    entry.frame.src = entry.url;
    document.body.append(entry.frame);
    // A failed document must not hold all the remaining preparation hostage.
    entry.mountTimer = setTimeout(() => {
        if (entry.revealed === undefined) entry.revealed = false;
        loaded(entry);
        applyVisibility();
    }, 7000);
}
function loaded(entry) {
    if (!entry.mounting) return;
    clearTimeout(entry.mountTimer);
    entry.mounting = false;
    loading--;
    prepareNext();
}
function prepareNext() {
    while (loading < 1 && waiting.length) {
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
    frame.style.colorScheme = 'normal';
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
    const signature = JSON.stringify(snapshot);
    if (!force && signature === entry.sent) {
        clearTimeout(entry.pendingTimer);
        entry.pendingTimer = undefined;
        return;
    }
    if (!force && entry.frame.hidden && now - entry.lastSent < 500) {
        // A static/paused match can send only one changed SSE payload. Do
        // not drop that last update when it arrives inside the throttle.
        if (entry.pendingTimer === undefined) {
            entry.pendingTimer = setTimeout(() => {
                entry.pendingTimer = undefined;
                dispatch(entry);
            }, 500 - (now - entry.lastSent));
        }
        return;
    }
    clearTimeout(entry.pendingTimer);
    entry.pendingTimer = undefined;
    entry.sent = signature;
    entry.lastSent = now;
    post(entry, {type:'deadlock-graphic-frame', snapshot});
}
function applyVisibility() {
    const duration = latest?.fadeMs;
    const target = frames.get(selected);
    if (!target || target.revealed === false) displayed = null;
    else if (target.revealed) displayed = selected;
    // While a cold target is preparing, leave the previous populated
    // graphic on air. If it reports no data, close rather than show a shell.
    for (const [key, entry] of frames) {
        if (!entry.mounted) continue;
        const wanted = key === displayed && entry.revealed === true;
        entry.frame.style.zIndex = wanted ? '2' : '1';
        fadeVisibility(entry.frame, wanted, duration);
    }
}
function choose(key) {
    key = frames.has(key) ? key : null;
    if (key !== selected) {
        selected = key;
        clearTimeout(selectionTimer);
        if (key) {
            const entry = frames.get(key);
            mount(entry); // A requested but not yet prepared card takes priority.
            dispatch(entry, true);
            post(entry, {type:'deadlock-graphic-activate'});
            // A broken child must not keep an unrelated graphic on air
            // indefinitely; normal warm switches need no such grace period.
            if (entry.revealed === undefined) selectionTimer = setTimeout(() => {
                if (selected === key && entry.revealed === undefined) {
                    entry.revealed = false;
                    applyVisibility();
                }
            }, 7000);
        }
    }
    applyVisibility();
}
window.addEventListener('message', event => {
    if (event.origin !== location.origin || !['deadlock-graphic-warm', 'deadlock-graphic-prepared', 'deadlock-graphic-availability'].includes(event.data?.type)) return;
    const entry = [...frames.values()].find(item => item.frame.contentWindow === event.source);
    if (!entry) return;
    if (event.data.type === 'deadlock-graphic-availability') {
        entry.revealed = event.data.available === true;
        applyVisibility();
        return;
    }
    if (event.data.type === 'deadlock-graphic-prepared') {
        loaded(entry);
        return;
    }
    entry.ready = true;
    const root = entry.frame.contentDocument?.documentElement;
    if (root) entry.frame.style.colorScheme = entry.frame.contentWindow.getComputedStyle(root).colorScheme;
    dispatch(entry, true);
});
// Establish the single shared stream before launching child documents and
// their asset requests. Each prepared child can then immediately receive the
// latest snapshot when its scripts announce readiness.
const stream = new EventSource('/api/v1/observer-graphics/events');
stream.onmessage = ({data}) => {
    try {
        latest = JSON.parse(data);
        clearTimeout(disconnectTimer);
        disconnectTimer = undefined;
        for (const entry of frames.values()) dispatch(entry);
        prepareNext();
        choose(latest.route === '/tournament-analytics/' && latest.mode === 'carousel'
            ? latest.route + 'carousel' : latest.route);
    } catch {}
};
stream.onerror = () => {
    if (disconnectTimer !== undefined) return;
    disconnectTimer = setTimeout(() => {
        choose(null);
        latest = null;
        for (const entry of frames.values()) {
            clearTimeout(entry.pendingTimer);
            entry.pendingTimer = undefined;
            entry.sent = null;
            entry.revealed = undefined;
            entry.lastSent = -Infinity;
            post(entry, {type:'deadlock-graphic-disconnected'});
        }
        disconnectTimer = undefined;
    }, 5000);
};
