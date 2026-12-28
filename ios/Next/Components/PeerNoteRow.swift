import DotEngine
import SwiftUI

/// What another agent of the group told this one while it worked (item 4342): one compact row like a routine's, on the
/// agents' side, with the group's glyph, the agent's name and what it did; a tap unfolds its words, drawn as an answer is.
struct PeerNoteRow: View {
    let note: PeerNote
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?
    @State private var unfolded: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    /// Half the height of a capital letter at the row's text size.
    @ScaledMetric(relativeTo: .footnote) private var firstLineMiddle: CGFloat = 4.6

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Button {
                withAnimation(motionAnimation(.disclosure, reduceMotion: reduceMotion)) { unfolded.toggle() }
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: unfolded)
            } label: {
                head
            }
            .buttonStyle(.plain)
            .accessibilityValue(unfolded ? String(localized: "Open", comment: "VoiceOver: a folded row is open") : String(localized: "Folded", comment: "VoiceOver: a folded row is closed"))
            .accessibilityIdentifier("peerNote.head")
            if unfolded {
                AnswerBody(markdown: note.words, writing: false).padding(.leading, Space.m).accessibilityIdentifier("peerNote.body")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var head: some View {
        HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
            Symbol(name: note.finished ? "person.2" : "text.bubble", context: .row).foregroundStyle(Tone.secondary)
                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + firstLineMiddle }
                .accessibilityHidden(true)
            Text(peerNoteHead(note)).textRole(.footnote).foregroundStyle(Tone.text)
                .lineLimit(dynamicTypeSize.isAccessibilitySize ? 3 : 1).truncationMode(.tail)
            Symbol(name: unfolded ? "chevron.up" : "chevron.down", context: .chevron).foregroundStyle(Tone.glyph)
                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + firstLineMiddle }
                .accessibilityHidden(true)
        }
        .padding(.horizontal, Space.m)
        .padding(.vertical, Space.s)
        .frame(minHeight: Metric.hit)
        .background(Tone.nested, in: rounded(Metric.hit / 2))
        .contentShape(rounded(Metric.hit / 2))
    }
}

/// The folded line: "X Radar finished its part", or "X Radar wrote". Pure.
func peerNoteHead(_ note: PeerNote) -> String {
    note.finished
        ? String(localized: "\(note.sender) finished its part", comment: "Group chat: a folded line, another agent of the team ended its part and said so; the argument is its name")
        : String(localized: "\(note.sender) wrote", comment: "Group chat: a folded line, another agent of the team wrote to this one while both work; the argument is its name")
}
