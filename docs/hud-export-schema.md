# HUD Manager data export — schema v1

HUD 0.4.101 adds kills, deaths and assists to the optional `records.kda` object in `tournament-analytics`. They belong to the same player and match as the numeric `value`, which remains (kills + assists) / max(1, deaths). The Alt+7 match record displays the original K/D/A. Its performance panel uses the existing mean `leaders.killParticipation`. No database migration or POV slot changes are required.

HUD 0.4.100 and Stat 1.0.92 also accept a late native trophy from the game's separate post-game page. Its own Match ID, full confirmed roster, unique exact name and any supplied hero ID must agree. The event only updates an existing final. It cannot change a winner, player counters or inventory. Both `mvp` exports use the whole row of the same selected player. An estimate can agree across both exports and still differ from the actual trophy. In the compact export, `matches[].winning_side` uses team numbers 1 and 2. `last_match.players[].side` and `mvp.side` use game sides 2 and 3.

The optional Alt+2 display value `history.confirmedStats.kdaShare` uses summed kills and assists divided by total K+D+A across confirmed games with complete counters. Zero actions yield a missing percentage. The header and `history.winRate` keep the fraction of games won. This changes neither the stored statistics nor the public match, POV or Sheets schemas.

HUD 0.4.99 and Stat 1.0.92 retain the optional integer `mvpRank` in the final player records inside `hud_game_finals.payload` and `hud_final_matches.payload`. The bound post-game board and coordinator metadata (`match_info.players[].mvp_rank`) can supply the award. Only a single Rank1 selects the official MVP. A missing or ambiguous award keeps the existing estimate until confirmation. Corrections apply to the same match and player. SQLite columns, the MVP dataset and Sheets columns stay unchanged.

For urn delivery, `actor` and `actorSide` identify the confirmed carrier at delivery. An observed pickup can supply `durationSeconds`. Late label corrections retain the event ID and time. The spectator target is independent of the delivery. Events after a verified match end are excluded.

HUD 0.4.98 adds optional fields to existing overlay payloads. Alt+2 teams may include winRate (fraction from confirmed tournament results). Alt+3 player.matchStatus is live, won, lost or unknown. A live result is never a loss. ultimate.sweepDegrees is the measured angle of the ability mask. A cooldown derived from its motion carries estimated=true and source=panoramaSweep. These presentation fields require no SQLite migration.

Alt+2 history.soulsSamples counts measured souls/minute samples alongside shotSamples.accuracy and shotSamples.headshotRate. Missing rates remain null. The Alt+3 live percentage uses (kills + assists) / (kills + deaths + assists) only in the display. Tournament winRate and stored match outcomes retain their original meaning. Stat can resume an unfinished map after a spectator cut when native-lifecycle-v2 proves a newer live frame with advancing game time. No table or binding changes are required.

The versioned export is a point-in-time copy of the data known **locally**
to HUD Manager; it is not a replay parser or a complete event log. It does
not ask the game, API, or other observer to fill missing values.

JSON documents have `schema: "deadlock-hud-export"`, `version: 1`, and one
of these kinds:

* `all`: `current` (the known live data, or null), `history` (every committed
  local match backup, with comparison rows and original saved snapshot),
  `tournaments` (confirmed tournament records and registered rosters), and
  `rows` (structured export rows).
* `overlay`: `overlay` (the same stable route name used by Alt+1–7),
  `match_id` (if known), `data` (the exact overlay data), and `rows`.
* `match-history`: one emergency JSON match backup, retaining the existing
  `match`, `players`, and `snapshot` comparison format.

CSV is UTF-8, with fixed English column names and one leading
`schema_version` field. The `scope` and `record_type` columns distinguish
different views of the same data. For tournament imports, use the authoritative
`roster` + `confirmed` scopes, not the calculated overlay views. For
comparison with another observer's match database use the `history` scope
and normalize account IDs; it includes incomplete observations. Do not count
the same match once for each exported view.

Confirmed match rows carry `match_id`, `tournament_id`; confirmed team and
player rows additionally carry `team_id` (registered UUID), and registered
players have `player_id` (registered UUID). `account_id` is the Steam
Account ID if actually known. For raw observations with no roster UUID,
`player_id` can be an account-based identity or, in persisted local history,
the database's match-scoped `unknown:…` identity. A blank identity must
not be joined by nickname alone. Use the composite IDs appropriate for the
scope; side and slot identify an observed coordinate, not a permanent team
or player. Rows may also carry `overlay`, `metric`, `value`, `sample_count`,
and other observed fields as appropriate to the record type.

Null or inapplicable values have empty CSV cells, not invented zeroes.
Original nested objects (items, loadouts, structures, and other telemetry)
are preserved in the `payload_json` column, which may contain an entire
snapshot, tournament, or overlay report. CSV textual cells that might be
interpreted as spreadsheet formulas have a leading apostrophe; use the
original value from the JSON payload for lossless import. Treat all export
values as data, not spreadsheet formulas.
