'use strict';
// A broadcast frame is never presented until the real first snapshot, its
// sprite sheets and initial font/logo decoding have settled. Keep collecting
// events while warming and render the newest snapshot, not an outdated queue.
window.DeadlockGraphic = (() => {
    const assets = [];
    const imageCache = new Map();
    const jsonCache = new Map();
    let pending, building = false, ready = false, assetsPrepared = false, available;
    const timeoutMs = 3500;
    function bounded(task, ms = timeoutMs) {
        let timer;
        return Promise.race([Promise.resolve(task).catch(() => null),
            new Promise(resolve => { timer = setTimeout(resolve, ms); })]).finally(() => clearTimeout(timer));
    }
    function sharedAssets() {
        // Managed children have a same-origin parent host. All seven graphics
        // share its in-flight asset requests rather than competing for the
        // handful of remaining HTTP/1.1 sockets during startup.
        if (new URLSearchParams(location.search).get('managed') !== '1' || window.parent === window)
            return null;
        try { return window.parent.DeadlockGraphic; } catch { return null; }
    }
    function image(src) {
        if (!src) return Promise.resolve();
        const shared = sharedAssets();
        if (shared) return shared.image(src);
        if (!imageCache.has(src)) {
            const art = new Image();
            art.src = src;
            if (imageCache.size >= 24) imageCache.delete(imageCache.keys().next().value);
            imageCache.set(src, bounded(art.decode()));
        }
        return imageCache.get(src);
    }
    function json(url) {
        const shared = sharedAssets();
        if (shared) return shared.json(url);
        const current = jsonCache.get(url), now = performance.now();
        if (current && now < current.expires) return current.task;
        const entry = {expires: Infinity};
        entry.task = fetch(url, {signal: AbortSignal.timeout(timeoutMs)})
            .then(response => response.ok ? response.json() : null)
            .catch(() => null).then(value => {
                // The native catalog changes during game startup. Recheck at
                // most once per second; the built-in atlas is immutable for
                // the lifetime of this host.
                entry.expires = performance.now() + (value && !url.endsWith('catalog.json') ? 30000 : 1000);
                return value;
            });
        jsonCache.set(url, entry);
        return entry.task;
    }
    function track(task) {
        if (!ready) assets.push(bounded(task, 2 * timeoutMs));
        return task;
    }
    function notifyAvailability(value) {
        if (value === available) return;
        available = value;
        if (sharedAssets()) window.parent.postMessage({
            type:'deadlock-graphic-availability', available:value,
        }, location.origin);
    }
    async function drain() {
        if (building) return;
        building = true;
        try {
            await Promise.all(assets);
            if (!assetsPrepared) {
                assetsPrepared = true;
                if (sharedAssets()) window.parent.postMessage({type:'deadlock-graphic-prepared'}, location.origin);
            }
            while (pending) {
                const [render, snapshot] = pending;
                pending = null;
                render(snapshot);
                const main = document.querySelector('main');
                if (main?.hidden) { notifyAvailability(false); continue; }
                // Force layout first so the selected theme's fonts are known.
                document.body.getBoundingClientRect();
                await Promise.all([bounded(document.fonts?.ready), ...Array.from(document.images, img => image(img.src))]);
                if (pending) continue;
                ready = true;
                document.documentElement.dataset.graphicReady = '1';
                document.body.style.visibility = 'visible';
                notifyAvailability(true);
            }
        } catch { /* A malformed frame must not reveal an unfinished graphic. */ }
        finally {
            building = false;
            if (pending) drain();
        }
    }
    function present(render, snapshot) {
        if (ready) {
            try {
                render(snapshot);
                notifyAvailability(!document.querySelector('main')?.hidden);
            } catch {}
        }
        else { pending = [render, snapshot]; drain(); }
    }
    function subscribe(endpoint, render, disconnected) {
        let timer;
        const receive = snapshot => {
            clearTimeout(timer);
            timer = undefined;
            if (snapshot && typeof snapshot === 'object') present(render, snapshot);
        };
        const error = () => {
            // EventSource reconnects on short receiver hiccups. Don't flash an
            // empty overlay between valid observations, but don't leave stale
            // live stats indefinitely after a sustained disconnect.
            if (timer === undefined) timer = setTimeout(() => {
                timer = undefined;
                pending = null;
                disconnected?.();
                notifyAvailability(false);
            }, 5000);
        };
        const managed = new URLSearchParams(location.search).get('managed') === '1' &&
            window.parent !== window;
        if (managed) {
            window.addEventListener('message', event => {
                if (event.origin !== location.origin || event.source !== window.parent) return;
                if (event.data?.type === 'deadlock-graphic-frame') receive(event.data.snapshot);
                else if (event.data?.type === 'deadlock-graphic-disconnected') {
                    available = undefined; // Force a fresh availability signal after reconnect.
                    error();
                }
            });
            window.parent.postMessage({type: 'deadlock-graphic-warm'}, location.origin);
            return;
        }
        const stream = new EventSource(endpoint);
        stream.onmessage = ({data}) => {
            try { receive(JSON.parse(data)); } catch {}
        };
        stream.onerror = error;
    }
    return {image, json, track, subscribe};
})();

// All broadcast graphics use the active HUD palette, including OBS sources.
window.DeadlockPalette = (() => {
    let names = {}, logos = {};
    return {
        apply(snapshot) {
            names = snapshot?.teamNames ?? {};
            logos = snapshot?.teamLogos ?? {};
            // Only the selected EMD profile changes the broadcast styling.
            const root = document.documentElement;
            const emd = snapshot?.hudPackage === 'battle-report-emd';
            if (emd && root.dataset.hudTheme !== 'emd') root.dataset.hudTheme = 'emd';
            else if (!emd && root.dataset.hudTheme === 'emd') delete root.dataset.hudTheme;
            for (const [key, property] of [['left', '--amber'], ['right', '--sapphire']]) {
                const color = snapshot?.teamColors?.[key];
                if (typeof color === 'string' && /^#[0-9a-f]{6}$/i.test(color))
                    document.documentElement.style.setProperty(property, color);
                else document.documentElement.style.removeProperty(property);
            }
        },
        name(side, fallback) { return names[String(side)] || fallback; },
        // Only tournament logos normalized and validated by the manager.
        logo(side) {
            const logo = logos[String(side)];
            if (typeof logo !== 'string' || logo.length > 1572886 ||
                !/^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(logo)) return null;
            const image = document.createElement('img');
            image.className = 'broadcast-team-logo';
            image.alt = '';
            image.setAttribute('aria-hidden', 'true');
            image.addEventListener('error', () => image.remove(), {once:true});
            image.src = logo;
            return image;
        }
    };
})();
