import Foundation

// Where a held message stands with its reactions over it and its menu under it (item 2449), as the web's
// `messagefocus.js`. Pure.

/// Where a held message's group stands on the screen: its top and the height the message is shown at.
public struct FocusPlacement: Equatable, Sendable {
    public let top: Double
    public let messageHeight: Double

    public init(top: Double, messageHeight: Double) {
        self.top = top
        self.messageHeight = messageHeight
    }
}

/// Where the held message's group stands: its reactions (`bar` tall, 0 for none), the message (`height` tall, its top at
/// `top`) and its menu (`menu` tall), `gap` apart, between `viewTop` and `viewBottom`. The group keeps the message where
/// it was when it fits there; else it moves up or down as little as it can, and a message taller than the room left is
/// shown to that height from its start.
public func focusPlacement(top: Double, height: Double, bar: Double, menu: Double, gap: Double, viewTop: Double, viewBottom: Double) -> FocusPlacement {
    let barPart: Double = bar > 0 ? bar + gap : 0
    let menuPart: Double = menu > 0 ? menu + gap : 0
    let room: Double = max(0, viewBottom - viewTop - barPart - menuPart)
    let messageHeight: Double = min(height, room)
    let lowest: Double = viewBottom - (barPart + messageHeight + menuPart)
    return FocusPlacement(top: max(viewTop, min(top - barPart, lowest)), messageHeight: messageHeight)
}

/// The height to lay a view out by that was `measured` on the screen: a taller one than it `was` at once, a shorter one from a point on.
/// Where a view stands by its own measured height, that alone goes on without end (item 4484): SwiftUI rounds a height to the
/// screen's pixels by where the view stands, so 51 pt put a held message's reactions where they measured 51.33, and 51.33 put them
/// back where they measured 51. The taller one stands, as words that scroll in less room than they take move under the finger.
public func settledHeight(_ measured: Double, was: Double) -> Double {
    measured > was || was - measured >= 1 ? measured : was
}
