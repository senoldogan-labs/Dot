// The life of a question card on the phone (item 2689), as the daemon keeps it (`agent/question_cards.py`) and the page
// mirrors it (`static/js/cardstate.js`): open while it waits; then answered (an option tapped, an answer written on it,
// or a message written in the chat instead of pressing it), skipped (dismissed), replaced (the run asked the same
// question again), closed (the run closed it, as it needs no answer now, with its reason) or expired (anything else
// that ended it unanswered). The status says whether the card ended; who decided tells replaced, closed and expired
// apart.

import Foundation

/// Who ended a question card without a press on it (`CHAT_DECIDER`, `REPLACED_DECIDER` and `AGENT_DECIDER` of the
/// daemon's `agent/question_cards.py`).
public enum QuestionCardDeciders {
    /// The owner wrote in the chat instead of pressing the card; the message is the card's note.
    public static let chat: String = "chat"
    /// The run asked the same question again; the new card is the one to answer.
    public static let replaced: String = "replaced"
    /// The run closed the card itself (`close_question`); its reason is the card's note.
    public static let agent: String = "agent"
}

/// How a question card ended, or that it still waits.
public enum QuestionCardState: String, Sendable, Equatable, Hashable {
    case open
    case answered
    case skipped
    case replaced
    case closed
    case expired
}

/// The state of a card whose record has `status`, decided by `decidedBy` (`nil` while open). `nil` for a status this
/// phone does not know, from a newer daemon: the card is drawn as it was read, never as one end it may not have had.
/// Pure.
public func questionCardState(status: String, decidedBy: String?) -> QuestionCardState? {
    switch status {
    case "pending", "left":
        return .open
    case "approved":
        return .answered
    case "denied":
        return .skipped
    case "expired":
        if decidedBy == QuestionCardDeciders.replaced { return .replaced }
        if decidedBy == QuestionCardDeciders.agent { return .closed }
        return .expired
    default:
        return nil
    }
}

/// How an answered choice card shows its answer, as the web's `answeredRow` reads it (`choicecard.js`, item 2689): the
/// option whose label the note is, with its letter filled; an answer written in the chat, with the card's own words; or
/// any other answer, written on the card or on another screen, with its pencil.
public enum ChoiceCardAnswer: Sendable, Equatable, Hashable {
    case option(Int)
    case inChat
    case words(String)
}

/// The answer an answered card shows, from its note, who decided and its options; `picked` is the option this phone just
/// tapped, while its answer is on its way. A message that is exactly an option's label is that option, as on the web.
/// Pure.
public func choiceCardAnswer(
    note: String, decidedBy: String?, choices: [AskOption], picked: String?
) -> ChoiceCardAnswer {
    // The note with the spaces around it gone, as the web's `settle` trims it before `answeredRow` reads it.
    let answer: String = picked ?? note.trimmingCharacters(in: .whitespacesAndNewlines)
    if let at: Int = choices.firstIndex(where: { $0.label == answer }) { return .option(at) }
    if picked == nil, decidedBy == QuestionCardDeciders.chat { return .inChat }
    return .words(answer)
}
