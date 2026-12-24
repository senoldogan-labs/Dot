import DotEngine
import DotLook
import SwiftUI

/// The head of a chat with one speaker (item 2997, the owner's ask of 2026-12-09): the face of whom the chat is with, round and
/// centred, its name under it, at the very top of the conversation, where it scrolls away with the first messages. The web
/// draws the same (`.chat-hero`); a group chat has none, its faces stand beside its messages.
struct ChatHero: View {
    let id: String
    let look: AgentLook?
    let name: String
    /// Dot's mascot in place of the face (item 3067), in a truly empty chat with Dot alone; `nil` for every other
    /// chat, whose face stands as before. While it shows, the header's small mascot stands down.
    var mascot: (session: MascotSession, feed: MascotFeed, size: CGFloat)?

    var body: some View {
        VStack(spacing: Space.xs) {
            if let mascot {
                DotMascot(session: mascot.session, feed: mascot.feed, size: mascot.size)
            } else {
                BotFace(id: id, look: look, size: Metric.heroFace)
            }
            Text(name)
                .dotRole(.profileHeaderName)
                .foregroundStyle(Tone.text)
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity)
        .padding(.top, Space.l)
        .padding(.bottom, Space.xs)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(name)
        // The player itself is hidden from VoiceOver; the hero's value says the mascot's state instead, so the
        // state is heard where the clip is seen. A face has no state and keeps no value.
        .accessibilityValue(mascot.map { mascotStateWords($0.session.state) } ?? "")
        .accessibilityIdentifier("chat.hero")
    }
}
