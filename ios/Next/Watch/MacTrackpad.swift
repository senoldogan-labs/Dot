import DotEngine
import SwiftUI
import UIKit

/// The trackpad under the picture used by hand: hands every touch to `TrackpadTouch` as it comes, with no recognizer in between
/// that would wait before the pointer moves.
struct MacTrackpad: UIViewRepresentable {
    let control: any HandControl
    /// Whether a touch reaches the screen now.
    let reaches: Bool
    /// The owner moved or clicked with it, so the words on it may go.
    let used: () -> Void

    func makeUIView(context: Context) -> MacTrackpadView {
        let view: MacTrackpadView = MacTrackpadView()
        view.control = control
        view.used = used
        view.say(reaches: reaches)
        return view
    }

    func updateUIView(_ view: MacTrackpadView, context: Context) {
        view.control = control
        view.used = used
        view.say(reaches: reaches)
    }
}

final class MacTrackpadView: UIView {
    weak var control: (any HandControl)?
    var used: (() -> Void)?
    private var touch: TrackpadTouch = TrackpadTouch()
    private var ids: [ObjectIdentifier: Int] = [:]
    private var nextId: Int = 0
    private var holdTask: Task<Void, Never>?

    override init(frame: CGRect) {
        super.init(frame: frame)
        isMultipleTouchEnabled = true
        backgroundColor = .clear
        isAccessibilityElement = true
        accessibilityTraits = [.allowsDirectInteraction]
        accessibilityIdentifier = "mac.trackpad"
        accessibilityLabel = String(localized: "Trackpad", comment: "VoiceOver: the area that moves the Mac's pointer")
    }

    /// The hint names the gestures only while a touch reaches the screen (item 4204), and is left alone while unchanged, so
    /// that it is not rewritten under VoiceOver's finger.
    func say(reaches: Bool) {
        let hint: String =
            reaches
            ? String(
                localized: "Slide to move the pointer, tap to click, hold and slide to drag. Slide two fingers to scroll, tap with two to right click.",
                comment: "VoiceOver hint of the trackpad for the Mac: all its gestures, as the words on it say them")
            : String(
                localized: "Touches do nothing until the picture is live again.",
                comment: "VoiceOver hint of the trackpad for the Mac while its picture stands still or is black")
        if accessibilityHint != hint { accessibilityHint = hint }
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { preconditionFailure("not made from a storyboard") }

    override func willMove(toWindow newWindow: UIWindow?) {
        super.willMove(toWindow: newWindow)
        if newWindow == nil { cancelAll() }
    }

    private func place(_ finger: UITouch) -> PadPoint {
        let at: CGPoint = finger.preciseLocation(in: self)
        return PadPoint(x: at.x, y: at.y)
    }

    private func act(_ next: (touch: TrackpadTouch, actions: [PadAction])) {
        touch = next.touch
        guard !next.actions.isEmpty else { return }
        control?.pad(next.actions)
        used?()
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        for finger in touches {
            nextId += 1
            ids[ObjectIdentifier(finger)] = nextId
            touch = touch.began(nextId, at: place(finger), time: finger.timestamp)
        }
        holdTask?.cancel()
        guard touch.rests else { return }
        holdTask = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(TrackpadTouch.holdSeconds)) } catch { return }
            guard let self else { return }
            self.act(self.touch.held())
        }
    }

    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
        var points: [Int: PadPoint] = [:]
        for finger in touches {
            if let id = ids[ObjectIdentifier(finger)] { points[id] = place(finger) }
        }
        guard let time: TimeInterval = touches.first?.timestamp else { return }
        act(touch.moved(points, time: time))
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        for finger in touches {
            if let id = ids.removeValue(forKey: ObjectIdentifier(finger)) { act(touch.ended(id, time: finger.timestamp)) }
        }
        if ids.isEmpty { holdTask?.cancel() }
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) { cancelAll() }

    private func cancelAll() {
        holdTask?.cancel()
        ids = [:]
        act(touch.cancelled())
    }
}
