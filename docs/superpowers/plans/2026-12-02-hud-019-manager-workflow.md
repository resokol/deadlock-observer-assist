# Tournament operator workflow and compact graphics (0.4.19)

**Goal:** improve live HUD readability, operator controls, result exchange, language and updates without losing existing layouts or historical data.

**Architecture:** preserve Battle Report variants and update only exact stock archives; no writes to custom HUD packages. Use the existing authenticated LAN Main role as authoritative tournament result receiver, with separate explicit write permission, atomic receipts and durable DSM outbox. Preserve DSM 1.0.11 Qt/history implementation recovered from its original build patch (SHA-256 1c74b4da7b46caff2977849df4ea4d832924a8d06d622ae8f29929e0b295bda3). UI localization uses the recovered Russian/English catalog extended for current HUD features. Verified game-native spectator speed only; no unverified client smoothing command.

- [x] Compact investment, structures and prediction; test both layouts and browser sizes.
- [x] Preview live graphics URL without toggling overlay; prevent wheel edits while scrolling.
- [x] Persist native observer speed; test validated Steam startup command.
- [x] Use selected team names in the winner chooser.
- [x] Preserve DSM history and profile exports; send a confirmed match via token-paired Main, test duplicate receipts, context rejection and peer propagation.
- [x] Add language setting and translate first-party HUD and manager UI; verify switching and user data preservation.
- [x] Show update stages and signed-download progress in native tools and Constellation.
- [ ] Run integration and Windows distribution verification; publish only verified packages.
