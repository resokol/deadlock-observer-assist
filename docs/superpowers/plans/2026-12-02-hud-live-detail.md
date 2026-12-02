# Live match HUD detail implementation plan

**Goal:** Improve operator detail graphics and restore game-specific live visual signals.

**Constraints:** Spectator-only data; no invented game telemetry; previous signed update channel and custom HUD files preserved. Forecast explicitly heuristic, not calibrated. Alt+1 uses current-match souls/min and hero damage/min, Alt+6 uses full-screen layout.

- [ ] Current-match rates and once-per-second bounded forecast based on available verified team economy, alive and building information.
- [ ] Tier palette and Alt+6 all-player inventory, upgrades and investments with unknown values clearly marked.
- [ ] Rejuvenator per claim/side/player, native crosshair and verified objective/map telemetry. Do not fabricate individual sphere identity or buildings if unavailable.
- [ ] Mid-boss deadline interpolation within one clock tick, correct on replay seek and pause; center objective panel and investment indicators; update only known stock archive files.
- [ ] Verify browser and unit tests, native telemetry pack and original signed Windows update.
