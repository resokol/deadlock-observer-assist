'use strict';

let frame = document.getElementById('overlay');
const params = new URLSearchParams(location.search);
const preview = params.get('preview') === '1';
const packageId = params.get('package');
const variant = params.get('variant');
const desktop = params.get('desktop') === '1';
const fit = params.get('fit') === '1';
const poll = params.get('poll') === '1';
function fitFrame(candidate) {
    if (!fit || !candidate) return;
    const scale = Math.min(innerWidth / 1920, innerHeight / 1080);
    if (!(scale > 0)) return;
    Object.assign(candidate.style, {
        width: '1920px', height: '1080px', inset: 'auto',
        left: ((innerWidth - 1920 * scale) / 2) + 'px',
        top: ((innerHeight - 1080 * scale) / 2) + 'px',
        transformOrigin: 'top left', transform: 'scale(' + scale + ')'
    });
}
if (fit) { fitFrame(frame); window.addEventListener('resize', () => fitFrame(frame)); }
// The native minimap is not part of a browser HUD. Only the dialog's fitted
// test surface draws a separate illustrative game-map composition.
const editorMap = document.getElementById('editor-minimap');
if (preview && fit && params.get('editorMinimap') === '1' && editorMap?.id === 'editor-minimap') {
    const position = () => {
        const scale = Math.min(innerWidth / 1920, innerHeight / 1080);
        Object.assign(editorMap.style, {
            left: ((innerWidth - 1920 * scale) / 2 + 1560 * scale) + 'px',
            top: ((innerHeight - 1080 * scale) / 2 + 710 * scale) + 'px',
            width: (336 * scale) + 'px', height: (345 * scale) + 'px'
        });
    };
    window.dhmSetEditorMinimap = options => {
        const query = new URLSearchParams({
            preview: '1', background: options.nativeBackground ? '1' : '0',
            contour: options.nativeBackdrop ? '1' : '0',
            numbers: options.nativeNumbersBroadcast || options.nativeNumbersObserver ? options.nativeNumbers : 'off',
            colors: options.nativeMinimapColors, left: options.leftColor || '#efad45',
            right: options.rightColor || '#94b8ff'
        });
        const url = '/hud-editor/minimap-preview.png?' + query.toString();
        if (editorMap.getAttribute('src') !== url) editorMap.src = url;
        position();
        editorMap.hidden = false;
    };
    window.addEventListener('resize', position);
}
// Browser and OBS window capture get the same operator graphic above the
// active HUD. Desktop has its own prepared native layer; previews stay pure.
const observer = document.getElementById('observer-layer');
const prepareObserver = observer?.id === 'observer-layer' && !desktop && !preview &&
        variant !== 'telemetry' && params.get('graphics') !== '0';
let observerUrl, observerRevision;
function startObserver() {
    if (!prepareObserver) return;
    const url = '/hud/graphics/' + (observerRevision ? '?v=' + encodeURIComponent(observerRevision) : '');
    // OBS may keep this page open across manager upgrades. A reconnect or
    // hotkey alone never reloads graphics; a changed shipped renderer does.
    if (url === observerUrl) return;
    observerUrl = url;
    observer.src = url;
    observer.hidden = false;
}
const endpoint = '/api/v1/huds/active' + (packageId ? '?package=' + encodeURIComponent(packageId) : '');
let activeUrl, savedLayout;
let failedSince = null;
const failureGraceMs = 4000;
const hudFrameLifetimeMs = 8000;

function frameReceivingData(candidate, now = Date.now()) {
    const stamp = Number(candidate.contentDocument?.documentElement?.dataset?.hudFrameAt);
    return Number.isFinite(stamp) && stamp > 0 && now - stamp >= 0 && now - stamp < hudFrameLifetimeMs;
}

const terminalMap = document.getElementById('terminal-minimap');
let mapLoading = false, nextMapPoll = 0, mapDeadline = 0;
function hideTerminalMap() {
    if (terminalMap?.id !== 'terminal-minimap') return;
    terminalMap.hidden = true;
    terminalMap.removeAttribute('src');
    mapDeadline = 0;
}
async function updateTerminalMap(eligible) {
    if (terminalMap?.id !== 'terminal-minimap') return;
    if (!eligible || frame.hidden) {
        hideTerminalMap();
        return;
    }
    const now = Date.now();
    if (mapDeadline && now >= mapDeadline) hideTerminalMap();
    if (mapLoading || now < nextMapPoll) return;
    mapLoading = true;
    const requestedUrl = activeUrl;
    try {
        const response = await fetch('/hud-minimap-transition',{cache:'no-store',signal:AbortSignal.timeout(1500)});
        if (!response.ok) throw new Error('Map unavailable');
        const data = await response.json();
        if (requestedUrl !== activeUrl || frame.hidden) return;
        const rect = data?.rect;
        if (typeof data?.image !== 'string' || data.image.length > 2000000 ||
            !/^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(data.image) ||
            !Array.isArray(rect) || rect.length !== 4 || !rect.every(Number.isFinite) ||
            rect[0] < 0 || rect[1] < 0 || rect[2] <= 0 || rect[3] <= 0 ||
            rect[0]+rect[2] > 1.0001 || rect[1]+rect[3] > 1.0001 ||
            !Number.isSafeInteger(data.expiresAt) || data.expiresAt <= Date.now()) {
            hideTerminalMap();
            return;
        }
        [terminalMap.style.left,terminalMap.style.top,terminalMap.style.width,terminalMap.style.height] =
            rect.map(value=>100*value+'%');
        if (terminalMap.getAttribute('src') !== data.image) terminalMap.src = data.image;
        mapDeadline = data.expiresAt;
        terminalMap.hidden = false;
    } catch {
        if (Date.now() >= mapDeadline) hideTerminalMap();
    } finally {
        mapLoading = false;
        nextMapPoll = Date.now() + (terminalMap.hidden ? 500 : 150);
    }
}

function showFrame(candidate) {
    if (candidate !== frame || !activeUrl ||
            (failedSince !== null && Date.now() - failedSince >= failureGraceMs && !frameReceivingData(candidate))) return;
    const child = candidate.contentDocument;
    if (!child?.documentElement || child.readyState !== 'complete' ||
            child.URL !== new URL(activeUrl, location.href).href) return;
    // Chromium paints an opaque canvas on frames with a different color scheme.
    const scheme = child.defaultView.getComputedStyle(child.documentElement).colorScheme;
    if (candidate.style.colorScheme !== scheme) candidate.style.colorScheme = scheme;
    window.dhmLayout?.apply(candidate, savedLayout);
    candidate.hidden = false;
    // The essential HUD must have loaded its modules before the optional
    // graphics fan out into several prepared documents. Otherwise opening
    // the capture window beside a live desktop HUD can starve its base feed.
    startObserver();
}

async function update() {
    try {
        const response = await fetch(endpoint, { signal: AbortSignal.timeout(2000) });
        if (!response.ok) throw new Error('HUD unavailable');
        const active = await response.json();
        if (!active || typeof active.id !== 'string' || !active.id ||
                (!active.studio && (typeof active.revision !== 'string' || !active.revision)))
            throw new Error('Invalid HUD state');
        failedSince = null;
        observerRevision = typeof active.observerRevision === 'string' && active.observerRevision ? active.observerRevision : null;
        const opacity = Number.isFinite(active.opacity) ? active.opacity / 100 : 1;
        const query = new URLSearchParams(active.studio ? { package: active.id } : { v: active.revision });
        if (preview) query.set('preview', '1');
        if (poll) query.set('poll', '1');
        let selectedVariant = variant ?? active.variant;
        // The game overlay stays click-through. The telemetry inspector is a
        // separate interactive window, never a screen-covering game overlay.
        if (desktop && selectedVariant === 'telemetry' && /^battle-report(?:-emd|-stock(?:-[0-9]+)?)?$/.test(active.id))
            selectedVariant = '';
        if (selectedVariant) query.set('variant', selectedVariant);
        const path = active.studio ? '/hud-editor/overlay.html' : '/hud/packages/' + encodeURIComponent(active.id) + '/';
        const url = path + '?' + query;
        savedLayout = active.layout;
        if (url !== activeUrl) {
            hideTerminalMap();
            const next = document.createElement('iframe');
            next.id = frame.id;
            next.title = frame.title;
            next.hidden = true;
            next.style.opacity = opacity;
            next.addEventListener('load', () => showFrame(next));
            next.src = url;
            const previous = frame;
            frame = next;
            activeUrl = url;
            previous.replaceWith(next);
            fitFrame(next);
        } else {
            frame.style.opacity = opacity;
            showFrame(frame);
        }
        // Only normal HUD surfaces warm the verified game crop. A dedicated
        // minimap source already uses its own native capture; previews,
        // scoreboard/player/telemetry inspector and custom editors opt out.
        const eligible = !preview && !active.studio &&
            /^(?:deadlock-default|battle-report(?:-emd|-stock(?:-[0-9]+)?)?)$/.test(active.id) &&
            (!selectedVariant || selectedVariant === 'center-vitals');
        void updateTerminalMap(eligible);
    } catch {
        // Metadata is not telemetry. One busy local server request must not
        // destroy the working frame, its EventSource or its rendered content.
        if (failedSince === null) failedSince = Date.now();
        if (Date.now() - failedSince >= failureGraceMs) {
            if (frameReceivingData(frame)) {
                if (frame.hidden) showFrame(frame);
            } else {
                frame.hidden = true;
                hideTerminalMap();
            }
        } else if (mapDeadline && Date.now() >= mapDeadline) hideTerminalMap();
    } finally {
        setTimeout(update, failedSince === null ? 300 : 500);
    }
}
update();
