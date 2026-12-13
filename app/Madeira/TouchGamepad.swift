import Foundation
import SwiftUI
import UIKit
import CoreMotion

// MARK: - Pure touch state (also compiled by the host regression test)
struct GamepadSample: Equatable, Sendable {
    var buttons: UInt16 = 0
    var lt: UInt8 = 0, rt: UInt8 = 0
    var lx: Int16 = 0, ly: Int16 = 0, rx: Int16 = 0, ry: Int16 = 0

    static func axis(_ value: Double) -> Int16 {
        guard value.isFinite else { return 0 }
        let v = max(-1, min(1, value))
        return Int16((v * (v < 0 ? 32768 : 32767)).rounded())
    }

    /// Same arbitration as the fork: a physical stick outside its XInput
    /// dead zone wins; otherwise use a deflected touch stick. A resting touch
    /// stick must not erase a small physical deflection.
    static func merge(physical p: Self, touch t: Self) -> Self {
        var result = p
        result.buttons |= t.buttons
        result.lt = max(p.lt, t.lt); result.rt = max(p.rt, t.rt)
        if hypot(Double(p.lx), Double(p.ly)) <= 7849 && (t.lx != 0 || t.ly != 0) {
            result.lx = t.lx; result.ly = t.ly
        }
        if hypot(Double(p.rx), Double(p.ry)) <= 8689 && (t.rx != 0 || t.ry != 0) {
            result.rx = t.rx; result.ry = t.ry
        }
        return result
    }
}

enum TouchPadAction {
    static let buttons: [String: UInt16] = [
        "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000,
        "D↑": 1, "D↓": 2, "D←": 4, "D→": 8,
        "LB": 0x0100, "RB": 0x0200, "L3": 0x0040, "R3": 0x0080,
        "Menu": 0x0010, "View": 0x0020, "Guide": 0x0400
    ]
    /// madeira-doge game layouts. A name may join inputs with "+" ("LB+RB":
    /// both at once), end in "~" (a latch: one tap holds it, the next lets go)
    /// and "Look" is a free area that drives the right stick.
    static func isLatch(_ name: String) -> Bool { name.hasSuffix("~") }
    static func parts(_ name: String) -> [String] {
        (isLatch(name) ? String(name.dropLast()) : name).split(separator: "+").map(String.init)
    }
    static func supported(_ name: String) -> Bool {
        let p = parts(name)
        return !p.isEmpty && p.allSatisfy { buttons[$0] != nil || ["LT", "RT", "LS", "RS", "Look", "LSrun", "Gyro"].contains($0) }
    }
    static func vector(x: Double, y: Double) -> (Double, Double) {
        guard x.isFinite && y.isFinite else { return (0, 0) }
        let length = max(1, hypot(x, y))
        return (x / length, y / length)
    }
    static func sample(_ name: String, x: Double = 0, y: Double = 0) -> GamepadSample {
        var result = GamepadSample()
        let (x, y) = vector(x: x, y: y)
        for n in parts(name) {
            result.buttons |= buttons[n] ?? 0
            if n == "LT" { result.lt = 255 }
            if n == "RT" { result.rt = 255 }
            if n == "LS" || n == "LSrun" { result.lx = GamepadSample.axis(x); result.ly = GamepadSample.axis(y) }   // "LSrun": the view adds a short L3 at full tilt
            if n == "RS" || n == "Look" { result.rx = GamepadSample.axis(x); result.ry = GamepadSample.axis(y) }
        }
        return result
    }
}

struct TouchGamepadState {
    private struct Hold { var control: UUID; var value: GamepadSample }
    private var allowed = Set<UUID>()
    private var holds: [UUID: Hold] = [:]
    private var suspendedConnection = false
    private(set) var acceptingInput = true
    /// Player 1 stays connected at rest for the whole session, even with no
    /// visible touch control (GamepadInput.reserveSessionSlot). Layout changes
    /// and lifecycle clearing release holds but keep the reservation.
    var reserved = false
    var connected: Bool { reserved || (!allowed.isEmpty && (acceptingInput || suspendedConnection)) }

    mutating func configure(_ controls: Set<UUID>, acceptingInput: Bool = true) {
        // Menus temporarily suppress controls, not the controller identity.
        // Preserve an already exposed pad, without connecting one early while
        // the session is still launching. Hiding/removing all controls disconnects.
        suspendedConnection = connected && !controls.isEmpty && !acceptingInput
        self.acceptingInput = acceptingInput
        allowed = controls
        // Layout changes invalidate all in-flight gestures, including remaps
        // which preserve the control's ID.
        clear()
    }
    mutating func update(owner: UUID, control: UUID, value: GamepadSample?) {
        guard acceptingInput, allowed.contains(control), let value else { holds[owner] = nil; return }
        holds[owner] = Hold(control: control, value: value)
    }
    mutating func clear() { holds.removeAll() }
    var sample: GamepadSample {
        var result = GamepadSample()
        for hold in holds.values {
            let s = hold.value
            result.buttons |= s.buttons
            result.lt = max(result.lt, s.lt); result.rt = max(result.rt, s.rt)
            // Duplicate stick controls choose the stronger vector; lexical
            // tie-breaking makes equal opposite inputs deterministic.
            func stronger(_ x: Int16, _ y: Int16, _ a: Int16, _ b: Int16) -> Bool {
                let n = Int64(x) * Int64(x) + Int64(y) * Int64(y)
                let m = Int64(a) * Int64(a) + Int64(b) * Int64(b)
                return n > m || (n == m && (x > a || (x == a && y > b)))
            }
            if stronger(s.lx, s.ly, result.lx, result.ly) { result.lx = s.lx; result.ly = s.ly }
            if stronger(s.rx, s.ry, result.rx, result.ry) { result.rx = s.rx; result.ry = s.ry }
        }
        return result
    }
}
// MARK: - UIKit touch lifetime

/// UIKit supplies explicit cancellation and independent finger identities;
/// SwiftUI's DragGesture.onEnded alone cannot release every interrupted press.
struct TouchPadSurface: UIViewRepresentable {
    let control: UUID
    let action: String
    let changed: (CGSize, Bool) -> Void
    func makeUIView(context: Context) -> TouchPadView { TouchPadView() }
    func updateUIView(_ view: TouchPadView, context: Context) {
        view.configure(control: control, action: action, changed: changed)
    }
    static func dismantleUIView(_ view: TouchPadView, coordinator: ()) { view.releaseAll() }
}

final class TouchPadView: UIView {
    private struct Finger {
        var owner: UUID; var start: CGPoint
        // madeira-doge game layouts ("LSrun"): pushed to the rim, L3 is held for a moment (the game's sprint), once per push
        var sprinted = false; var l3Until: CFTimeInterval = 0; var last = GamepadSample()
    }
    private var fingers: [ObjectIdentifier: Finger] = [:]
    private var control = UUID()
    private var action = ""
    private var changed: ((CGSize, Bool) -> Void)?
    private var previousSize = CGSize.zero
    private var latched: UUID?   // madeira-doge game layouts: the hold of a latched ("~") control
    private var motion: CMMotionManager?   // madeira-doge game layouts: "Gyro" in a latched control aims with the phone while held

    init() {
        super.init(frame: .zero)
        isMultipleTouchEnabled = true
        backgroundColor = .clear
        NotificationCenter.default.addObserver(self, selector: #selector(interrupted),
            name: UIApplication.willResignActiveNotification, object: nil)
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
    deinit { NotificationCenter.default.removeObserver(self) }
    func configure(control: UUID, action: String, changed: @escaping (CGSize, Bool) -> Void) {
        if self.control != control || self.action != action { releaseAll() }
        self.control = control; self.action = action; self.changed = changed
    }
    override func layoutSubviews() {
        super.layoutSubviews()
        if previousSize != bounds.size { releaseAll(); previousSize = bounds.size }
    }
    override func didMoveToWindow() { super.didMoveToWindow(); if window == nil { releaseAll() } }
    @objc private func interrupted() { releaseAll(); changed?(.zero, false) }
    func releaseAll() {
        for finger in fingers.values {
            GamepadInput.shared.touch(owner: finger.owner, control: control, value: nil)
        }
        fingers.removeAll()
        if let owner = latched {
            GamepadInput.shared.touch(owner: owner, control: control, value: nil)
            latched = nil
        }
        stopGyro()
    }

    // MARK: madeira-doge gyro aiming
    /// While a latched control that names "Gyro" is held, the phone's rotation
    /// rate is the right stick: turning the phone left or right turns the
    /// camera, tilting it aims up or down. A rate, not an angle, because the
    /// game's stick is a rate too; a small dead zone keeps a hand's tremor out
    /// and the first step jumps past the game's own stick dead zone. A touch on
    /// the look area still wins when it is the stronger of the two.
    private func startGyro(owner: UUID) {
        guard TouchPadAction.parts(action).contains("Gyro") else { return }
        let m = motion ?? CMMotionManager()
        motion = m
        guard m.isDeviceMotionAvailable else { return }
        m.deviceMotionUpdateInterval = 1.0 / 60.0
        let base = TouchPadAction.sample(action)
        let ctl = control
        m.startDeviceMotionUpdates(to: .main) { [weak self] data, _ in
            guard let self, self.latched == owner, let r = data?.rotationRate else { return }
            let o = self.window?.windowScene?.interfaceOrientation ?? .landscapeRight
            // Device axes in landscape: x lies along the screen's height, y along its width.
            var yaw = r.x, pitch = r.y
            switch o {
            case .landscapeLeft: break
            case .landscapeRight: yaw = -yaw; pitch = -pitch
            case .portraitUpsideDown: yaw = -r.y; pitch = r.x
            default: yaw = r.y; pitch = -r.x
            }
            func stick(_ rate: Double) -> Double {
                let a = abs(rate)
                guard a > 0.04 else { return 0 }                 // rad/s: tremor
                let v = 0.16 + 0.84 * min(1, (a - 0.04) / 2.2)  // full tilt at about 2.2 rad/s
                return rate < 0 ? -v : v
            }
            var value = base
            value.rx = GamepadSample.axis(stick(yaw))
            value.ry = GamepadSample.axis(stick(pitch))
            GamepadInput.shared.touch(owner: owner, control: ctl, value: value)
        }
    }
    private func stopGyro() {
        motion?.stopDeviceMotionUpdates()
    }
    /// madeira-doge game layouts: the look area covers the screen, so it leaves a
    /// session's menu button and performance overlay, and the overlay's top bar, alone.
    override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
        if action == "Look" {
            let p = convert(point, to: nil)
            let library = LibraryModel.shared
            if library.current != nil {
                if library.menuButtonRect.contains(p) || (library.performance && library.performanceRect.contains(p)) { return nil }
            } else if p.y < 68, let w = window, abs(p.x - w.bounds.midX) < 140 {
                return nil
            }
        }
        return super.hitTest(point, with: event)
    }
    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        if TouchPadAction.isLatch(action) {   // madeira-doge game layouts: one tap holds, the next lets go
            if let owner = latched {
                GamepadInput.shared.touch(owner: owner, control: control, value: nil)
                latched = nil
                stopGyro()
                changed?(.zero, false)
            } else {
                let owner = UUID()
                latched = owner
                GamepadInput.shared.touch(owner: owner, control: control, value: TouchPadAction.sample(action))
                startGyro(owner: owner)
                changed?(.zero, true)
            }
            return
        }
        for touch in touches {
            fingers[ObjectIdentifier(touch)] = Finger(owner: UUID(), start: touch.location(in: self))
        }
        update(touches)
    }
    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) { update(touches) }
    private func update(_ touches: Set<UITouch>) {
        guard UIApplication.shared.applicationState == .active else { interrupted(); return }
        for touch in touches {
            let key = ObjectIdentifier(touch)
            guard var finger = fingers[key] else { continue }
            let point = touch.location(in: self)
            let radius = action == "Look" ? CGFloat(70) : max(1, bounds.width * 0.35)   // madeira-doge: the look area is a floating stick
            let rawX = Double((point.x - finger.start.x) / radius), rawY = Double((finger.start.y - point.y) / radius)
            let (x, y) = TouchPadAction.vector(x: rawX, y: rawY)
            var value = TouchPadAction.sample(action, x: x, y: y)
            if action == "LSrun" {   // madeira-doge game layouts: sprint at full tilt
                let tilt = hypot(rawX, rawY), now = CACurrentMediaTime()
                if tilt >= 1.0 && !finger.sprinted {
                    finger.sprinted = true
                    finger.l3Until = now + 0.15
                    Task { @MainActor [weak self] in
                        try? await Task.sleep(nanoseconds: 170_000_000)
                        self?.endSprintPulse(key)
                    }
                } else if tilt < 0.6 {
                    finger.sprinted = false
                }
                finger.last = value
                if now < finger.l3Until { value.buttons |= 0x0040 }
                fingers[key] = finger
            }
            GamepadInput.shared.touch(owner: finger.owner, control: control, value: value)
            changed?(CGSize(width: x, height: -y), true)
        }
    }
    /// The L3 of a sprint push is let go even when the finger has not moved since.
    private func endSprintPulse(_ key: ObjectIdentifier) {
        guard action == "LSrun", let finger = fingers[key] else { return }
        GamepadInput.shared.touch(owner: finger.owner, control: control, value: finger.last)
    }
    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) { finish(touches) }
    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) { finish(touches) }
    private func finish(_ touches: Set<UITouch>) {
        for touch in touches {
            guard let finger = fingers.removeValue(forKey: ObjectIdentifier(touch)) else { continue }
            GamepadInput.shared.touch(owner: finger.owner, control: control, value: nil)
        }
        if fingers.isEmpty && latched == nil { changed?(.zero, false) }
    }
}
