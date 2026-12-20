import Foundation

// The rules of a rewind whose answer the phone never saw (item 3531), pure so that they are tested without a screen.
// They follow the web's own (`rewindrules.js`, item 3073): the daemon rewinds the chat before it answers and keeps
// what it answered (`GET /api/runs/{id}/rewind`), so an edit or retry cut off between sending and the reply is
// settled by asking for that receipt, never by sending the rewind again and never by calling an unknown outcome
// unsent. Keeping the note of a rewind asked for, and putting its words back in the composer, are the app's part;
// what the daemon's answer means is decided here.

/// How long a rewind the daemon has no receipt for is waited for before it is taken to have never been made (the
/// web's `WAIT_FOR_ANSWER_MS`): the receipt is kept as soon as the chat is rewound, so a daemon that has had this
/// long and holds none was never asked, or refused before it rewound.
public let rewindWaitForAnswer: Double = 120

/// Whether the daemon, which has no receipt for a rewind asked for at `askedAt`, has had time to make one by `now`
/// (the web's `neverMade`). Both are seconds since 1970. Pure.
public func rewindNeverMade(askedAt: Double, now: Double) -> Bool {
    now - askedAt > rewindWaitForAnswer
}

/// Whether the failure of the request that asked for a rewind leaves it unknown whether the chat was rewound (the
/// web's `unknownWhether`): no answer at all, a timeout, a fault of the daemon's, or an answer that came back
/// unreadable, which means a 2xx arrived and the chat was rewound. Any other refusal is the daemon's word that it
/// made nothing, and a call the proof stopped was never sent. Pure.
public func unknownWhetherRewound(_ error: DaemonRequestError) -> Bool {
    switch error {
    case .transport, .undecodable: true
    case .status(_, let code, _): code == 408 || code >= 500
    case .unproven, .proofUnanswered, .daemonTooOld: false
    }
}

/// What is known of a rewind whose answer was lost, once the daemon has been asked for its receipt.
public enum RewindRecovery: Equatable, Sendable {
    /// The rewind landed: the receipt is what it answered, and its words and files go back to the owner. The
    /// rewind is never asked for again; a receipt that says files were left still proves the chat was rewound.
    case landed(RewindView)
    /// The daemon holds no receipt and has had time to make one: the chat was never rewound, so the note of the
    /// rewind can be let go and its words given back.
    case notLanded
    /// The daemon holds no receipt yet, but the wait is not over: it may still be making one. Ask again later;
    /// nothing is given back and nothing is let go meanwhile.
    case waiting
    /// The daemon could not be asked, or answered something that is not a receipt's absence: whether the chat was
    /// rewound is unknown, so the note is kept and the receipt asked for again when the Mac is reachable.
    case unknown(DaemonRequestError)
}

/// What a receipt read settles for a rewind asked for at `askedAt`, read at `now` (seconds since 1970): the receipt
/// itself is the landed rewind, its absence is `waiting` until the wait is over and `notLanded` after it, and a
/// failed read is `unknown`, never an absence. Pure.
public func rewindRecovery(receipt: Result<RewindView?, DaemonRequestError>, askedAt: Double, now: Double) -> RewindRecovery {
    switch receipt {
    case .success(let cut?): .landed(cut)
    case .success(nil): rewindNeverMade(askedAt: askedAt, now: now) ? .notLanded : .waiting
    case .failure(let error): .unknown(error)
    }
}

/// The composer's words with a recovered rewind's words put back (the web's `joinedDraft`, words only): ahead of what
/// the box already holds, and not twice when the box already holds them, so a recovery after the words were put back
/// but before the note was let go changes nothing. Pure.
public func joinedRewindWords(held: String, cut: String) -> String {
    if cut.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return held }
    let heldTrimmed = held.trimmingCharacters(in: .whitespacesAndNewlines)
    if heldTrimmed.isEmpty { return cut }
    if heldTrimmed == cut.trimmingCharacters(in: .whitespacesAndNewlines) { return cut }
    if held.hasPrefix(cut + "\n\n") || held.hasSuffix("\n" + cut) { return held }
    return cut + "\n\n" + held
}

/// Where a held rewind note's words and files go when the phone settles every note it holds, not only the open
/// chat's (item 3578; the web's recovery of item 3073, `rewind.js`).
public enum RewindNotePlace: Equatable, Sendable {
    /// The chat is open: its screen puts the words back in the composer it holds, so the whole-phone pass leaves
    /// the note to it and never writes a draft under the loaded box.
    case openChat
    /// The chat stands and is not open: its own draft, kept for when it opens.
    case chatDraft
    /// The chat is gone, or the rewind emptied it: a new chat's draft, as on the web.
    case newChatDraft
    /// The words and files are already kept for good in the draft they belong in: the note can end as it stands.
    case alreadyDelivered
}

/// The place of the held note of `thread`, open on screen as `openThread`. Already delivered wins over
/// everything, and gone or emptied wins over open: a deleted chat on screen has no composer to give back to, and
/// a new chat's draft is never the loaded box. Nothing is sent: every place is a draft the owner opens. Pure.
public func rewindNotePlace(
    thread: String, openThread: String?, chatGone: Bool, emptied: Bool, alreadyDelivered: Bool
) -> RewindNotePlace {
    if alreadyDelivered { return .alreadyDelivered }
    if chatGone || emptied { return .newChatDraft }
    if thread == openThread { return .openChat }
    return .chatDraft
}
