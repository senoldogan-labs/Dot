import SwiftUI
import UIKit

// A tap outside what stands open closes it, and still does what it landed on (the composer's + menu): no layer lies
// over the screen to take it, a tap recognizer on the window hears it beside whatever it touched.

/// The views a tap outside spares, such as a menu's rows and the button that opens it.
@MainActor
final class SparedViews {
    let views: NSHashTable<UIView> = NSHashTable<UIView>.weakObjects()
}

/// Marks the frame it is laid behind as spared.
struct SparedGround: UIViewRepresentable {
    let spared: SparedViews

    func makeUIView(context: Context) -> UIView {
        let view: UIView = UIView()
        view.isUserInteractionEnabled = false
        spared.views.add(view)
        return view
    }

    func updateUIView(_ view: UIView, context: Context) {}
}

/// Calls `act` for a tap anywhere in its window outside the spared views, for as long as it stands.
struct TapOutside: UIViewRepresentable {
    let spared: SparedViews
    let act: () -> Void

    func makeUIView(context: Context) -> TapOutsideView { TapOutsideView(spared: spared, act: act) }

    func updateUIView(_ view: TapOutsideView, context: Context) { view.act = act }
}

final class TapOutsideView: UIView, UIGestureRecognizerDelegate {
    private let spared: SparedViews
    var act: () -> Void
    private let tap: UITapGestureRecognizer = UITapGestureRecognizer()

    init(spared: SparedViews, act: @escaping () -> Void) {
        self.spared = spared
        self.act = act
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        tap.addTarget(self, action: #selector(tapped))
        // The touch is the tapped view's too: a field takes the cursor, Send sends.
        tap.cancelsTouchesInView = false
        tap.delaysTouchesEnded = false
        tap.delegate = self
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { preconditionFailure("not made from a storyboard") }

    override func willMove(toWindow newWindow: UIWindow?) {
        super.willMove(toWindow: newWindow)
        window?.removeGestureRecognizer(tap)
        newWindow?.addGestureRecognizer(tap)
    }

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
        !spared.views.allObjects.contains { $0.window != nil && $0.bounds.contains(touch.location(in: $0)) }
    }

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
        true
    }

    @objc private func tapped() { act() }
}
