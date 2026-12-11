# Deadlock HUD Manager — broadcast desk

## Design direction

A dark, warm, restrained desktop workspace for a tournament producer working in a dim control room. Use the existing product's amber and sapphire team identities and warm off-white typography. LHM informs the task flow: a stable side navigation, searchable records, deliberate forms, and HUD selection. Use the DHM logo, the existing native application chrome, compact tables, full-height workspace and a distinctive broadcast strip for the game connection and mode.

## Visual system

- Ink-black olive canvas, subtle warm-neutral panels and separations instead of stacked decorative boxes.
- Amber for the selected workspace and primary actions; sapphire for the right team and useful live data states. Green/red communicate connection or error status only.
- Native Qt typography at a fixed scale, clear headings, text hierarchy and accessible contrast; resize the structure for small operator screens.
- Compact list rows with identity images, plain labels and explicit edit/import actions. Keep long forms scrollable with persistent action buttons.
- Distinctive team color blocks for the two opposing teams, and clear bracket connector labels. Empty states explain the next action.
- The top strip retains the work mode, current match identity, and launch action. Preferences, LAN sync and operational modules live in settings categories.

## Verification

Verify the actual Qt application in contextual demo state and at normal/narrow window sizes, both themes and Russian/English. Validate source-to-consumer transport and historical database compatibility before releasing.
