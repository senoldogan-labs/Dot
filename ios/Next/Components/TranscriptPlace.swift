import SwiftUI
import UIKit

/// Keeps what the owner reads where it is on the screen while the rows above it change their height (item 4468).
///
/// The rows above a chat's last twenty are lazy: out of sight they are only estimated, and they are measured for seconds after
/// an opening, as a scroll comes to them, and as older ones join. Some of these corrections the scroll view follows itself, those
/// the lazy stack makes above rows of its own; as the last twenty are read, or older rows join, it stays at its offset, and all
/// that was in sight moved by the whole correction, hundreds of points at a time: the page went blank under a small drag, and a
/// flick up was thrown back. Only at its end, with that end's anchor on, does it hold (`EndHoldFollow`), and there it misses a
/// second change in one pass: the page showed other messages for a fifth of a second with no finger on it.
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
    /// How far the page went last since the rows were laid out before, and as the first of them told that it moved: by a finger, by
    /// its glide, or by the scroll view, which follows the lazy stack's rows itself just before they tell.
    private var last: CGFloat = 0
    private var followed: CGFloat = 0
    fileprivate weak var probe: UIView?

    /// Older rows that join above what is on the screen: told of, and laid out with no row on the screen that says yet where it
    /// stands, as the lazy stack makes its rows anew then, first at a place that is not theirs.
    private enum Join { case none, waits, came }

    /// Another row is the first of `rows` than `before` was. With that one still among them older rows joined.
    func first(was before: String?, of rows: [String]) {
        join = before.map(rows.dropFirst().contains) == true ? .waits : .none
    }

    /// How far the offset was moved here since the last call, so that it is not taken for the owner's scroll.
    func takeMoved() -> Int {
        defer { moved = 0 }
        return moved
    }

    func stands(_ id: String, at frame: CGRect) {
        if stands.isEmpty { followed = last }
        stands[id] = frame
        probe?.setNeedsLayout()
    }

    func pageWent(_ way: CGFloat) { last = way }

    func goes(_ id: String) {
        stood[id] = nil
        stands[id] = nil
    }

    /// `changed` is where the page stood as the content's size changed, `nil` when it did not. What a finger or its glide moved it
    /// since is the owner's.
    func laidOut(in scroll: UIScrollView, from changed: CGFloat?, endIsHeld: Bool) {
        defer { (last, followed) = (0, 0) }
        let now: CGFloat = scroll.contentOffset.y
        let glides: Bool = scroll.isDragging || scroll.isDecelerating
        let offset: CGFloat = glides ? now : changed ?? now
        let grown: CGFloat = scroll.contentSize.height - height
        // What is read stood on the screen before the page followed.
        let above: CGFloat = glides || changed == nil ? now - followed : offset
        let screen: ClosedRange<CGFloat> = above...(above + scroll.bounds.height)
        let top = stood.filter { $0.value.maxY > screen.lowerBound && $0.value.minY < screen.upperBound }.min { $0.value.minY < $1.value.minY }
        if join == .waits, grown != 0 { join = .came } else if join == .came, top != nil { join = .none }
        // A row that tells nothing has not moved.
        func went(_ row: (key: String, value: CGRect)) -> CGFloat { (stands[row.key] ?? row.value).minY - row.value.minY }
        let shift: CGFloat
        if join == .came, let last = stood.max(by: { $0.value.minY < $1.value.minY }) {
            // The last row is not made anew, and moves by what came above it, less what grew from the row being read down to it.
            let read: CGFloat = top?.value.minY ?? screen.lowerBound
            shift = stands.reduce(went(last)) { left, row in
                guard let before = stood[row.key], before.minY >= read, before.minY < last.value.minY else { return left }
                return left - (row.value.height - before.height)
            }
        } else {
            shift = join == .came ? grown : top.map(went) ?? 0
        }
        height = scroll.contentSize.height
        stood.merge(stands) { _, now in now }
        stands.removeAll(keepingCapacity: true)
        // The scroll view followed the rows by as much, to a pixel.
        guard abs(shift) > 0.5, abs(followed - shift) > 0.5 else { return }
        let end: CGFloat = scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height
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
        private var ways: NSKeyValueObservation?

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
            ways = scroll?.observe(\.contentOffset, options: [.old, .new]) { [weak self] _, change in
                MainActor.assumeIsolated {
                    if let from = change.oldValue, let to = change.newValue { self?.place.pageWent(to.y - from.y) }
                }
            }
        }

        override func layoutSubviews() {
            super.layoutSubviews()
            if let scroll { place.laidOut(in: scroll, from: offset, endIsHeld: endIsHeld()) }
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
