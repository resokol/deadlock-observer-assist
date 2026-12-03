# Simpler DSM, local corrections and encounter-only Patron HP

**Goal:** make DSM usable with six main sections, add prepared live JSON blocks, correct finished local stats without changing source archives, recover automatically after a spectator reconnect, and render Patron health only during a confirmed fight.

**Constraints:** explicit LAN read URLs self-contained; keep authorization in URL, result-write PIN only in Connection. No unrequested change to saved PINs or export token. No raw database manipulation by tools against user data. Back up migrations and edits, preserve immutable source and receipt history, do not overwrite local corrections on sync. Never fake an end or identity. Real source entity damage only, current match, selected camera, limited freshness, no guess. Shared Stock/EMD/OBS renderer, no passive Patron HP strip.

## Tasks
- Keep six top-level DSM sections in exact order Connection (overview included), Incoming, Players, Export, Manual JSON, Database. Database nested records/history/import/analytics; migration of prior saved selection; compact 710px and EN/RU tests.
- Export ready authenticated URLs for external graphics, no confusing standalone raw key, explicit rotation and backward-compatible settings. Test actual loopback URL and authorization.
- Manual JSON: tree of all incoming source and table blocks, expand to nested values, all seven known overlay templates or actual data, editable field key, add to object or array, duplicate/invalid blocked, prior published document unchanged until publish. Test actual Qt picker and data insert.
- Finished Gold and already acknowledged result local correction projection, backup and migration to v5, match/player statistics and derived exports/analytics reflect local edits; immutable raw source and receipt. Pending network results still protected; never resurrect edited/deleted source rows.
- Same ID reconnect keeps measured data and restarts configured sync, old/partial captures cannot regress verified results, process actual end flag/independent archive, retry unchanged Gold transient failure. Test disconnect, reconnect, final, source change and no duplicate.
- Patron damage tracking and red large encounter bar use the same verified selected-participant rule as MidBoss. Match/phase/side guards, same renderer both themes and OBS. Real replay proof and UI geometry tests.
- Run full independent suites, targeted Windows and verified signed public installers: HUD 0.4.42 and DSM 1.0.21.
