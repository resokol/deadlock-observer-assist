# Database management, roster recovery and spectator menu Implementation Plan

**Goal:** let an operator repair competition database records and changing lineups without losing finalized match statistics, while restoring native spectator navigation and visible throne HP.

**Architecture:** keep SQLite edits transactional and back up before destructive operator actions. Reconcile only verified identities in Gold synchronization; preserve unlinked anonymous observations separately and surface conflicts for explicit resolution. Keep raw final snapshots independent of roster assignment. Use legitimate read-only native spectator/SourceTV measurements, with official game menu available and one shared HUD renderer.

**Tech Stack:** Python/SQLite/PySide6, Panorama JavaScript, SourceTV, shared web HUD and Windows installers.

## Global constraints

- No editing actual user data during development. Explicit confirmation for destructive operations, backups with recoverable files, no arbitrary SQL UI.
- Never join a player by nickname alone or silently replace a previously confirmed identity/roster/history. Preserve past match teams; new roster changes apply to future/current assignments.
- Unresolved identity cannot block recording final snapshot independently. Missing measurements remain missing.
- No guessed throne HP; both actual sides, current/max or measured percent where available, hidden when unavailable. Preserve tower layout and common OBS/desktop renderer.
- Native Escape opens the actual game menu; no changes to unrelated keyboard shortcuts, no intrusive input hooks.

## Tasks

1. `stat_manager/hud_import.py`: reproduce anonymous local result conflict, preserve source observations and allow confirmed Gold from changing roster; verify idempotence, conflicts and no duplicate participants. `tests/test_hud_import.py` and targeted regression.
2. Database storage mutations: explicit backup, edit/delete transactional, relationship validation and sync ownership; tests with temporary SQLite, no real data. Provide UI-facing structured API.
3. DSM Qt management page: searchable record list, precise target selection, editable allowed fields and contextual confirmation before deletion. Integrate with navigation and refresh remaining screens. Qt tests for edit and cancel/delete.
4. HUD final capture and roster recovery: identify blocked final/pending paths; preserve raw final even if registration incomplete; correct roster via exact Steam identities and retry pending results without changing earlier matches. Test failed save, new roster, retry, duplicates.
5. Native spectator Escape: reproduce hidden stock pause/menu problem in selective HUD; preserve official menu and quit/settings controls on repeated activation. Native test.
6. Throne HP: verify data sources; wire real health with match/source checks, render both sides without resizing or cover-up. Test absent/destroyed/stale and OBS/desktop parity.
7. Verify changed modules, full independent suites, migration and Windows candidate signatures; update product versions (HUD 0.4.40, DSM 1.0.19) and release only verified installers to existing channels.
