// Interpolate at most one game-clock tick, never run a second wall-clock timer indefinitely.
export function secondsOf(value) {
    const match = /^(\d{1,4}):([0-5]\d)$/.exec(value ?? '');
    return match ? Number(match[1]) * 60 + Number(match[2]) : null;
}
// Preserve the full game countdown in telemetry; only the on-air graphic
// appears in the final minute. Zero is the spawn state, not another timer.
export function visibleBossCountdown(value) {
    const seconds = secondsOf(value);
    return seconds !== null && seconds > 0 && seconds <= 60 ? value : null;
}
export class BossClock {
    observe(telemetry, now = performance.now()) {
        if (telemetry?.matchEnded === true) {
            this.deadline = this.current = this.lastRemaining = this.fallback = null;
            return;
        }
        const current = secondsOf(telemetry?.gameClock);
        const raw = secondsOf(telemetry?.midBossTimer);
        const provided = telemetry && Object.hasOwn(telemetry, 'midBossRespawnAt');
        const deadline = provided ? telemetry.midBossRespawnAt : current !== null && raw !== null ? current + raw : null;
        if (!Number.isFinite(deadline) || current === null || deadline <= current) {
            this.deadline = this.current = this.lastRemaining = null;
            this.fallback = !provided && current === null && raw !== null ? telemetry.midBossTimer : null;
            return;
        }
        this.fallback = null;
        if (deadline !== this.deadline || this.current == null || current < this.current || current - this.current > 3) {
            this.anchor = now;
            this.lastRemaining = null;
        } else if (current !== this.current) {
            // Maintain the previous one-second phase, allowing only modest drift correction.
            this.anchor = Math.min(now, Math.max(now - 250, this.anchor + (current - this.current) * 1000));
        }
        this.current = current;
        this.deadline = deadline;
        this.lastSample = now;
        this.paused = telemetry?.paused === true;
        if (this.paused) this.anchor = now;
    }
    text(now = performance.now()) {
        if (this.deadline == null || this.current == null) return this.fallback ?? null;
        const fresh = now - this.lastSample < 650;
        const advance = this.paused || !fresh ? 0 : Math.max(0, Math.min(1, (now - this.anchor) / 1000));
        const computed = Math.ceil(this.deadline - this.current - advance);
        const left = this.lastRemaining == null ? computed : Math.min(this.lastRemaining, computed);
        this.lastRemaining = left;
        return left > 0 ? Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0') : null;
    }
}
