import DotEngine
import SwiftUI

/// A question beside the work that asked it. A tap or dismissal waits for the Mac; the Mac's record supplies its end.
struct ChoiceCard: View {
    let anchor: AskAnchor
    let entry: DockEntry?
    let reply: ChoiceReply?
    /// The words of the choice in the outbox, "" for a dismissal: what the card shows as picked after it was opened again.
    let waiting: String?
    let decide: (_ ask: Ask, _ approve: Bool, _ note: String) -> Void

    /// The option tapped here, drawn with its letter unfilled until the Mac's record fills it.
    @State private var tapped: String?

    private var picked: Int? { anchor.choices.firstIndex { $0.label == tapped ?? waiting } }

    private var display: ChoiceCardDisplay {
        choiceCardDisplay(state: anchor.cardState, phase: entry?.phase, reply: reply)
    }

    private var ask: Ask? {
        guard display == .options || display == .retry, entry?.phase.answerable == true else { return nil }
        return entry?.ask
    }

    /// What the run closed the card for, with the spaces around it gone.
    private var closedReason: String { anchor.note.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            VStack(alignment: .leading, spacing: Space.xxs) {
                HStack(alignment: .top, spacing: Space.xs) {
                    Text(anchor.summary).textRole(.body).fontWeight(.semibold)
                        .foregroundStyle(ask != nil ? Tone.text : Tone.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.top, Space.s)
                    if let ask {
                        Button {
                            tapped = nil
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
                switch display {
                case .options: options
                case .retry:
                    line(String(localized: "Your Mac didn’t confirm the response. You can try again.", comment: "Choice card: no final receipt; a still-open question can be answered again"))
                    options
                case .unconfirmed:
                    line(String(localized: "No confirmation from your Mac.", comment: "Choice card: no final receipt and no known open question to retry"))
                case .waiting:
                    if let picked { pickedRow(picked) }
                    // An answer sent while the phone is online is there in a moment: a line would only flash.
                    if picked == nil || entry?.phase != .submitting {
                        line(String(localized: "Waiting for your Mac to confirm…", comment: "Choice card: a choice or dismissal is pending, including while offline"))
                    }
                case .received:
                    if let picked {
                        pickedRow(picked)
                    } else {
                        line(String(localized: "Your Mac received the response.", comment: "Choice card: the Mac accepted the response; its transcript is catching up"))
                    }
                case .tooLate: lateLine
                case .ended(let state, let late):
                    foldedRow(state)
                    if late { lateLine }
                }
            }
            .padding(.leading, Space.m)
            .padding(.trailing, Space.xs)
            .padding(.bottom, Space.xs)
            .background(Tone.chatCard, in: rounded(Radius.bubble))
            if ask != nil {
                Text(String(localized: "Or reply in chat.", comment: "Choice card: under Dot's question, the owner may write an answer of their own instead"))
                    .textRole(.caption).foregroundStyle(Tone.tertiary).padding(.horizontal, Space.m)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var lateLine: some View {
        line(String(localized: "Your response came too late. The question had already ended.", comment: "Choice card: the Mac reported that this phone's response arrived after the question ended"))
    }

    /// The question's options while it waits, each lettered and a tap answering it.
    @ViewBuilder private var options: some View {
        ForEach(Array(anchor.choices.enumerated()), id: \.offset) { index, option in
            Button {
                guard let ask else { return }
                tapped = option.label
                decide(ask, true, option.label)
            } label: {
                optionRow(index: index, option: option)
            }
            .buttonStyle(.plain)
            .disabled(ask == nil)
            .accessibilityIdentifier("choiceCard.option.\(index)")
        }
    }

    /// The option picked, before the Mac's record says that it is the answer.
    private func pickedRow(_ at: Int) -> some View {
        answerRow(label: anchor.choices[at].label) { LetterBox(letter: letter(at), filled: false) }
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
        switch choiceCardAnswer(note: anchor.note, decidedBy: anchor.decidedBy, choices: anchor.choices) {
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
