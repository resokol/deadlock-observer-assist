# Stat Manager Qt, exports, history and languages

Approved direction: user selected Qt on 2026-11-30 after the six-point proposal, then added team win probability and Russian/English switching for HUD, Stat and POV managers. Their unfinished third addition will arrive later and does not block this work.

## Intent and constraints

Broadcast operators must select the data they need once and use the same result in the player preview, CSV file, copied CSV and vMix JSON. Preserve Panorama/SourceTV collection, existing RIO CSV templates, activation, updates and authenticated LAN access. Use Python 3.11+, PySide6 and SQLite from the standard library. Match the existing HUD Manager Qt components and light/dark themes. Work is based on `release/0.4.11-condebug` (`cc4e3a5`), because `main` predates Stat Manager.

## Approaches and decisions

The user chose Qt over retaining Tkinter with approximate styling. Reuse existing collection and table resolution rather than replace the decoder. SQLite stores locally observed matches; historical API import is outside this initial implementation. Preserve existing settings by migrating their JSON values. Use stable export identifiers and machine keys independently from UI language. Native source code for POV arrives from the pinned offline archive during staging, so localize through the supported staging patch.

## Export contract

Named profiles contain stable ID, display name, selected existing column keys, optional output aliases and layout (`players` or `single_row`). Both player-relative and arbitrary global JSON pointers are selectable. Preview exactly what is exported. `players` gives one row per player; `single_row` prefixes keys by stable team/slot and includes twelve slots, including absent slots. A global-only profile yields one row even without players. Missing values stay empty and actual zero stays zero. Global JSON, default vMix player table and custom profile endpoints are explained separately.

Serve authenticated `/api/v1/exports/<id>.json` and `.csv` using the existing LAN listener. Files, clipboard and URL profiles use the same renderer. CSV uses real csv quoting and Unicode. Existing template layout overrides selected fields explicitly. Profile edits propagate without restarting collection. Store profiles and layout in settings.

## UI

Qt shell matches HUD Manager header, rail, section buttons, responsive layout and theme tokens. Sections: connection/settings, players, incoming data, exports and history. Search spans translated field names, raw keys, JSON pointers and player names, with visible category and player filters and clear reset. Distinguish current match from API hero history and explain missing history. Column/profile editors expose order and aliases. LAN controls offer clearly described complete JSON, selected player table and custom JSON/CSV profile links. Keep source connection, export writer and UI work off each other's event loops.

## History

SQLite tables store matches, stable Steam account identities, nickname history and one player result per match/account. Store timestamps, season, hero, team, result, final/incomplete state, K/D/A, souls, hero/objective damage and healing. Repeated live updates upsert rather than count extra matches. Different accounts with the same nickname remain distinct; unknown identity is retained only within its match. Filter by inclusive calendar dates, season, player and hero; default summaries use final matches. Report count, wins, win rate, mean K/D/A, aggregate KDA `(sum K + sum A)/max(1,sum D)`, average/max damage and healing, objective damage and souls/minute where duration is known. Missing metrics are excluded from their averages. Show the source match of a maximum. Season is operator-assigned, not inferred from a changing calendar. Provide filtered JSON/CSV through ordinary profiles where practical.

Integration decision: standard normalized feeds do not always include a final/winner marker. Add explicit operator result confirmation, correction and undo in History; never infer a completed match from disconnection. Persist `result_source` so operator-entered outcomes are distinct from source outcomes. Version 2 migrates this column in place. Database freshness checks and writes share an immediate transaction across multiple connections.

## Win estimate

Provide complementary Amber/Sapphire percentages, method and availability status as selectable/exportable global data and in the UI. Prefer a validated upstream probability when present. Otherwise a transparent local souls-advantage estimate is explicitly labelled uncalibrated, never advertised as a trained model. Do not fabricate 50/50 for missing or stale data; expose unavailable. Final winner yields 100/0. Validate finite values and parse the project's k-formatted souls. A calibrated predictor requires a labelled historical dataset and is not implied by this first estimator.

## Languages

Persist Russian/English choice in each manager and apply it at runtime to static controls, menus, tooltips, placeholders, table headings, field descriptions, dynamic statuses, errors and dialogs. Do not translate player names, file paths, URLs, IDs or export machine keys. Preserve theme, selections, connection and unsaved inputs. Share a translation catalog and helpers across Qt apps and copy them into both companion stages.

## Verification

Reproduce the original missing `history/soulsPerMinute` CSV defect, then verify preview/file/clipboard/HTTP parity, both layouts, zero/missing and quoting, token enforcement, profile updates, database reopen/dedup/date boundaries/identity/missing metrics, prediction validity and language switch state preservation. Run existing Python tests and relevant POV staging tests. Inspect the Qt window in both themes/languages at supported desktop sizes. Windows executable installation cannot be tested on Linux; stage imports and release configuration must still pass.
