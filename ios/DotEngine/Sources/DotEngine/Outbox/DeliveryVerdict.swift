import Foundation

/// What the outbox does after a doing failed (item 2108): try it again after a wait, or stop and say why under the
/// message, with Try again. A doing never waits in silence for a failure that will not pass by itself.
public enum DeliveryVerdict: Sendable, Equatable {
    case again
    case refuse
    /// The address did not prove it holds the key (item 2957), so nothing was sent: the doing waits, uncounted, and goes
    /// once the address proves itself (fixed, the Mac updated, or the phone paired again, which clears the outbox).
    case hold
}

/// The most failures in a row a doing is tried again for when the Mac answered with a failure that may pass (a 5xx, 408,
/// 429): about seven seconds of waits, then the owner sees the Mac's own words and decides.
public let mostAnsweredFailures: Int = 3
/// The most failures in a row a doing is tried again for when no answer came while the link read as up (the request ran
/// out of time, the connection broke): about half a minute of waits. With the link down nothing is tried, so nothing is
/// counted: a message typed in a lift still waits for the link as long as it takes.
public let mostUnansweredFailures: Int = 5

/// Whether a 409's body is the daemon's word that the same key's first sending is still under way (`sending.py`),
/// read without regard to case, as the web reads it (`sendingAlready`).
public func isBeingSentAlready(_ body: String) -> Bool {
    body.lowercased().contains("being sent already")
}

/// The verdict on the `failures`-th failure in a row (1 for the first) of a doing (pure):
/// - 409 "being sent already": the Mac is still taking the same key's first sending; waited out, never counted.
/// - 507 (the Mac's disk is below the floor Dot keeps free) and 413 (too large): they do not pass by being asked again:
///   refused at once (the stall of 2026-11-28: a photo's upload refused with 507 was tried again unseen for minutes).
/// - Another 5xx, 408, 429: tried again up to ``mostAnsweredFailures`` times.
/// - No answer: tried again up to ``mostUnansweredFailures`` times.
/// - The proof's answer stopped it (another key's proof, a daemon with no `/api/proof`, an unreadable answer): held.
/// - Any other answer: refused.
public func deliveryVerdict(_ failure: DaemonRequestError, failures: Int) -> DeliveryVerdict {
    switch failure {
    case .status("/api/proof", _, _), .unproven, .proofUnanswered, .daemonTooOld: .hold
    case .status(_, 409, let body): isBeingSentAlready(body) ? .again : .refuse
    case .status(_, 507, _), .status(_, 413, _): .refuse
    case .status: failure.isRetryable && failures < mostAnsweredFailures ? .again : .refuse
    case .transport: failures < mostUnansweredFailures ? .again : .refuse
    case .undecodable: .refuse
    }
}

/// Whether the card's `record` holds the answer a phone sent (pure): the same yes or no, with the same words where it
/// had any.
public func holdsDecision(_ record: ApprovalRecord, approve: Bool, note: String) -> Bool {
    let words: String = note.trimmingCharacters(in: .whitespacesAndNewlines)
    guard record.status == (approve ? "approved" : "denied") else { return false }
    return words.isEmpty || record.note?.trimmingCharacters(in: .whitespacesAndNewlines) == words
}

/// Whether a message whose `attempt`-th try ended with `failure` may be at the Mac all the same (pure): no answer, one
/// that could not be read, a server error, or a refusal of a later try, whose first may have been taken (item 3708). A
/// full disk (507) is a refusal: the Mac says it before it takes anything.
public func mayHaveArrived(_ failure: DaemonRequestError, attempt: Int) -> Bool {
    switch failure {
    case .transport, .undecodable: true
    case .status(_, let code, _): (code >= 500 && code != 507) || attempt > 1
    case .unproven, .proofUnanswered, .daemonTooOld: false
    }
}
