import Foundation

// The rules of a chat's message actions (package W4), pure so that they are tested without a screen. Each follows the
// web's own rule (`views/run.js`), so the phone offers what the web offers, on the same routes.

/// The sources of a run that carries no message of the owner's (`history.js`): a resumed run, Dot's welcome, a note
/// about a command in the background, a work order's attempt, a helper's report (item 2329).
let runsWithoutOwnersWords: Set<String> = ["resume", "welcome", "background", "work_order", "helper_report"]

/// How a run whose model declined its task ended (`RunRecord.end_reason`, web `restartline.js` `MODEL_REFUSED`).
let modelRefused: String = "model_refused"
/// How a run ended that is done as far as it can go and waits on the owner (`RunRecord.end_reason`, item 2070).
let ownerWait: String = "owner_wait"
/// The status of the end card of a run that waits on the owner (item 2070, and item 1061's failed run that said what it
/// needs): "Waiting for you", not "The run failed".
public let waitingEnd: String = "waiting"

/// Whether a terminal run's end is shown as a wait on the owner (items 1061 and 2070). Its own needs are not its
/// helper's needs. The known terminal status stands; when the view still says active, use the received end. The
/// receipt's usage-limit notice takes precedence just as it does in the transcript. A read, never a run transition.
public func endedWaitingOnOwner(
    status: String?, endReason: String?, parentRunId: String?, finished: EventRecord?
) -> Bool {
    guard parentRunId == nil else { return false }
    let stored = status.flatMap { ["done", "failed", "cancelled"].contains($0) ? $0 : nil }
    let receiptStatus: String? = finished.flatMap { $0.kind == "run_finished" ? $0.data["status"]?.string : nil }
    guard let terminal = stored ?? receiptStatus, ["done", "failed"].contains(terminal) else { return false }
    let data: [String: JSONValue]? = receiptStatus == terminal ? finished?.data : nil
    let reason: String? = data?["end_reason"]?.string ?? (stored == terminal ? endReason : nil)
    if shownStatus(terminal, endReason: reason) != "done", data?["error"]?["kind"]?.string == "plan_limit" { return false }
    if reason == ownerWait || data?["waiting"]?.bool == true { return true }
    let needs: String = (data?["needs"]?.string ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    return terminal == "failed" && !needs.isEmpty
}

/// The mark under which the daemon writes what the goal check made of a run's answer (`store/endings.py`
/// `GOAL_CHECK_MARK`): the check's own words, the run inspector's, never the answer's (item 2130).
let goalCheckMark: String = "\n\n---\nGoal check: "

/// A run's answer as the owner reads it: its words before the goal check's note, if it has one, and without the markup
/// of a tool call an older run stored in it (`withoutCallMarkup`). Pure.
public func answerWords(_ result: String) -> String {
    guard let mark: Range<String.Index> = result.range(of: goalCheckMark) else { return withoutCallMarkup(result) }
    return withoutCallMarkup(String(result[..<mark.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines))
}

/// The mark under which the owner's answer to a question of a run stands in the goal of the run that carries the work on
/// (`ANSWER_MARK`, the daemon's `owner_words.py`): the goal of the run the answer came from, then this.
let answerMark: String = "\n\n(Answer to a question of the run) "

/// A run's goal as the conversation shows it as the owner's message (the web's `messageWords`): the answer alone when
/// an answer to a question of the run started it, as the request it goes on with is in the chat already. Any other goal
/// stands whole. Pure.
public func messageWords(_ goal: String) -> String {
    guard let mark: Range<String.Index> = goal.range(of: answerMark, options: .backwards) else { return goal }
    return String(goal[mark.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
}

/// What the goal check made of a run's answer, its last note, for the run inspector; `nil` when it has none. Pure.
public func goalCheckNote(_ result: String) -> String? {
    guard let mark: Range<String.Index> = result.range(of: goalCheckMark, options: .backwards) else { return nil }
    let note: String = String(result[mark.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
    return note.isEmpty ? nil : note
}

/// Whether a run's last words are the daemon's or the harness's, not the run's (the web's `runFailure` and
/// `isStoppedResult`, `errors.js`): a fault inside Dot, a model service's answer, empty replies, replies cut short, a
/// stall, a limit, a stop by the owner or the emergency stop, a restart, a run that never started, a model that
/// declined. Such words stand once, in the line that says the run failed; any other words are the run's own report and
/// stand as its answer, as the web draws them. Pure.
public func harnessWords(_ line: String) -> Bool {
    let text: String = line.trimmingCharacters(in: .whitespacesAndNewlines)
    let exact: [String] = [
        "The run was stopped.",
        "The daemon was shut down while this run was active.",
        "The dotx command that drove this run was told to end while the run was active.",
    ]
    if exact.contains(text) { return true }
    let starts: [String] = [
        "Internal error: ",
        "provider answered HTTP ",
        "Emergency stop: ",
        "The model returned empty replies and did not finish.",
        "The model's replies were cut short",
        "Stopped: the run reached its limit",
        "The run could not be started.",
        "The model declined this task",
        "daemon stopped while the run was active",
        "The dotx command that drove this run ",
        "Stopped: the agent kept repeating the same failing actions",
        "Stopped: the agent was not making progress",
    ]
    return starts.contains { text.hasPrefix($0) }
}

/// Why a run that did not end done ended, in the daemon's own words, for the line that says it did not end: the
/// message of the error that ended it; else what the goal check made of its answer (the note it wrote under it, which
/// is the reason a refusal carries, `store/endings.py`); else the answer's own first line, which a run that failed by
/// its own report wrote. `ending` is the run's `end_reason`; an event stored before it carried one (`""`) still finds
/// the check's note. `result` is the run's answer as the daemon stored it, the check's note under it still. Pure.
public func endCause(status: String, ending: String, error: String, result: String) -> String {
    let cause: String
    if !error.isEmpty {
        cause = firstLine(error)
    } else if ending == "unverified" || ending == "partial" {
        // The line's own title already says it ("Not verified: Dot never checked part of what it did", "Partly done:
        // the plan you asked for was not shown as a page"), and the answer stands above it: nothing is added by the
        // answer's first line.
        cause = ""
    } else if status == "failed",
        ending.isEmpty || ending == "goal_check_refused" || ending == unmetEvidence,
        let note: String = goalCheckNote(result)
    {
        cause = note
    } else {
        cause = status == "failed" ? firstLine(answerWords(result)) : ""
    }
    return plainWords(cause)
}

/// `text` as plain words on one line: the markdown a model writes taken off — a heading's `#`, a quote's `>`, a bullet's
/// `-` or `*` at the start of a line, and `**bold**` and `` `code` `` with the words they wrap kept — and its lines and
/// runs of spaces taken to single spaces. A mark inside a word stays: a URL's `#anchor`, `C#`, `__init__.py`, `2 * 3`
/// are the words themselves (the review of item 2236). Pure.
public func plainWords(_ text: String) -> String {
    let lines: [String] = text.split(whereSeparator: \.isNewline).map { line in
        var words: String = String(line).trimmingCharacters(in: .whitespaces)
        // A heading's, a quote's or a bullet's mark, never a minus of a number or a mark inside a word.
        while let first: Character = words.first,
            first == "#" || first == ">" || ((first == "-" || first == "*") && words.dropFirst().first == " ")
        {
            words = String(words.dropFirst()).trimmingCharacters(in: .whitespaces)
        }
        return words
    }
    var flat: String = lines.joined(separator: " ")
    for pattern: String in ["\\*\\*(.+?)\\*\\*", "`(.+?)`"] {
        flat = flat.replacingOccurrences(of: pattern, with: "$1", options: .regularExpression)
    }
    return flat.split(whereSeparator: \.isWhitespace).joined(separator: " ")
}

/// The run an owner's message of the transcript belongs to: `u:<run>` (its goal); `nil` for a message still on its way
/// (`p:`) or a steer into a run (`s:`), which no rewind reaches.
public func runOfOwnerMessage(_ itemId: String) -> String? {
    itemId.hasPrefix("u:") ? String(itemId.dropFirst(2)) : nil
}

/// The run an end card belongs to (`e:<run>`).
public func runOfEndCard(_ itemId: String) -> String? {
    itemId.hasPrefix("e:") ? String(itemId.dropFirst(2)) : nil
}

/// The run a run's final answer belongs to (`r:<run>`); `nil` for an answer inside a run's work (`a:`), one being written
/// (`w:`) or any other row. Only a final answer starts a chat (item 2864).
public func runOfFinalAnswer(_ itemId: String) -> String? {
    itemId.hasPrefix("r:") ? String(itemId.dropFirst(2)) : nil
}

/// Whether the answer of `run` can start a chat of its own (New chat from here, item 2864; the web's `canBranch`,
/// `branchrules.js`): a finished answer of the chat's own, in a chat that is no task of another, not a helper's, nor one
/// that failed or was stopped, as the daemon holds (`store/branching.py`). Pure.
public func canStartChat(from run: RunRecord, in thread: ThreadRecord) -> Bool {
    run.status == "done" && run.parentRunId == nil && thread.laneOf == nil
}

/// The keys of New chat from here's calls: one per answer, kept until its call went through, so that a tap sent again
/// after a failure is the same call and makes one chat, never two (the daemon answers a repeated key with the chat it
/// made). Pure.
public struct BranchKeys: Sendable {
    private var kept: [String: String] = [:]
    private let make: @Sendable () -> String

    public init(make: @escaping @Sendable () -> String = { UUID().uuidString }) { self.make = make }

    /// The key of the call for the answer of `run`: the same until `done`.
    public mutating func key(for run: String) -> String {
        if let key: String = kept[run] { return key }
        let key: String = make()
        kept[run] = key
        return key
    }

    /// The call for `run` went through: a later tap is a new call.
    public mutating func done(_ run: String) { kept[run] = nil }
}

/// What the owner may do with a message of theirs: Edit from here and Retry need a chat that can go back to before it
/// (`rewindable`), a message of their own in a run of the chat's own (not a helper's), and no run at work in the chat
/// (the daemon refuses a rewind under a working run).
public struct OwnerMessageOffer: Equatable, Sendable {
    public let canRewind: Bool
    /// Why Edit from here is not offered now, in the engine's words for the screen to say; `nil` when it is.
    public let refusal: RewindRefusal?
}

public enum RewindRefusal: Equatable, Sendable {
    /// A run of the chat works: stop it or wait for it.
    case working
    /// The chat cannot go back to before this message (a helper's run, an older run, Dot's own note).
    case notRewindable
}

public func ownerMessageOffer(run: RunRecord, chatWorking: Bool) -> OwnerMessageOffer {
    let message: Bool = run.followsReaction == nil && !run.carriesEarlierGoal
    let own: Bool = run.parentRunId == nil && message && !runsWithoutOwnersWords.contains(run.source)
    guard own, run.rewindable == true else { return OwnerMessageOffer(canRewind: false, refusal: .notRewindable) }
    guard !chatWorking else { return OwnerMessageOffer(canRewind: false, refusal: .working) }
    return OwnerMessageOffer(canRewind: true, refusal: nil)
}

/// What the card at the end of a run that did not end done offers: Continue (`POST /runs/{id}/resume`) when the daemon
/// says the run can be resumed (cut off, blocked or failed, the newest of its chat) and its model did not decline the
/// task (item 1889: such a run is restarted on another model, never continued on the one that declined it), and Retry
/// (rewind, then the message again) whenever its message can be gone back to, as the web offers it under any answer of
/// such a message; `cutOff` names how a restart cut it off.
public struct EndOffer: Equatable, Sendable {
    public let resume: Bool
    public let retry: Bool
    public let cutOff: String?

    public init(resume: Bool, retry: Bool, cutOff: String?) {
        self.resume = resume
        self.retry = retry
        self.cutOff = cutOff
    }
}

/// What the end card of a run with the status `status` offers: nothing for one that waits on the owner (item 2130: its
/// question card above carries the work on, and Retry or Continue would ask again what it asked), else `offer`. Pure.
public func endOffer(_ offer: EndOffer, status: String) -> EndOffer {
    status == waitingEnd ? EndOffer(resume: false, retry: false, cutOff: nil) : offer
}

/// `newest` is the chat's newest run as the view gives it; `run` the run the card ends.
public func endOffer(run: RunRecord, newest: RunDetail?, chatWorking: Bool) -> EndOffer {
    let isNewest: Bool = newest?.run.id == run.id
    // A run the goal check's own trouble ended shows as a finished answer, which offers no Continue (item 2981).
    let resume: Bool =
        isNewest && !chatWorking && newest?.resumable == true && newest?.run.endReason != modelRefused
        && !endedCheckTrouble(status: run.status, endReason: run.endReason)
    let retry: Bool = ownerMessageOffer(run: run, chatWorking: chatWorking).canRewind
    return EndOffer(resume: resume, retry: retry, cutOff: isNewest ? newest?.cutOff : nil)
}

/// How the end card of `run` hands the task to another model (items 3857 and 4048): a declined task starts again on the
/// chosen model (`POST /runs/{id}/restart`), while a resumable provider limit, balance or service refusal continues
/// from where it stopped (`POST /runs/{id}/resume` with `model`). Pure.
public enum AnotherModelWay: Equatable, Sendable {
    case restart
    case resume
}

/// The daemon's `_service_line` failure reasons (`store/endings.py`) that tell the owner to choose another model
/// (item 4048): their end cards offer Try another model directly instead of making them hunt for the model menu.
private let anotherModelFailureReasons: Set<String> = [
    "The account reached its limit for now. Send a message here later to go on, or choose another model.",
    "The account's balance or plan does not pay for this model. Top it up on the service's site, or choose another model, then send a message here to go on.",
    "The service refused the request. Choose another model, or send a message here later to go on.",
    "Your Claude plan reached its limit for now. Continue here after it resets, or choose another model.",
]

/// How the end card of `run` offers its task to another model (items 3857 and 4048); `nil` when it does not. Only the
/// chat's newest finished run when nothing works there, never the retired Share mode. Pure.
public func anotherModelWay(run: RunRecord, newest: RunDetail?, chatWorking: Bool) -> AnotherModelWay? {
    guard run.finishedAt != nil, run.mode != "share", newest?.run.id == run.id, !chatWorking else { return nil }
    if run.endReason == modelRefused { return .restart }
    if run.status == "failed", newest?.resumable == true, let reason = run.failureReason,
        anotherModelFailureReasons.contains(reason)
    {
        return .resume
    }
    return nil
}

/// Whether the end card of `run` offers its task to another model (items 3857 and 4048). Pure.
public func offersAnotherModel(run: RunRecord, newest: RunDetail?, chatWorking: Bool) -> Bool {
    anotherModelWay(run: run, newest: newest, chatWorking: chatWorking) != nil
}

/// Retry's new run (web `retry`, item 1185): the rewound message's words and files, with the choices the chat keeps, for
/// the same agent, in the same chat even when the rewind left no run in it: the phone stays on the chat it retried in
/// (the web opens a new chat then, which a phone would leave the owner looking at an empty one for). The kept effort
/// goes only when the chosen model offers it (`efforts`, the model's levels from `GET /api/models`), as the web checks
/// the level against the model's own: the daemon refuses a level its model does not offer.
public func retryRun(cut: RewindView, choices: ChatChoices?, past: RunRecord, efforts: [String], key: String) -> RetryRun {
    let effort: String? = choices?.effort.flatMap { efforts.contains($0) ? $0 : nil }
    return RetryRun(
        goal: cut.text, key: key, mode: choices?.mode ?? past.mode, model: choices?.model, effort: effort, speed: choices?.speed ?? "standard",
        approvals: choices?.approvals, goalMode: choices?.goalMode, threadId: cut.threadId, agentId: past.agentId,
        attachments: cut.files.map(\.id), retryOf: past.id)
}

/// A model reference as the owner reads it: the provider apart from the model ("opencode_go:deepseek-v4.1-flash" →
/// "opencode_go", "deepseek-v4.1-flash"); a reference with no provider has none.
public struct ModelParts: Equatable, Sendable {
    public let provider: String?
    public let model: String
}

public func modelParts(_ ref: String) -> ModelParts {
    guard let colon = ref.firstIndex(of: ":"), colon != ref.startIndex else { return ModelParts(provider: nil, model: ref) }
    return ModelParts(provider: String(ref[..<colon]), model: String(ref[ref.index(after: colon)...]))
}

/// A provider's name as the owner reads it ("claude_code" → "Claude Code", "opencode_go" → "OpenCode Go"); one the
/// table does not know is its words with each first letter raised.
public func providerTitle(_ id: String) -> String {
    let known: [String: String] = [
        "claude_code": "Claude Code", "opencode": "OpenCode", "opencode_go": "OpenCode Go", "openrouter": "OpenRouter", "ollama": "Ollama",
        "deepseek": "DeepSeek", "anthropic": "Anthropic", "openai": "OpenAI", "codex": "Codex", "gemini": "Gemini", "lmstudio": "LM Studio",
    ]
    if let name = known[id] { return name }
    return id.split(separator: "_").map { $0.prefix(1).uppercased() + $0.dropFirst() }.joined(separator: " ")
}
