import DotEngine
import SwiftUI

/// How much of its tag colour a mention's capsule wears over the chat's ground (item 3778): pale enough that the ink
/// over it keeps at least 9:1 for every body colour in the themes with the chat look, and over 4.5:1 in the others.
private let mentionWash: Double = 0.22

/// One mention as a tag (item 3778, the rule is DotEngine's `mentionTags`): the bot's (or the team's) small face
/// before its name, on its own colour washed pale. The face is the one mascot component (item 3627); a team wears the
/// face its id draws. The capsule stands on the chat's own ground wherever it is, the owner's solid bubble too: on the
/// ink of that bubble an ink or cream body (Dot's among them) would vanish, as would the words' contrast.
struct MentionChip: View {
    let tag: MentionTag

    var body: some View {
        HStack(spacing: Space.xxs) {
            // Dot wears its saved look through DotFace, as the `@` panel's row does; a bot its own, a team the
            // face its id draws.
            if tag.id == dotAgentId {
                DotFace(size: 16)
            } else {
                BotFace(id: tag.id, look: tag.look, size: 16)
            }
            Text(tag.token)
                .textRole(.label)
                .fontWeight(.semibold)
                .foregroundStyle(Tone.text)
                .lineLimit(1)
        }
        .padding(.horizontal, Space.xs)
        .padding(.vertical, Space.xxs)
        .background {
            Capsule()
                .fill(Tone.chatGround)
                .overlay(Capsule().fill(botLook(id: tag.id, look: tag.look).1.color.opacity(mentionWash)))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(tag.name)
        .accessibilityIdentifier("mention.\(tag.token)")
    }
}

/// Some words' mention tags in one row: as wide as the tags while they fit, so an owner's bubble still hugs its
/// words, and scrolling sideways when they do not.
struct MentionChips: View {
    let tags: [MentionTag]

    var body: some View {
        ViewThatFits(in: .horizontal) {
            row
            ScrollView(.horizontal, showsIndicators: false) { row }
        }
    }

    private var row: some View {
        HStack(spacing: Space.xs) {
            ForEach(tags) { tag in MentionChip(tag: tag) }
        }
    }
}
