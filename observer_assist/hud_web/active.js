'use strict';

let frame = document.getElementById('overlay');
const params = new URLSearchParams(location.search);
const preview = params.get('preview') === '1';
const packageId = params.get('package');
const variant = params.get('variant');
const desktop = params.get('desktop') === '1';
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
let activeUrl;
let failedSince = null;
const failureGraceMs = 4000;

function showFrame(candidate) {
    if (candidate !== frame || !activeUrl ||
            (failedSince !== null && Date.now() - failedSince >= failureGraceMs)) return;
    const child = candidate.contentDocument;
    if (!child?.documentElement || child.readyState !== 'complete' ||
            child.URL !== new URL(activeUrl, location.href).href) return;
    // Chromium paints an opaque canvas on frames with a different color scheme.
    const scheme = child.defaultView.getComputedStyle(child.documentElement).colorScheme;
    if (candidate.style.colorScheme !== scheme) candidate.style.colorScheme = scheme;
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
        let selectedVariant = variant ?? active.variant;
        // The game overlay stays click-through. The telemetry inspector is a
        // separate interactive window, never a screen-covering game overlay.
        if (desktop && selectedVariant === 'telemetry' && /^battle-report(?:-emd|-stock(?:-[0-9]+)?)?$/.test(active.id))
            selectedVariant = '';
        if (selectedVariant) query.set('variant', selectedVariant);
        const path = active.studio ? '/hud-editor/overlay.html' : '/hud/packages/' + encodeURIComponent(active.id) + '/';
        const url = path + '?' + query;
        if (url !== activeUrl) {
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
        } else {
            frame.style.opacity = opacity;
            showFrame(frame);
        }
    } catch {
        // Metadata is not telemetry. One busy local server request must not
        // destroy the working frame, its EventSource or its rendered content.
        if (failedSince === null) failedSince = Date.now();
        if (Date.now() - failedSince >= failureGraceMs) frame.hidden = true;
    } finally {
        setTimeout(update, failedSince === null ? 300 : 500);
    }
}
update();
