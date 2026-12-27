import Foundation

/// Where an owner's message stands (plan §13 B3, §10.6), one word for the app to say. "Seen" is claimed only for a
/// steer the run itself said it read (`steer_seen`, item 2947).
public enum Delivery: Sendable, Equatable {
    /// In the outbox, no link.
    case offline
    /// In the outbox, going out.
    case sending
    /// Accepted into the chat's queue at `position` (1 = next); starts after the run at work.
    case queued(position: Int)
    /// Accepted into a held queue: it waits for "Resume queue".
    case held(position: Int)
    /// Handed to the running task.
    case sentToRun
    /// Handed to the running task while a tool of it is open: Dot reads it once that step ends.
    case readsAfterStep
    /// The run read it at its next step and said so (the daemon's `steer_seen` event, item 2947): the web's 👋 on the
    /// bubble.
    case seen
    /// Taken by the daemon; the chat shows it in its place.
    case delivered
    /// Not taken; the reason is the item's.
    case rejected(OutboxItem.Failure)
}

/// An owner's message the daemon took and the stream has not shown yet: drawn as an overlay keyed by the client id
/// (R-b §8 #9), never as an edit of the daemon's records.
public struct AcceptedMessage: Codable, Sendable, Equatable {
    public let key: String
    public let thread: String?
    public let text: String
    public let kind: SendingKind
    /// The queued message it became, when it was queued.
    public let queuedId: String?
    /// The run it started or was handed to.
    public let runId: String?
    public let at: Double
    /// The chat's runs when it was taken: a run with its words that is not among them is the one it started (no clock of
    /// the phone is compared with the Mac's).
    public let runsBefore: Set<String>
    /// The newest event id of the chat the phone held when it was sent: a steer of its words with a higher id is this
    /// message sent on into the run at work, not an older one of the same words ("continue").
    public let newestEventBefore: Int

    public init(
        key: String, thread: String?, text: String, kind: SendingKind, queuedId: String?, runId: String?, at: Double, runsBefore: Set<String>,
        newestEventBefore: Int
    ) {
        self.runsBefore = runsBefore
        self.newestEventBefore = newestEventBefore
        self.key = key
        self.thread = thread
        self.text = text
        self.kind = kind
        self.queuedId = queuedId
        self.runId = runId
        self.at = at
    }
}

/// The accepted message an outcome makes; `nil` for an outcome that is no message. `drawsTasks` is whether the chat it was
/// sent to draws its tasks itself (`ChatProjection.drawsTasks`). Pure.
public func accepted(
    from outcome: OutboxOutcome, at: Double, runsBefore: Set<String>, newestEventBefore: Int, drawsTasks: Bool
) -> AcceptedMessage? {
    switch outcome {
    case .delivered(let item, let queue):
        guard let text: String = item.text else { return nil }
        // A message the chat's router sent elsewhere (item 2012) is drawn where it went, the chat its answer names: the
        // chat it was sent to never shows it, so an overlay kept there waited for a run that never came, "Starting…" under
        // it for good (the owner's report of 2026-12-04, a message `/new` or the router started as a task of its own).
        // A chat that draws its tasks shows it, so it stays there (item 4045).
        if let routed: RoutedMessage = queue.routed {
            return accepted(
                item.id, text: text, routed: routed, sentTo: item.thread, at: at, runsBefore: runsBefore, newestEventBefore: newestEventBefore,
                stays: drawsTasks || routed.threadId == item.thread)
        }
        // A request of its own started at once in a chat of its own while the chat's run worked (item 915): drawn there.
        if let beside: String = queue.besideThreadId, beside != item.thread {
            return AcceptedMessage(
                key: item.id, thread: beside, text: text, kind: .queue, queuedId: nil, runId: queue.besideRunId, at: at, runsBefore: [],
                newestEventBefore: 0)
        }
        // An older daemon does not name the queued message: the newest one with these words is then the one this sending
        // made (a message starts at once when no run works).
        let queuedId: String? = queue.messageId ?? queue.messages.last { $0.text == text }?.id
        return AcceptedMessage(
            key: item.id, thread: item.thread, text: text, kind: .queue, queuedId: queuedId, runId: queue.besideRunId, at: at,
            runsBefore: runsBefore, newestEventBefore: newestEventBefore)
    case .steered(let item):
        guard let text: String = item.text, case .steer(let run, _, _, _, _) = item.action else { return nil }
        return AcceptedMessage(key: item.id, thread: item.thread, text: text, kind: .steer, queuedId: nil, runId: run, at: at, runsBefore: runsBefore, newestEventBefore: newestEventBefore)
    case .started(let item, let run):
        guard let text: String = item.text else { return nil }
        return AcceptedMessage(key: item.id, thread: run.threadId, text: text, kind: .run, queuedId: nil, runId: run.id, at: at, runsBefore: runsBefore, newestEventBefore: newestEventBefore)
    default:
        return nil
    }
}

/// The overlay of a message the chat's router sent where `routed` says: in the chat it was sent to when it `stays` there,
/// else in the one it went to; `nil` for a stop, which starts and queues nothing. What the phone knew of the chat it was
/// sent to (`runsBefore`, `newestEventBefore`) says nothing of another chat. Pure.
private func accepted(
    _ key: String, text: String, routed: RoutedMessage, sentTo: String?, at: Double, runsBefore: Set<String>, newestEventBefore: Int, stays: Bool
) -> AcceptedMessage? {
    if routed.kind == "stopped" { return nil }
    return AcceptedMessage(
        key: key, thread: stays ? sentTo : routed.threadId, text: text, kind: routed.kind == "steered" ? .steer : .queue,
        queuedId: routed.messageId, runId: routed.runId, at: at, runsBefore: stays ? runsBefore : [],
        newestEventBefore: stays ? newestEventBefore : 0)
}

/// An accepted queued message with the words its queued message holds now: an edit (on this phone or the Mac) changes
/// the words the run it starts will have, so the overlay follows them and is dropped once that run shows. Pure.
public func following(_ message: AcceptedMessage, in chat: ChatProjection) -> AcceptedMessage {
    guard message.kind == .queue, let id: String = message.queuedId, let queued: QueuedMessageView = chatQueue(chat.view).first(where: { $0.id == id }),
        queued.text != message.text
    else { return message }
    return AcceptedMessage(
        key: message.key, thread: message.thread, text: queued.text, kind: message.kind, queuedId: message.queuedId, runId: message.runId,
        at: message.at, runsBefore: message.runsBefore, newestEventBefore: message.newestEventBefore)
}

/// Where an accepted message stands in the chat's picture, or `nil` once the chat shows it in its own place (the overlay
/// is then dropped). Pure.
public func delivery(of message: AcceptedMessage, in chat: ChatProjection) -> Delivery? {
    switch message.kind {
    case .queue:
        if let id: String = message.queuedId, let place: Delivery = queuedPlace(of: id, in: chat) { return place }
        // Not queued (or no longer): it became a run of the chat, or was sent on into the run at work (the queue's
        // steer, from this phone or another screen); once either is seen, the transcript shows it in its place. A
        // steered message starts no run, so waiting for one kept it under the newest answer, "Sent" with a
        // "Starting…" line, long after its run ended (the owner's report of 2026-11-28).
        return startedRunSeen(message, chat) || steerSeen(message, chat) ? nil : .delivered
    case .run:
        return startedRunSeen(message, chat) ? nil : .delivered
    case .steer:
        guard let run: String = message.runId else { return .sentToRun }
        let told: [EventRecord] = chat.runs[run]?.events ?? chat.shownEvents.filter { $0.runId == run }
        return told.contains { steers(message, $0) } || queuedAfter(run, message, chat) ? nil : .sentToRun
    }
}

/// Whether the run a message was handed to ended without reading it, and the Mac queued its words instead (item 4333):
/// they wait in the chat's queue or began its next run, and the ended run never gets their steer. The daemon names
/// neither by the message's key, so they are told by their words: in a queued message made since that run began, or in a
/// run the chat did not hold when the message was sent. While the run works, such words are another message's.
private func queuedAfter(_ run: String, _ message: AcceptedMessage, _ chat: ChatProjection) -> Bool {
    let held: [RunRecord] = (chat.view?.runs ?? []) + chat.taskRuns
    guard let ended: RunRecord = held.first(where: { $0.id == run && !$0.isActive }) else { return false }
    return chatQueue(chat.view).contains { $0.text == message.text && $0.createdAt >= ended.createdAt } || newRunSeen(message, chat)
}

/// Where the queued message `id` waits: its place in the chat's queue, or in the queue of a task of the chat (item 4045);
/// `nil` once it waits in neither. Pure.
func queuedPlace(of id: String, in chat: ChatProjection) -> Delivery? {
    guard let view: ThreadView = chat.view else { return nil }
    if let at: Int = view.queue.messages.firstIndex(where: { $0.id == id }) {
        return view.queue.held ? .held(position: at + 1) : .queued(position: at + 1)
    }
    let waiting: [QueuedMessageView] = view.laneQueue ?? []
    guard let message: QueuedMessageView = waiting.first(where: { $0.id == id }) else { return nil }
    let place: Int = waiting.filter { $0.threadId == message.threadId && $0.position < message.position }.count + 1
    return heldQueues(view).contains(message.threadId) ? .held(position: place) : .queued(position: place)
}

/// Whether `event` is the steer of `message`: the one its name is on (`sent_as`, item 3710), so that of two messages of
/// the same words each keeps its own place. A steer with no name (an older daemon's) is told by its words, and by having
/// come after the message was sent. Pure.
private func steers(_ message: AcceptedMessage, _ event: EventRecord) -> Bool {
    guard event.kind == "steer" else { return false }
    if let name: String = event.data["sent_as"]?.string { return name == message.key || name == message.queuedId }
    return event.data["text"]?.string == message.text && event.id > message.newestEventBefore
}

/// Whether a run of the chat, or of a task of it, holds the steer of `message`: the queued message sent on into the run
/// at work.
private func steerSeen(_ message: AcceptedMessage, _ chat: ChatProjection) -> Bool {
    chat.runs.values.contains { $0.events.contains { steers(message, $0) } } || chat.shownEvents.contains { steers(message, $0) }
}

private func startedRunSeen(_ message: AcceptedMessage, _ chat: ChatProjection) -> Bool {
    let held: [RunRecord] = (chat.view?.runs ?? []) + chat.taskRuns
    if let run: String = message.runId, chat.runs[run] != nil || held.contains(where: { $0.id == run }) { return true }
    return newRunSeen(message, chat)
}

/// Whether the chat, or a task of it, holds a run of the message's words that it did not hold when the message was sent.
private func newRunSeen(_ message: AcceptedMessage, _ chat: ChatProjection) -> Bool {
    let held: [RunRecord] = (chat.view?.runs ?? []) + chat.taskRuns
    // A run that goes on with an earlier goal draws no bubble, so it never takes the place of the owner's pending one.
    let drawn: [RunRecord] = held.filter { !$0.carriesEarlierGoal }
    if drawn.contains(where: { $0.goal == message.text && !message.runsBefore.contains($0.id) }) { return true }
    // Its `run_queued` came on the stream before the view was read again.
    return chat.runs.contains { id, timeline in
        guard !message.runsBefore.contains(id), let first: EventRecord = timeline.events.first else { return false }
        return first.kind == "run_queued" && first.data["goal"]?.string == message.text && first.data["goes_on"]?.bool != true
    }
}

/// The words of `item` when it is an owner's message drawn while it waits, its row under the outbox's key (`p:`); `nil`
/// for any other row. Pure.
public func waitingWords(_ item: TranscriptItem) -> String? {
    guard case .owner(let id, let text, _, _) = item, id.hasPrefix("p:") else { return nil }
    return text
}

/// Whether `item` is the row that took the place of a message drawn waiting with the words `waited`: once the Mac takes
/// it, its row is the run's (`u:`) or the steer's (`s:`), a new id for the message that stood there already, so it does
/// not arrive a second time (item 4176). Told by the words, as `startedRunSeen` tells the run of a message. Pure.
public func standsForWaiting(_ item: TranscriptItem, waited: Set<String>) -> Bool {
    guard case .owner(let id, let text, _, _) = item, id.hasPrefix("u:") || id.hasPrefix("s:") else { return false }
    return waited.contains(text)
}

/// Where an outbox item stands before the daemon took it. Pure.
public func delivery(of item: OutboxItem, online: Bool) -> Delivery {
    switch item.phase {
    case .failed: .rejected(item.failure ?? .unreadable)
    case .sending: .sending
    case .waiting: online ? .sending : .offline
    }
}

/// Whether the run said it read `steer`, a message of the owner's that reached it while it worked (item 2947): the daemon
/// puts a `steer_seen` event right after the `steer` event of each message it reads, so the first of the two kinds that
/// follows `steer` says it. A note of Dot's or an answer to a question has none after it. Pure.
public func seenByRun(steer: EventRecord, in timeline: RunTimeline) -> Bool { seenAt(steer: steer, in: timeline) != nil }

/// When the run read `steer` (`seenByRun`); `nil` while it has not. Pure.
func seenAt(steer: EventRecord, in timeline: RunTimeline) -> Double? {
    let next: EventRecord? = timeline.events.first { $0.id > steer.id && ($0.kind == "steer" || $0.kind == "steer_seen") }
    return next?.kind == "steer_seen" ? next?.ts : nil
}

/// A steer stored in a run while a tool of the run was open (a `tool_call` with no `tool_result` after it yet): Dot reads it
/// after that step (R-e §4 b3). The `steer` event is the harness's own word that it handed the message over. Pure.
public func readsAfterStep(steer: EventRecord, in timeline: RunTimeline) -> Bool {
    var open: Set<String> = []
    for event in timeline.events {
        if event.id >= steer.id { break }
        let call: String = event.data["call_id"]?.string ?? event.data["id"]?.string ?? ""
        if event.kind == "tool_call" { open.insert(call) }
        if event.kind == "tool_result" { open.remove(call) }
    }
    guard !open.isEmpty else { return false }
    // Once a result or a reply follows the steer, the step has ended and the message was read with it.
    return !timeline.events.contains { $0.id > steer.id && ($0.kind == "tool_result" || $0.kind == "assistant" || $0.kind == "run_finished") }
}
