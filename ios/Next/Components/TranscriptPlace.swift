import DotEngine
import SwiftUI
import UIKit

/// Keeps what the owner reads where it is on the screen while the rows above it change their height (item 4468).
///
/// The rows above a chat's last twenty are lazy: out of sight they are only estimated, and they are measured for seconds after
/// an opening, as a scroll comes to them, and as older ones join. Some of these corrections the scroll view follows itself, those
/// the lazy stack makes above rows of its own; as the last twenty are read, or older rows join, it stays at its offset, and all
/// that was in sight moved by the whole correction, hundreds of points at a time: the page went blank under a small drag, and a
/// flick up was thrown back. Only at its end, with that end's anchor on, does it hold (`EndHoldFollow`), and there it misses a
/// second change in one pass, and one as the room under the rows changes with it: the page showed other messages for up to a second
/// with no finger on it.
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
    /// The rows that went since: as the phone is turned, what was read goes before the content's size changes.
    private var gone: Set<String> = []
    private var height: CGFloat = 0
    /// Where the page stands at the transcript's end, as it was last laid out.
    private var end: CGFloat = 0
    private var join: Join = .none
    /// How far the offset was moved since it was last asked for, which no finger did, in the whole points it is read in.
    private var moved: Int = 0
    /// How far the page went since the rows were laid out: its last step before one of them told that it moved, and each since. A
    /// finger or its glide makes them, or the scroll view, as it follows the lazy stack's rows itself.
    private var ways: [CGFloat] = []
    /// How much of it the scroll view pulled the page back to the end of a content that got shorter, since its size began to change.
    private var pulled: CGFloat = 0
    /// What was read as the content's size began to change.
    private var read: Reading?
    /// How much room the bar over the page took then.
    private var bar: CGFloat = 0
    /// What was read as the page took another width, while the passes of that turn come (item 4476).
    private var turned: (reading: Reading, seeks: Int)?
    /// Until when they come.
    private var turning: CFTimeInterval = 0
    fileprivate weak var probe: UIView?

    /// The topmost row under the head and how far down it the page stands, or the transcript's end.
    private enum Reading {
        case row(String, part: CGFloat)
        case end
    }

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
        stands[id] = frame
        gone.remove(id)
        probe?.setNeedsLayout()
    }

    /// The page went by `way`: pulled, by the scroll view itself, back to the end of a content that got shorter.
    func pageWent(_ way: CGFloat, pulled back: Bool = false) {
        ways = stands.isEmpty ? [way] : ways + [way]
        if back { pulled += way }
    }

    /// Whether the passes of a turn still come: the page may stand at the end of rows that are not measured yet.
    var isTurned: Bool { CACurrentMediaTime() < turning }

    /// The rows take another width, as the phone is turned, or are still measured after that: in steps, each some tenths of a second
    /// after the last one. The scroll says so before they are laid out.
    func turnBegins() {
        if !isTurned { turned = nil }
        turning = CACurrentMediaTime() + 1
    }

    /// The owner's finger moves the page, or a scroll of the scroll view's own: a turn has nothing to put back any more.
    fileprivate func goesOn() { (turned, turning) = (nil, 0) }

    func goes(_ id: String) {
        gone.insert(id)
        stands[id] = nil
    }

    /// The content's size is about to change, and every row still stands where it was read.
    fileprivate func changes(in scroll: UIScrollView) {
        (bar, pulled) = (scroll.adjustedContentInset.top, 0)
        let top: CGFloat = scroll.contentOffset.y + bar
        // The end as it was last laid out, as the page may have its new height already, or as the room under the rows put it since.
        let last: CGFloat = max(end, scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height)
        guard !isAtEnd(distanceFromEnd: last - scroll.contentOffset.y) else { return read = .end }
        read = stood.filter { $0.value.maxY > top }.min { $0.value.minY < $1.value.minY }.map {
            .row($0.key, part: max(0, top - $0.value.minY) / max($0.value.height, 1))
        }
    }

    /// The content took another width: every row is laid out anew, in half the height or twice it, and the scroll view stays at its offset, or
    /// at the end of what is left. What was read before the first of a turn's widths is put back while its passes come.
    fileprivate func turns() {
        turnBegins()
        stood = [:]
        turned = turned ?? read.map { ($0, 0) }
    }

    /// Puts what was read before a turn back under the head. `seek` takes the page to a row that the lazy stack did not make where the
    /// page stands now.
    fileprivate func putsBack(in scroll: UIScrollView, seek: (String) -> Void) {
        guard let (reading, seeks) = turned else { return }
        let (from, start): (CGFloat, CGFloat) = (scroll.contentOffset.y, -scroll.adjustedContentInset.top)
        var place: CGFloat = end
        if case .row(let id, let part) = reading {
            guard let row = stood[id] else {
                // Sought over rows that are still estimated far too short, it is beyond their end at first.
                guard seeks < 5 else { return }
                turned?.seeks += 1
                turnBegins()
                return seek(id)
            }
            place = min(row.minY + part * row.height + start, end)
        }
        scroll.contentOffset.y = max(place, start)
        moved += Int(scroll.contentOffset.y.rounded()) - Int(from.rounded())
        // Rows above are still measured. The end goes on by itself as well, as words are written.
        if case .row = reading, abs(scroll.contentOffset.y - from) > 0.5 { turnBegins() }
    }

    /// `changed` is where the page stood as the content's size changed, `nil` when it did not. What a finger or its glide moved it
    /// since is the owner's.
    func laidOut(in scroll: UIScrollView, from changed: CGFloat?, endIsHeld: Bool) {
        gone.forEach { stood[$0] = nil }
        gone.removeAll(keepingCapacity: true)
        let now: CGFloat = scroll.contentOffset.y
        let glides: Bool = scroll.isDragging || scroll.isDecelerating
        let offset: CGFloat = glides ? now : changed ?? now
        let grown: CGFloat = scroll.contentSize.height - height
        // Where the end was before this pass, also when the room under the rows has changed since the last one, or changes with it.
        let ended: CGFloat = min(end, height + scroll.adjustedContentInset.bottom - scroll.bounds.height)
        end = scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height
        defer {
            height = scroll.contentSize.height
            // Two rows never stand in one place. One that the lazy stack keeps out of sight does not tell where it went, and gives way.
            for (id, row) in stood where stands[id] == nil && stands.values.contains(where: { overlap($0, row) > min($0.height, row.height) / 2 }) {
                stood[id] = nil
            }
            stood.merge(stands) { _, now in now }
            stands.removeAll(keepingCapacity: true)
            (ways, pulled) = ([], 0)
        }
        // While the passes of a turn come the page is put back to what was read (`putsBack`), however far its rows went.
        if endIsHeld || !isTurned { turned = nil }
        guard turned == nil else { return }
        // Each step of a scroll the scroll view makes itself, to the top as the status bar is tapped, says where the page stands: moved
        // for a row beside that, the page stood off its way for one frame.
        if scroll.isScrollAnimating {
            if grown != 0 { join = .none }
            return
        }
        let place: CGFloat
        if endIsHeld {
            // The end's anchor follows a change by itself, but not each of two in one pass, nor one with the room under the rows.
            if join == .waits, grown != 0 { join = .none }
            guard height > 0, isAtEnd(distanceFromEnd: ended - offset), abs(now - end) > 0.5 else { return }
            place = end
        } else {
            let shift: CGFloat = went(in: scroll, since: glides || changed == nil ? now - ways.reduce(0, +) : offset, grown: grown)
            // Where the scroll view followed the rows itself, it went by as much, to a pixel.
            guard abs(shift) > 0.5, !ways.contains(where: { abs($0 - shift) <= 0.5 }) else { return }
            // Where the scroll view itself took the page in this pass: back to the end of a content that got shorter, in one step or in
            // several, and along with the bar over it as that got another height.
            let back: CGFloat = glides || changed == nil ? 0 : pulled
            let lift: CGFloat = bar - scroll.adjustedContentInset.top
            let slid: CGFloat = abs(now - lift - back - offset) < 1 ? lift : 0
            // Any other move was meant, a scroll to a row: Find in chat draws every row and goes to a match in one go.
            guard abs(now - slid - back - offset) < 1 else { return }
            place = (back < 0 ? min(offset + shift, end) : offset + shift) + slid
        }
        scroll.contentOffset.y = max(place, -scroll.adjustedContentInset.top)
        moved += Int(scroll.contentOffset.y.rounded()) - Int(offset.rounded())
    }

    private func overlap(_ one: CGRect, _ other: CGRect) -> CGFloat { min(one.maxY, other.maxY) - max(one.minY, other.minY) }

    /// How far what is read went in the transcript: the topmost row on the screen as the page stood at `above`, before it followed.
    private func went(in scroll: UIScrollView, since above: CGFloat, grown: CGFloat) -> CGFloat {
        let screen: ClosedRange<CGFloat> = above...(above + scroll.bounds.height)
        let top = stood.filter { $0.value.maxY > screen.lowerBound && $0.value.minY < screen.upperBound }.min { $0.value.minY < $1.value.minY }
        if join == .waits, grown != 0 { join = .came } else if join == .came, top != nil { join = .none }
        // A row that tells nothing has not moved.
        func went(_ row: (key: String, value: CGRect)) -> CGFloat { (stands[row.key] ?? row.value).minY - row.value.minY }
        guard join == .came else { return top.map(went) ?? 0 }
        guard let last = stood.max(by: { $0.value.minY < $1.value.minY }) else { return grown }
        // The last row is not made anew, and moves by what came above it, less what grew from the row being read down to it.
        let read: CGFloat = top?.value.minY ?? screen.lowerBound
        return stands.reduce(went(last)) { left, row in
            guard let before = stood[row.key], before.minY >= read, before.minY < last.value.minY else { return left }
            return left - (row.value.height - before.height)
        }
    }
}

/// Stands behind the transcript in its scroll view, and is laid out after the rows in the same pass.
struct HoldsTranscriptPlace: UIViewRepresentable {
    let place: TranscriptPlace
    /// Whether the scroll view holds its own end now, asked as rows move.
    let endIsHeld: () -> Bool
    /// Takes the page to a row that may not be made.
    let seek: (String) -> Void

    func makeUIView(context: Context) -> Probe { Probe(place: place) }

    func updateUIView(_ view: Probe, context: Context) { (view.endIsHeld, view.seek) = (endIsHeld, seek) }

    final class Probe: UIView {
        private let place: TranscriptPlace
        fileprivate var endIsHeld: () -> Bool = { true }
        fileprivate var seek: (String) -> Void = { _ in }
        private weak var scroll: UIScrollView?
        private var offset: CGFloat?
        /// How much room the bar over the page took as the page last went anywhere.
        private var bar: CGFloat = 0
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
            sizes = scroll?.observe(\.contentSize, options: [.prior, .old, .new]) { [weak self] scroll, change in
                MainActor.assumeIsolated {
                    if !change.isPrior, let was = change.oldValue?.width, was > 0, was != change.newValue?.width { self?.place.turns() }
                    guard change.isPrior, let self, self.offset == nil else { return }
                    self.offset = scroll.contentOffset.y
                    self.place.changes(in: scroll)
                    self.setNeedsLayout()
                }
            }
            ways = scroll?.observe(\.contentOffset, options: [.old, .new]) { [weak self] scroll, change in
                MainActor.assumeIsolated {
                    if scroll.isDragging || scroll.isDecelerating || scroll.isScrollAnimating { self?.place.goesOn() }
                    guard let self, let from = change.oldValue?.y, let to = change.newValue?.y else { return }
                    let (room, lift): (CGFloat, CGFloat) = (scroll.adjustedContentInset.bottom, self.bar - scroll.adjustedContentInset.top)
                    self.bar -= lift
                    let end: CGFloat = scroll.contentSize.height + room - scroll.bounds.height
                    // SwiftUI pulls the page back as well, to an end that leaves some of the room under the rows out.
                    let pulled: Bool = to < from && from > end - 1 && (end - room - 1...end + 1).contains(to) && abs(to - from - lift) > 0.5
                    self.place.pageWent(to - from, pulled: pulled)
                }
            }
        }

        override func layoutSubviews() {
            super.layoutSubviews()
            if let scroll {
                place.laidOut(in: scroll, from: offset, endIsHeld: endIsHeld())
                place.putsBack(in: scroll, seek: seek)
            }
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
