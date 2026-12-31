import SwiftUI
import UIKit

/// Keeps what the owner reads where it is on the screen while the rows above it change their height (item 4468).
///
/// The rows above a chat's last twenty are lazy: out of sight they are only estimated, and they are measured for seconds after
/// an opening, as a scroll comes to them, and as older ones join. The scroll view stays at its offset then, so all that was
/// in sight moved by the whole correction, hundreds of points at a time: the page went blank under a small drag, and a flick
/// up was thrown back again and again. Only at its end, with that end's anchor on, does it hold (`EndHoldFollow`), and there it
/// misses a second change in one pass: the page showed other messages for a fifth of a second with no finger on it.
///
/// The topmost row on the screen stays where it is. Each row tells where it stands in the transcript as that changes, which a
/// scroll alone does not do, and the offset follows in the same layout pass: no frame shows the one without the other, and a
/// finger or a glide goes on from there. A row that grows on the screen, words being written among them, moves only what is
/// below it (item 2110). A change is answered once, and nothing is asked for in return (item 1932).
@MainActor
final class TranscriptPlace {
    nonisolated static let space: String = "chat.transcript.place"

    /// Where each row stood in the transcript as it was last laid out, and where those that moved since stand now.
    private var stood: [String: CGRect] = [:]
    private var stands: [String: CGRect] = [:]
    private var height: CGFloat = 0
    private var join: Join = .none
    /// How far the offset was moved since it was last asked for, which no finger did, in the whole points it is read in.
    private var moved: Int = 0
    fileprivate weak var probe: UIView?

    /// Older rows that join above what is on the screen: told of, and laid out with no row on the screen that says yet where it
    /// stands, as the lazy stack makes its rows anew then, first at a place that is not theirs.
    private enum Join { case none, waits, came }

    /// Another row is the first of `rows` than `before` was. With that one still among them older rows joined.
    func first(was before: String?, of rows: [String]) {
        if let before, rows.dropFirst().contains(before) { join = .waits }
    }

    /// How far the offset was moved here since the last call, so that it is not taken for the owner's scroll.
    func takeMoved() -> Int {
        defer { moved = 0 }
        return moved
    }

    func stands(_ id: String, at frame: CGRect) {
        stands[id] = frame
        probe?.setNeedsLayout()
    }

    func goes(_ id: String) {
        stood[id] = nil
        stands[id] = nil
    }

    /// `changed` is where the page stood as the content's size changed. What a finger or its glide moved it since is the owner's.
    func laidOut(in scroll: UIScrollView, from changed: CGFloat, endIsHeld: Bool) {
        let offset: CGFloat = scroll.isDragging || scroll.isDecelerating ? scroll.contentOffset.y : changed
        let grown: CGFloat = scroll.contentSize.height - height
        let screen: ClosedRange<CGFloat> = offset...(offset + scroll.bounds.height)
        let top = stood.filter { $0.value.maxY > screen.lowerBound && $0.value.minY < screen.upperBound }.min { $0.value.minY < $1.value.minY }
        if join == .waits, grown != 0 { join = .came } else if join == .came, top != nil { join = .none }
        // What grew below the row being read, words being written among them.
        let below: CGFloat = stands.reduce(0) { sum, row in
            guard let before = stood[row.key], before.minY > top?.value.minY ?? screen.lowerBound else { return sum }
            return sum + row.value.height - before.height
        }
        // A row that tells nothing has not moved.
        func went(_ row: (key: String, value: CGRect), _ edge: (CGRect) -> CGFloat) -> CGFloat { edge(stands[row.key] ?? row.value) - edge(row.value) }
        let shift: CGFloat =
            if join == .came {
                // The last row is not made anew, and moves by all that came above its end.
                stood.max { $0.value.maxY < $1.value.maxY }.map { went($0, \.maxY) - below } ?? grown
            } else {
                top.map { went($0, \.minY) } ?? 0
            }
        height = scroll.contentSize.height
        stood.merge(stands) { _, now in now }
        stands.removeAll(keepingCapacity: true)
        guard abs(shift) > 0.5 else { return }
        let end: CGFloat = scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height
        let now: CGFloat = scroll.contentOffset.y
        let place: CGFloat
        if endIsHeld {
            // The end's anchor follows by itself, but for a second change in one pass: the page stands where the end was then.
            guard abs(now + shift - end) < 1 else { return }
            place = end
        } else if offset > end, abs(now - end) < 1 {
            // A scroll view at rest is pulled back to the end of a content that got shorter.
            place = min(offset + shift, end)
        } else {
            // Any other move in this pass was meant, a scroll to a row: Find in chat draws every row and goes to a match in one go.
            guard abs(now - offset) < 1 else { return }
            place = offset + shift
        }
        scroll.contentOffset.y = max(place, -scroll.adjustedContentInset.top)
        moved += Int(scroll.contentOffset.y.rounded()) - Int(offset.rounded())
    }
}

/// Stands behind the transcript in its scroll view, and is laid out after the rows in the same pass.
struct HoldsTranscriptPlace: UIViewRepresentable {
    let place: TranscriptPlace
    /// Whether the scroll view holds its own end now, asked as rows move.
    let endIsHeld: () -> Bool

    func makeUIView(context: Context) -> Probe { Probe(place: place) }

    func updateUIView(_ view: Probe, context: Context) { view.endIsHeld = endIsHeld }

    final class Probe: UIView {
        private let place: TranscriptPlace
        fileprivate var endIsHeld: () -> Bool = { true }
        private weak var scroll: UIScrollView?
        private var offset: CGFloat?
        private var sizes: NSKeyValueObservation?

        init(place: TranscriptPlace) {
            self.place = place
            super.init(frame: .zero)
            place.probe = self
        }

        @available(*, unavailable) required init?(coder: NSCoder) { preconditionFailure("made in code alone") }

        override func didMoveToWindow() {
            super.didMoveToWindow()
            var view: UIView? = superview
            while let now = view, !(now is UIScrollView) { view = now.superview }
            scroll = view as? UIScrollView
            sizes = scroll?.observe(\.contentSize, options: .prior) { [weak self] scroll, change in
                MainActor.assumeIsolated {
                    guard change.isPrior, let self, self.offset == nil else { return }
                    self.offset = scroll.contentOffset.y
                    self.setNeedsLayout()
                }
            }
        }

        override func layoutSubviews() {
            super.layoutSubviews()
            if let scroll { place.laidOut(in: scroll, from: offset ?? scroll.contentOffset.y, endIsHeld: endIsHeld()) }
            offset = nil
        }
    }
}

extension View {
    /// Tells `place` where this row stands in the transcript.
    func stands(in place: TranscriptPlace, as id: String) -> some View {
        onGeometryChange(for: CGRect.self) { $0.frame(in: .named(TranscriptPlace.space)) } action: { place.stands(id, at: $0) }
            .onDisappear { place.goes(id) }
    }
}
