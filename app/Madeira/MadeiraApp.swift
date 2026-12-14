import Foundation
import SwiftUI

@main
struct MadeiraApp: App {
    init() {
        // Opt-in iPhone pointer experiments (PhonePointer.m, upstream #461): before any scene exists.
        madeira_phone_pointer_setup()
        // madeira-bcd: the Metal Performance HUD's performance insights (the
        // notes that stack up left of its panel: shader compiles, similar render
        // passes, blit encoders) cover the game. Off unless madeira.cfg says
        // env.MTL_HUD_INSIGHTS_ENABLED = 1, which is exported later and wins.
        setenv("MTL_HUD_INSIGHTS_ENABLED", "0", 0)
        // ml1172: read the screen on the main thread; library entries, whose
        // default Resolution comes from it, are also made on other threads.
        _ = ResolutionChoices.screen
        // A sign-in an installer left goes into the Keychain before anything else runs
        // (SigningRefresh.swift, upstream #264).
        SigningAccountStore.takeIn()
        // madeira-doge (2026-12-05; FINAL FANTASY VII REBIRTH): the call the port of
        // ProfileUnification never had. Steam Cloud put the saves under users\mythic while the
        // game read users\mobile. Once per prefix, before Wine starts (SteamCloud.swift).
        ProfileUnification.run()
        // madeira-doge: Social Club layout 2's address hold, before anything can land there.
        StikJITHelper.takeLayout2HoldEarly()
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .modifier(ClaimGamepadEvents())
                .onAppear {
                    ExternalDrives.shared.mountAll()
                    GamepadInput.shared.start()
                    HardwareInput.shared.start()
                    JITNetworkShortcut.shared.restoreLeftover()   // also starts its network path monitor
                }
                // madeira://jit-network/... (the Madeira JIT shortcut returning, JITNetwork.swift),
                // else madeira://play?exe=... (Home Screen shortcuts, SavesAndShortcuts.swift).
                .onOpenURL { url in if !JITNetworkShortcut.shared.handle(url) { ShortcutRouter.shared.handle(url) } }
        }
    }
}
