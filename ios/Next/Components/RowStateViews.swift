import DotEngine
import SwiftUI

/// The words a row says for where it stands (item 1920), `nil` at rest (the row then shows its last line).
func rowStateWords(_ state: RowState) -> String? {
    switch state {
    case .needsYou: String(localized: "Needs you", comment: "Chat row: an approval, a question or a secret waits for the owner")
    case .working: String(localized: "Working", comment: "Chat row: a run of the chat is at work")
    case .waitingOnHelpers(let count):
        String(localized: "Waiting for \(count) helpers", comment: "Chat row: the run waits for its helpers; the argument is how many")
    case .waiting(let what): String(localized: "Waiting · \(what)", comment: "Chat row: something works for the chat in the background; the argument names it")
    case .rest: nil
    }
}

/// A row's second line (item 1920): where it stands when something is going on, else its last line. What waits on the
/// owner is the strongest, in the accent; work in progress shimmers as the work log's live line does; what waits in
/// the background is quiet.
struct RowStateLine: View {
    let state: RowState
    let preview: String
    let lineLimit: Int

    var body: some View {
        switch state {
        case .needsYou:
            Text(rowStateWords(state) ?? "").textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.action).lineLimit(lineLimit)
        case .working, .waitingOnHelpers:
            Text((rowStateWords(state) ?? "") + "…").textRole(.footnote).lineLimit(lineLimit).modifier(Shimmer())
        case .waiting:
            Text(rowStateWords(state) ?? "").textRole(.footnote).foregroundStyle(Tone.tertiary).lineLimit(lineLimit)
        case .rest:
            Text(preview).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(lineLimit)
        }
    }
}

/// A row's top right (items 1920 and 3519): its time, always shown; where the chat stands is its second line's word.
struct RowTrailing: View {
    let time: String

    var body: some View {
        Text(time).textRole(.label).foregroundStyle(Tone.tertiary).tabularNumbers()
    }
}
