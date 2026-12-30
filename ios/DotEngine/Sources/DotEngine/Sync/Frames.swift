import Foundation

/// One frame of a chat's or the list's stream, read (plan §9). Every frame is an event as `/api/runs/{id}/stream` sends
/// it; the stream's own kinds (`thread_changed`, `synchronized`) carry their payload in the event's `data`, and
/// `resync` carries none.
public enum StreamFrame: Sendable, Equatable {
    /// A stored event of a run (id > 0).
    case event(EventRecord)
    /// Words being written (id 0, kind `delta`): they only add to the step being written.
    case delta(EventRecord)
    /// Another live-only event (id 0): the owner's spoken line of a Talk call (`heard`) is read by the chat, any other the
    /// store has no rule for is dropped.
    case live(EventRecord)
    case threadChanged(ThreadChanged)
    case synchronized(Synchronized)
    /// How far the older events of a run were sent, while they come after its newest ones (item 4445).
    case historySent(HistorySent)
    /// The list's stream fell behind: read the list again.
    case resync
    /// A frame that does not read as the contract says. `id` is its SSE id when it had one, so the run's cursor can go
    /// past it; the view is read again (plan §9: a decode defect = re-read).
    case defect(id: Int?, kind: String?)
}

/// The stream's own kinds, as `thread_sync.py` names them.
public enum StreamKind {
    public static let threadChanged: String = "thread_changed"
    public static let synchronized: String = "synchronized"
    public static let resync: String = "resync"
    public static let historySent: String = "history_sent"
    public static let delta: String = "delta"
    /// The owner's spoken line of a Talk call as it is written down (id 0, `{"text", "final"}`, item 2886).
    public static let heard: String = "heard"
    /// The model of a run's open step writes a tool call, or no longer does (id 0, `{"step", "preparing"}`, item 4008):
    /// no call yet, only a sign that one comes.
    public static let preparation: String = "tool_preparation"
    /// A run's open step waits for a free place of its provider or for its next try, or no longer does (id 0,
    /// `{"step", "waiting"}` with a fixed reason or null, item 3892): nothing of the call itself.
    public static let callWait: String = "model_call_wait"
    /// The end of what a command at work printed so far (id 0, `{"call_id", "text"}`, item 4021): each one whole, in
    /// place of the one before.
    public static let output: String = "tool_output"
}

/// Reads one SSE message as a frame. Pure.
public func readFrame(_ message: SSEMessage) -> StreamFrame {
    let sseId: Int? = message.id.flatMap { Int($0) }
    if message.event == StreamKind.resync { return .resync }
    let decoder: JSONDecoder = JSONDecoder()
    guard let data: Data = message.data.data(using: .utf8), let event: EventRecord = try? decoder.decode(EventRecord.self, from: data) else {
        return .defect(id: sseId, kind: message.event)
    }
    switch event.kind {
    case StreamKind.threadChanged:
        guard let changed: ThreadChanged = decodeData(ThreadChanged.self, event.data) else { return .defect(id: sseId, kind: event.kind) }
        return .threadChanged(changed)
    case StreamKind.synchronized:
        guard let synced: Synchronized = decodeData(Synchronized.self, event.data) else { return .defect(id: sseId, kind: event.kind) }
        return .synchronized(synced)
    case StreamKind.historySent:
        guard let sent: HistorySent = decodeData(HistorySent.self, event.data) else { return .defect(id: sseId, kind: event.kind) }
        return .historySent(sent)
    default:
        if event.id > 0 { return .event(event) }
        return event.kind == StreamKind.delta ? .delta(event) : .live(event)
    }
}

private func decodeData<T: Decodable>(_ type: T.Type, _ data: [String: JSONValue]) -> T? {
    guard let encoded: Data = try? JSONEncoder().encode(data) else { return nil }
    return try? JSONDecoder().decode(type, from: encoded)
}
