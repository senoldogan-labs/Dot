import DotEngine
import SwiftUI

/// The conversation's choice card (item 2457, the owner's screenshots of another assistant, 2026-12-02): a question Dot
/// asked while its run works, with options of which one is picked, stands where it was asked rather than in the dock.
/// Its question and an ✕, its options lettered A, B, C, and under it "Or answer in the chat below". A tap answers at
/// once, while the run goes on; the ✕ dismisses it, and the run is told to pick itself. Answered, it folds to its
/// question and the option chosen, its letter filled; dismissed, to its question and "Skipped". Its other ends (item
/// 2689, the web's `choicecard.js` and `cardstate.js`) fold it too: answered by a message written in the chat instead,
/// to "Answered in the chat"; asked again, to "Replaced by the same question below"; closed by the run, to "No longer
/// needed" and its reason; ended any other way, to "No longer open". A folded card has no buttons.
struct ChoiceCard: View {
    let anchor: AskAnchor
    /// The ask while it waits for its answer; `nil` once it is decided, or while the chat's asks are not read yet.
    let entry: DockEntry?
    let decide: (_ ask: Ask, _ approve: Bool, _ note: String) -> Void
    /// What was picked here while the answer is on its way: an option's label, or "" for a dismissal.
    @State private var picked: String?

    private var ask: Ask? { folded == nil && entry?.phase.answerable == true ? entry?.ask : nil }

    /// How the card ended, `nil` while it is open (item 2689): read from its status and who decided, as the web reads
    /// its record (`questionCardState`, mirroring the daemon's `card_state`).
    private var folded: QuestionCardState? {
        if let picked { return picked.isEmpty ? .skipped : .answered }
        guard let state: QuestionCardState = anchor.cardState, state != .open else { return nil }
        return state
    }

    /// What the run closed the card for, with the spaces around it gone.
    private var closedReason: String { anchor.note.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            VStack(alignment: .leading, spacing: Space.xxs) {
                HStack(alignment: .top, spacing: Space.xs) {
                    Text(anchor.summary).textRole(.body).fontWeight(.semibold)
                        .foregroundStyle(folded == nil ? Tone.text : Tone.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.top, Space.s)
                    if let ask {
                        Button {
                            picked = ""
                            decide(ask, false, "")
                        } label: {
                            Image(systemName: "xmark").font(.body).foregroundStyle(Tone.secondary)
                                .frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(String(localized: "Dismiss; Dot picks itself", comment: "Choice card: the ✕ that dismisses Dot's question, so Dot picks an option itself"))
                        .accessibilityIdentifier("choiceCard.dismiss")
                    }
                }
                if let folded {
                    foldedRow(folded)
                } else {
                    options
                }
            }
            .padding(.leading, Space.m)
            .padding(.trailing, Space.xs)
            .padding(.bottom, Space.xs)
            .background(Tone.chatCard, in: rounded(Radius.bubble))
            if ask != nil {
                Text(String(localized: "Or answer in the chat below", comment: "Choice card: under Dot's question, the owner may write an answer of their own instead"))
                    .textRole(.caption).foregroundStyle(Tone.tertiary).padding(.horizontal, Space.m)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// The question's options while it waits, each lettered and a tap answering it.
    @ViewBuilder private var options: some View {
        ForEach(Array(anchor.choices.enumerated()), id: \.offset) { index, option in
            Button {
                guard let ask else { return }
                picked = option.label
                decide(ask, true, option.label)
            } label: {
                optionRow(index: index, option: option)
            }
            .buttonStyle(.plain)
            .disabled(ask == nil)
            .accessibilityIdentifier("choiceCard.option.\(index)")
        }
    }

    /// The card once it ended, in the web's words: the option chosen, the answer written in the chat, or how it ended
    /// without one.
    @ViewBuilder private func foldedRow(_ state: QuestionCardState) -> some View {
        switch state {
        case .answered:
            answeredRow
        case .skipped:
            line(String(localized: "Skipped", comment: "Transcript anchor: a question or hand-off skipped"))
        case .replaced:
            line(String(localized: "Replaced by the same question below", comment: "Choice card: the run asked the same question again, and the new card below is the one to answer"))
        case .closed:
            line(
                closedReason.isEmpty
                    ? String(localized: "No longer needed", comment: "Choice card: the run closed the question it no longer needs answered, with no reason")
                    : String(localized: "No longer needed: \(closedReason)", comment: "Choice card: the run closed the question it no longer needs answered; the argument is why"))
        case .expired:
            line(String(localized: "No longer open", comment: "Choice card: a question that ended without an answer, its chat rewound or its time run out"))
        case .open:
            EmptyView()
        }
    }

    /// Answered: an option's letter filled when the note is exactly its label; a message written in the chat otherwise,
    /// with the card's own words; any other answer, written on the card or on another screen, with its pencil. The rule
    /// is `choiceCardAnswer`, beside the card's states.
    @ViewBuilder private var answeredRow: some View {
        switch choiceCardAnswer(note: anchor.note, decidedBy: anchor.decidedBy, choices: anchor.choices, picked: picked) {
        case .option(let at):
            answerRow(label: anchor.choices[at].label) {
                LetterBox(letter: letter(at), filled: true)
            }
        case .inChat:
            answerRow(
                label: String(localized: "Answered in the chat", comment: "Choice card: the owner answered Dot's question by writing in the chat, not by pressing the card")
            ) {
                Image(systemName: "bubble.left").font(.footnote).foregroundStyle(Tone.secondary).frame(width: 26)
                    .accessibilityHidden(true)
            }
        case .words(let words):
            answerRow(label: words) {
                Image(systemName: "pencil").font(.footnote).foregroundStyle(Tone.secondary).frame(width: 26)
                    .accessibilityHidden(true)
            }
        }
    }

    /// One answered row: the answer's mark in the card's slot, then its words.
    private func answerRow<Mark: View>(label: String, @ViewBuilder mark: () -> Mark) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Space.m) {
            mark()
            Text(label).textRole(.body).foregroundStyle(Tone.secondary)
        }
        .frame(minHeight: Metric.hit, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    /// One quiet line of how the card ended without an answer.
    private func line(_ text: String) -> some View {
        Text(text).textRole(.body).foregroundStyle(Tone.secondary)
            .frame(minHeight: Metric.hit, alignment: .leading)
    }

    private func letter(_ index: Int) -> String {
        String(UnicodeScalar(UInt8(65 + min(index, 25))))
    }

    private func optionRow(index: Int, option: AskOption) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Space.m) {
            LetterBox(letter: letter(index), filled: false)
            VStack(alignment: .leading, spacing: 2) {
                Text(option.recommended ? String(localized: "\(option.label) (Recommended)", comment: "Ask dock: the option Dot recommends; the argument is its label") : option.label)
                    .textRole(.body).foregroundStyle(Tone.text)
                if !option.detail.isEmpty {
                    Text(option.detail).textRole(.footnote).foregroundStyle(Tone.secondary)
                }
            }
            Spacer(minLength: 0)
        }
        .frame(minHeight: Metric.hit)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

}

/// An option's letter in its small box; filled once that option was chosen.
private struct LetterBox: View {
    let letter: String
    let filled: Bool

    var body: some View {
        Text(letter).textRole(.caption).fontWeight(.semibold)
            .foregroundStyle(filled ? Tone.ground : Tone.secondary)
            .frame(width: 26, height: 26)
            .background(filled ? Tone.text : Tone.nested, in: rounded(6))
            .accessibilityHidden(true)
    }
}
