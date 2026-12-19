import SwiftUI

// A swipe to the left on a row the list's own swipe actions cannot reach (item 2465): the home's bots stand in a scroll
// view, not a List, so a row there takes a pan of its own. The row follows the finger with what it does written behind
// it (Hide, or Unhide in the Hidden list); past the threshold the release does it, and a light tap is felt as it passes.
// VoiceOver has the same as an action of the row, and its menu holds it too.

/// How far a row is drawn to the left at most, and the pull at which its release acts.
let hideSwipeLimit: CGFloat = 120
let hideSwipeThreshold: CGFloat = 72

/// How far a drag draws a row to the left (pure, a positive length): nothing unless it goes left and more across than
/// down, so a scroll is never taken; then a rubber band that follows the finger and slows towards `hideSwipeLimit`.
func hidePull(width: CGFloat, height: CGFloat) -> CGFloat {
    guard width < 0, -width > abs(height) * 1.5 else { return 0 }
    return hideSwipeLimit * (1 - exp(width / hideSwipeLimit))
}

struct SwipeToHide: ViewModifier {
    let label: String
    let systemImage: String
    /// Told each time the row moves under the finger: a Button around the row fires on the touch's release even after
    /// the pan took it, so its action asks whether the row was just swiped (`swipedJustNow`).
    let moved: () -> Void
    let act: () -> Void
    @State private var pull: CGFloat = 0
    @State private var passes: Int = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    private var passed: Bool { pull >= hideSwipeThreshold }

    func body(content: Content) -> some View {
        ZStack(alignment: .trailing) {
            if pull > 0 {
                Label { Text(label) } icon: { AppGlyph(name: systemImage, size: 16) }
                    .labelStyle(.titleAndIcon)
                    .textRole(.footnote).fontWeight(.semibold)
                    .foregroundStyle(passed ? Tone.text : Tone.secondary)
                    .padding(.trailing, Space.gutter)
                    .frame(maxHeight: .infinity)
                    .opacity(min(1, Double(pull / hideSwipeThreshold)))
                    .accessibilityHidden(true)
            }
            content.offset(x: -pull)
        }
        .background(pull > 0 ? Tone.nested : Color.clear)
        .contentShape(Rectangle())
        .gesture(
            LeftPan(
                follow: { now in
                    if pull < hideSwipeThreshold, now >= hideSwipeThreshold { passes += 1 }
                    if now > 0 { moved() }
                    pull = now
                },
                release: { final in
                    if final >= hideSwipeThreshold { act() }
                    withAnimation(reduceMotion ? nil : .spring(response: 0.3, dampingFraction: 0.8)) { pull = 0 }
                })
        )
        .haptic(.light, trigger: passes)
        .accessibilityAction(named: Text(label), act)
    }
}

/// The swipe as a UIKit pan on the row's own view, which begins only for a pull to the left that is more across than
/// down: the scroll view beside it keeps every vertical drag, and the navigation's pull-back goes the other way.
struct LeftPan: UIGestureRecognizerRepresentable {
    let follow: (CGFloat) -> Void
    let release: (CGFloat) -> Void

    @MainActor
    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            guard let pan = gestureRecognizer as? UIPanGestureRecognizer else { return false }
            let velocity: CGPoint = pan.velocity(in: pan.view)
            return velocity.x < 0 && -velocity.x > abs(velocity.y) * 1.5
        }

        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
            true
        }
    }

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator { Coordinator() }

    func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
        let pan: UIPanGestureRecognizer = UIPanGestureRecognizer()
        pan.delegate = context.coordinator
        return pan
    }

    func handleUIGestureRecognizerAction(_ pan: UIPanGestureRecognizer, context: Context) {
        let moved: CGPoint = pan.translation(in: pan.view)
        let pull: CGFloat = hidePull(width: moved.x, height: moved.y)
        switch pan.state {
        case .changed: follow(pull)
        case .ended: release(pull)
        case .cancelled, .failed: release(0)
        default: break
        }
    }
}

/// How long after a row last moved under a swipe a tap on it is the swipe's release, not a tap.
let swipeReleaseWindow: TimeInterval = 0.6

/// Whether a row that last moved under a swipe at `moved` was swiped just before `now` (pure).
func swipedJustNow(_ moved: Date?, now: Date) -> Bool {
    guard let moved else { return false }
    return now.timeIntervalSince(moved) < swipeReleaseWindow
}

extension View {
    /// Swipe the row to the left to `act` (Hide, or Unhide), said as `label`; `moved` is told as it moves.
    func swipeToHide(_ label: String, systemImage: String, moved: @escaping () -> Void, act: @escaping () -> Void) -> some View {
        modifier(SwipeToHide(label: label, systemImage: systemImage, moved: moved, act: act))
    }
}
