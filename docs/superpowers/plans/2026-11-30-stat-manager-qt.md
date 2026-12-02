# Stat Manager Qt Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Ship Qt Stat Manager with unified custom exports, SQLite player history, team win estimates, and RU/EN in all three managers.

**Architecture:** Preserve collection and existing LAN server. Share a pure export renderer between writer and UI, a standalone history repository, and a translation catalog. Qt owns only presentation and event delivery.

**Tech Stack:** Python 3.11+, PySide6, sqlite3, pytest.

**Spec:** docs/superpowers/specs/2026-11-30-stat-manager-qt-design.md

## Global Constraints

- Match HUD Manager themes and native Qt navigation; migrate existing settings.
- Preserve RIO CSV templates, collection, activation, updates and token enforcement.
- Missing data stays missing; zero stays zero; unknown identities never merge by nickname.
- UI language never changes machine keys, URLs, paths or user-entered content.
- No publishing or shared-branch push; the working branch is `work`, based on cc4e3a5.

## Review Focus

- Delayed hero history and profile changes must update CSV even when base player stats do not change.
- Global-only profiles must work before player data arrives; single-row slots must remain stable.
- Closing/reconnecting must stop old workers and prevent stale results entering the new session.
- Database queries must separate incomplete matches and exclude unknown numeric metrics.
- Language switches must preserve combo selection semantics and unsaved user text.

### Task 1: Unified export engine

Files: new `stat_manager/export_profiles.py`, edit `stat_manager/stat_manager.py`, `stat_manager/network_export.py`, `observer_assist/match_stats.py`; tests `tests/test_export_profiles.py`.

Interfaces: `ExportProfile(identifier, name, columns=None, layout='players', aliases=None)` with `to_dict()`/`from_dict()`; `render_export(snapshots, profile, player_data, match_id, ordinary_rows)` returns `(headers, rows)`; `csv_text(headers, rows)`; `profile_rows(...)` JSON dictionaries. `run(args)` optionally consumes `args.profile_provider` callable and selected column settings; no Qt dependency. `start_export(..., profiles_snapshot=...)` callable returns `{id: (headers, rows)}` for custom JSON/CSV URLs. Profile IDs are validated against path injection.

- [x] Write and run failing tests for history column CSV, profile change without base-data change, global-only profile, stable twelve-slot layout, Unicode/quoting and authenticated URLs.
- [x] Implement renderer and collector/writer integration. Preserve default and template paths.
- [x] Run new tests plus existing Stat Manager and LAN tests; report exact results.

### Task 2: History database

Files: new `stat_manager/history.py`, `tests/test_stat_history.py`.

Interfaces: `HistoryStore(path)`, `record_match(snapshot, *, season='', observed_at=None)`, `summary(*, start=None, end=None, season=None, account_id=None, hero_id=None, include_incomplete=False)` returns list of player summary dicts; `matches(...)` filtered match dictionaries; `close()`. `record_match` accepts match snapshot teams/players plus accountId/_accountId and returns count saved. ISO date filters inclusive by user calendar date. Store observed timestamp and optional actual start independently. Summary dictionary has stable English keys, per-field counts and max-match IDs.

Integration addition: `set_result(match_id, *, winning_side=None, final=True)` supports reversible operator confirmation when the feed omits a final marker. `matches()` includes `result_source` and the History UI exposes correction and undo. Schema version 2 migrates without losing records.

- [x] Write/run failing tests for durable reopen, repeated updates, same-nickname accounts, unidentified players, date/season/finality filters, averages excluding missing and records pointing to matches.
- [x] Implement transactional schema/migrations and repository; use one connection per calling thread or safe serialized operations.
- [x] Run repository tests and existing Stat Manager tests; report results.

### Task 3: Win probability estimate

Files: new `stat_manager/win_probability.py`, tests `tests/test_win_probability.py`.

Interfaces: `win_probability(snapshot)` returns `{'status', 'method', 'amber', 'sapphire'}` with percentage numbers or null; upstream validated probabilities preferred, otherwise local souls heuristic explicitly method `souls_heuristic_uncalibrated`; stale/waiting/incomplete inputs unavailable, final winner 100/0.

- [x] Write/run failing tests for missing/stale input, symmetry, finite bounds, k-number souls, validated upstream and final winner.
- [x] Implement and test pure estimator; document heuristic formula and its limitations.

### Task 4: Qt Stat Manager

Files: replace `stat_manager/stat_manager_ui.py`, new focused Qt helper modules as needed; update `release/windows/stage_companion.py`; tests `tests/test_stat_manager_qt.py`.

Interfaces: `StatManagerWindow(settings_path=None, *, start_workers=True)` QWidget suitable for offscreen tests; retain `main()` module entry point. JSON settings migration. Use Tasks 1–3 APIs. Maintain a thread-safe immutable export profile snapshot; UI event queue never reads Qt widgets from workers. Add `sources['prediction']` so probability fields appear in normal catalog and export. Persist history automatically from received match snapshots enriched with account identities from POV/raw source, preserving match IDs. History UI exposes date range/season/hero/player, table and filtered export.

- [x] Write/run failing offscreen smoke and behavioral tests for Qt startup, columns/copy/file parity, profile controls, categories/search, history filters and safe session shutdown.
- [x] Build HUD-styled shell, five sections, editor dialogs, worker collection, updates/activation using existing Qt helpers, history and win estimates.
- [x] Stage all required shared Qt modules for DSM; ensure no Tkinter entry point remains.
- [x] Run Qt tests and Stat Manager/release tests, capture screenshots in light/dark.

### Task 5: RU/EN across managers

Files: shared `observer_assist/i18n.py` and Qt helper/catalog modules; HUD UI entry points; Stat Qt UI; new `release/windows/pov_language.py` staging patch and staging updates; tests `tests/test_i18n.py`.

Interfaces: pure `tr(text, language='ru', **values)` backed by catalog; persistent UI language selector and retranslation support for static and dynamic text. Use existing Qt widgets, preserve every user entry/selection and machine identifiers. POV uses supported patch of pinned source, no external download required for core tests.

- [x] Write/run failing tests for catalog coverage, dynamic statuses, RU/EN round trips, preservation of nicknames/paths/settings and staged shared files.
- [x] Add selectors and translate UI/dialogs including dynamic errors. Patch POV staging and test synthetic source fixtures plus pinned-source tests if archive available.
- [x] Run affected suites and inspect Stat/HUD in English and Russian.

### Task 6: Integration and review

Files: `stat_manager/README.md`, this plan, implementation ledger and any integration fixes.

- [x] Run full Python suite and relevant Node/POV tests; fix regressions with focused reproductions.
- [x] Review complete diff against spec, with an independent reviewer; address correctness findings.
- [x] Document formats, links, history semantics, prediction limitations and language selection; record verification and Windows-only limits.
