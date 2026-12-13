import DotEngine
import DotLook
import SwiftUI

// Dot's welcome on an empty Dot (item 2185, the phone's side of item 2184): in Dot's new chat while there is no chat
// at all, the line under Dot's face is a message in Dot's own voice that streams in word by word, written by the app (no
// model is called), once for an empty Dot and at once after that or with Reduce Motion.

/// The welcome's words: Dot's name in them.
func welcomeWords(name: String) -> String {
    String(
        localized: "Hi! I'm \(name). I work for you on your Mac, even while you're away. Let's get started — what would you like me to do?",
        comment: "Welcome of an empty Dot, streamed under its face in a new chat; the argument is what the owner calls Dot")
}

/// The message, streamed into place. The task that streams it ends with the last word, or when the view goes.
struct WelcomeMessage: View {
    let text: String
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @AppStorage(PrefKey.welcomeStreamed) private var streamed: Bool = false
    @State private var shown: String = ""

    var body: some View {
        // The whole text sets the height from the start, so the composer under it does not move as the words come.
        Text(text)
            .hidden()
            .overlay(alignment: .top) { Text(shown).frame(maxWidth: .infinity) }
            .textRole(.body)
            .foregroundStyle(Tone.text)
            .multilineTextAlignment(.center)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(text)
            .accessibilityIdentifier("welcome.message")
            .task(id: text) { await stream() }
    }

    private func stream() async {
        if reduceMotion || streamed {
            shown = text
            return
        }
        streamed = true
        shown = ""
        let chunks: [String] = welcomeChunks(text)
        let pauses: [Int] = welcomePauses(chunks)
        for (chunk, pause) in zip(chunks, pauses) {
            shown += chunk
            do {
                try await Task.sleep(for: .milliseconds(pause))
            } catch {
                // The view went: what is left is written at once, should it come back drawn from this state.
                shown = text
                return
            }
        }
    }
}

/// Fixed drafts are shown without animation. Choosing one only fills the composer's text.
struct ChatStarterList: View {
    let cards: [ChatStarter]
    let fill: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Text(String(localized: "What I can do for you", comment: "Suggestions above an empty composer"))
                .dotRole(.sectionHeader).foregroundStyle(Tone.secondary)
                .accessibilityAddTraits(.isHeader)
            ScrollView {
                VStack(spacing: Space.xs) {
                    ForEach(cards, id: \.self) { card in
                        Button { fill(card.prompt) } label: {
                            HStack(spacing: Space.s) {
                                Symbol(name: card.glyph, context: .row).foregroundStyle(Tone.secondary)
                                    .frame(width: Metric.iconSlot).accessibilityHidden(true)
                                Text(card.title).textRole(.body).foregroundStyle(Tone.text)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .padding(.horizontal, Space.m)
                            .frame(minHeight: Metric.hit)
                            .background(Tone.card, in: RoundedRectangle(cornerRadius: Radius.inner))
                            .overlay(RoundedRectangle(cornerRadius: Radius.inner).strokeBorder(Tone.separator, lineWidth: Space.hair))
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("chatStarter.\(card.rawValue)")
                    }
                }
            }
            .frame(maxHeight: 225)
        }
        .padding(.horizontal, Space.gutter)
        .padding(.bottom, Space.s)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chatStarters")
    }
}

private extension ChatStarter {
    var glyph: String {
        switch self {
        case .mail: "envelope"
        case .calendar: "calendar"
        case .downloads: "arrow.down.circle"
        case .cartoon: "paintbrush"
        case .week: "list.bullet"
        case .draft: "pencil"
        case .ideas: "lightbulb"
        case .explain: "bubble.left"
        }
    }

    var title: String {
        switch self {
        case .mail: String(localized: "Summarise today's email", comment: "Empty chat suggestion title")
        case .calendar: String(localized: "Check today's calendar", comment: "Empty chat suggestion title")
        case .downloads: String(localized: "Tidy my Downloads", comment: "Empty chat suggestion title")
        case .cartoon: String(localized: "Draw a little cartoon", comment: "Empty chat suggestion title")
        case .week: String(localized: "Plan my week", comment: "Empty chat suggestion title")
        case .draft: String(localized: "Draft a message", comment: "Empty chat suggestion title")
        case .ideas: String(localized: "Think through an idea", comment: "Empty chat suggestion title")
        case .explain: String(localized: "Explain something simply", comment: "Empty chat suggestion title")
        }
    }

    var prompt: String {
        switch self {
        case .mail: String(localized: "Read today's email and tell me what needs an answer. Don't send anything.", comment: "Empty chat suggestion prompt")
        case .calendar: String(localized: "Tell me what's on my calendar today and what I should prepare for.", comment: "Empty chat suggestion prompt")
        case .downloads: String(localized: "Look at my Downloads folder and suggest how to tidy it. Don't move or delete anything yet.", comment: "Empty chat suggestion prompt")
        case .cartoon: String(localized: "Help me make a simple cartoon as a drawing. Ask me what to draw first.", comment: "Empty chat suggestion prompt")
        case .week: String(localized: "Help me make a simple plan for the week. Start by asking what matters most.", comment: "Empty chat suggestion prompt")
        case .draft: String(localized: "Help me draft a message. Ask who it's for and what I want to say. Don't send it.", comment: "Empty chat suggestion prompt")
        case .ideas: String(localized: "Help me think through an idea. Ask me to describe it, then suggest where to start.", comment: "Empty chat suggestion prompt")
        case .explain: String(localized: "Ask what I'd like to understand, then explain it in plain language with one example.", comment: "Empty chat suggestion prompt")
        }
    }
}
