import SwiftUI

// Quoting a message (item 1972): a swipe on a message, or Quote in its menu, puts its words in the composer as a chip above
// the text; the message sent starts with them as a "> quote", which the model reads and the chat shows as a quote.

/// The most characters of a message a quote keeps.
let quoteLimit: Int = 280

/// The quote of a message's words: trimmed, runs of blank lines folded into one, cut at `quoteLimit` with an ellipsis;
/// `nil` when there is nothing to quote (pure).
func quoteOf(_ text: String) -> String? {
    let lines: [String] = text.split(separator: "\n", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
    var kept: [String] = []
    for line in lines where !(line.isEmpty && (kept.last?.isEmpty ?? true)) { kept.append(line) }
    let joined: String = kept.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
    guard !joined.isEmpty else { return nil }
    return joined.count > quoteLimit ? String(joined.prefix(quoteLimit - 1)) + "…" : joined
}

/// The quote's first line, for the chip (pure).
func quoteChipText(_ quote: String) -> String {
    let first: Substring = quote.split(separator: "\n", omittingEmptySubsequences: true).first ?? Substring(quote)
    return first.split(whereSeparator: \.isWhitespace).joined(separator: " ")
}

/// The words to send: each line of the quote behind "> ", a blank line, then the owner's words (pure).
func quotedWords(_ words: String, quote: String?) -> String {
    guard let quote else { return words }
    let block: String = quote.split(separator: "\n", omittingEmptySubsequences: false).map { $0.isEmpty ? ">" : "> " + $0 }.joined(separator: "\n")
    return block + "\n\n" + words
}

/// A sent message split into its leading quote and the rest (pure): the quote's lines without their "> ", `nil` when the
/// message does not start with one.
func splitQuote(_ text: String) -> (quote: String?, rest: String) {
    var quoted: [String] = []
    var lines: ArraySlice<Substring> = text.split(separator: "\n", omittingEmptySubsequences: false)[...]
    while let line = lines.first, line.hasPrefix(">") {
        quoted.append(String(line.dropFirst().drop { $0 == " " }))
        lines = lines.dropFirst()
    }
    // A quote is the block this file writes: its lines, then a blank one; words that only start with ">" are words.
    guard !quoted.isEmpty, lines.first?.isEmpty == true else { return (nil, text) }
    lines = lines.dropFirst()
    return (quoted.joined(separator: "\n"), lines.joined(separator: "\n"))
}

/// How far a drag pulls a message to the right (pure): nothing unless it starts away from the screen's edge (the back
/// gesture's) and goes more across than down, so a scroll is never taken; then a rubber band that follows the finger and
/// slows towards `swipeLimit`.
func swipePull(startX: CGFloat, width: CGFloat, height: CGFloat) -> CGFloat {
    guard startX >= swipeEdge, width > 0, width > abs(height) * 1.5 else { return 0 }
    return swipeLimit * (1 - exp(-width / swipeLimit))
}

/// How far a message is pulled at most, the pull at which it counts, and the strip of the screen's edge left to the system.
let swipeLimit: CGFloat = 72
let swipeThreshold: CGFloat = 44
let swipeEdge: CGFloat = 32

/// A message pulled to the right by a swipe draws a reply arrow behind it; past the threshold it is quoted when the finger
/// lets go (a light tap is felt as it passes). It follows the finger as a rubber band and snaps back.
struct SwipeToQuote: ViewModifier {
    let words: String
    let quote: (String) -> Void
    @State private var pull: CGFloat = 0
    /// How many times a pull has passed the threshold, which the haptic follows (it respects the owner's switch).
    @State private var passes: Int = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    private var passed: Bool { pull >= swipeThreshold }

    func body(content: Content) -> some View {
        // The arrow stands behind the row and adds nothing to its height, so one side's bubbles can stand close together.
        content.offset(x: pull).background(alignment: .leading) {
            Image(systemName: "arrowshape.turn.up.left")
                .font(.system(.body, weight: .medium))
                .foregroundStyle(passed ? Tone.text : Tone.secondary)
                .frame(width: Metric.hit, height: Metric.hit)
                .scaleEffect(passed ? 1.1 : 0.8)
                .opacity(min(1, Double(pull / swipeThreshold)))
                .accessibilityHidden(true)
        }
        // The whole width of the row takes the swipe, not only the bubble's own pixels.
        .contentShape(Rectangle())
        .gesture(
            SwipePan(
                follow: { now in
                    if pull < swipeThreshold, now >= swipeThreshold { passes += 1 }
                    pull = now
                },
                release: { final in
                    if final >= swipeThreshold { quote(words) }
                    withAnimation(reduceMotion ? nil : .spring(response: 0.3, dampingFraction: 0.75)) { pull = 0 }
                })
        )
        .haptic(.light, trigger: passes)
        .accessibilityAction(named: Text(String(localized: "Quote", comment: "Message menu and VoiceOver action: puts the message in the composer as a quote"))) { quote(words) }
    }
}

/// The swipe as a UIKit pan on the message's own view, so that it sees the touches that begin on the message's text or its
/// menu (a SwiftUI drag on a parent does not), and begins only for a pull to the right that is more across than down, from
/// away from the screen's edge. The row declines the edge touch itself, before either pan needs to begin. A swipe on
/// the row still has priority over iOS 26's content pull-back, but never delays the native screen-edge gesture.
struct SwipePan: UIGestureRecognizerRepresentable {
    let follow: (CGFloat) -> Void
    let release: (CGFloat) -> Void

    @MainActor
    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        private(set) var startX: CGFloat = 0

        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
            guard gestureRecognizer.numberOfTouches == 0, let window = touch.window else { return false }
            let x = touch.location(in: window).x
            startX = x - window.bounds.minX
            // The quote is a rightward drag; reserve the system's leading edge in right-to-left layouts as well.
            return startX >= swipeEdge && (window.effectiveUserInterfaceLayoutDirection != .rightToLeft || window.bounds.maxX - x >= swipeEdge)
        }

        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            guard let pan = gestureRecognizer as? UIPanGestureRecognizer else { return false }
            // If the main thread receives moves together, instantaneous velocity can be zero or point along the
            // last segment. The movement from touch-down is what the release also judges.
            let moved: CGPoint = pan.translation(in: nil)
            let direction: CGPoint = moved == .zero ? pan.velocity(in: nil) : moved
            return swipePull(startX: startX, width: direction.x, height: direction.y) > 0
        }

        /// A nested scroller may recognize alongside the row, but not a navigation gesture.
        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
            !isPullBack(other, near: gestureRecognizer.view)
        }

        /// Ask only the content pull-back to wait; do not make the system's screen-edge recognizer wait for the row.
        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldBeRequiredToFailBy other: UIGestureRecognizer) -> Bool {
            guard let navigation = enclosingNavigation(of: gestureRecognizer.view) else { return false }
            return other === navigation.interactiveContentPopGestureRecognizer && other !== navigation.interactivePopGestureRecognizer
        }
    }

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator { Coordinator() }

    func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
        let pan: UIPanGestureRecognizer = UIPanGestureRecognizer()
        pan.delegate = context.coordinator
        return pan
    }

    func handleUIGestureRecognizerAction(_ pan: UIPanGestureRecognizer, context: Context) {
        let moved: CGPoint = pan.translation(in: nil)
        let pull: CGFloat = swipePull(startX: context.coordinator.startX, width: moved.x, height: moved.y)
        switch pan.state {
        case .changed: follow(pull)
        case .ended: release(pull)
        case .cancelled, .failed: release(0)
        default: break
        }
    }
}

/// Both message pans keep navigation exclusive: the quote goes right and the time reveal goes left.
@MainActor
func isPullBack(_ other: UIGestureRecognizer, near view: UIView?) -> Bool {
    guard let navigation = enclosingNavigation(of: view) else { return false }
    return other === navigation.interactivePopGestureRecognizer || other === navigation.interactiveContentPopGestureRecognizer
}

/// The navigation controller whose content and edge pull-backs compete with a message swipe.
@MainActor
private func enclosingNavigation(of view: UIView?) -> UINavigationController? {
    var responder: UIResponder? = view
    while let current = responder {
        if let navigation = current as? UINavigationController { return navigation }
        responder = current.next
    }
    return nil
}

extension View {
    /// Swipe the message to the right to quote its `words`.
    func swipeToQuote(_ words: String, quote: @escaping (String) -> Void) -> some View {
        modifier(SwipeToQuote(words: words, quote: quote))
    }
}

/// The quote chip above the composer's text: its first line, and a cross that drops it.
struct QuoteChip: View {
    let quote: String
    let remove: () -> Void

    var body: some View {
        HStack(spacing: Space.xs) {
            Text(quoteChipText(quote)).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("composer.quote")
            Button(action: remove) {
                Symbol(name: "xmark", context: .status).foregroundStyle(Tone.glyph)
                    .frame(width: Metric.hit, height: Metric.hit)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(String(localized: "Remove the quote", comment: "VoiceOver: the cross on the composer's quote chip"))
            .accessibilityIdentifier("composer.quote.remove")
        }
        .padding(.leading, Space.m)
        .padding(.trailing, Space.xxs)
        .frame(minHeight: Metric.hit)
        .background(Tone.nested, in: Capsule())
        .padding(.horizontal, Space.xs)
        .padding(.top, Space.xs)
        .accessibilityElement(children: .contain)
    }
}

/// A quote in a sent message: a bar and the quoted words, small and quiet, above the message that quotes it.
struct QuoteBlock: View {
    let quote: String

    var body: some View {
        HStack(alignment: .top, spacing: Space.xs) {
            RoundedRectangle(cornerRadius: 1).fill(Tone.tertiary).frame(width: 2)
            Text(quote).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(4)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.leading, Space.s)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(String(localized: "Quote: \(quote)", comment: "VoiceOver: a quoted message above a message; the argument is the quote"))
        .accessibilityIdentifier("message.quote")
    }
}
