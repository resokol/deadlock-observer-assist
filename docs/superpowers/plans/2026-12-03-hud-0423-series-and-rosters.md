# HUD 0.4.23 Gold — series, roster and logo update

- Reproduce selected-player soul counters missing when joining existing matches; fix the responsible native/relay layer and keep reliable same-context readings. Never fabricate unsecured souls.
- Render a segmented BO bar beneath each team plate, N segments for BON, wins in the team's palette; inner-facing logo placement and responsive widened team name. Preserve custom themes/settings. Migrate only exact known stock Battle Report archives to 1.13.0.
- Archive removed teams and players from active tournament rosters with explicit confirmation, keep historical identities and results. Preserve earlier saved data and don't silently re-add removed entities.
- Accept and store normalized 512×512 logo PNGs with safe size limits; allow bounded Main/Slave payloads and keep confirmed Gold sync compact. Bump DSM to 1.0.14 for schema/validator compatibility.
- Focused real Qt/Chromium and native tests, full local regression, Windows packaging and signed public update verification.
- Suppress the native rift-opening toast only when the active desktop stock HUD supplies its warning. Match the stock GenericAnnouncement title against the game's exact localization token, leave other announcements and map markers intact. Requires managed game relaunch.
