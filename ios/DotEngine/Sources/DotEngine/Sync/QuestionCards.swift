// The life of a question card on the phone (item 2689), as the daemon keeps it (`agent/question_cards.py`):
// open while it waits; then answered (an option tapped, an answer written on it,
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

/// A choice card displays the answer in its Mac record, never the label of an unconfirmed tap.
public func choiceCardAnswer(note: String, decidedBy: String?, choices: [AskOption]) -> ChoiceCardAnswer {
    let answer = note.trimmingCharacters(in: .whitespacesAndNewlines)
    if let at = choices.firstIndex(where: { $0.label == answer }) { return .option(at) }
    if decidedBy == QuestionCardDeciders.chat { return .inChat }
    return .words(answer)
}

/// No answer text is kept here. Only a receipt marks a choice as received by this Mac.
public enum ChoiceReply: String, Sendable {
    case attempted, received, tooLate, retry, unrecognized
}

/// The outbox already distinguishes a decision taken from one refused and read back. An open read-back is not an ending.
public func choiceReceipt(_ outcome: OutboxOutcome) -> (id: String, reply: ChoiceReply)? {
    let item: OutboxItem
    let reply: ChoiceReply
    switch outcome {
    case .answered(let sent, _): (item, reply) = (sent, .received)
    case .expired(let sent, let status):
        item = sent
        switch questionCardState(status: status, decidedBy: nil) {
        case .open: reply = .retry
        case nil: reply = .unrecognized
        default: reply = .tooLate
        }
    case .refused(let sent, _): (item, reply) = (sent, .retry)
    default: return nil
    }
    guard case .decision(let id, _, _, _, _, _) = item.action else { return nil }
    return (id, reply)
}

/// A visible choice may be tapped twice before the next drawing. Check its local phase before enqueuing, and its
/// outbox too: a reopened app can draw the cached question before the outbox picture has caught up.
public func hasPendingChoice(_ id: String, in outbox: [OutboxItem]) -> Bool { pendingChoice(id, in: outbox) != nil }

/// The words of the choice on its way to the Mac for the card `id`, "" for a dismissal; `nil` when none is.
public func pendingChoice(_ id: String, in outbox: [OutboxItem]) -> String? {
    for item in outbox where item.phase != .failed {
        if case .decision(let approval, _, _, _, let note, _) = item.action, approval == id { return note }
    }
    return nil
}

public func canBeginChoice(_ id: String, phase: AskPhase, reply: ChoiceReply?, outbox: [OutboxItem]) -> Bool {
    guard phase.answerable, !hasPendingChoice(id, in: outbox) else { return false }
    let display = choiceCardDisplay(state: .open, phase: phase, reply: reply)
    return display == .options || display == .retry
}

/// A successful receipt cannot be undone by the terminal conflict of a previously queued duplicate. Only the Mac's
/// transcript supplies the actual answer, including in this case.
public func choiceReplyAfterReceipt(_ current: ChoiceReply, _ receipt: ChoiceReply) -> ChoiceReply {
    if current == .received || receipt == .received { return .received }
    if current == .tooLate { return .tooLate }
    return receipt
}

public enum ChoiceCardDisplay: Sendable, Equatable {
    case options, waiting, received, retry, tooLate, unconfirmed
    case ended(QuestionCardState, late: Bool)
}

/// The Mac's transcript always wins, including when it arrives before the outbox receipt or the open-asks refresh.
public func choiceCardDisplay(state: QuestionCardState?, phase: AskPhase?, reply: ChoiceReply?) -> ChoiceCardDisplay {
    if let state, state != .open { return .ended(state, late: reply == .tooLate) }
    if reply == .tooLate { return .tooLate }
    if reply == .received { return .received }
    if phase == .submitting || phase == .queuedOffline { return .waiting }
    if reply == .unrecognized { return .unconfirmed }
    if reply == .attempted && phase == nil { return .waiting }
    if reply == .retry || reply == .attempted { return phase?.answerable == true ? .retry : .unconfirmed }
    if case .retry = phase { return .retry }
    return .options
}
