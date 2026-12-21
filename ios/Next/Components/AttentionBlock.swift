import DotEngine
import SwiftUI

/// The attention block (item 2777): that Dot's work is not fully verified, said once in
/// one component, as the web draws it (`js/attentionblock.js`, `.attention`): a quiet tint of the theme's own card with a
/// trace of its warning tone (`Tone.attentionFill`, never a colour of its own, so it reads in every theme and
/// appearance), the owner's bubble radius, a small icon in the warning tone and a quiet title over the words. No stroke,
/// as no surface of the app has one; the web's hairline is the platform's difference.
struct AttentionBlock<Actions: View>: View {
    let symbol: String
    let title: String
    let words: String?
    let titleIdentifier: String?
    private let actions: Actions

    init(symbol: String, title: String, words: String?, titleIdentifier: String? = nil, @ViewBuilder actions: () -> Actions) {
        self.symbol = symbol
        self.title = title
        self.words = words
        self.titleIdentifier = titleIdentifier
        self.actions = actions()
    }

    private var heading: some View {
        Text(verbatim: title).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                Symbol(name: symbol, context: .tool).foregroundStyle(Tone.warn)
                    .frame(width: Metric.iconSlot)
                    .accessibilityHidden(true)
                if let titleIdentifier { heading.accessibilityIdentifier(titleIdentifier) } else { heading }
            }
            if let words, !words.isEmpty {
                // The whole ask stands, wrapped to the width the block has, selectable (a code to copy).
                Text(words).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            actions
        }
        .padding(.horizontal, Space.m)
        .padding(.vertical, Space.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.attentionFill, in: rounded(Radius.bubble))
        .accessibilityElement(children: .contain)
    }
}

/// A system notice in the transcript (item 3783, the owner's shake report): centred, no background and no icon, in
/// the stronger ink, as a messaging app says a thing that happened. "Waiting for you" and a refusal stand so; the
/// words under the title (what the wait needs) centre with it and stay selectable, and VoiceOver reads both.
struct CentredNotice: View {
    let title: String
    let words: String?
    let titleIdentifier: String?
    let titleTraits: AccessibilityTraits

    var body: some View {
        VStack(alignment: .center, spacing: Space.xxs) {
            if let titleIdentifier { heading.accessibilityIdentifier(titleIdentifier) } else { heading }
            if let words, !words.isEmpty {
                Text(words).textRole(.footnote).foregroundStyle(Tone.text).textSelection(.enabled)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.horizontal, Space.m)
        .padding(.vertical, Space.xs)
        .frame(maxWidth: .infinity, alignment: .center)
        .accessibilityElement(children: .contain)
    }

    private var heading: some View {
        Text(verbatim: title).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text)
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(titleTraits)
    }
}

/// Whether the end of a run stands as the centred notice: it waits on the owner (item 3783). A cut-off end keeps
/// its plain line and its Continue.
func endStandsAsCentredNotice(status: String, cutOff: Bool) -> Bool {
    !cutOff && status == waitingEnd
}

/// Whether an ask anchor stands as the centred notice: a secret or an approval was refused (item 3783). A skipped
/// question or hand-off, and every other anchor (allowed, answered, still waiting in the dock), keeps its quiet
/// left-aligned row.
func anchorStandsAsCentredNotice(status: String, severity: String) -> Bool {
    status == "denied" && severity != "question" && severity != "handoff"
}

/// Whether the end of a run stands as the attention block: it ended partly done or not verified (item 2777; a wait
/// on the owner is the centred notice since item 3783). A failure, a stop, a cut-off and a usage limit stay the one
/// plain line of the run end card.
func endStandsAsAttention(status: String, partial: Bool, unverified: Bool, cutOff: Bool) -> Bool {
    !cutOff && (partial || unverified)
}
