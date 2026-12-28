import Foundation

/// What a run at work does now, for the one live line under the last message (item 1769, the web's "What it is doing",
/// `workstatus.js` of items 663, 971 and 1091): drawn while the work log's steps are hidden (Hide all, Zen). Each state
/// comes from an event, so the line's words change only when the run does something else, never on a timer.
public enum WorkNow: Sendable, Equatable {
    /// Queued: the run has not started (no `run_started` yet).
    case queued
    /// Waiting for its model: the three typing dots and "Typing".
    case typing
    /// The model's thinking streams.
    case thinking
    /// The model writes a tool call (item 4008): a long file or command takes it a while, and nothing runs yet.
    case preparing
    /// The step's model call waits for a free place of its provider or for its next try after a passing fault
    /// (item 3892), told live only once the wait has lasted a few seconds.
    case callWait(CallWaitReason)
    /// A call at work, said with what it is about ("Running gh repo view").
    case tool(HelperStep)
    /// Work handed to an agent, by its name. A plain helper has none: its call is said with its job (`tool`).
    case handoff(agent: String)
    /// What the run's newest message said it does next, while that step's calls run (item 1131): its first line.
    case told(String)
    /// Words being written that are in sight: the line steps aside.
    case writing
    /// An approval or a question waits for the owner.
    case waitingForYou
    /// A desktop step waits for the owner to step away from the Mac (`desktop_waiting_away` with no `desktop_away` after
    /// it, item 1890): said so, not "Working on the Mac", which read as a step that hung (item 2222).
    case waitingAway
    /// The provider has not answered. The retry is a wall-clock timestamp, not a countdown from when the chat opened.
    case modelWait(ModelWaitReason, retryAt: Double?)
    /// The older part of the chat is being summarised before the next step (a `compacting` event, item 3762), which can
    /// take minutes.
    case compacting
    /// Stop was pressed and the run has not ended.
    case stopping
}

/// Only protocol-defined reasons, never provider errors, hosts or account information.
public enum ModelWaitReason: Sendable, Equatable {
    case unavailable, rateLimit, usageWindow, offline
}

/// Why a step's model call waits (item 3892): a fixed reason of the live sign, never an error, provider or model.
public enum CallWaitReason: Sendable, Equatable {
    /// For a free place of its provider: other calls go first.
    case turn
    /// Before its next try, after a passing fault.
    case retry
}

private func modelWait(_ events: [EventRecord]) -> (line: WorkNow, since: Double, step: Int?)? {
    guard let event = events.last(where: { event in
        switch event.kind {
        case "model_waiting", "model_back", "model_reconnected", "model_switched", "assistant": true
        default: false
        }
    }), event.kind == "model_waiting" else { return nil }
    let step = event.data["step"]?.int
    if event.data["offline"]?.string != nil { return (.modelWait(.offline, retryAt: nil), event.ts, step) }
    let reason: ModelWaitReason = switch event.data["spent"]?.string {
    case "rate limited": .rateLimit
    case "usage window spent": .usageWindow
    default: .unavailable
    }
    let retryAt: Double? = event.data["retry_in_s"]?.double.flatMap { delay in
        let date = event.ts + delay
        return delay >= 0 && date.isFinite && date >= 0 && date <= Date.distantFuture.timeIntervalSince1970 ? date : nil
    }
    return (.modelWait(reason, retryAt: retryAt), event.ts, step)
}

/// Whether the run is summarising the older part of its chat: its `compacting` event stands until the summary is kept, a
/// message to the run cuts it short, or the run goes on in any other way.
private func compacting(_ events: [EventRecord]) -> Bool {
    let ends: Set<String> = ["compacted", "steer", "assistant", "model_waiting", "model_switched", "step_route_failed"]
    return events.last { $0.kind == "compacting" || ends.contains($0.kind) }?.kind == "compacting"
}

/// The tools whose call hands work to another run: the agent's name is said when the call names one.
let handoffTools: Set<String> = ["message_agent", "delegate"]
/// The calls the line says nothing of: the answer and the reaction say them (item 664).
let unsaidTools: Set<String> = ["finish", "react"]

/// What `run` of `chat` does now (`stopping`: the owner pressed Stop), or `nil` once it ended. Pure.
public func workNow(of chat: ChatProjection, run: String, stopping: Bool) -> WorkNow? {
    let events: [EventRecord] = chat.runs[run]?.events ?? []
    if events.contains(where: { $0.kind == "run_finished" }) { return nil }
    let record = chat.view?.runs.first { $0.id == run }
    if let record, !record.isActive { return nil }
    if stopping { return .stopping }
    // The owner is still speaking in a Talk call (item 2886): the run is their line, and nothing works on it yet.
    if let line: HeardLine = chat.heard[run], !line.settled { return nil }
    // Queued by the run's own status, or while its only event is its `run_queued`: the window of a run's newest events
    // may leave its `run_started` out.
    let status: String? = record?.status
    if status == "queued" || (!events.isEmpty && events.allSatisfy { $0.kind == "run_queued" }) { return .queued }
    let asked: Set<String> = Set(events.filter { $0.kind == "approval_requested" }.compactMap { $0.data["approval_id"]?.string })
    // A card that stays on the chat is waited for no more (item 4382): the run went on beside it.
    let decided: Set<String> = Set(
        events.filter { $0.kind == "approval_decided" || ($0.kind == "question_left" && $0.data["stays"]?.bool == true) }
            .compactMap { $0.data["approval_id"]?.string })
    if !asked.subtracting(decided).isEmpty { return .waitingForYou }
    if let wait: Int = events.lastIndex(where: { $0.kind == "desktop_waiting_away" }),
        !events[wait...].contains(where: { $0.kind == "desktop_away" })
    {
        return .waitingAway
    }
    // A wait of the call itself stands over the words its last try left and over a sign of a call being written:
    // while it waits, the model writes nothing.
    if let wait: CallWait = chat.callWait[run] { return .callWait(wait.reason) }
    if chat.preparing[run] != nil { return .preparing }
    if let wait = modelWait(events) {
        // A reopened chat's tail need not contain the ask that its view still holds.
        if chat.view?.asks.contains(where: { $0.runId == run && $0.status == "pending" && !decided.contains($0.id) }) == true {
            return .waitingForYou
        }
        // The retry may already be streaming; the durable model_back arrives only after it finishes.
        if let activity = chat.streamActivity[run], activity.ts > wait.since, wait.step == nil || activity.step == wait.step,
            let work = activity.work { return work }
        return wait.line
    }
    if let words: String = chat.writing[run], !words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return .writing }
    if let thought: LiveThought = chat.thinking[run], !thought.text.isEmpty { return .thinking }
    if compacting(events) { return .compacting }
    let lastStep: Int? = events.lastIndex { $0.kind == "assistant" }
    // What the newest message said it does next stands while its calls run and the model is asked again (item 1131).
    if let step: Int = lastStep, let told: String = toldWords(events[step]) { return .told(told) }
    return callAtHand(events)
}

/// What the line says where the run's messages are in sight (item 2472): `workNow`, but for the words the newest
/// message told, which stand right above the line as that message; the line says the call at hand instead ("Searching
/// the web for “Gistsmith channels”"), as Grok Bot's line under its message does, never the same sentence twice. Pure.
public func workNowBesideMessages(of chat: ChatProjection, run: String, stopping: Bool) -> WorkNow? {
    let now: WorkNow? = workNow(of: chat, run: run, stopping: stopping)
    guard case .told? = now else { return now }
    return callAtHand(chat.runs[run]?.events ?? [])
}

/// The fast model's few words of what `run` is doing (its newest `work_words` event, items 2555 and 2556: "Gistsmith
/// için kanal araştırıyor"), or `nil` while it has written none. Pure.
public func workSummary(of chat: ChatProjection, run: String) -> String? {
    guard let event: EventRecord = chat.runs[run]?.events.last(where: { $0.kind == "work_words" }),
        let text: String = event.data["text"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty
    else { return nil }
    return text
}

/// Whether the line says the fast model's words in place of what `now` says (item 2556): while the run is at its own
/// work (its model typing or thinking, a call, a handoff, what its message told), as Grok Bot's line says the work rather
/// than the call at hand. A wait, its stop and words being written in sight are said as before. Pure.
public func summarySays(_ now: WorkNow) -> Bool {
    switch now {
    case .typing, .thinking, .preparing, .tool, .handoff, .told: true
    case .queued, .writing, .waitingForYou, .waitingAway, .callWait, .modelWait, .compacting, .stopping: false
    }
}

/// The first call of the newest step that has not come back and that the line says, or typing once none is open (the
/// model is asked again when the last of the step's calls came back). Pure.
private func callAtHand(_ events: [EventRecord]) -> WorkNow {
    let lastStep: Int? = events.lastIndex { $0.kind == "assistant" }
    let since: ArraySlice<EventRecord> = events[((lastStep ?? -1) + 1)..<events.count]
    let answered: Set<String> = Set(since.filter { $0.kind == "tool_result" }.compactMap { $0.data["call_id"]?.string })
    let open: [EventRecord] = since.filter { event in
        guard event.kind == "tool_call", let call: String = event.data["call_id"]?.string else { return false }
        return !answered.contains(call)
    }
    // The model is asked again once the last of the step's calls came back: it is typing.
    guard let first: EventRecord = open.first(where: { !unsaidTools.contains($0.data["tool"]?.string ?? "") }) else { return .typing }
    guard let call: HelperStep = helperStep(of: first) else { return .typing }
    if handoffTools.contains(call.tool), let agent: String = first.data["args"]?["agent"]?.string, !agent.isEmpty { return .handoff(agent: agent) }
    return .tool(call)
}

/// The first line of what a step's message said it does next, without markdown's marks or its closing stop, when the
/// step also calls a tool that goes on with the work ("Kanıt netleşti. Son bir kontrol yapıp sonucu yazıyorum.").
private func toldWords(_ step: EventRecord) -> String? {
    let calls: [String] = (step.data["tool_calls"]?.array ?? []).compactMap(\.string)
    guard calls.contains(where: { !unsaidTools.contains($0) }), let text: String = step.data["text"]?.string else { return nil }
    let first: String = text.trimmingCharacters(in: .whitespacesAndNewlines).split(whereSeparator: \.isNewline).first.map(String.init) ?? ""
    let plain: String = first.filter { !"*_`#>".contains($0) }.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    let trimmed: String = String(plain.reversed().drop { ".:;…".contains($0) }.reversed())
    return trimmed.isEmpty ? nil : trimmed
}
