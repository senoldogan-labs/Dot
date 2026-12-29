import SwiftUI

/// A menu that is made again only when `drawn`, all that its items and its face are drawn from, changes (item 4423). The
/// asks dock is drawn again while a task works, and a menu made anew under the finger lets the tap on an item go.
/// Use it with `.equatable()`.
struct SteadyMenu<Items: View, Face: View>: View, Equatable {
    let drawn: [String]
    @ViewBuilder let items: () -> Items
    @ViewBuilder let face: () -> Face

    nonisolated static func == (one: Self, other: Self) -> Bool { one.drawn == other.drawn }

    var body: some View { Menu(content: items, label: face) }
}
