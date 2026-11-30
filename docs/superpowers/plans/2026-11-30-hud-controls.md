# HUD controls and display fixes

**Goal:** Implement the user's six requested improvements for the current HUD and Battle Report, including independent switches for every block (specifically BO and rift time).

**Approach:** Keep the current Qt manager and HTML HUD. Add reusable help, numeric/grouped package settings, independent visibility controls, and a match-clock deadline for the mid-boss countdown. Preserve existing package settings and support old telemetry without the new deadline.

- [x] Add always-accessible Russian setup help in the manager; verify open/reopen/close behavior.
- [x] Fix the sampler deadline and propagate `midBossRespawnAt` through Python to the HUD. Check pause, asynchronous labels, replay seek, and faster clock frames between roster packets.
- [x] Reproduce long-name layout in a real browser engine; keep player text inside its panel and add a single 50–150% font scale for every top roster name. Long event names were expanding their grid/flex containers; verified containment at 1280, 1920, and 2560 pixels.
- [x] Support number fields and grouped settings, preserve old saved settings on preset update, and add independent switches for all visible blocks, including BO, mid-boss timer, rift timer, player statistics, inventory, abilities, events, and custom plates. Battle Report 1.8.0 has 48 settings.
- [x] Verify Rejuvenator split rewards against the October 30, 2026 change: three crystals can be split between teams; credits belong to teams rather than necessarily to individual collectors.
- [ ] Run Python/JavaScript verification, prepare an updated Battle Report ZIP and Windows manager, rebuild sampler VPK resources, verify update signatures, and publish using the existing HUD key/channel. Keep signing keys separate and remove only this run's intermediate build files.

**Proof:** Real Qt WebEngine layout and visibility checks at 1280×720, 1920×1080, and 2560×1440, package migration tests, countdown VM tests, help tests, and packaged Windows configuration checks. Do not alter live game configuration or close the user's applications during implementation.

Python suite: 303 passed, exit 0 (including nine isolated browser cases). JavaScript suite: 44 passed. Explicit deferred deletion of test-owned Qt libraries prevents teardown heap corruption in the settings round-trip test. Browser view checks run in a separate process to isolate WebEngine profiles from widget tests.
