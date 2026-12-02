# HUD 0.4.22 and Stat Manager 1.0.13 Integration Plan
> Use systematic debugging and focused regression tests; verify on Windows before publishing.
**Goal:** adjustable HUD tournament carousel and a durable Gold data workflow in Stat Manager with a clearer operator UI.
**Architecture:** keep the existing Qt application and SQLite history; independently validate/preview/import versioned HUD exports, preserve stable identities and old settings, expose selected confirmed tournament data over explicit authenticated LAN. Retain existing result outbox and network profiles. Use current dark/light theme foundations with clear task-oriented navigation and a dedicated tournament analytics page.
**Constraints:** no fake metrics or inferred winner, never join accounts by nickname, reimport idempotently; conflict report and confirmation, no silent deletion or overwrite of existing match results. Old CSV/JSON and current source modes continue working; no arbitrary private archive exposure via LAN. Native minimap issue investigate prior code and documented game behavior, do not bypass protected game APIs.

- [ ] HUD carousel: 3–60 seconds, default 6, QSettings persistence, live change via analytics SSE, optional URL override. Test UI restart and real Chromium.
- [ ] Import model: parse Gold JSON and CSV, validate scope/IDs/payload size, preview, atomic merge into HistoryStore with stable source mapping, confirmed matches and raw data preserved, duplicate/conflict handling.
- [ ] Sync: fetch Gold active confirmed tournament with existing authenticated HUD link, tolerate old HUD; same import path, no duplicate records.
- [ ] Stat UI: reorganize existing sections, add tournaments/analytics and import flow, status and browse filters; preserve controls/settings/exports and RU/EN; use actual Qt render tests.
- [ ] Full tests, native Windows builds for HUD and DSM, verify previous release signatures and public updater downloads.
