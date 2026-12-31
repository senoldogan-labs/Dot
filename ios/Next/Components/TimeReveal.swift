import DotEngine
import SwiftUI
import UIKit

// A drag of the chat to the left slides its rows to show when each message was written (item 2450), as the web's
// `timereveal.js`.

/// How far the chat's rows slide left, and whether the times show: one for the chat, read by the stack that slides and
/// by each row's time, so that a frame of the drag draws only those.
@MainActor
@Observable
final class TimeReveal {
    var offset: CGFloat = 0
    var shown: Bool = false
}

/// The transcript's stack, slid left by the drag.
struct TimeShift: ViewModifier {
    let reveal: TimeReveal

    func body(content: Content) -> some View {
        content.offset(x: -reveal.offset)
    }
}

/// A row of the chat that a drag to the left slides: past its right edge stands the time its message was written, which
/// the slide brings into sight (a row that is no message has none). The time is for the eye: VoiceOver reads it with the
/// message (`MessageStamp`).
struct TimeColumn: ViewModifier {
    let id: String
    let thread: String
    let reveal: TimeReveal
    @Environment(AppModel.self) private var model: AppModel

    func body(content: Content) -> some View {
        content
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(alignment: .trailing) {
                if reveal.shown, let chat = model.chat(thread), let time = messageTime(of: id, in: chat) {
                    Text(verbatim: revealClock(time, timeZone: .current))
                        .textRole(.label).foregroundStyle(Tone.tertiary).tabularNumbers()
                        .frame(width: CGFloat(timeColumnWidth))
                        .offset(x: CGFloat(timeColumnWidth) + Space.gutter)
                        .accessibilityHidden(true)
                }
            }
            .gesture(TimePan(reveal: reveal))
    }
}

/// The drag that shows the times, as a UIKit pan on the row's own view (as the swipe to quote, `SwipePan`): it begins only
/// for a drag to the left more across than down, so the scroll, the swipe to quote and the navigation's pull-back, all
/// to the right or down, stay theirs. Letting go springs the rows back.
struct TimePan: UIGestureRecognizerRepresentable {
    let reveal: TimeReveal

    @MainActor
    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            guard let pan = gestureRecognizer as? UIPanGestureRecognizer else { return false }
            let moved: CGPoint = pan.translation(in: pan.view)
            let velocity: CGPoint = pan.velocity(in: pan.view)
            switch dragIntent(dx: Double(moved.x), dy: Double(moved.y)) {
            case .reveal: return true
            case .other: return false
            case .undecided: return velocity.x < 0 && abs(velocity.x) > abs(velocity.y) * 1.5
            }
        }

        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
            !isPullBack(other, near: gestureRecognizer.view)
        }
    }

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator { Coordinator() }

    func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
        let pan: UIPanGestureRecognizer = UIPanGestureRecognizer()
        pan.delegate = context.coordinator
        return pan
    }

    func handleUIGestureRecognizerAction(_ pan: UIPanGestureRecognizer, context: Context) {
        switch pan.state {
        case .began:
            reveal.shown = true
        case .changed:
            reveal.offset = CGFloat(revealOffset(dx: Double(pan.translation(in: pan.view).x)))
        case .ended, .cancelled, .failed:
            let reveal: TimeReveal = reveal
            if UIAccessibility.isReduceMotionEnabled {
                reveal.offset = 0
                reveal.shown = false
            } else {
                withAnimation(.spring(response: 0.3, dampingFraction: 0.8)) { reveal.offset = 0 } completion: { reveal.shown = false }
            }
        default:
            break
        }
    }
}
