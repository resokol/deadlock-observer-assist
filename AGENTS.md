# Project instructions

## Live Deadlock telemetry — mandatory source priority
- **Panorama is the primary source for live HUD, spectator camera, match lifecycle, and events.** Process native frames/events immediately; never block or delay them waiting for SourceTV.
- SourceTV is supplementary only: use it for fields not available from Panorama and validate exact Match ID, player identity and game-clock freshness. Do not overwrite fresh native observations with delayed relay data, invent missing measurements, or reuse previous-match events.
- Preserve native camera controls and manual operator authority. Automatic camera control is opt-in, spectator-only, and must suspend on missing/stale data, pause, menu, unconfirmed switching or a failed Main/Slave connection (except the uniquely Main-designated standby, which takes over after loss and returns to Slave on a healthy Main heartbeat). Main/Slave coordination uses the existing authenticated local LAN sync; no remote arbitrary game commands.
- Keep both HUD designs and OBS consumers consistent; no background blur. Preserve saved tournament results and explicit operator edits.
