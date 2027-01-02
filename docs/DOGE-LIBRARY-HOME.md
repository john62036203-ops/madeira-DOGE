# DOGE Library home adaptation

Presentation-only adaptation of the current upstream Madeira library design (willfaust/Madeira, main tree b6e8b50c1fa02d2568c237bb21c46f05633e8ab4, LibraryHome.swift / NewLook.swift; design credited to LiamTheAppDev and upstream contributors). DOGE's #973 remains the base; no FEX, Wine, DXMT, bundle identifier, save format or profile changes.

- Library: last played artwork banner, Play and Game page, quick navigation, Jump back in, pinned games (long press), Recently added, existing library sections and controller behavior.
- Stores: existing Steam and Epic sections, sign-in, install and game sheets; Steam specials retained inside Stores.
- Downloads: existing Steam and Epic progress/state; tap a row for the existing pause/resume/cancel controls.
- Settings: existing sections and controls, plus games and download counts and New Library look toggle.
- Search: games, owned titles and shortcuts to Settings and Steam specials searches.
- Classic fallback: Settings > Appearance > New Library look off or env.MADEIRA_LIBRARY_HOME = 0. Older developer/BCD interfaces unchanged.

This is an adaptation for the older DOGE engine, not a wholesale merge of the much newer upstream store, controller, or game-page libraries. Upstream-only stores, controller focus engine, sidebar gestures and revised game configuration model are not imported here. Existing per-game detail and config editors remain intact.

Device smoke checks after successful IPA build: same signed app identity; Library opens with the original entries; last-played banner and Play invoke existing launch profile; Game page shows existing CFG editor; Steam/Epic downloads and sign-in open; Search routes to correct page; turn New Library look off/on and check old library; no changed games or saves. A successful build alone does not verify the iPhone UI or game FPS.

