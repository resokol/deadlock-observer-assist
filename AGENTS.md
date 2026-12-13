# Project instructions

Before editing HUD, POV or Stat, consult [the function atlas](docs/function-atlas.md). Reuse the existing data path and keep affected entries and regression checks current.

## Live Deadlock telemetry — mandatory source priority
- **Panorama is the primary source for live HUD, spectator camera, match lifecycle, and events.** Process native frames/events immediately; never block or delay them waiting for SourceTV.
- SourceTV is supplementary only: use it for fields not available from Panorama and validate exact Match ID, player identity and game-clock freshness. Do not overwrite fresh native observations with delayed relay data, invent missing measurements, or reuse previous-match events.
- Preserve native camera controls and manual operator authority. Automatic camera control is opt-in, spectator-only, and must suspend on missing/stale data, pause, menu, unconfirmed switching or a failed Main/Slave connection (except the uniquely Main-designated standby, which takes over after loss and returns to Slave on a healthy Main heartbeat). Main/Slave coordination uses the existing authenticated local LAN sync; no remote arbitrary game commands.
- Keep both HUD designs and OBS consumers consistent; no background blur. Preserve saved tournament results and explicit operator edits.



## Workstation project storage policy (owner decision, 2026-12-05)

This owner decision supersedes all earlier local storage-location instructions for these four projects.

Applies to CastLink, DeadlockHUD, DeadlockPOV and DeadlockSTAT on this PC.
Canonical project roots: D:\CastLink, D:\DeadlockHUD, D:\DeadlockPOV, D:\DeadlockSTAT.
Store all project source, worktrees, artifacts, tests, logs, downloads, scratch files, and project-specific caches under the corresponding project root. Do not create new project directories in C:\Temp, C:\tmp, C:\, or the root of D:\. D:\GitHub legacy paths are compatibility junctions, not destinations for new scattered project folders.

- Reuse the primary source repository or one existing worktree. The three Deadlock products share source where practical; do not clone or duplicate dependencies for every release.
- Use one shared build environment per project, one Work directory, and a Temp directory. Set TEMP and TMP to the project's Temp directory for each build/agent process; set tool-specific caches on D:. Do not change global Windows TEMP for unrelated apps.
- Keep current work, one verified previous stable rollback package where necessary, unique unpushed commits and patches, essential configuration/credentials (private), databases, user assets, and small release manifests/test summaries. Reuse shared dependency stores.
- After every task/release, remove disposable builds, transport chunks, duplicate archives, temporary profiles, logs that are not needed for diagnosis, and disposable QA WSL/VM instances when verified unused. Do not keep full per-version workspaces. Prefer remote Git history and published release assets for reproducible outputs.
- Verify remote ancestry and uncommitted/untracked/ignored user data before deleting a repository. Never delete active work, live runtime data, the only backup, unique source, private historical archives that cannot be reproduced, or registered VM/WSL data without verifying purpose and inactivity. Preserve compatibility links while existing scripts require them.
- No automatic hourly console cleanup tasks. Use explicit cleanup at the end of builds; if background housekeeping is ever needed, require a genuinely windowless launcher and test it.
- Before a large download/build, check free space. If it would leave less than 20 GiB on C: or 100 GiB on D:, stop and clean reproducible project artifacts first. Do not fill the user's computer with duplicate build data.

## Build workstation entry points (2026-12-09)

- On DESKTOP-J85GSE8, use D:\DeadlockHUD\Work\shared-source as the shared Deadlock source checkout and D:\CastLink\Source as the CastLink checkout. Reuse existing verified tooling and do not create per-version clones. If a checkout contains unique work, preserve it rather than resetting it.
- Before downloading or running any build command (including manually assembled PowerShell commands), resolve the working, output, cache, and transport destinations. A bare D:\DL-* or project directory outside the canonical roots is forbidden even for a one-off release.
- Write published installers into the corresponding project's Releases directory, retain current and one known rollback package, and remove generated staging directories after validation. Keep test evidence and unique local commits/patches, not duplicate source checkouts.
- A task is not complete until a root-directory check confirms that it created no new real project folders in D:\ or C:\. Do not add recurring cleanup jobs, delete unrelated files, or remove compatibility junctions without checking their consumers.

## Owner-approved scope only (owner decision, 2026-12-09)

- Do not independently add, restore, enable, redesign or change any feature, native game element, overlay, control, default, setting, integration or behavior outside the owner's explicitly agreed request.
- If an extra change seems useful or necessary, describe the exact proposed change, reason and affected surfaces to the owner and wait for explicit approval BEFORE implementing it. Silence, a prior broad redesign request, or an existing test is not approval for a new behavior.
- Bug fixes must restore the requested existing behavior without unrelated changes. Preserve both HUDs, all other features and settings. Do not make speculative improvements or silently revert owner decisions.
- Before release, review the full diff against the approved scope; test both HUDs and relevant operator screens, and disclose anything that could not be verified. Do not release unapproved changes.

## Compatibility across HUD Manager, POV Manager and Stat Manager (owner decision, 2026-12-10)

- For every change in any of the three programs or their mods, trace the affected data or behavior from its producer through packaging, configuration and transport to every consumer. Include standalone Panorama VPKs, JSON-only mode and LAN endpoints when they participate. Update all affected dependencies in the same task and preserve compatibility with the versions operators have installed. For a change confined to one program, record why its consumers are unaffected.
- When the shared match feed changes, run POV and Stat concurrently against one HUD Manager instance using the release artifacts or their actual readers. Exercise both supported launch paths: Deadlock through HUD Manager, and Deadlock through Mod Manager with the standalone VPK and HUD in JSON-only mode. Feed each consumer its normal LAN endpoint from the same match. Verify that POV receives the 12 players in camera-slot order, and that Stat accepts those same players for the same Match ID with the game clock and available statistics. Cover the case where only HUD knows the Match ID. Switch matches and verify both consumers discard the old roster.
- Before distributing a VPK, installer or channel update, record the versions and combinations tested, inputs, and results for each affected consumer. If a dependency breaks or the joint check is missing, keep the candidate out of the channel until corrected and verified. Coordinate the release order when multiple components need updating so installed consumers keep working throughout the rollout.

- HUD Manager owns tournaments, teams, players, rosters, logos and series scoring. Stat stores received data and exposes operator-selected JSON and Sheets exports. Keep every manual directory creation or roster import entry point in HUD Manager. Preserve existing Stat databases and bindings.
- A managed JSON-only game launch uses the telemetry-only VPK and stock graphics. Never create or mount the graphics pak88 in JSON-only mode. In HUD and JSON mode, apply the selected HUD and minimap options. An external Mod Manager launch uses its active data mod and console log. A full-mode session exposes its configured sampler under a unique resource name so a higher-priority DMM data mod can find it. Exercise both load orders. Validate both consumers and the return from one mode to the other.
