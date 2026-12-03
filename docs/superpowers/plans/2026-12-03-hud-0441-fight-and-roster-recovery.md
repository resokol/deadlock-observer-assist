# Battle Report parity, engagement-only boss HP, roster recovery and fight recap

**Goal:** Both built-in themes share features without changing their distinct artwork. Old pending results must never block a new roster. Mid-boss HP is shown only for a verified participant in current boss combat. Fight recap uses readable outer team labels and a richer, chronological event list.

**Constraints:** Only legitimate, measured spectator/SourceTV data. Never infer an attacker from proximity, a boss HP decrease alone, or unconfirmed identity. Reset engagement by match, seek, camera and expiry, obey pause. Preserve all historical team assignments and pending snapshots/receipts; exact-account historical membership permits recovering old matches after transfers. No silent discard or data overwrite. Preserve user-customized stock packages; stock/EMD visual distinction and shared render paths, no blur, no scroll at supported broadcast resolutions.

## Tasks
- Reproduce new-match import blocked by previous unresolved result; make old match recoverable independently, preserving historical membership, audit and network request idempotency. Test transfers, pending, stale, known conflict, network and historical results.
- Verify actual boss-combat evidence; wire explicit engagement signal to same-match selected hero and current HP. Test shown only during eligible interaction, hidden if stale/ambiguous/end/seek/camera change. Render large red bar in shared Battle Report/EMD safe center area; keep native spawn notices/other objective indicators intact.
- Improve Fight Recap team headings and logo sizes, readable time/actor/target/reward and confirmed assists; preserve order and exact data. Test both profiles at 720p/1080p and actual browser/OBS.
- Audit all previous common HUD features and overlays in both built-in themes. Upgrade only verified stock files; custom assets preserved. Ensure old installations get current styling without reset.
- Main observer connection and DSM result-write codes: exactly six cryptographically random digits, distinct, preserve leading zeros, persisted until explicit rotation. User explicitly approved one-time conversion of old long Main codes; clients re-pair once. Bound failed LAN authentication, retain constant-time comparison and unrelated strong export tokens. Test migration/restart/rotation, code scopes, rate limiter and both client apps.
- Run targeted and full regression, Windows installs & verified signed channels, publish HUD 0.4.41 and DSM 1.0.20 for the paired credential update.
