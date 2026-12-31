import SwiftUI

/// How far a newly arrived message starts below its place, in points. Reduce Motion keeps it still.
func messageRiseOffset(reduceMotion: Bool) -> CGFloat {
    reduceMotion ? 0 : 10
}

/// The spring a newly arrived message rises on, or none under Reduce Motion.
func messageRiseAnimation(reduceMotion: Bool) -> Animation? {
    if reduceMotion { return nil }
    return .spring(duration: 0.38, bounce: 0.12)
}

/// Whether this block rises into the chat (item 4127). Opening seeds the rows already there; only a new last one rises,
/// and no stretch of steps, which come one after another. Load earlier adds rows above the last, which stay still. Pure.
func messageRises(id: String, lastId: String?, arrived: Set<String>, seeded: Bool) -> Bool {
    guard seeded, id == lastId, !arrived.contains(id) else { return false }
    return !id.hasPrefix("steps:")
}

/// A newly arrived message bubble fades and rises into place. Reduce Motion shows it at once.
struct MessageEntrance: ViewModifier {
    let play: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @State private var shown: Bool

    init(play: Bool) {
        self.play = play
        _shown = State(initialValue: !play)
    }

    func body(content: Content) -> some View {
        content
            .opacity(shown ? 1 : 0)
            .offset(y: shown ? 0 : messageRiseOffset(reduceMotion: reduceMotion))
            .onAppear {
                guard play, !shown else {
                    shown = true
                    return
                }
                if let animation = messageRiseAnimation(reduceMotion: reduceMotion) {
                    withAnimation(animation) { shown = true }
                } else {
                    shown = true
                }
            }
    }
}

extension View {
    /// Rise this row if it is a newly arrived last message (item 4127).
    func messageEntrance(play: Bool) -> some View {
        modifier(MessageEntrance(play: play))
    }
}
