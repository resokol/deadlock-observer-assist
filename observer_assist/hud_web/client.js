'use strict';

const themedHud = new Set(['deadlock-default', 'amber-sapphire', 'contour-esports', 'deadlock-sideline']);
let paintRejuvenator;

function playerStateStyle() {
    if (document.getElementById('hud-player-status-style')) return;
    const style = document.createElement('link');
    style.id = 'hud-player-status-style';
    style.rel = 'stylesheet';
    style.href = '/hud-player-status.css';
    document.head.append(style);
}

// All bundled layouts subscribe here, including layouts without a health
// dock. Never infer a hit from totals or play a queued hit after a camera cut.
function createHitDisplay() {
    let context, layer, timer;
    const seen = new Set();
    function clear() {
        clearTimeout(timer);
        if (layer) {
            layer.hidden = true;
            layer.replaceChildren();
        }
    }
    function update({telemetry, settings}) {
        const selected = telemetry?.selected;
        const reading = selected?.damageReading;
        const key = JSON.stringify([telemetry?.matchId, telemetry?.selection, selected?.player]);
        const reset = context !== key;
        if (reset) {
            context = key;
            seen.clear();
            clear();
        }
        if (reading?.source !== 'panorama' || !Array.isArray(reading.hits)) {
            if (layer && !layer.hidden) clear();
            return;
        }
        const match = /^(\d{1,4}):([0-5]\d)$/.exec(telemetry.gameClock || '');
        const whole = match ? Number(match[1]) * 60 + Number(match[2]) : NaN;
        const millis = reading.observedGameMillis;
        const sec = Number.isInteger(millis) && Math.floor(millis / 1000) === whole ? millis / 1000 : whole;
        const enabled = settings?.showDamageMeters === true && selected.player && !selected.dead &&
            !telemetry.cameraSwitching && !telemetry.frameHeld && !telemetry.matchEnded && !telemetry.paused &&
            Number.isFinite(reading.gameSeconds) && sec >= reading.gameSeconds && sec - reading.gameSeconds <= .75;
        const fresh = [];
        for (const hit of reading.hits) {
            if (!Number.isInteger(hit?.id) || !Number.isInteger(hit.amount) || hit.amount <= 0 ||
                    !Number.isFinite(hit.gameSeconds) || hit.gameSeconds > sec) continue;
            const id = hit.id + ':' + hit.gameSeconds;
            if (seen.has(id)) continue;
            seen.add(id);
            if (!reset && enabled && sec - hit.gameSeconds <= .75) fresh.push(hit);
        }
        while (seen.size > 256) seen.delete(seen.values().next().value);
        if (!enabled) return clear();
        if (!fresh.length) return;
        if (!layer) {
            playerStateStyle();
            layer = document.createElement('div');
            layer.id = 'damage-hit-popup';
            (document.getElementById('hud') || document.body).append(layer);
        }
        layer.replaceChildren(...fresh.slice(-3).map(hit => {
            const text = document.createElement('span');
            text.textContent = hit.amount.toLocaleString('en-US') + (hit.critical === true ? ' CRIT' : '');
            if (hit.critical === true) text.dataset.critical = 'true';
            return text;
        }));
        layer.hidden = false;
        clearTimeout(timer);
        timer = setTimeout(clear, 520);
    }
    return {update, remove() { clear(); layer?.remove(); }};
}

function applyPlayerState(selected, themed) {
    const root = document.documentElement;
    const lowHp = selected?.lowHp === true;
    const spree = selected?.killingSpree === true;
    const streak = Number.isInteger(selected?.killStreak) ? String(selected.killStreak) : '';
    root.toggleAttribute('data-low-hp', lowHp);
    if (spree) root.dataset.killingSpree = streak;
    else delete root.dataset.killingSpree;
    if (themed) {
        const name = document.getElementById('player-name');
        if (name && spree) name.dataset.streakLabel = streak ? 'Серия ' + streak : 'Серия убийств';
        else if (name) delete name.dataset.streakLabel;
    }
}

function decoratePortrait(portrait, player) {
    if (!portrait) return;
    paintRejuvenator?.(portrait, player?.rejuvenator);
    const count = player?.killStreak;
    const streak = Number.isInteger(count) && count >= 3 && !(parseInt(player.respawn, 10) > 0)
        ? String(count) : '';
    if (streak) {
        playerStateStyle();
        if (portrait.dataset.portraitStreak !== streak) portrait.dataset.portraitStreak = streak;
    } else {
        delete portrait.dataset.portraitStreak;
    }
}

const renderedRawName = name => typeof name === 'string' ? name.replace(/<[^>]*>/g, '').trim() : '';

function ownName(label, appliedNames) {
    const previous = appliedNames.get(label);
    if (previous && previous.node === label.firstChild && label.childNodes.length === 1 &&
            previous.alias === label.textContent) return previous;
}

function matchesRawName(label, raw, formatted, appliedNames) {
    if (!label || typeof raw !== 'string' || !raw) return false;
    const previous = ownName(label, appliedNames);
    if (previous) return previous.raw === raw;
    return label.textContent === raw || Boolean(formatted && renderedRawName(label.textContent) === formatted);
}

function paintBroadcastName(label, raw, displayName, matched, appliedNames) {
    if (!label) return;
    const previous = ownName(label, appliedNames);
    const alias = typeof displayName === 'string' && displayName.trim() && displayName !== raw ? displayName : '';
    if (!alias) {
        const restore = previous && (raw == null || previous.raw === raw);
        if (restore) label.replaceChildren(...previous.original);
        if (!previous || restore || label.textContent === raw) appliedNames.delete(label);
        return;
    }
    if (!matched || label.textContent === alias) return;
    const original = previous && previous.raw === raw ? previous.original : [...label.childNodes];
    label.textContent = alias;
    appliedNames.set(label, { raw, alias, original, node: label.firstChild });
}

function decorateTeamRosters(teams, themed, appliedNames) {
    for (const [side, id] of [[2, 'left-roster'], [3, 'right-roster']]) {
        const roster = document.getElementById(id);
        if (!roster || roster.hidden) continue;
        const players = teams?.find(team => team.side === side)?.players ?? [];
        const names = players.map(player => renderedRawName(player?.name));
        const cards = roster.querySelectorAll('.studio-member, li');
        for (const [index, card] of cards.entries()) {
            const player = players[index];
            const label = card.querySelector('.name, strong');
            const raw = player?.name;
            const marker = card.dataset.rosterPlayer;
            const formatted = names[index];
            const unique = formatted && names.indexOf(formatted) === names.lastIndexOf(formatted);
            // An applied alias is never evidence of another player's identity.
            const matched = marker !== undefined ? marker === raw :
                matchesRawName(label, raw, unique ? formatted : '', appliedNames);
            if (themed) decoratePortrait(card.querySelector('.art, .studio-art'), matched ? player : null);
            paintBroadcastName(label, raw, player?.displayName, matched, appliedNames);
        }
    }
}

window.DeadlockHUD = Object.freeze({
    decoratePortrait,
    subscribe(onState, packageId) {
        const id = packageId ?? location.pathname.split('/')[3];
        const themed = themedHud.has(id);
        if (themed) playerStateStyle();
        const parameters = new URLSearchParams(location.search);
        const preview = parameters.get('preview') === '1';
        const hits = ['', 'default-hud', 'center-vitals'].includes(parameters.get('variant') || '') ? createHitDisplay() : null;
        // Test surfaces and the in-app monitor share Chromium's HTTP/1.1
        // connection pool with the live capture. Leave long-lived streams
        // to the on-air HUD and graphics so metadata can still be fetched.
        const pollOnly = preview || parameters.get('poll') === '1';
        const endpoint = '/api/v1/huds/' + encodeURIComponent(id);
        const query = preview ? '?preview=1' : '';
        let stopped = false;
        let timer;
        let stream;
        let retryTimer;
        let polling = false;
        let pollingGeneration = 0;
        let failedSince = null;
        let last;
        let latest;
        let riftNotice;
        let midBossNotice;
        // Stock broadcast HUDs already combine the warning and capture in
        // their own notice/feed. Do not also spawn a duplicate floating card.
        const sharedRift = Boolean(document.getElementById('rift-warning'));
        const sharedFeed = Boolean(document.getElementById('event-feed'));
        const bossNoticeEvent = telemetry => sharedFeed && telemetry?.midBoss ?
            {...telemetry.midBoss, claimId: undefined, claimedAt: null} : telemetry?.midBoss;
        const appliedNames = new WeakMap();
        const watchedLabels = new WeakSet();
        const nameObserver = new MutationObserver(decoratePlayers);

        function decoratePlayers() {
            const { selected, teams } = latest?.telemetry ?? {};
            const playerName = document.getElementById('player-name');
            const raw = selected?.player;
            const matched = playerName?.textContent === raw ||
                matchesRawName(playerName, raw, renderedRawName(raw), appliedNames);
            paintBroadcastName(playerName, raw, selected?.displayName, matched, appliedNames);
            decorateTeamRosters(teams, themed, appliedNames);
        }

        function observeNames() {
            for (const rootId of ['player-name', 'left-roster', 'right-roster']) {
                const root = document.getElementById(rootId);
                if (!root || watchedLabels.has(root)) continue;
                watchedLabels.add(root);
                nameObserver.observe(root, { childList: true, characterData: true, subtree: true });
            }
        }
        if (themed) {
            import('/hud-rift.js').then(({ createRiftNotice }) => {
                if (stopped || sharedRift) return;
                riftNotice = createRiftNotice(document.body, { floating: true });
                riftNotice.update(latest?.telemetry?.rift);
            }).catch(() => {});
            import('/hud-mid-boss.js').then(({ createMidBossNotice, setRejuvenatorBadge }) => {
                if (stopped) return;
                paintRejuvenator = setRejuvenatorBadge;
                midBossNotice = createMidBossNotice(document.body, { floating: true });
                const teams = latest?.telemetry?.teams;
                midBossNotice.update(bossNoticeEvent(latest?.telemetry), { teams, settings: latest?.settings });
                decoratePlayers();
            }).catch(() => {});
        }

        function deliver(state) {
            if (stopped) return;
            if (!state.telemetry) delete document.documentElement.dataset.hudFrameAt;
            // The outer page handles opacity for embedded overlays. Standalone links from
            // earlier versions still need it when opened directly in OBS.
            if (window === window.top && Number.isFinite(state.opacity)) {
                document.documentElement.style.opacity = state.opacity / 100;
            }
            const serialized = JSON.stringify(state);
            if (serialized !== last) {
                last = serialized;
                latest = state;
                const teams = state.telemetry?.teams;
                riftNotice?.update(state.telemetry?.rift);
                midBossNotice?.update(bossNoticeEvent(state.telemetry), { teams, settings: state.settings });
                onState(state);
                if (typeof state.settings?.showDamageMeters === 'boolean') hits?.update(state);
                applyPlayerState(state.telemetry?.selected, themed);
                observeNames();
                decoratePlayers();
            }
            if (state.telemetry) document.documentElement.dataset.hudFrameAt = String(Date.now());
        }

        const failureGraceMs = 4000;

        function validState(state) {
            return state && typeof state === 'object' && !Array.isArray(state) &&
                Object.prototype.hasOwnProperty.call(state, 'telemetry');
        }

        function accept(state) {
            failedSince = null;
            deliver(state);
        }

        function unavailable() {
            // Keep the last real snapshot through transient transport failures.
            // Clear once after a sustained outage, keeping appearance settings.
            if (failedSince === null) failedSince = Date.now();
            if (Date.now() - failedSince >= failureGraceMs) {
                deliver({...latest, preview, telemetry: null, settings: latest?.settings ?? {}});
            }
        }

        function stopPolling() {
            polling = false;
            pollingGeneration += 1;
            clearTimeout(timer);
            timer = undefined;
        }

        function startPolling() {
            if (stopped || polling) return;
            polling = true;
            update(pollingGeneration);
        }

        async function update(generation) {
            let state;
            try {
                const response = await fetch(endpoint + '/state' + query, { signal: AbortSignal.timeout(2000) });
                if (!response.ok) throw new Error('HUD unavailable');
                const received = await response.json();
                if (!validState(received)) throw new Error('Invalid HUD state');
                state = received;
            } catch {
                // A failed transport is not a new match snapshot.
            }
            if (stopped || !polling || generation !== pollingGeneration) return;
            // Schedule first, so a rendering callback's exception does not
            // stop data collection or masquerade as a transport failure.
            timer = setTimeout(() => update(generation), state ? (preview ? 350 : 200) : 500);
            if (state) accept(state);
            else unavailable();
        }

        function connectStream() {
            if (stopped || stream) return;
            const connection = new EventSource(endpoint + '/events' + query);
            stream = connection;
            connection.addEventListener?.('heartbeat', () => {
                if (!stopped && stream === connection && document.documentElement.dataset.hudFrameAt) {
                    document.documentElement.dataset.hudFrameAt = String(Date.now());
                }
            });
            connection.onmessage = ({ data }) => {
                if (stopped || stream !== connection) return;
                let state;
                try {
                    state = JSON.parse(data);
                    if (!validState(state)) throw new Error('Invalid HUD state');
                } catch {
                    // A malformed message is not an explicit empty match.
                    streamFailed(connection);
                    return;
                }
                stopPolling();
                clearTimeout(retryTimer);
                retryTimer = undefined;
                accept(state);
            };
            connection.onerror = () => streamFailed(connection);
        }

        function streamFailed(connection) {
            if (stopped || stream !== connection) return;
            connection.close();
            stream = undefined;
            unavailable();
            startPolling();
            clearTimeout(retryTimer);
            retryTimer = setTimeout(connectStream, 5000);
        }

        if (!pollOnly && typeof EventSource === 'function') {
            connectStream();
        } else {
            startPolling();
        }
        return () => {
            stopped = true;
            stopPolling();
            clearTimeout(retryTimer);
            stream?.close();
            delete document.documentElement.dataset.hudFrameAt;
            hits?.remove();
            riftNotice?.remove();
            midBossNotice?.remove();
            nameObserver.disconnect();
        };
    },
});
