// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright 2026 125hz
// Madeira Converter Exception: see LICENSE-EXCEPTION.md

import UIKit
import BackgroundTasks
import UserNotifications
import AVFoundation

// Steam downloads keep going when Madeira leaves the foreground
// (docs/STEAM_LIBRARY.md, "Downloads in the background").
//
// iOS 26 and later: a BGContinuedProcessingTask, submitted when a download
// starts, lets Madeira keep running in the background for the whole queue; iOS
// shows its own progress UI for it (title, game, percentage, a cancel control),
// fed from the downloader's byte counts. Its identifier is
// "<bundle id>.download.queue", permitted by the `$(PRODUCT_BUNDLE_IDENTIFIER).download.*`
// entry of BGTaskSchedulerPermittedIdentifiers in Info.plist.
//
// Earlier iOS, or when iOS refuses the request (for example a re-signed bundle
// whose identifier no longer matches the permitted one): the usual short
// background grace period, then the download pauses cleanly (every finished
// chunk is journaled) and continues when Madeira is active again. A local
// notification says so, and reports a download that finished or failed while
// Madeira was in the background; the permission is asked for when the first
// download starts.
//
// `env.MADEIRA_BACKGROUND_DOWNLOADS = 0`: no continued-processing task (the
// grace period and the clean pause remain). `env.MADEIRA_DOWNLOAD_NOTIFICATIONS
// = 0`: no notifications and no permission request.
//
// Epic downloads use a second instance (source "Epic Games", identifier
// "<bundle id>.download.epic", the same permitted wildcard), attached with
// closures instead of a SteamOwnedLibrary, so each store's queue continues on its
// own. Ported from willfaust/Madeira#207 (iediot).
// Log tag: [bg-download] (counts and states only).
@MainActor final class SteamDownloadBackground {
    static let shared = SteamDownloadBackground()
    /// On iOS 26 and later, Steam downloads continue in the background as a continued-processing task that iOS shows with its progress. 0: only the short grace period, then a clean pause until Madeira is active again.
    static var continuedEnabled: Bool { SteamSignIn.flag("MADEIRA_BACKGROUND_DOWNLOADS", default: true) }
    /// Local notifications when a Steam download finishes, fails or pauses while Madeira is in the background (permission asked at the first download). 0: none, and no permission request.
    static var notificationsEnabled: Bool { SteamSignIn.flag("MADEIRA_DOWNLOAD_NOTIFICATIONS", default: true) }
    /// madeira-doge: off by default. A background-download request that iOS accepted but never started is cancelled and submitted again when the next download starts, instead of blocking every later request until Madeira restarts.
    static var resubmitEnabled: Bool { SteamSignIn.flag("MADEIRA_BG_DOWNLOAD_RESUBMIT", default: false) }

    /// Names the store in iOS's progress UI and in notifications.
    private let source: String
    /// The last part of the task identifier ("<bundle id>.download.<suffix>").
    private let suffix: String
    private var activeDownload: (() -> Bool)?
    private var pauseDownloads: (() -> Void)?
    private var resumeDownloads: (() -> Void)?

    init(source: String = "Steam", suffix: String = "queue") {
        self.source = source
        self.suffix = suffix
    }

    private var graceTask: UIBackgroundTaskIdentifier = .invalid
    private var continued: AnyObject?            // BGContinuedProcessingTask (iOS 26+)
    private var continuedPending = false
    private var pendingSince = Date.distantPast
    private var registered: String?
    private var observing = false
    private var askedNotifications = false
    private var logged = 0
    private var currentName = ""

    private func log(_ line: String) {
        guard logged < 48 else { return }
        logged += 1
        SteamLog.event("[bg-download] " + line)
    }

    private var isBackground: Bool { UIApplication.shared.applicationState != .active }

    /// The permitted "<bundle id>.download.*" identifier from Info.plist, made concrete.
    private var taskIdentifier: String? {
        let permitted = Bundle.main.object(forInfoDictionaryKey: "BGTaskSchedulerPermittedIdentifiers") as? [String] ?? []
        guard let wildcard = permitted.first(where: { $0.hasSuffix(".download.*") }) else { return nil }
        return String(wildcard.dropLast()) + suffix
    }

    /// Called once, when the library model starts.
    func attach(_ library: SteamOwnedLibrary) {
        attach(active: { [weak library] in library?.hasActiveDownload == true },
               pause: { [weak library] in library?.pauseForBackground() },
               resume: { [weak library] in library?.resumeAfterBackground(); library?.reconcileSession() })
    }

    /// Called once, by a download queue that is not SteamOwnedLibrary (Epic's).
    func attach(active: @escaping () -> Bool, pause: @escaping () -> Void, resume: @escaping () -> Void) {
        activeDownload = active
        pauseDownloads = pause
        resumeDownloads = resume
        guard !observing else { return }
        observing = true
        NotificationCenter.default.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.beginGrace() }
        }
        NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.endGrace()
                self?.resumeDownloads?()
            }
        }
    }

    /// A download became active (always a user action or its queue).
    func downloadStarted(appID: Int, name: String) {
        currentName = name
        DownloadKeepAlive.shared.hold(suffix)
        requestNotificationPermission()
        if #available(iOS 26.0, *), Self.continuedEnabled { submitContinued() }
        if #available(iOS 26.0, *), let task = continued as? BGContinuedProcessingTask {
            task.updateTitle("Downloading \(name)", subtitle: "\(source) download in Madeira")
        }
        if isBackground { beginGrace() }
    }

    func progress(_ progress: SteamDownloadProgress) {
        self.progress(doneBytes: progress.doneBytes, totalBytes: progress.totalBytes)
    }

    func progress(doneBytes: UInt64, totalBytes: UInt64) {
        if #available(iOS 26.0, *), let task = continued as? BGContinuedProcessingTask {
            let total = Int64(clamping: max(totalBytes, 1))
            if task.progress.totalUnitCount != total { task.progress.totalUnitCount = total }
            task.progress.completedUnitCount = Int64(clamping: min(doneBytes, totalBytes))
        }
    }

    enum Outcome { case completed, failed(String), paused }

    /// One download ended. `queueEmpty`: nothing else is waiting.
    func downloadEnded(appID: Int, name: String, outcome: Outcome, queueEmpty: Bool) {
        if isBackground {
            switch outcome {
            case .completed: notify("\(name) is ready to play", body: "The \(source) download finished.")
            case .failed(let reason): notify("\(name) download stopped", body: reason)
            case .paused: break
            }
        }
        guard queueEmpty else { return }
        DownloadKeepAlive.shared.release(suffix)
        finishContinued(success: { if case .completed = outcome { return true }; return false }())
        endGrace()
    }

    // MARK: iOS 26 continued processing

    @available(iOS 26.0, *)
    private func submitContinued() {
        // madeira-doge: a request submitted when Madeira became active again after
        // iOS expired the task was accepted but never ran (log of 2026-12-18), and
        // `continuedPending` then refused every later submit, leaving only the
        // short grace period. With the switch on, such a request is withdrawn.
        if continuedPending, continued == nil, Self.resubmitEnabled,
           Date().timeIntervalSince(pendingSince) >= 3, let stale = taskIdentifier {
            BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: stale)
            continuedPending = false
            log("continued-processing request never ran; submitting again")
        }
        guard continued == nil, !continuedPending, let identifier = taskIdentifier else { return }
        if registered != identifier {
            let ok = BGTaskScheduler.shared.register(forTaskWithIdentifier: identifier, using: .main) { [weak self] task in
                guard let task = task as? BGContinuedProcessingTask else { task.setTaskCompleted(success: false); return }
                MainActor.assumeIsolated { self?.attach(task) }
            }
            guard ok else { log("register refused id-suffix=\(suffix)"); return }
            registered = identifier
        }
        let request = BGContinuedProcessingTaskRequest(identifier: identifier, title: "Downloading \(currentName)",
                                                       subtitle: "\(source) download in Madeira")
        request.strategy = .fail
        do {
            try BGTaskScheduler.shared.submit(request)
            continuedPending = true
            pendingSince = Date()
            log("continued-processing submitted")
        } catch {
            log("continued-processing refused")
        }
    }

    @available(iOS 26.0, *)
    private func attach(_ task: BGContinuedProcessingTask) {
        continuedPending = false
        continued = task
        task.progress.totalUnitCount = 1
        task.expirationHandler = { [weak self] in
            DispatchQueue.main.async {
                // madeira-doge: the keep-alive audio keeps Madeira running, so the download goes on.
                if DownloadKeepAlive.shared.isPlaying {
                    self?.log("continued-processing expired; keep-alive audio is playing, downloads continue")
                    self?.finishContinued(success: false)
                    return
                }
                self?.log("continued-processing expired; pausing downloads")
                self?.pauseDownloads?()
                self?.notify("Download paused", body: "Open Madeira to continue downloading.")
                self?.finishContinued(success: false)
            }
        }
        log("continued-processing running")
        if activeDownload?() != true { finishContinued(success: true) }
    }

    private func finishContinued(success: Bool) {
        if #available(iOS 26.0, *), let task = continued as? BGContinuedProcessingTask {
            task.setTaskCompleted(success: success)
            log("continued-processing completed success=\(success ? 1 : 0)")
        }
        continued = nil
    }

    // MARK: Short grace period (all iOS versions)

    private func beginGrace() {
        guard graceTask == .invalid, continued == nil, activeDownload?() == true else { return }
        graceTask = UIApplication.shared.beginBackgroundTask(withName: "Madeira \(source) download") { [weak self] in
            MainActor.assumeIsolated {
                guard let self else { return }
                // Continued processing keeps the app running; only pause without it.
                if self.continued == nil, DownloadKeepAlive.shared.isPlaying {
                    self.log("background time over; keep-alive audio is playing, downloads continue")
                } else if self.continued == nil {
                    self.log("background time over; pausing downloads")
                    self.pauseDownloads?()
                    self.notify("Download paused", body: "Open Madeira to continue downloading.")
                }
                self.endGrace()
            }
        }
        log("background grace begun continued=\(continued == nil ? 0 : 1)")
    }

    private func endGrace() {
        guard graceTask != .invalid else { return }
        UIApplication.shared.endBackgroundTask(graceTask)
        graceTask = .invalid
    }

    // MARK: Notifications

    private func requestNotificationPermission() {
        guard !askedNotifications, Self.notificationsEnabled else { return }
        askedNotifications = true
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { granted, _ in
            DispatchQueue.main.async { SteamDownloadBackground.shared.log("notifications granted=\(granted ? 1 : 0)") }
        }
    }

    private func notify(_ title: String, body: String) {
        guard Self.notificationsEnabled else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "madeira.download.\(UUID().uuidString)",
                                                                     content: content, trigger: nil))
    }
}

// madeira-doge: `env.MADEIRA_BG_DOWNLOAD_AUDIO = 1` (off by default). iOS ended
// the continued-processing task after about 23 minutes of a locked download
// (log of 2026-12-18) and the download then waited for Madeira to be opened.
// With this on, Madeira plays a silent sound for as long as a download is
// active, which iOS treats as background audio (UIBackgroundModes "audio" in
// Info.plist) and so keeps the app running while locked; the two places that
// pause downloads when background time ends leave them running while it plays.
// It mixes with other apps' sound. The sound stops when the queue is empty or
// paused. The audio session is not deactivated here: a game session that starts
// next sets its own category and owns the session.
// Log tag: [bg-download] keep-alive ...
@MainActor final class DownloadKeepAlive {
    static let shared = DownloadKeepAlive()
    /// madeira-doge: off by default. While a Steam or Epic download is active Madeira plays a silent sound, so iOS keeps it running when the phone is locked and the download is not paused when its background time ends. Uses more battery. Untested on a device.
    static var enabled: Bool { SteamSignIn.flag("MADEIRA_BG_DOWNLOAD_AUDIO", default: false) }

    private var player: AVAudioPlayer?
    private var holders = Set<String>()
    private var observing = false
    private var logged = 0

    var isPlaying: Bool { player?.isPlaying == true }

    private func log(_ line: String) {
        guard logged < 32 else { return }
        logged += 1
        SteamLog.event("[bg-download] keep-alive " + line)
    }

    /// A download queue (Steam's or Epic's) has an active download.
    func hold(_ who: String) {
        guard Self.enabled else { return }
        holders.insert(who)
        observe()
        start(reason: "download")
    }

    /// That queue is empty or paused.
    func release(_ who: String) {
        guard holders.remove(who) != nil, holders.isEmpty else { return }
        if let current = player {
            current.stop()
            player = nil
            log("audio stopped")
        }
    }

    private func start(reason: String) {
        guard !holders.isEmpty, !isPlaying else { return }
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback, mode: .default, options: [.mixWithOthers])
            try session.setActive(true)
            let current: AVAudioPlayer
            if let existing = player {
                current = existing
            } else {
                current = try AVAudioPlayer(data: Self.silentWAV())
                current.numberOfLoops = -1
                current.volume = 0
                player = current
            }
            let ok = current.play()
            log("audio started ok=\(ok ? 1 : 0) reason=\(reason)")
        } catch {
            log("audio failed reason=\(reason)")
        }
    }

    /// A call or an alarm stops the sound; start it again afterwards, and when Madeira leaves the foreground.
    private func observe() {
        guard !observing else { return }
        observing = true
        NotificationCenter.default.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { note in
            let raw = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? NSNumber)?.uintValue ?? 0
            MainActor.assumeIsolated {
                if raw == AVAudioSession.InterruptionType.ended.rawValue { DownloadKeepAlive.shared.start(reason: "interruption-ended") }
            }
        }
        NotificationCenter.default.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { DownloadKeepAlive.shared.start(reason: "background") }
        }
    }

    /// One second of 16-bit mono silence at 8 kHz, as a WAV file in memory.
    private static func silentWAV() -> Data {
        let rate: UInt32 = 8000
        let dataSize: UInt32 = rate * 2
        var bytes: [UInt8] = []
        func u32(_ value: UInt32) { for shift in [0, 8, 16, 24] { bytes.append(UInt8((value >> UInt32(shift)) & 0xff)) } }
        func u16(_ value: UInt16) { bytes.append(UInt8(value & 0xff)); bytes.append(UInt8(value >> 8)) }
        bytes.append(contentsOf: Array("RIFF".utf8)); u32(36 + dataSize)
        bytes.append(contentsOf: Array("WAVEfmt ".utf8))
        u32(16); u16(1); u16(1); u32(rate); u32(rate * 2); u16(2); u16(16)
        bytes.append(contentsOf: Array("data".utf8)); u32(dataSize)
        bytes.append(contentsOf: [UInt8](repeating: 0, count: Int(dataSize)))
        return Data(bytes)
    }
}
