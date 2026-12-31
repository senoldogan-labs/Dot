import SwiftUI
import UIKit

/// Keeps what stands under a lazy stack where it is on the screen while the stack changes its height (item 4468). A lazy stack
/// only estimates its rows out of sight, and goes on measuring them for seconds after a chat opened: the rows over a long
/// chat's last twenty stood at 14,470 pt in all, and a second later at 27,800. The scroll view leaves its offset as it is, so
/// all that is in sight moves by the whole change: the page went blank under a small drag and came back as a rubber band.
/// Only at its end, with that end's anchor on, does it hold (`EndHoldFollow`), and a finger takes the anchor away.
///
/// The offset moves with the height in the same layout pass, so no frame shows the one without the other, and a finger or a
/// glide goes on from there. Nothing is stored in SwiftUI's state: it moves once for a change and asks for none (item 1932).
/// What grows below, words as they are written, is not the stack's height and moves nothing (item 2110).
struct KeepsPlaceBelow: UIViewRepresentable {
    /// The first row under the stack. With another one, rows went over from the one to the other and nothing in sight moved.
    let below: String?
    /// Whether the scroll view holds its own end now, asked as the height changes.
    let endIsHeld: () -> Bool

    func makeUIView(context: Context) -> StackHeight { StackHeight() }

    func updateUIView(_ view: StackHeight, context: Context) {
        view.endIsHeld = endIsHeld
        if view.below != below { (view.below, view.height) = (below, nil) }
    }

    /// Stands behind the stack, as tall as it is.
    final class StackHeight: UIView {
        fileprivate var endIsHeld: () -> Bool = { true }
        fileprivate var below: String?
        fileprivate var height: CGFloat?
        private weak var scroll: UIScrollView?
        /// The offset as the content's size changes.
        private var offset: CGFloat?
        private var sizes: NSKeyValueObservation?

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
            defer { (height, offset) = (bounds.height, nil) }
            guard let height, height != bounds.height, !endIsHeld(), let scroll else { return }
            let stood: CGFloat = offset ?? scroll.contentOffset.y
            // A scroll view at rest is pulled back to the end of a content that got shorter; any other move in this pass was
            // meant, a scroll to a row.
            let end: CGFloat = scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height
            let pulledBack: Bool = stood > end && abs(scroll.contentOffset.y - end) < 1
            guard pulledBack || abs(scroll.contentOffset.y - stood) < 1 else { return }
            // With a row of the stack on the screen the scroll view keeps that row in its place itself.
            guard convert(bounds.origin, to: scroll).y + height <= stood else { return }
            scroll.contentOffset.y = stood + bounds.height - height
        }
    }
}
