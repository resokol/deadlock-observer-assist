# DSM export catalog 1.0.45

Normal workflow: Export → Data → choose a dataset, then the tournament, phase/date or match source. The same dataset can be saved locally or copied as a stable authenticated LAN URL. CSV and JSON are alternate serializations, not separate datasets.

| Data | Grain and unique fields | Scope |
|---|---|---|
| Live players | One player per current frame, separate K/D/A, economy, damage, healing | Current selected source or fixed HUD slot |
| Final match players | One row per player and match, gameplay totals, optional accuracy/streak data | Current broadcast, fixed HUD slot or exact Match ID; preserves existing URLs |
| Final match teams | One row per side, team totals, result | Same match scope |
| Tournament matches | One row per Match ID, date, phase, sides, winner, duration; no player rows | Fixed tournament, all / stage / date |
| Tournament players | One row per stable identity, match/result counts, totals, averages, win rate, DPS, KDA×100; no raw matches | Same scope |
| Tournament teams | One row per stable team ID, game wins/losses, team totals and averages | Same scope |
| Tournament heroes | One row per hero ID, picks, wins, averages | Same scope |
| Tournament records | Best observed result per metric, reference to player and Match ID; shortest/longest game | Same scope |
| Tournament series | One row per explicitly confirmed series, including technical wins, stable sides and score | All / stage only (tech wins have no game timestamp) |
| HUD history | Validated HUD-specific schema, including team/player registrations and confirmed matches for Alt+2/3/7; no CSV | All / stage / date, optional qualified teams only |
| Day archive | One local JSON package: match facts and each individual player result once, plus the separate derived tables and unmatched Match IDs | Selected tournament + local game start date |

Counts and averages in new tabular feeds are integer-rounded for graphic workstations. IDs remain strings where required for exact precision. KDA ratio is encoded as `kda_x100` (e.g. 235 = 2.35), win rate is integer percent. Missing observations are blank in tabular feeds, null in raw player rows of an archive; they are not converted to zero. Team totals use observed complete side samples. The stable headings do not change as more data arrives. Game win rates exclude technical wins, visible in the series feed. Final match feeds retain their established schemas.

## Legacy endpoints audit

Do not delete or silently change working workstation URL contracts:
- `/api/v1/stats/all` and JSON pointers; /api/v1/stats also returns the current match: raw sources and derived preview table, diagnostically useful but overlapping.
- `/api/v1/broadcast/players`: fixed live player table; equivalent to the default player profile when its columns match.
- `/api/v1/exports/<profile>.json|csv`: customizable views, may intentionally overlap.
- `tournament-...-broadcast`, `season-...`, `match-...-final`: old mixed schemas repeat data in rankings, aggregate and match-detail rows; preserved for compatibility but not offered in the normal data selector.
- `tournament-...-players|teams|matches`: legacy narrower tables without fixed stage/date scopes.
- `match-current-final-players|teams`, `id-...-final-players|teams`, `hud-...-final-players|teams`, `hud-...-live-players`: compact feeds; retained.
- `dsm-overlay-...`: existing HUD-specific feed. It isn't an ordinary graphics table.
- Manual JSON URLs: user-defined documents; existing definitions remain untouched.
- Old daily HUD-compatible snapshot still supported by the codec; the new day archive is a normal operator report, not a HUD import. To import into HUD, select HUD History instead.

The main data catalog uses distinct row grains and purpose-built schemas. The advanced export tools are for customization, CSV overlays, old links and raw diagnostics; they are not recommended as duplicate standard feeds.
