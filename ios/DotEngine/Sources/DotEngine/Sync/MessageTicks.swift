import Foundation

// What the ticks beside an owner's message say (item 3801, the owner's ask of 2026-12-21: to know whether a message sent
// while a task works was seen), as a messenger's do. Pure.

/// How far an owner's message has come: a clock, one tick, two ticks, two coloured ticks.
public enum MessageTicks: String, Sendable, Equatable, CaseIterable {
    /// Still on the phone: going out, or kept until the link is back.
    case waiting
    /// On the Mac, and no run has it yet: queued, or its run is still to start.
    case taken
    /// Handed to the run at work, which has not said it read it.
    case handed
    /// Read: the run said so, or it is the message the run began with.
    case seen
}

/// The ticks of the owner's message `itemId`, a transcript row's id: a message still on the phone (`p:`), one a run
/// began with (`u:`) or one sent into a run (`s:`). `nil` for a message that was not sent, whose own line says why, and
/// for a row that is no owner's message. "Seen" is never guessed: a message sent into a run has it only once the run said
/// it read it (`Delivery.seen`), and a run's first message once that run has started.
public func messageTicks(of itemId: String, delivery: Delivery?, in chat: ChatProjection) -> MessageTicks? {
    switch delivery {
    case .rejected: return nil
    case .offline, .sending: return .waiting
    case .queued, .held, .delivered: return .taken
    case .sentToRun, .readsAfterStep: return .handed
    case .seen: return .seen
    case nil: break
    }
    if itemId.hasPrefix("s:") { return .handed }
    guard itemId.hasPrefix("u:") else { return nil }
    let run: String = String(itemId.dropFirst(2))
    return runHasStarted(run, in: chat) ? .seen : .taken
}

/// Whether the run `id` has begun its work: its `run_started` came on the stream, or its status says so. A run stopped
/// while it waited read nothing, and its status alone does not tell it from one stopped at work.
private func runHasStarted(_ id: String, in chat: ChatProjection) -> Bool {
    if chat.runs[id]?.events.contains(where: { $0.kind == "run_started" }) == true { return true }
    guard let status: String = chat.heldRuns.first(where: { $0.id == id })?.status else { return false }
    return status != "queued" && status != "cancelled"
}
