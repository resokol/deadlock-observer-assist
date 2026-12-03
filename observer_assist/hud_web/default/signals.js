export const ACTIVE_KEYS = ['Z', 'X', 'C', 'V'];

const AMMO_GAP_MS = 750;
const INFINITE_CONFIRM_MS = 1500;

export function createAmmoReading() {
    let camera;
    let lastSample;
    let finite;
    let finiteAt;
    let infiniteSince;
    return (selected, identity, at) => {
        if (!selected?.player || camera !== identity || at < lastSample) {
            finite = finiteAt = infiniteSince = undefined;
        }
        if (at - lastSample > AMMO_GAP_MS) infiniteSince = undefined;
        camera = identity;
        lastSample = at;
        if (!selected?.player) return null;

        const { ammo, maxAmmo, ammoInfinite } = selected;
        if (Number.isSafeInteger(ammo) && ammo >= 0) {
            finite = { ammo, maxAmmo };
            finiteAt = at;
            infiniteSince = undefined;
            return finite;
        }
        if (ammoInfinite === true) {
            if (infiniteSince === undefined) {
                infiniteSince = at;
                if (at - finiteAt > AMMO_GAP_MS) finite = undefined;
            }
            if (at - infiniteSince >= INFINITE_CONFIRM_MS) return { infinite: true };
            return finite ?? null;
        }
        infiniteSince = undefined;
        return finite && at - finiteAt <= AMMO_GAP_MS ? finite : null;
    };
}

export function splitInventory(slots) {
    const active = Array(ACTIVE_KEYS.length).fill(null);
    const passive = [];
    for (const item of slots) {
        if (!item) continue;
        const key = String(item.key ?? '').trim().toUpperCase();
        const index = Math.max(ACTIVE_KEYS.indexOf(key), ['Я', 'Ч', 'С', 'М'].indexOf(key));
        if (index >= 0 && !active[index]) active[index] = { ...item, key: ACTIVE_KEYS[index] };
        else passive.push(item);
    }
    return { active, passive };
}

export function meter(value, maximum) {
    if (!Number.isFinite(value) || !Number.isFinite(maximum) || maximum <= 0) return null;
    value = Math.max(0, Math.min(value, maximum));
    return { value, percent: 100 * value / maximum };
}

export function lowHealth(player) {
    const health = meter(player?.hp, player?.maxHp) ?? meter(player?.hpPercent, 100);
    if (health) return health.percent > 0 && health.percent <= 25;
    return typeof player?.lowHp === 'boolean' ? player.lowHp : null;
}

function defeated(player, observed) {
    return Number(observed?.respawn ?? player?.respawn) > 0 ||
        (observed?.hp ?? observed?.hpPercent ?? player?.hp ?? player?.hpPercent) === 0;
}

export function activeKillStreak(player, observed) {
    const count = observed?.killStreak ?? player?.killStreak;
    return Number.isInteger(count) && count >= 3 && !defeated(player, observed) ? count : null;
}

export function heroPortraitState(player, observed) {
    if (defeated(player, observed)) return 'normal';
    if (lowHealth(observed) ?? lowHealth(player)) return 'critical';
    return activeKillStreak(player, observed) ? 'gloat' : 'normal';
}

export function englishItemName(item, names, catalog) {
    const label = String(item.name ?? '').normalize('NFKC').trim().toLowerCase();
    const itemNames = names?.itemNames;
    for (const key of [item.itemId, item.id, catalog?.abilityNames?.[label], names?.itemAliases?.[label]]) {
        const name = key == null ? null : itemNames?.[key];
        if (typeof name === 'string' && name) return name;
    }
    return 'Unknown item';
}

export function seriesScore(settings) {
    const { bestOf, leftWins, rightWins } = settings.series ?? {};
    if (!Number.isInteger(bestOf) || bestOf < 1 || bestOf > 9) return null;
    const wins = [leftWins, rightWins];
    const validScore = wins.every(win => Number.isInteger(win) && win >= 0 && win <= Math.floor(bestOf / 2) + 1) &&
        leftWins + rightWins <= bestOf;
    return { bestOf, wins: validScore ? wins : null };
}

export function recentEvents(events, now) {
    if (!Array.isArray(events)) return [];
    return events.filter(event => event && ['kill', 'urnPickup', 'urnDelivery', 'midBossKilled', 'rejuvenatorClaimed'].includes(event.kind) &&
        typeof event.id === 'string' && event.id && Number.isFinite(event.at) && event.at > 0 &&
        now - event.at < 12000).sort((left, right) => right.at - left.at).slice(0, 4);
}

const playerName = value => typeof value === 'string' ? value.replace(/<[^>]*>/g, '').trim() : '';

export function eventParticipant(teams, value, side) {
    const name = playerName(value);
    if (!name) return null;
    const knownSide = side === 2 || side === 3 ? side : null;
    const matches = teams.filter(team => knownSide === null || team.side === knownSide).flatMap(team =>
        (team.players ?? []).filter(player => playerName(player.name) === name).map(player => ({ player, side: team.side })));
    if (matches.length !== 1) return { name, side: knownSide };
    const match = matches[0];
    return { ...match, name: match.player.displayName || name };
}

export function recentPurchases(history) {
    if (!Array.isArray(history)) return [];
    return history.filter(item => item && (typeof item.name === 'string' && item.name.trim() ||
        Number.isSafeInteger(item.itemId) && item.itemId > 0) &&
        Number.isFinite(item.gameSeconds) && item.gameSeconds >= 0)
        .sort((left, right) => left.gameSeconds - right.gameSeconds).slice(-6);
}

export function recentPlayerPurchases(selected, rosterPlayer) {
    if (!selected?.player) return [];
    const reported = recentPurchases(selected.purchaseHistory);
    const roster = rosterPlayer?.name === selected.player ? rosterPlayer.purchaseHistory : null;
    return (reported.length ? reported : recentPurchases(roster)).slice(-4).reverse();
}

export function purchaseOrder(slots, history = [], aliases, seen = new Set()) {
    const identity = item => {
        const name = String(item.name ?? '').normalize('NFKC').trim().toLowerCase();
        const id = Number(item.itemId ?? item.id ?? aliases?.[name]);
        return Number.isSafeInteger(id) && id > 0 ? String(id) : name || item.icon || item.image;
    };
    const bought = new Map();
    for (const [index, item] of (history ?? []).entries()) {
        if (!item || !Number.isFinite(item.gameSeconds) || item.gameSeconds < 0) continue;
        const key = identity(item);
        const previous = bought.get(key);
        if (key && (!previous || item.gameSeconds >= previous.time)) bought.set(key, {time: item.gameSeconds, index});
    }
    const owned = slots.filter(Boolean).map(item => ({item, key: identity(item)}));
    const keys = new Set(owned.map(({key}) => key));
    for (const key of seen) if (!keys.has(key)) seen.delete(key);
    for (const key of keys) seen.add(key);
    const seenOrder = new Map([...seen].map((key, index) => [key, index]));
    owned.sort((left, right) => {
        const a = bought.get(left.key), b = bought.get(right.key);
        return (a?.time ?? -1) - (b?.time ?? -1) ||
            (a?.index ?? seenOrder.get(left.key)) - (b?.index ?? seenOrder.get(right.key));
    });
    return [...owned.map(({item}) => item), ...Array(slots.length - owned.length).fill(null)];
}

// Match identity comes from the actual roster, never a display nickname or
// an arbitrary first occurrence of an ambiguous name.
function accountKey(row) {
    const raw = row?._accountId ?? row?.accountId;
    return /^[0-9]+$/.test(String(raw ?? '')) && Number(raw) > 0 && Number(raw) <= 0xffffffff ? Number(raw) : null;
}
const normalizedName = value => String(value ?? '').normalize('NFC').trim();
export function selectedRosterMember(selected, teams = []) {
    if (!selected?.player) return null;
    let candidates = teams.flatMap(team => (team.players ?? []).map(player => ({side:team.side,player})));
    const account = accountKey(selected);
    if ([2,3].includes(selected.side ?? selected.team)) candidates = candidates.filter(row => row.side === (selected.side ?? selected.team));
    if (account !== null) candidates = candidates.filter(row => accountKey(row.player) === account);
    else {
        candidates = candidates.filter(row => normalizedName(row.player.name) === normalizedName(selected.player));
        if (Number.isSafeInteger(selected.heroId) && selected.heroId > 0) {
            // Prefer a matching confirmed hero; a lone same-side player with
            // a missing hero field is still a valid match during feed gaps.
            const byHero = candidates.filter(row => row.player.heroId === selected.heroId);
            if (byHero.length || candidates.length !== 1 || Number.isSafeInteger(candidates[0].player.heroId))
                candidates = byHero;
        }
    }
    return candidates.length === 1 ? candidates[0] : null;
}

const clockSeconds = text => {
    const match = /^(\d{1,4}):([0-5]\d)$/.exec(text ?? '');
    return match ? Number(match[1])*60+Number(match[2]) : null;
};
const validEventId = value => ['number','string'].includes(typeof value) && String(value).length > 0 && String(value).length <= 128;

// The game provider's wall timestamp determines age. Cache a local deadline
// for each real claim so unchanged data, reconnects or replay pauses cannot
// keep the notice open indefinitely (including on a clock-skewed LAN PC).
export function createClaimWindow() {
    let match, boss, clock;
    const deadlines = new Map();
    return (telemetry, now = Date.now()) => {
        const rows = (telemetry?.midBoss?.claims ?? []).filter(row => row && validEventId(row.id) && [2,3].includes(row.side));
        const seconds = clockSeconds(telemetry?.gameClock);
        const nextMatch = telemetry?.matchId;
        const nextBoss = telemetry?.midBoss?.id;
        const rewind = nextMatch === match && seconds !== null && clock !== null && clock !== undefined && seconds < clock;
        if (nextMatch !== match || nextBoss !== boss) deadlines.clear();
        match = nextMatch;
        boss = nextBoss;
        clock = seconds;
        if (rewind) {
            deadlines.clear();
            for (const row of rows) deadlines.set(row.id,-Infinity);
            return [];
        }
        const sampledAt = telemetry?.sampledAt;
        const reference = Number.isFinite(sampledAt) && sampledAt > 0
            ? (Math.abs(sampledAt - now) <= 30000 ? Math.max(now,sampledAt) : sampledAt)
            : now;
        for (const row of rows) {
            if (!deadlines.has(row.id)) {
                const age = reference - row.at;
                deadlines.set(row.id, Number.isFinite(row.at) && row.at > 0 && age >= -500 && age < 10000
                    ? now + 10000 - Math.max(0,age) : -Infinity);
            }
        }
        return rows.some(row => now < deadlines.get(row.id)) ? rows : [];
    };
}

// A newly confirmed purchase may arrive several seconds behind the native
// spectator feed. Show it for four seconds from detection, while rejecting
// old histories, camera-switch replays, and repeated frames.
export function createPurchaseNotice() {
    let match, clock, identity, started = false;
    const seen = new Set();
    const valid = row => row && validEventId(row.id) &&
        (typeof row.name === 'string' && row.name.trim() || Number.isSafeInteger(row.itemId) && row.itemId > 0);
    return (telemetry, now = Date.now()) => {
        if (!telemetry) { identity = undefined; return null; }
        const selected = telemetry.selected;
        const observed = selectedRosterMember(selected, telemetry.teams);
        const nextIdentity = selected?.player ? JSON.stringify(Number.isSafeInteger(telemetry.selection)
            ? ['camera', telemetry.selection, normalizedName(selected.player)]
            : [accountKey(selected) ?? accountKey(observed?.player), observed?.side ?? selected.side, normalizedName(selected.player)]) : undefined;
        const nextMatch = telemetry.matchId;
        const seconds = clockSeconds(telemetry.gameClock);
        const newMatch = started && nextMatch !== match;
        const rewind = started && !newMatch && seconds !== null && clock !== null && seconds < clock;
        if (newMatch) seen.clear();
        const switched = started && nextIdentity !== identity;
        const seed = !started || newMatch || switched || rewind;
        started = true;
        match = nextMatch; clock = seconds; identity = nextIdentity;
        const allRows = (telemetry.teams ?? []).flatMap(t => (t.players ?? []).flatMap(p => p.purchaseHistory ?? []));
        const rows = [...(observed?.player.purchaseHistory ?? []), ...(selected?.purchaseHistory ?? []),
            selected?.itemPurchase].filter(valid);
        const fresh = rows.filter(row => !seen.has(String(row.id))).filter(row => {
            if (seconds !== null && Number.isFinite(row.gameSeconds))
                return row.gameSeconds >= 0 && seconds >= row.gameSeconds && seconds - row.gameSeconds <= 7;
            const reference = Number.isFinite(telemetry.sampledAt) && telemetry.sampledAt > 0 ? telemetry.sampledAt : now;
            return Number.isFinite(row.at) && reference - row.at >= 0 && reference - row.at < 4000;
        }).sort((a,b) => (a.gameSeconds ?? a.at ?? 0) - (b.gameSeconds ?? b.at ?? 0));
        for (const row of [...allRows.filter(valid), ...rows]) seen.add(String(row.id));
        // Explicit current-purchase packets are allowed on initial attach
        // only if genuinely recent; histories cannot fire on attach/switch.
        const explicit = selected?.itemPurchase;
        const initial = seed && !newMatch && !switched && !rewind && valid(explicit) &&
            fresh.some(row => String(row.id) === String(explicit.id));
        return nextIdentity && (!seed || initial) ? fresh.at(-1) ?? null : null;
    };
}

// A missing label during a partial native frame is not a measured zero.
// Preserve the last measurement only within the same observed entity/clock.
export function createObservedReading(valid = value => Number.isFinite(value) && value >= 0) {
    let previousIdentity, previousSeconds, previousValue;
    return (value, identity, seconds) => {
        if (identity == null || identity !== previousIdentity ||
            Number.isFinite(seconds) && Number.isFinite(previousSeconds) && seconds < previousSeconds) previousValue = undefined;
        previousIdentity = identity;
        previousSeconds = seconds;
        if (identity != null && valid(value)) previousValue = value;
        return previousValue;
    };
}

export function riftWarningState(rift, settings = {}) {
    if (settings.showObjectives === false || settings.showRiftTimer === false && settings.showRiftNotice !== true) return null;
    if (!['warning','spawned'].includes(rift?.phase)) return null;
    const seconds = Number.isFinite(rift.secondsUntil) && rift.secondsUntil >= 0 ? Math.ceil(rift.secondsUntil) : undefined;
    if (rift.phase === 'warning' && seconds > 15) return null;
    return {phase: rift.phase, seconds: rift.phase === 'warning' ? seconds : undefined,
        estimated: rift.estimated === true, location: rift.location};
}
