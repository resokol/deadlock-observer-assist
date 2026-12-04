# Tournament operator audit — 2026-12-04

This is a source-code audit, not a claim that all fields were observed in a live match.

## Live HUD source contract

| Field | Current primary source | Important limitation |
|---|---|---|
| Selected hero HP, regeneration, shields, abilities, cooldowns, inventory slots | Panorama frame via `console.log` | Native panels must be initialized; selection changes are explicitly guarded. |
| Score, player names, K/D/A, souls, respawn, team structures | Panorama roster | Roster sampling is separate (750 ms); KDA may be supplemented by clock-aligned SourceTV. |
| Objective HP fill | Panorama visible objective bars in the fast frame | Exact numeric objective HP and combat engagement can be supplemented by SourceTV; the live percentage is preferred. |
| Mid-boss timer, pause, native kill/feed, minimap | Panorama | SourceTV can supplement missing events only with appropriate match and clock evidence. |
| Floating numerical player damage, accumulated player damage, healing, objective damage | SourceTV where native values are unavailable | The currently sampled stock damage-impact panel has a critical label and health layers, not numerical damage labels. Do not infer a player's damage from someone else's lost HP. |
| Official completed match statistics | Official exact Match ID metadata in DSM | Terminal metadata can appear after the end of a game. Missing statistics must not be turned into zero. |

Panorama is the source; `-condebug` is the game's console-log recording option. HUD Manager already launches Deadlock with this flag, writes structured sampler messages, and follows the local log. The 25 ms native sampling interval and 20 ms log poll interval are configured intervals, not measured end-to-end maximum latency. SourceTV is decoded asynchronously and is never required before publication of an available native frame.

## Tournament operator workflow

- Create/select a tournament and enter its stage (free text; suggested stages include Qualification, Main stage, Quarterfinal, Semifinal, Final).
- Add Match IDs in groups at the appropriate stage. Persist the tournament and stage for each new ID before starting/continuing final collection. A late result and a restart must not move an existing ID into another stage.
- Matches are keyed by Match ID; players by Steam account identity, and each match has an independent Amber/Sapphire → tournament-team mapping.
- A HUD operator can swap the two teams while retaining their BO score. A genuinely different pair resets the previous pair's score. Manual score correction remains available.
- Export a daily summary or export accumulated HUD history for the selected tournament/stage; review unassigned teams instead of guessing.
- A distinct automatic series record (series ID, exact participating teams, BO rule, ordered match IDs, series winner) is not yet implemented in DSM. Repeated encounters between the same teams must not be inferred to belong to one series.

Before a tournament broadcast, rehearse the exact live setup and confirm captured fields on the actual PCs. Verify both team identities and final names before publishing ranked statistics, especially where Steam IDs are unavailable.
