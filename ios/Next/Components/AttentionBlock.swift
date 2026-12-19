import DotEngine
import SwiftUI

/// The attention block (item 2777): what Dot needs from the owner, or that its work is not fully verified, said once in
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

/// Whether the end of a run stands as the attention block: it waits on the owner, ended partly done or ended not
/// verified (item 2777). A failure, a stop, a cut-off and a usage limit stay the one plain line of the run end card.
func endStandsAsAttention(status: String, partial: Bool, unverified: Bool, cutOff: Bool) -> Bool {
    !cutOff && (status == waitingEnd || partial || unverified)
}
