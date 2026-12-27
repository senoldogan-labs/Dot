import DotEngine
import SwiftUI
import UIKit

// Social posts a run showed (`show_cards`, kind "post", item 2188), drawn as the web's `postcard.js` draws them and as
// their platform sets a post rather than as a report: a row of cards that scrolls sideways and stops on a card, the next
// one peeking in. Each card is the account's round face, its name (or "Posted" / "Draft" for the owner's own) over its
// handle, a copy button, the text as written, a quiet note, and its action across the foot. A posted post has "Open on
// X". A draft has "Use this draft" in the card's menu, which puts the words in the composer and sends nothing. A reply
// carries the post it answers above it, the two faces joined by a thread line.

/// A row of post cards. The cards of the row are as tall as the tallest, so their actions line up.
struct ShownPostsCard: View {
    let posts: ShownPosts
    /// Puts a draft's words in the composer (never over a half-written message).
    let use: (String) -> Void
    /// Says a copy was made.
    let copied: () -> Void

    var body: some View {
        ScrollView(.horizontal) {
            HStack(alignment: .top, spacing: Space.s) {
                ForEach(posts.posts) { post in
                    PostCard(post: post, use: use, copied: copied)
                        .frame(width: posts.posts.count == 1 ? Self.single : Self.width)
                        .frame(maxHeight: .infinity, alignment: .top)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .scrollTargetLayout()
        }
        .scrollTargetBehavior(.viewAligned)
        .scrollIndicators(.hidden)
        // The next card is seen to the screen's edge, as the strip of pictures is.
        .scrollClipDisabled()
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Posts", comment: "VoiceOver: a row of social post cards in the chat"))
        .accessibilityIdentifier("shownPosts")
    }

    /// A card's width in a row: one in sight with the next peeking in at a phone's width.
    static let width: CGFloat = 300
    /// A card alone in its row.
    static let single: CGFloat = 340
}

/// One post card.
private struct PostCard: View {
    let post: ShownPosts.Post
    let use: (String) -> Void
    let copied: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Space.m) {
            if let replied = post.inReplyTo {
                HStack(alignment: .top, spacing: Space.s) {
                    VStack(spacing: Space.xxs) {
                        PostFace(author: replied.author, fallback: post.platformName)
                        // The thread line, from the answered post's face down to the answer's.
                        Capsule().fill(Tone.separator).frame(width: 2).frame(maxHeight: .infinity)
                    }
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        RepliedName(author: replied.author)
                        Text(replied.text)
                            .textRole(.body).foregroundStyle(Tone.text)
                            .lineLimit(8)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .accessibilityElement(children: .combine)
                HStack(alignment: .top, spacing: Space.s) {
                    PostFace(author: post.author, fallback: label)
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        HStack(alignment: .top) {
                            OwnName(label: label, handle: post.author.handleText)
                            Spacer(minLength: Space.xs)
                            tools
                        }
                        words
                    }
                }
            } else {
                HStack(alignment: .center, spacing: Space.s) {
                    PostFace(author: post.author, fallback: label)
                    OwnName(label: label, handle: post.author.handleText)
                    Spacer(minLength: Space.xs)
                    tools
                }
                words
            }
            if let note = post.note {
                Text(note).textRole(.label).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            foot
        }
        .padding(Space.l)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Tone.chatCard, in: rounded(Radius.section - 4))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("postCard")
    }

    /// The name line of the owner's own post: their name, else "Posted" or "Draft".
    private var label: String {
        if let name = post.author.name { return name }
        return post.state == .posted
            ? String(localized: "Posted", comment: "Name line of the owner's own post card in the chat once it is posted")
            : String(localized: "Draft", comment: "Name line of the owner's own post card in the chat while it is a draft")
    }

    private var words: some View {
        Text(post.text)
            .textRole(.body).foregroundStyle(Tone.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier("postText")
    }

    /// The copy button, and a draft's menu beside it.
    @ViewBuilder private var tools: some View {
        HStack(spacing: 0) {
            copy
            if post.state == .draft { menu }
        }
        .padding(.vertical, -Space.s)
        .padding(.trailing, -Space.s)
    }

    private var copy: some View {
        Button {
            UIPasteboard.general.string = post.text
            copied()
        } label: {
            Image(pen: "doc.on.doc").font(.body).foregroundStyle(Tone.glyph)
                .frame(width: Metric.hit, height: Metric.hit)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(String(localized: "Copy the post", comment: "VoiceOver: the copy button of a post card in the chat"))
        .accessibilityIdentifier("postCopy")
    }

    private var menu: some View {
        Menu {
            Button {
                use(post.text)
            } label: { AppMenuLabel(String(localized: "Use this draft", comment: "Post card menu: puts the draft's words in the composer"), systemImage: "pencil") }
            .accessibilityIdentifier("postUse")
        } label: {
            Image(pen: "ellipsis").font(.body).foregroundStyle(Tone.glyph)
                .frame(width: Metric.hit, height: Metric.hit)
                .contentShape(Rectangle())
        }
        .accessibilityLabel(String(localized: "More for this post", comment: "VoiceOver: the menu button of a post card in the chat"))
        .accessibilityIdentifier("postMore")
    }

    // MARK: The foot

    /// A posted post's way to its page on the platform; a draft has no foot.
    @ViewBuilder private var foot: some View {
        if post.state == .posted, let url = post.url {
            Link(destination: url) {
                Text(String(localized: "Open on \(post.platformName)", comment: "Post card button: opens the posted post on its platform; argument the platform"))
                    .textRole(.label).fontWeight(.semibold).foregroundStyle(Tone.text)
                    .frame(maxWidth: .infinity, minHeight: Metric.hit)
                    .background(Tone.nested, in: rounded(Radius.inner))
                    .contentShape(rounded(Radius.inner))
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("postOpen")
        }
    }
}

/// The owner's name line: the label (bold) over the handle (quiet).
private struct OwnName: View {
    let label: String
    let handle: String

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(label).textRole(.body).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(1)
            if !handle.isEmpty {
                Text(handle).textRole(.label).foregroundStyle(Tone.secondary).lineLimit(1)
            }
        }
    }
}

/// The answered post's name line: name, verified mark and handle on one line.
private struct RepliedName: View {
    let author: ShownPosts.Author

    var body: some View {
        let name: String = author.name ?? author.handleText
        let verified: String = String(localized: "Verified", comment: "VoiceOver: the verified mark beside an account's name on a post card")
        HStack(spacing: Space.xxs) {
            Text(name).textRole(.body).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(1)
                .layoutPriority(1)
                .accessibilityLabel(author.verified ? "\(name), \(verified)" : name)
            if author.verified {
                Image(pen: "checkmark.seal.fill").font(.footnote).foregroundStyle(Color(uiColor: .systemBlue))
            }
            if author.name != nil {
                Text(author.handleText).textRole(.label).foregroundStyle(Tone.secondary).lineLimit(1)
            }
        }
        .frame(minHeight: PostFace.side)
    }
}

/// An account's round face: its stored avatar, decoded small once (`AppModel.avatar`), else its first letter.
private struct PostFace: View {
    let author: ShownPosts.Author
    let fallback: String
    @Environment(AppModel.self) private var model: AppModel
    @State private var image: UIImage?

    static let side: CGFloat = 40

    var body: some View {
        ZStack {
            if let image {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                Tone.nested
                Text(String((author.name ?? (author.handle.isEmpty ? fallback : author.handle)).prefix(1)).uppercased())
                    .font(.system(size: Self.side * 0.42, weight: .semibold)).foregroundStyle(Tone.text)
            }
        }
        .frame(width: Self.side, height: Self.side)
        .clipShape(Circle())
        .accessibilityHidden(true)
        .task(id: author.avatar) {
            guard let name = author.avatar else { return }
            image = await model.avatar(named: name)
        }
    }
}
