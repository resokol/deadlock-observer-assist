# Tournament and observer synchronization implementation plan

**Goal:** Keep operator graphics out of reserved HUD areas, provide purchases on a shortcut, and count only explicitly recorded tournament matches with a selected Main distributing shared state to Slaves.

**Architecture:** Existing local telemetry and overlay routes remain the data source. A local SQLite tournament store owns rosters, match results and derived histories. The observer confirms final results; no unscoped public career or lane analytics are used by the manager. LAN synchronization is opt-in, read-only on Slave, and does not replace local observer camera or settings.

**Constraints:** Preserve existing UI style, signed update channel, local user settings and independent camera. No public data requests for tournament statistics. Save one result per match ID per tournament; no fabricated statistics when data is missing. Main binds an explicitly chosen private address and requires pairing token.

- [ ] Overlay geometry and Alt+5 purchase history: regression tests, responsive reserved regions, existing hotkeys retained.
- [ ] Tournament store: persistent separated rosters and results, duplicate and unknown-player rejection, aggregate current hero and lane histories.
- [ ] Tournament tab: create/activate tournament, teams, players (optional Steam account ID), select two teams, confirm match ID/result and capture live snapshot. Display count and data source; empty history without tournament.
- [ ] Main/Slave: independent LAN transport, explicit role and pair, Main snapshot tournament + series; Slave applies remote read-only state without overwriting local DB; disconnect restores local tournament/series.
- [ ] Integration tests and Windows verification before any release; test no tournament, no live ID, duplicate ID, same nick on different teams, disconnected Slave, reserved keys and different aspect ratios.
