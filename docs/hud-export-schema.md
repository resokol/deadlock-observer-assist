# HUD Manager data export — schema v1

HUD 0.4.98 adds optional fields to existing overlay payloads. Alt+2 teams may include winRate (fraction from confirmed tournament results). Alt+3 player.matchStatus is live, won, lost or unknown. A live result is never a loss. ultimate.sweepDegrees is the measured angle of the ability mask. A cooldown derived from its motion carries estimated=true and source=panoramaSweep. These presentation fields require no SQLite migration.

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
