# Objective signals, live feed and roster transfer plan

**Goal:** improve live spectator HUD readability and objective information, and allow legitimate mid-tournament roster transfers without invalidating results.

**Architecture:** Use actual observed game UI signals and legitimate existing SourceTV data; no invented objective values. Shared HUD renderer serves both the game spectator and OBS. A registered player remains the same stable person through a confirmed change of current team; completed match sides remain immutable. The DSM importer must accept the new verified history shape rather than dropping data.

## Constraints

- Mid boss HP and live bridge buffs/remaining duration are shown only when measured; absent/ambiguous identity or readings must remain unknown rather than estimated. Spawn notices use confirmed game transitions, not guessed fixed timers. Do not change approved tower layout or victory prediction.
- Kill and objective events surface at earliest confirmed observation, preserve event chronology, no double entries or cross-match stale events. Report measured internal transport latency separately from game/API delay.
- Right-aligned EMD killfeed with connected color-coded participants, full nicks, assist and reward data only when available; visually distinct design, no full-frame blur or backdrop.
- Health bar shows current genuine HP and short-lived recent damage segment with reset on camera/identity/respawn; remove duplicate HP-adjacent stamina only, preserve the native ammo-adjacent information.
- Transfers require explicit confirmation plus verified exact account and both target teams; preserve old matches, aliases, player IDs and outcomes. Repeat import idempotent; reject ambiguous identity. DSM merge supports forward history while rejecting unrelated or conflicting changes; validate stale input and rollback.
- Ship current stock HUD updates without overwriting custom packages; EMD/stock share rendering. Windows + actual Chromium proof; signed independent channels for affected products.

## Tasks

1. Native objective data + render: inspect documented game panels/stock assets, implement only confirmed readable values, test actual update/hide/reset and spawn notices with simulated source; verify bridge data limits explicitly.
2. Native event path and timing: trace sampling, forwarding, SourceTV and rendering. Reproduce delayed source handling, remove unnecessary deferral, retain deduplication and stable time order. Test kills + map events end-to-end and transport resilience.
3. Feed paint: use existing renderer, test long names and supported resolutions, assist/reward presence/absence, right alignment and original palette, no theme regression.
4. Selected HP: test recent damage, heal/respawn, max HP changes, camera switches and no duplicate stamina. Preserve original layout and existing packages with exact stock digest migration.
5. Transfer: validate history chain and exact ID, require operator plan/confirmation, preserve existing match team assignments, adapt DSM sync/analytics, test import with archived/disparate teams and duplicate/stale/branch/conflict cases.
6. Integrate source, run full tests and Windows builders, publish only verified releases.
