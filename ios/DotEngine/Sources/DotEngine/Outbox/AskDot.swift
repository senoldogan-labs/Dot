import Foundation

/// Whether Ask Dot (item 3607) can reach the paired Mac, read before keeping anything: words kept while unpaired
/// could be adopted later by a different Mac, so they are never kept.
public enum AskDotPairing: Sendable, Equatable {
    case paired
    case notPaired
    case keyUnreadable
    case noStorage
}

/// Where an Ask Dot message stands after its one delivery try; `notTried` is the decision before keeping it.
public enum AskDotDelivery: Sendable, Equatable {
    case notTried
    /// The daemon took it as a new chat.
    case sent
    /// Not sent, kept for the app to adopt under the same key (offline, unproven, too old, app took it first).
    case keptForTheApp
    /// Refused for good and kept, marked refused, for the app to show as "Not sent" with the words.
    case refusedKept
}

/// What the Ask Dot intent does next, or says. The dialog never repeats the words.
public enum AskDotDecision: Sendable, Equatable {
    case askAgain
    case fail(AskDotPairing)
    case keepAndSend(text: String)
    case sayAsked
    case sayKept
    case sayRefusedKept
}

/// The Ask Dot rule (pure): empty words are asked for again and never sent, an unpaired phone keeps nothing, and a
/// kept message lands in a new chat with Dot (`ShareTarget.newChat(agent: nil)` through `deliver`, the composer's
/// `POST /api/runs` route) or in the app's outbox under its key. Every input is explicit.
public func askDot(words: String, pairing: AskDotPairing, delivery: AskDotDelivery) -> AskDotDecision {
    let text: String = words.trimmingCharacters(in: .whitespacesAndNewlines)
    if text.isEmpty { return .askAgain }
    if pairing != .paired { return .fail(pairing) }
    switch delivery {
    case .notTried: return .keepAndSend(text: text)
    case .sent: return .sayAsked
    case .keptForTheApp: return .sayKept
    case .refusedKept: return .sayRefusedKept
    }
}
