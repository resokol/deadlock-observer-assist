function participant(controller) {
    if (controller?.class.name !== 'CCitadelPlayerController') return null;
    const team = controller.getField('m_iTeamNum');
    const name = controller.getField('m_iszPlayerName');
    const heroId = controller.getField('m_PlayerDataGlobal.m_nHeroID');
    if (![2, 3].includes(team) || typeof name !== 'string' || !name.trim() || !(heroId > 0)) return null;
    return { team, name, heroId };
}

function participantAt(demo, index) {
    if (!Number.isInteger(index) || index <= 0) return null;
    const entity = demo.getEntity(index);
    if (entity?.class.name === 'CCitadelPlayerController') return participant(entity);
    if (entity?.class.name !== 'CCitadelPlayerPawn') return null;
    const handle = entity.getField('m_hController');
    return Number.isInteger(handle) ? participant(demo.getEntityByHandle(handle)) : null;
}

// Periodic roster samples remain once per game second, while a confirmed
// kill is forwarded with the first complete demo packet that contains it.
export class SnapshotGate {
    #next = 0;
    #urgent = false;
    #last = -Infinity;
    wants(tick) { return tick > 0 && (this.#urgent || tick >= this.#next); }
    urgent() { this.#urgent = true; }
    // Every verified hit schedules a trailing snapshot, even if it happens
    // during the rate limit. Retain the 4 Hz combat budget for full rosters.
    combat(tick,tps) {
        this.#next = Math.min(this.#next, Math.max(tick,this.#last+Math.ceil(tps/4)));
    }
    sent(tick, tps) {
        this.#last = tick;
        this.#next = tick + tps;
        this.#urgent = false;
    }
}

export class MatchEvents {
    #purchases = new Map();
    #kills = [];
    firstBlood = null;
    #lastTick;
    #ordinal = 0;

    constructor(matchId) {
        this.matchId = matchId;
    }

    record(demo, tick, gameSeconds, kind, data) {
        if (!Number.isSafeInteger(tick) || tick < 0 || !Number.isFinite(gameSeconds)) return false;
        if (tick !== this.#lastTick) {
            this.#lastTick = tick;
            this.#ordinal = 0;
        }
        const id = `${this.matchId}:${kind}:${tick}:${this.#ordinal++}`;
        gameSeconds = Math.max(0, gameSeconds);
        if (kind === 'purchase') {
            const { purchaserPlayerSlot, abilityId: itemId, change } = data;
            if (change !== 0 || !Number.isInteger(purchaserPlayerSlot) || purchaserPlayerSlot < 0 ||
                !Number.isInteger(itemId) || itemId <= 0 || itemId > 0xffffffff) return false;
            // Network player slots are zero-based controller indices, unlike lobby slots.
            const controller = demo.getEntity(purchaserPlayerSlot + 1);
            if (!participant(controller)) return false;
            const history = this.#purchases.get(controller.handle) ?? [];
            history.push({ id, itemId, gameSeconds });
            if (history.length > 96) history.shift();
            this.#purchases.set(controller.handle, history);
            return true;
        } else if (kind === 'kill') {
            const victim = participantAt(demo, data.entindexVictim);
            if (!victim) return false;
            const killer = participantAt(demo, data.entindexScorer) ?? participantAt(demo, data.entindexAttacker);
            const assistIndices = data.entindexAssisters;
            const assists = (assistIndices ?? []).map(index => participantAt(demo, index)).filter(Boolean);
            const assistsComplete = Array.isArray(assistIndices) && assists.length === assistIndices.length;
            const firstBlood = data.firstBlood === true;
            const souls = data.killfeedGold;
            if (firstBlood && killer && !this.firstBlood)
                this.firstBlood = {name:killer.name, side:killer.team, gameSeconds};
            this.#kills.push({
                id, kind, gameSeconds, killer, victim, assists, assistsComplete,
                ...(firstBlood && { firstBlood }),
                ...(Number.isSafeInteger(souls) && souls > 0 && { souls }),
            });
            if (this.#kills.length > 32) this.#kills.shift();
            return true;
        }
        return false;
    }

    purchasesFor(controller) {
        return this.#purchases.get(controller.handle) ?? [];
    }

    get kills() {
        return this.#kills;
    }
}


// Use the replicated match clock. Demo ticks are not elapsed match time after
// pauses or a late spectator join. Older recordings only have the start time.
export function matchClockSeconds(rules, tick, tickRate) {
    if (!Number.isFinite(tickRate) || tickRate <= 0 || !Number.isSafeInteger(tick)) return null;
    const updated = rules.getField('m_pGameRules.m_nMatchClockUpdateTick');
    const elapsed = rules.getField('m_pGameRules.m_flMatchClockAtLastUpdate');
    if (Number.isSafeInteger(updated) && updated > 0 && tick >= updated &&
        Number.isFinite(elapsed) && elapsed >= 0) {
        const paused = rules.getField('m_pGameRules.m_bServerPaused');
        return elapsed + (paused ? 0 : (tick - updated) / tickRate);
    }
    const start = rules.getField('m_pGameRules.m_flGameStartTime');
    const totalPaused = rules.getField('m_pGameRules.m_nTotalPausedTicks') ?? 0;
    const pauseStart = rules.getField('m_pGameRules.m_nPauseStartTick');
    const currentPause = rules.getField('m_pGameRules.m_bServerPaused') &&
        Number.isInteger(pauseStart) && pauseStart > 0 ? Math.max(0, tick - pauseStart) : 0;
    return Number.isFinite(start) && start > 0 ? (tick - totalPaused - currentPause) / tickRate - start : null;
}
