import Foundation

// How long a message of the owner's waited for Dot's first words on this phone (item 3890): from the tap on Send to the
// first words of the answer drawn in its chat. Numbers only, never a word of a message or a chat's id in what goes to
// the Mac. Pure: the caller gives the time, a monotonic clock's in seconds.

/// What a row of the transcript shows of the run that answers a message.
public enum SeenRow: Sendable, Equatable {
    /// Dot's words as the run begins, said at once or by the fast model: not the answer.
    case earlyLine
    /// Words of the answer, being written or whole.
    case answer
    /// The run shows no answer for now: it asks, or it ended without words.
    case noAnswer
}

/// What `item` shows and which run's it is; `nil` for a row that says nothing of an answer. Pure.
public func seenRow(of item: TranscriptItem, in chat: ChatProjection) -> (row: SeenRow, run: String)? {
    func after(_ prefix: String, _ id: String) -> String? { id.hasPrefix(prefix) ? String(id.dropFirst(prefix.count)) : nil }
    switch item {
    case .answer(let id, _, _, _):
        if let run: String = after("w:", id) ?? after("r:", id) { return (.answer, run) }
        guard let event: Int = after("a:", id).flatMap(Int.init),
            let run: String = chat.runs.first(where: { $0.value.event(id: event) != nil })?.key
        else { return nil }
        return (.answer, run)
    case .firstWords(let id, _):
        return after("fw:", id).map { (.earlyLine, $0) }
    case .ended(let id, _, _), .stopped(let id, _), .limit(let id, _):
        return after("e:", id).map { (.noAnswer, $0) }
    case .decision(let anchor):
        guard anchor.status == "pending",
            let run: String = chat.runs.first(where: { $0.value.events.contains { $0.data["approval_id"]?.string == anchor.approvalId } })?.key
        else { return nil }
        return (.noAnswer, run)
    default:
        return nil
    }
}

/// Whether a message about to be sent into `chat` can be timed: a chat that is current, with nothing at work, queued or
/// still to be sent, so that the next run of it answers this message. One sent into a run at work (`steerInto`) or
/// behind one waits for that work, not for Dot's first words. Pure.
public func timesAnswer(in chat: ChatProjection?, steerInto run: String?, unsent: [PendingMessage], online: Bool) -> Bool {
    // A refused message waits for the owner and holds nothing back.
    let onItsWay: Bool = unsent.contains { if case .rejected = $0.delivery { false } else { true } }
    guard online, run == nil, !onItsWay, let chat, chat.freshness == .live, let view: ThreadView = chat.view else { return false }
    return view.queue.messages.isEmpty && !view.runs.contains(where: \.isActive)
}

/// Whether the Mac's answer to a send says the message is not answered next in the chat it was typed in: stopped or
/// routed to another chat, started beside as a chat of its own, or left in the queue. Pure.
public func goesElsewhere(_ item: OutboxItem, _ queue: QueueView) -> Bool {
    if let routed: RoutedMessage = queue.routed { return routed.kind == "stopped" || routed.threadId != item.thread }
    if let beside: String = queue.besideThreadId { return beside != item.thread }
    return queue.messages.contains { $0.text == item.text }
}

/// The messages that wait for their answer on screen, and the numbers of those that are done. Every change is a new
/// value.
public struct SendTimings: Sendable, Equatable {
    private struct Waiting: Sendable, Equatable {
        let key: String
        var thread: String
        let at: Double
        /// The runs the chat held at the tap: any other one is the message's.
        let runsBefore: Set<String>
        var earlyDrawn: Bool
    }

    private var waiting: [Waiting] = []
    /// The chats whose end the owner does not look at now: a message sent there gets no time, whatever is drawn later.
    private var outOfSight: Set<String> = []
    public private(set) var answerMs: [Int] = []
    public private(set) var earlyLineMs: [Int] = []
    public private(set) var untimed: Int = 0

    public init() {}

    public var isWaiting: Bool { !waiting.isEmpty }

    /// Whether there is a number to tell.
    public var isEmpty: Bool { answerMs.isEmpty && earlyLineMs.isEmpty && untimed == 0 }

    /// A message tapped at `at` waits for its answer in `thread` (a new chat's: its outbox key). One still waiting there
    /// is given up: it never drew its answer. One sent while the chat's end is out of sight is counted and not timed.
    public func sent(_ key: String, thread: String, at: Double, runsBefore: Set<String>) -> SendTimings {
        var next: SendTimings = giveUp { $0.thread == thread }
        guard !outOfSight.contains(thread) else { return next.skipped() }
        next.waiting.append(Waiting(key: key, thread: thread, at: at, runsBefore: runsBefore, earlyDrawn: false))
        return next
    }

    /// A message that is not timed: the answer it gets would not say how fast Dot's first words are.
    public func skipped() -> SendTimings {
        var next: SendTimings = self
        next.untimed += 1
        return next
    }

    /// A row of `run` was drawn in `thread` at `at`, in front of the owner.
    public func drew(_ row: SeenRow, run: String, thread: String, at: Double) -> SendTimings {
        guard let index: Int = waiting.firstIndex(where: { $0.thread == thread && !$0.runsBefore.contains(run) }) else { return self }
        var next: SendTimings = self
        let message: Waiting = waiting[index]
        let ms: Int = max(0, Int(((at - message.at) * 1000).rounded()))
        switch row {
        case .earlyLine:
            guard !message.earlyDrawn else { return self }
            next.earlyLineMs.append(ms)
            next.waiting[index].earlyDrawn = true
        case .answer:
            next.answerMs.append(ms)
            next.waiting.remove(at: index)
        case .noAnswer:
            next.untimed += 1
            next.waiting.remove(at: index)
        }
        return next
    }

    /// A row of `run` came in `thread` while the owner was not looking at its end.
    public func missed(run: String, thread: String) -> SendTimings {
        giveUp { $0.thread == thread && !$0.runsBefore.contains(run) }
    }

    /// The end of the chat went out of the owner's sight: what it answers is not seen as it comes.
    public func left(_ thread: String) -> SendTimings {
        var next: SendTimings = giveUp { $0.thread == thread }
        next.outOfSight.insert(thread)
        return next
    }

    /// The end of the chat is in the owner's sight again: a message sent from now on is timed.
    public func cameBack(_ thread: String) -> SendTimings {
        var next: SendTimings = self
        next.outOfSight.remove(thread)
        return next
    }

    /// The message was refused, or went elsewhere than the chat it was typed in.
    public func dropped(_ key: String) -> SendTimings { giveUp { $0.key == key } }

    /// The app left the screen, or the link to the Mac went.
    public func leftAll() -> SendTimings { giveUp { _ in true } }

    /// The new chat started by `key` has its name now.
    public func renamed(_ key: String, to thread: String) -> SendTimings {
        var next: SendTimings = self
        for index in next.waiting.indices where next.waiting[index].thread == key { next.waiting[index].thread = thread }
        return next
    }

    /// The numbers told: the messages still waiting stay.
    public func told() -> SendTimings {
        var next: SendTimings = SendTimings()
        next.waiting = waiting
        next.outOfSight = outOfSight
        return next
    }

    private func giveUp(where given: (Waiting) -> Bool) -> SendTimings {
        var next: SendTimings = self
        next.waiting.removeAll(where: given)
        next.untimed += waiting.count - next.waiting.count
        return next
    }
}
