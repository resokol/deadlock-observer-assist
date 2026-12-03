# Broadcast readability and fades implementation plan

> **For agentic workers:** use superpowers:subagent-driven-development or superpowers:executing-plans, with red/green regression checks per component.

**Goal:** Improve on-air legibility in Gold without changing established EMD branding, tower layout, telemetry or update trust.

**Architecture:** Existing graphics routes and HUD packages remain the single source for browser, game and OBS capture. Keep each presentation change independent of identity persistence and animation; durations travel through the existing telemetry endpoints. Native objective identity must be grounded in an actual gameplay signal and asset, not inferred from an arbitrary visual.

**Tech stack:** Python / PySide6, Qt Chromium, HTML CSS JS, Panorama stock resources, SQLite tournament history.

## Global constraints

- No full-screen background, blur, dimming, or scrolling. At conventional 720p,1080p and ultrawide sizes all twelve players and their available loadout/skill upgrade slots must fit.
- Large clear icons prioritized over decorative spacing. Preserve all confirmed values and never invent unavailable stats.
- Alt+1 design remains the reference for Alt+2 team color separators. Preserve EMD palette and exact tower design.
- Kill feed actor badges and event labels expand to content; preserve long names and urn delivery duration, stable time order.
- Exact player identity for per-player settings, default 100%; no history or account identity mutation.
- Fade configuration shared and persisted; no browser reload on toggle; first visible frame already populated; rapid toggles do not show stale graphics.
- Release only after renderer, persistence, package and Windows verification. Stat Manager unchanged.

## Tasks

1. **Alt+6 and Alt+2:** change `observer_assist/hud_web/overview.css/js` and `hero-stats.css` and tests in `tests/browser_cases/observer_overlay_cases.py`. Reproduce max-loadout and team separator cases, verify horizontal rows, readable icon sizes, no overflow or cropping, A/B EMD geometry and actual screenshots.
2. **Alt+7:** `tournament-analytics.css/js/html`, `tests/browser_cases/tournament_analytics_cases.py`. Enlarge team marks, hero portraits and item tiles without losing fields, support summary/carousel. Check all icons and max rows fit in actual renderer.
3. **Killfeed and urn:** stock HUD package and embedded mirrors, relevant panorama and tests. Assert content-sized badges/full nick and delivery text, no ellipsis at supported viewports, preserve chronological behavior. Check actual game assets and active carry state; only render verified icon/state.
4. **Individual nickname sizing:** tournament roster store/UI and live telemetry enrichment, stock HUD/mirrors. Red/green exact ID, default, valid bounds, aliases, persistence and render checks in both themes.
5. **Fades:** shared observer graphics host, HUD purchase panel, global setting in existing UI and server. Red/green prepared-reveal, fade-out hold content, reversible rapid toggles, zero-duration mode, server propagation; verify actual browser and window capture. Preserve transparent pixels outside panels.
6. **Integrate:** check stock package asset mirrors, git diff, run Node and Python suites plus relevant real browser cases. Build verified Windows candidate Gold 0.4.37, verify update signature with previous Gold 0.4.36 trust, publish and verify public installer.
