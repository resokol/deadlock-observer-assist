# HUD 0.4.20: tournament operation, readable overlays and durable history

**Goal:** make real-match inspection usable, preserve existing operator data, and support compact broadcast graphics.

- [ ] Separate interactive live telemetry inspector from mouse-transparent desktop overlay. Migrate exact stock presets without replacing local edits; allow independent stock copy.
- [ ] Import current roster into selected tournament, resolve stable identities, allow team and display nickname edits and bounded team logo persistence. Propagate existing Main/Slave state.
- [ ] Apply roster/selected-player/team name size, team colors and logo display; preserve raw identity and both HUD layouts.
- [ ] Rejuvenator claim notice ordered by capture, 10-second visibility, compact and nonrepeating; investment meters enlarged at far right of selected header; recent purchase notice above player header.
- [ ] Rename Alt+2 to tournament statistics. Make Alt+6 centered at 85% and compact in Fight Recap palette; browser backdrop blur with safe dim fallback when compositor cannot blur other windows.
- [ ] Persist HUD per-match backups using Stat Manager history schema plus raw latest meaningful match data, no invented winner and no stale live replay.
- [ ] Tests, package stock compatibility, signed Windows update, public download verification.

Non-goals: overwrite user-edited HUD archives; expose raw match databases to network; invent missing game telemetry; employ unsupported Windows game capture or input injection for blur.
