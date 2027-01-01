import Foundation

// The daemon's sync contract (item 1686, `docs/schemas/thread-sync.schema.json`) as the engine reads it. Each type decodes
// the fields the app uses; a field the app does not read is not named, so a daemon that adds fields breaks nothing.
// `ContractSchemaTests` decodes the smallest and the fullest instance the schema allows into every type here.

/// One event of a run, as `/api/runs/{id}/stream` and the chat's stream send it. `id` 0 is a live-only event (the
/// words being written, `thread_changed`).
public struct EventRecord: Codable, Sendable, Hashable {
    public let id: Int
    public let runId: String
    public let ts: Double
    public let kind: String
    public let data: [String: JSONValue]

    public init(id: Int, runId: String, ts: Double, kind: String, data: [String: JSONValue]) {
        self.id = id
        self.runId = runId
        self.ts = ts
        self.kind = kind
        self.data = data
    }

    enum CodingKeys: String, CodingKey {
        case id, ts, kind, data
        case runId = "run_id"
    }
}

public struct ThreadRecord: Codable, Sendable, Hashable {
    public let id: String
    public let title: String
    public let source: String
    public let createdAt: Double
    public let updatedAt: Double
    public let agentId: String?
    /// The chat this thread is a task of (item 2013: a lane); `nil` for a chat, and from a daemon before lanes.
    public var laneOf: String? = nil

    enum CodingKeys: String, CodingKey {
        case id, title, source
        case createdAt = "created_at"
        case updatedAt = "updated_at"
        case agentId = "agent_id"
        case laneOf = "lane_of"
    }
}

/// A chat as the list shows it.
public struct ThreadSummary: Codable, Sendable, Hashable {
    public let id: String
    public let title: String
    public let source: String
    public let createdAt: Double
    public let updatedAt: Double
    public let pinnedAt: Double?
    public let runCount: Int
    public let latestRunId: String
    public let latestStatus: String
    public let latestCreatedAt: Double
    public let unread: Bool
    public let actorId: String?
    public let lastMessage: String
    public let lastRole: String
    /// Why the newest run ended as the store keeps it (`unverified`: an act of it no call was seen to hold, item 2096);
    /// `nil` while it works, when no reason was kept, and from an older daemon.
    public var latestEndReason: String? = nil
    /// When the owner hid the chat from the lists (item 2465, on any device); `nil` for one in sight and from an older
    /// daemon.
    public var hiddenAt: Double? = nil
    /// The bot whose main chat this is (item 2608): an agent's id, or `dot` for Dot's; `nil` for any other chat and from
    /// an older daemon.
    public var mainOf: String? = nil
    /// The chat's tasks (its lanes, item 2013) the owner has not seen since they ended, by their threads' ids (item
    /// 2756): no list holds a lane, so its chat carries them; `nil` from an older daemon.
    public var unreadTasks: [String]? = nil
    /// How many of the chat's tasks (its lanes) work now (item 4244); one that waits for the owner is not counted.
    /// `nil` from an older daemon, which says nothing of them.
    public var workingTasks: Int? = nil

    /// Whether the chat holds anything the owner has not seen (item 2756): its own newest run, or one of its tasks'.
    public var hasUnread: Bool { unread || !(unreadTasks ?? []).isEmpty }

    enum CodingKeys: String, CodingKey {
        case id, title, source, unread
        case createdAt = "created_at"
        case updatedAt = "updated_at"
        case pinnedAt = "pinned_at"
        case runCount = "run_count"
        case latestRunId = "latest_run_id"
        case latestStatus = "latest_status"
        case latestCreatedAt = "latest_created_at"
        case actorId = "actor_id"
        case lastMessage = "last_message"
        case lastRole = "last_role"
        case latestEndReason = "latest_end_reason"
        case hiddenAt = "hidden_at"
        case mainOf = "main_of"
        case unreadTasks = "unread_tasks"
        case workingTasks = "working_tasks"
    }
}

/// A chat the composer's `@` panel offers (item 2755, `GET /api/threads/mentions`, the newest first): every chat with a
/// run a person started, a bot's tasks and the group chats among them, by its title. Whose it is: the group's when
/// `teamId` names one, else the bot's of `agentId` (`dot` for Dot's own).
public struct MentionChat: Codable, Sendable, Hashable {
    public let id: String
    public let title: String
    public let latestAt: Double
    public let agentId: String
    public let teamId: String?

    public init(id: String, title: String, latestAt: Double, agentId: String, teamId: String?) {
        self.id = id
        self.title = title
        self.latestAt = latestAt
        self.agentId = agentId
        self.teamId = teamId
    }

    enum CodingKeys: String, CodingKey {
        case id, title
        case latestAt = "latest_at"
        case agentId = "agent_id"
        case teamId = "team_id"
    }
}

/// The reasons a run ended stored failed only because the goal check itself could not give a verdict (items 1402 and
/// 2502): no model could answer it (`unavailable`, and `goal_check_unavailable`, the name stored before), the provider
/// refused it, or its answer was no verdict after its retry. As the web reads it (`runoutcome.js` `CHECK_TROUBLE`).
private let checkTroubleReasons: Set<String> = ["unavailable", "goal_check_unavailable", "provider_refusal", "malformed_verdict"]

/// Whether a run ended stored failed only for the goal check's own trouble (item 2981). The run's work stands and nothing
/// in it failed, and the owner can do nothing about the check: the chat shows its answer as a plain finished one, with no
/// "Not verified" card, no reviewer text and no Continue (``endOffer(run:newest:chatWorking:)``); the store, the run's
/// steps and events and the run inspector keep the facts. Pure.
public func endedCheckTrouble(status: String, endReason: String?) -> Bool {
    status == "failed" && endReason.map(checkTroubleReasons.contains) == true
}

/// The status a chat shows a run's end under: `done` for one that ended only for the goal check's own trouble
/// (``endedCheckTrouble(status:endReason:)``), else its stored status. Pure.
public func shownStatus(_ status: String, endReason: String?) -> String {
    endedCheckTrouble(status: status, endReason: endReason) ? "done" : status
}

/// Whether a run ended not verified (item 2096): stored failed with the reason `unverified` (an act of it was never seen
/// to hold), `goal_check_refused` (its end the goal check did not accept, item 2249), or `unmet_evidence` (the evidence
/// did not show the goal reached, item 2502). It finished with its work and Dot could not confirm all of it: neither
/// done nor "The run failed", as the web says it (`runoutcome.js`). Not one the goal check's own trouble ended
/// (``endedCheckTrouble(status:endReason:)``, item 2981).
public func endedUnverified(status: String, endReason: String?) -> Bool {
    status == "failed" && (endReason == "unverified" || endReason == "goal_check_refused" || endReason == unmetEvidence)
}

/// How a run ended whose goal check found the evidence not enough (`RunRecord.end_reason`, item 2502).
public let unmetEvidence: String = "unmet_evidence"

/// Whether a run ended partly done (item 2581): stored failed with the reason `partial`, which only the daemon's end
/// writes. Its answer stands, and an outcome the owner asked for (a plan's page) was not delivered: "Partly done" in
/// amber, never "The run failed", as the web says it (`runoutcome.js`).
public func endedPartial(status: String, endReason: String?) -> Bool {
    status == "failed" && endReason == "partial"
}

/// What a chat's newest waiting ask wants (item 3590): its kind (a question, or anything else as an approval) and a
/// question's short topic from its header, empty when it has none.
public struct AskPreview: Codable, Sendable, Hashable {
    public let kind: String
    public let topic: String?
}

public struct ThreadRow: Codable, Sendable, Hashable {
    public let summary: ThreadSummary
    public let revision: Int
    public let asks: Int
    /// How many of its helpers its run waits on, at work (item 1920; absent from an older daemon).
    public let helpers: Int?
    /// What works for it with no run of it waiting: helpers let go, background commands, its loop (item 1920; absent
    /// from an older daemon).
    public let background: [BackgroundWork]?
    /// What its newest waiting ask wants (item 3590; absent when none waits or from an older daemon).
    public var ask: AskPreview? = nil
}

/// `GET /api/threads/view`.
public struct ThreadsView: Codable, Sendable, Hashable {
    public let revision: Int
    public let threads: [ThreadRow]
}

public struct RunRecord: Codable, Sendable, Hashable {
    public let id: String
    public let threadId: String
    public let goal: String
    public let mode: String
    public let model: String
    public let status: String
    public let createdAt: Double
    public let finishedAt: Double?
    public let result: String
    public let parentRunId: String?
    public let source: String
    public let effort: String?
    /// The tokens the run's model read and wrote, in all (absent in older daemons' views).
    public let inputTokens: Int?
    public let outputTokens: Int?
    /// The approval mode it ran with (`supervised`, `ask`, `auto`, `yolo`).
    public let approvals: String?
    /// The owner's reaction the run follows up (item 844): the transcript draws no owner's message for it.
    public let followsReaction: String?
    /// Whether the run goes on from an earlier one with that run's goal (item 4044); `nil` from a daemon that does not say.
    public var goesOn: Bool? = nil
    /// Whether the chat can be rewound to before this run's message (Edit from here and Retry, item 282); `nil` from a
    /// daemon or a fixture that does not say.
    public var rewindable: Bool? = nil
    /// The agent the run belongs to (item 86), `nil` for Dot.
    public var agentId: String? = nil
    /// Why the run ended (`model_refused` when its model declined the task, item 1889), `nil` while it works.
    public var endReason: String? = nil
    /// The stable line the Mac sends for a failed run; absent on older Macs.
    public var failureReason: String? = nil
    /// The opaque token the daemon gave this run (item 3636): sent back as `before_cursor`, as it was given and
    /// never built here, to read the page before this run. `nil` from a daemon from before item 3636.
    public var cursor: String? = nil

    public init(
        id: String, threadId: String, goal: String, mode: String, model: String, status: String, createdAt: Double, finishedAt: Double?,
        result: String, parentRunId: String?, source: String, effort: String?, inputTokens: Int?, outputTokens: Int?,
        approvals: String?, followsReaction: String?
    ) {
        self.id = id
        self.threadId = threadId
        self.goal = goal
        self.mode = mode
        self.model = model
        self.status = status
        self.createdAt = createdAt
        self.finishedAt = finishedAt
        self.result = result
        self.parentRunId = parentRunId
        self.source = source
        self.effort = effort
        self.inputTokens = inputTokens
        self.outputTokens = outputTokens
        self.approvals = approvals
        self.followsReaction = followsReaction
    }

    enum CodingKeys: String, CodingKey {
        case id, goal, mode, model, status, result, source, effort, approvals
        case threadId = "thread_id"
        case createdAt = "created_at"
        case finishedAt = "finished_at"
        case parentRunId = "parent_run_id"
        case inputTokens = "input_tokens"
        case outputTokens = "output_tokens"
        case followsReaction = "follows_reaction"
        case goesOn = "goes_on"
        case rewindable
        case agentId = "agent_id"
        case endReason = "end_reason"
        case failureReason = "failure_reason"
        case cursor
    }

    /// Whether the run still goes (it can be stopped, a steer reaches it).
    public var isActive: Bool { status == "queued" || status == "running" || status == "blocked" || status == "ending" }

    /// Whether the run's goal is an earlier run's, so that no message of the owner's stands for it (item 4044). An older
    /// daemon does not say; a resumed run (source `resume`) is one all the same.
    public var carriesEarlierGoal: Bool { goesOn == true || source == "resume" }

    /// The same run after a ``run_finished`` event of the stream says how it ended (item 3580), before the view is
    /// read again: the chat's capsule leaves Waiting for you as soon as a stopped run's end arrives.
    public func ended(_ status: String, result: String, at: Double?, endReason: String? = nil) -> RunRecord {
        var copy: RunRecord = RunRecord(
            id: id, threadId: threadId, goal: goal, mode: mode, model: model, status: status, createdAt: createdAt,
            finishedAt: at ?? finishedAt, result: result, parentRunId: parentRunId, source: source, effort: effort,
            inputTokens: inputTokens, outputTokens: outputTokens, approvals: approvals, followsReaction: followsReaction)
        copy.goesOn = goesOn
        copy.rewindable = rewindable
        copy.agentId = agentId
        copy.endReason = endReason ?? self.endReason
        copy.failureReason = failureReason
        copy.cursor = cursor
        return copy
    }
}

public struct ChatChoices: Codable, Sendable, Hashable {
    public let mode: String
    public let model: String?
    public let effort: String?
    public let speed: String
    public let approvals: String?
    public let goalMode: Bool?

    public init(mode: String, model: String?, effort: String?, speed: String, approvals: String?, goalMode: Bool?) {
        self.mode = mode
        self.model = model
        self.effort = effort
        self.speed = speed
        self.approvals = approvals
        self.goalMode = goalMode
    }

    /// The same choices with another model and effort.
    public func with(model next: String?, effort level: String?) -> ChatChoices {
        ChatChoices(mode: mode, model: next, effort: level, speed: speed, approvals: approvals, goalMode: goalMode)
    }

    /// The same choices with another speed (`standard` or `fast`).
    public func with(speed next: String) -> ChatChoices {
        ChatChoices(mode: mode, model: model, effort: effort, speed: next, approvals: approvals, goalMode: goalMode)
    }

    /// The same choices with another approval mode; `nil` takes the daemon's `[policy] approvals`.
    public func with(approvals next: String?) -> ChatChoices {
        ChatChoices(mode: mode, model: model, effort: effort, speed: speed, approvals: next, goalMode: goalMode)
    }

    /// The same choices with another mode (`auto`, `task`, `chat` or `research`). A chat has no goal mode (the daemon
    /// refuses `chat` with goal mode on), so `chat` leaves goal mode to the daemon, as the web sends it.
    public func with(mode next: String) -> ChatChoices {
        ChatChoices(mode: next, model: model, effort: effort, speed: speed, approvals: approvals, goalMode: next == "chat" ? nil : goalMode)
    }

    /// The same choices with goal mode on or off; `nil` takes `[agent] goal_mode`. A chat keeps none.
    public func with(goalMode next: Bool?) -> ChatChoices {
        ChatChoices(mode: mode, model: model, effort: effort, speed: speed, approvals: approvals, goalMode: mode == "chat" ? nil : next)
    }

    /// What a new chat starts with when the owner chose nothing: the daemon's model, level and approvals, the words
    /// settling the mode (item 495).
    public static let daemons: ChatChoices = ChatChoices(mode: "auto", model: nil, effort: nil, speed: "standard", approvals: nil, goalMode: nil)

    enum CodingKeys: String, CodingKey {
        case mode, model, effort, speed, approvals
        case goalMode = "goal_mode"
    }

    /// Every field is written, `null` for the daemon's: its `ChatChoices` requires them all, and a body that leaves one
    /// out (Swift's own encoding drops a `nil`) is refused with 422, so a model picked for a chat was never kept.
    public func encode(to encoder: any Encoder) throws {
        var container: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(mode, forKey: .mode)
        try container.encode(model, forKey: .model)
        try container.encode(effort, forKey: .effort)
        try container.encode(speed, forKey: .speed)
        try container.encode(approvals, forKey: .approvals)
        try container.encode(goalMode, forKey: .goalMode)
    }
}

/// The newest run's page (`GET /api/runs/{id}`), the part the engine reads.
public struct RunDetail: Codable, Sendable, Hashable {
    public let run: RunRecord
    public let title: String
    public let active: Bool
    public let held: Bool
    public let choices: ChatChoices?
    /// Whether the run was cut off, blocked or failed and a new run can go on from where it stopped (`POST
    /// /runs/{id}/resume`); `nil` from a daemon or a fixture that does not say.
    public var resumable: Bool? = nil
    /// How the run was cut off (`daemon_restarted`, `daemon_shutdown`, `process_ended`, `process_died`), else `nil`.
    public var cutOff: String? = nil
    /// The context of the run's model in tokens (item 2729), which "Chat space used" measures a step's prompt against;
    /// `nil` from a daemon before it.
    public var contextTokens: Int? = nil
    /// When the run, which the Claude plan's limit ended, goes on by itself (epoch seconds, item 4066); `nil` when it
    /// waits for the owner.
    public var autoResumeAt: Double? = nil

    enum CodingKeys: String, CodingKey {
        case run, title, active, held, choices, resumable
        case cutOff = "cut_off"
        case contextTokens = "context_tokens"
        case autoResumeAt = "auto_resume_at"
    }
}

public struct QueuedMessageView: Codable, Sendable, Hashable {
    public let id: String
    public let threadId: String
    public let position: Int
    public let text: String
    public let createdAt: Double
    public let source: String
    /// Whether it may start now as a task of its own of its chat (item 2131, **Run separately**): a plain message of a
    /// chat that may run several tasks and is not a team's. A daemon before it says nothing, which is `false`.
    public var separate: Bool = false

    enum CodingKeys: String, CodingKey {
        case id, position, text, source, separate
        case threadId = "thread_id"
        case createdAt = "created_at"
    }
}

extension QueuedMessageView {
    public init(from decoder: any Decoder) throws {
        let container: KeyedDecodingContainer<CodingKeys> = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        threadId = try container.decode(String.self, forKey: .threadId)
        position = try container.decode(Int.self, forKey: .position)
        text = try container.decode(String.self, forKey: .text)
        createdAt = try container.decode(Double.self, forKey: .createdAt)
        source = try container.decode(String.self, forKey: .source)
        separate = try container.decodeIfPresent(Bool.self, forKey: .separate) ?? false
    }
}

/// A chat's queue: what starts after the run at work, in order; `held` while the owner held it.
public struct QueueView: Codable, Sendable, Hashable {
    public let held: Bool
    public let messages: [QueuedMessageView]
    public let besideRunId: String?
    public let besideThreadId: String?
    /// Where a message just sent to a chat with several tasks went (item 2012); `nil` for any other message, and from a
    /// daemon before tasks.
    public var routed: RoutedMessage? = nil
    /// The run at work a message sent with Steer went into (item 2441); `nil` when it was routed elsewhere or queued,
    /// and for any other message.
    public var steeredRunId: String? = nil
    /// The queued message a message just sent became (item 3710), also when it has left the queue since; `nil` for one
    /// that went elsewhere, and from an older daemon.
    public var messageId: String? = nil

    public init(held: Bool, messages: [QueuedMessageView], besideRunId: String?, besideThreadId: String?) {
        self.held = held
        self.messages = messages
        self.besideRunId = besideRunId
        self.besideThreadId = besideThreadId
    }

    enum CodingKeys: String, CodingKey {
        case held, messages, routed
        case besideRunId = "beside_run_id"
        case besideThreadId = "beside_thread_id"
        case steeredRunId = "steered_run_id"
        case messageId = "message_id"
    }
}

/// Where a message sent to a chat with several tasks went (item 2012, `RoutedMessage`): `kind` is `stopped`, `new`,
/// `queued`, `steered` or `continued`; `threadId` the task's thread (the chat's own for a stop of every task), `runId`
/// the run it started, steered or stopped, `messageId` the queued message it became.
public struct RoutedMessage: Codable, Sendable, Hashable {
    public let kind: String
    public let threadId: String
    public let runId: String?
    public let messageId: String?

    public init(kind: String, threadId: String, runId: String?, messageId: String?) {
        self.kind = kind
        self.threadId = threadId
        self.runId = runId
        self.messageId = messageId
    }

    enum CodingKeys: String, CodingKey {
        case kind
        case threadId = "thread_id"
        case runId = "run_id"
        case messageId = "message_id"
    }
}

/// A task of a chat with several (item 2013, `ChatTaskView`): its thread (the chat's own, or a lane), its title, its
/// newest run and that run's status, `state` (`working`, `waits` for the owner, or `ended`), and whether it is the chat's
/// own.
public struct ChatTaskView: Codable, Sendable, Hashable, Identifiable {
    public let threadId: String
    public let title: String
    public let runId: String
    public let status: String
    public let state: String
    public let own: Bool
    /// The task has a card that waits for the owner, even while its run still says running (item 4213).
    /// Older Macs omit it; their blocked status still tells the wait.
    public var waitingForOwner: Bool? = nil
    /// Its newest run ended after the owner last saw it (item 2756); `nil` from an older daemon.
    public var unread: Bool? = nil
    /// Who works on it (item 2760): the bot its newest run is of (`dot` for Dot's own), whose face its row wears; `nil`
    /// from an older daemon.
    public var agentId: String? = nil
    /// That bot's name; `nil` once the bot was deleted, or from an older daemon.
    public var agentName: String? = nil

    public init(
        threadId: String, title: String, runId: String, status: String, state: String, own: Bool, unread: Bool?, agentId: String?,
        agentName: String?
    ) {
        self.threadId = threadId
        self.title = title
        self.runId = runId
        self.status = status
        self.state = state
        self.own = own
        self.unread = unread
        self.agentId = agentId
        self.agentName = agentName
    }

    public var id: String { threadId }

    enum CodingKeys: String, CodingKey {
        case title, status, state, own, unread
        case waitingForOwner = "waiting_for_owner"
        case threadId = "thread_id"
        case runId = "run_id"
        case agentId = "agent_id"
        case agentName = "agent_name"
    }
}

/// The tasks of a chat (item 2013, `TasksView`): the chat, its title, how many tasks may work at once, and its tasks,
/// none while it has no lane.
public struct TasksView: Codable, Sendable, Hashable {
    public let chatId: String
    public let chatTitle: String
    public let cap: Int
    public let tasks: [ChatTaskView]

    public init(chatId: String, chatTitle: String, cap: Int, tasks: [ChatTaskView]) {
        self.chatId = chatId
        self.chatTitle = chatTitle
        self.cap = cap
        self.tasks = tasks
    }

    enum CodingKeys: String, CodingKey {
        case cap, tasks
        case chatId = "chat_id"
        case chatTitle = "chat_title"
    }
}

/// An approval or a question waiting for the owner.
public struct ApprovalRecord: Codable, Sendable, Hashable {
    public let id: String
    public let runId: String
    public let createdAt: Double
    public let status: String
    public let tool: String
    public let summary: String
    public let severity: String
    /// What the ask carries: a question's `question`, `options` and `multiple`; a secret's `label` and `why`; an
    /// approval's `target`, `kind` and `flags`.
    public let args: [String: JSONValue]?
    public let note: String?
    /// When a step kept for the owner lapses (item 482); `nil` for any other.
    public let keptUntil: Double?
    /// Who decided it (`decided_by`): the owner's route, or one of `QuestionCardDeciders` when the card ended without a
    /// press on it (item 2683, which the phone reads from item 2689). `nil` while it waits, and from a daemon before it.
    public let decidedBy: String?

    public init(
        id: String, runId: String, createdAt: Double, status: String, tool: String, summary: String, severity: String,
        args: [String: JSONValue]?, note: String?, keptUntil: Double?, decidedBy: String?
    ) {
        self.id = id
        self.runId = runId
        self.createdAt = createdAt
        self.status = status
        self.tool = tool
        self.summary = summary
        self.severity = severity
        self.args = args
        self.note = note
        self.keptUntil = keptUntil
        self.decidedBy = decidedBy
    }

    enum CodingKeys: String, CodingKey {
        case id, status, tool, summary, severity, args, note
        case runId = "run_id"
        case createdAt = "created_at"
        case keptUntil = "kept_until"
        case decidedBy = "decided_by"
    }
}

/// What a helper does now (`step` of a helper): the tool, a short target of its arguments, the plain line.
public struct HelperStep: Codable, Sendable, Hashable {
    public let tool: String
    public let target: String
    public let line: String
    public let at: Double

    public init(tool: String, target: String, line: String, at: Double) {
        self.tool = tool
        self.target = target
        self.line = line
        self.at = at
    }
}

/// A run a run of the chat started in a chat of its own (plan §18).
public struct HelperView: Codable, Sendable, Hashable {
    public let runId: String
    public let parentRunId: String?
    public let threadId: String
    public let agentId: String?
    /// The name of the bot a message started this run with (item 2738, its `run_queued`'s `agent_name`): the chat says
    /// its failed or stopped run by it. `nil` for a helper that is no bot's message.
    public let agentName: String?
    public let title: String
    public let status: String
    public let startedAt: Double
    public let finishedAt: Double?
    public let provider: String
    public let model: String
    public let effort: String?
    public let step: HelperStep?
    public let blocking: Bool
    public let stop: String

    public init(
        runId: String, parentRunId: String?, threadId: String, agentId: String?, agentName: String? = nil, title: String,
        status: String, startedAt: Double, finishedAt: Double?, provider: String, model: String, effort: String?,
        step: HelperStep?, blocking: Bool, stop: String
    ) {
        self.runId = runId
        self.parentRunId = parentRunId
        self.threadId = threadId
        self.agentId = agentId
        self.agentName = agentName
        self.title = title
        self.status = status
        self.startedAt = startedAt
        self.finishedAt = finishedAt
        self.provider = provider
        self.model = model
        self.effort = effort
        self.step = step
        self.blocking = blocking
        self.stop = stop
    }

    enum CodingKeys: String, CodingKey {
        case title, status, provider, model, effort, step, blocking, stop
        case runId = "run_id"
        case parentRunId = "parent_run_id"
        case threadId = "thread_id"
        case agentId = "agent_id"
        case agentName = "agent_name"
        case startedAt = "started_at"
        case finishedAt = "finished_at"
    }

    /// The same helper ended with `status` at `at`.
    public func ended(status next: String, at: Double) -> HelperView {
        HelperView(
            runId: runId, parentRunId: parentRunId, threadId: threadId, agentId: agentId, agentName: agentName, title: title, status: next,
            startedAt: startedAt, finishedAt: at, provider: provider, model: model, effort: effort, step: nil,
            blocking: blocking, stop: stop)
    }

    /// The helper's title as a row shows it: the first sentence of what the daemon names it, ids taken out, at most 40
    /// characters (the lead's look at N1c: a goal is no title).
    public var shortTitle: String { DotEngine.shortTitle(title) }

    /// The same helper doing `next`.
    public func doing(_ next: HelperStep) -> HelperView {
        HelperView(
            runId: runId, parentRunId: parentRunId, threadId: threadId, agentId: agentId, agentName: agentName, title: title, status: status,
            startedAt: startedAt, finishedAt: finishedAt, provider: provider, model: model, effort: effort, step: next,
            blocking: blocking, stop: stop)
    }
}

/// What works for the chat with no run of it waiting: `helper`, `command` or `loop`.
public struct BackgroundWork: Codable, Sendable, Hashable {
    public let kind: String
    public let id: String
    /// A command's few words from its model, else the command itself.
    public let title: String
    /// A command whole (item 4413); `nil` for a helper or a loop, and from a Mac before the field, whose `title` it is.
    public let command: String?
    public let startedAt: Double

    enum CodingKeys: String, CodingKey {
        case kind, id, title, command
        case startedAt = "started_at"
    }
}

public struct ReactionRecord: Codable, Sendable, Hashable {
    public let runId: String
    public let message: String
    public let reaction: String

    enum CodingKeys: String, CodingKey {
        case message, reaction
        case runId = "run_id"
    }
}

public struct DraftRecord: Codable, Sendable, Hashable {
    public let id: String
    public let runId: String
    public let channel: String
    public let subject: String
    public let status: String
    /// The draft's words: a run that writes the draft again (item 2047) changes them while it still waits, so a card
    /// that keys on the record reads it again.
    public let body: String?

    enum CodingKeys: String, CodingKey {
        case id, channel, subject, status, body
        case runId = "run_id"
    }
}

/// A work order a run of the chat handed out, as the chat's card lists it (item 4095, the daemon's `OrderRow`).
public struct ChatOrder: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    /// `nil` for an order that read outside content: its words are not shown as Dot's own.
    public let title: String?
    public let status: String
    public let agentId: String
    public let agentName: String
    /// The run that handed it out.
    public let runId: String?
    /// The chat of its newest attempt; `nil` before the first, or once that run is gone.
    public let tryThreadId: String?
    public let handedAt: Double
    public let changedAt: Double

    enum CodingKeys: String, CodingKey {
        case id, title, status
        case agentId = "agent_id"
        case agentName = "agent_name"
        case runId = "run_id"
        case tryThreadId = "try_thread_id"
        case handedAt = "handed_at"
        case changedAt = "changed_at"
    }

    public init(
        id: String, title: String?, status: String, agentId: String, agentName: String, runId: String?, tryThreadId: String?,
        handedAt: Double, changedAt: Double
    ) {
        self.id = id
        self.title = title
        self.status = status
        self.agentId = agentId
        self.agentName = agentName
        self.runId = runId
        self.tryThreadId = tryThreadId
        self.handedAt = handedAt
        self.changedAt = changedAt
    }
}

/// `GET /api/threads/{id}/view`: the chat's small state at `revision`, and the newest run's tail.
public struct ThreadView: Codable, Sendable, Hashable {
    public let revision: Int
    public let thread: ThreadRecord
    public let summary: ThreadSummary?
    public let runs: [RunRecord]
    public let older: Bool
    public let newest: RunDetail?
    public let newestEvents: [EventRecord]
    public let newestEventsCut: Bool
    /// What the runs in this window showed in the conversation (page references, card events with a chart). Older
    /// daemons and cached views omit the field.
    public let shownEvents: [EventRecord]?
    public let queue: QueueView
    public let asks: [ApprovalRecord]
    public let helpers: [HelperView]
    public let background: [BackgroundWork]
    public let reactions: [ReactionRecord]
    public let drafts: [DraftRecord]
    /// The schedules that belong to the chat (`schedules`, item 1333): a routine's message is named by its schedule.
    /// `nil` from a daemon that sends none.
    public var schedules: [ChatSchedule]? = nil
    /// The tasks of the chat this thread is, or is a lane of (item 2013); `nil` from a daemon before tasks.
    public var tasks: TasksView? = nil
    /// Where the chat came from when it was started from a finished answer (item 2864); `nil` for any other chat, and
    /// from a daemon before it.
    public var branchedFrom: BranchOrigin? = nil
    /// The work orders the chat's runs handed out, oldest first (item 4095); `nil` from a daemon before them.
    public var orders: [ChatOrder]? = nil
    /// The runs of the chat's tasks (its lanes) that were at work within this page's time, oldest first (item 4043);
    /// `nil` from a daemon before them, none in a task's own view.
    public var laneRuns: [RunRecord]? = nil
    /// The owner's messages waiting in the queues of the chat's tasks (item 4043).
    public var laneQueue: [QueuedMessageView]? = nil
    /// The threads of those tasks whose queue waits for the owner's Resume.
    public var laneQueueHeld: [String]? = nil

    enum CodingKeys: String, CodingKey {
        case revision, thread, summary, runs, older, newest, queue, asks, helpers, background, reactions, drafts
        case schedules, tasks, orders
        case laneRuns = "lane_runs"
        case laneQueue = "lane_queue"
        case laneQueueHeld = "lane_queue_held"
        case branchedFrom = "branched_from"
        case newestEvents = "newest_events"
        case newestEventsCut = "newest_events_cut"
        case shownEvents = "shown_events"
    }

    /// The same view with its helpers replaced (a helper's step came on the stream).
    public func with(helpers next: [HelperView]) -> ThreadView {
        ThreadView(
            revision: revision, thread: thread, summary: summary, runs: runs, older: older, newest: newest,
            newestEvents: newestEvents, newestEventsCut: newestEventsCut, queue: queue, asks: asks, helpers: next,
            background: background, reactions: reactions, drafts: drafts, shownEvents: shownEvents
        ).withAdded(of: self)
    }

    /// This view with what newer daemons added to `other`.
    private func withAdded(of other: ThreadView) -> ThreadView {
        var view: ThreadView = self
        view.schedules = other.schedules
        view.tasks = other.tasks
        view.branchedFrom = other.branchedFrom
        view.orders = other.orders
        view.laneRuns = other.laneRuns
        view.laneQueue = other.laneQueue
        view.laneQueueHeld = other.laneQueueHeld
        return view
    }

    /// The same view with its asks replaced (a question card that ended leaves the dock, item 2689).
    public func with(asks next: [ApprovalRecord]) -> ThreadView { with(runs: runs, asks: next) }

    /// The same view with its runs and asks replaced (a stopped run's end closes its cards, item 3580).
    public func with(runs nextRuns: [RunRecord], asks nextAsks: [ApprovalRecord]? = nil) -> ThreadView {
        ThreadView(
            revision: revision, thread: thread, summary: summary, runs: nextRuns, older: older, newest: newest,
            newestEvents: newestEvents, newestEventsCut: newestEventsCut, queue: queue, asks: nextAsks ?? asks,
            helpers: helpers, background: background, reactions: reactions, drafts: drafts, shownEvents: shownEvents
        ).withAdded(of: self)
    }

    public init(
        revision: Int, thread: ThreadRecord, summary: ThreadSummary?, runs: [RunRecord], older: Bool, newest: RunDetail?,
        newestEvents: [EventRecord], newestEventsCut: Bool, queue: QueueView, asks: [ApprovalRecord],
        helpers: [HelperView], background: [BackgroundWork], reactions: [ReactionRecord], drafts: [DraftRecord],
        shownEvents: [EventRecord]? = nil
    ) {
        self.revision = revision
        self.thread = thread
        self.summary = summary
        self.runs = runs
        self.older = older
        self.newest = newest
        self.newestEvents = newestEvents
        self.newestEventsCut = newestEventsCut
        self.shownEvents = shownEvents
        self.queue = queue
        self.asks = asks
        self.helpers = helpers
        self.background = background
        self.reactions = reactions
        self.drafts = drafts
    }
}

/// Where a chat that was started from a finished answer came from (item 2864): the chat it was started from, by its
/// current name, and the answer's run, which opens the source at that turn.
public struct BranchOrigin: Codable, Sendable, Hashable {
    public let threadId: String
    public let title: String
    public let runId: String

    enum CodingKeys: String, CodingKey {
        case title
        case threadId = "thread_id"
        case runId = "run_id"
    }
}

/// `POST /api/threads/{id}/branch`: the chat a finished answer started (item 2864): its newest run (the copy of the
/// answer), the chat and the answer it came from, how many turns of the source it holds, and whether this call made it
/// (`false` when the same key had made it already).
public struct BranchedChat: Codable, Sendable, Hashable {
    public let threadId: String
    public let runId: String
    public let title: String
    public let sourceThreadId: String
    public let sourceRunId: String
    public let runs: Int
    public let created: Bool

    enum CodingKeys: String, CodingKey {
        case title, runs, created
        case threadId = "thread_id"
        case runId = "run_id"
        case sourceThreadId = "source_thread_id"
        case sourceRunId = "source_run_id"
    }
}

/// `thread_changed`: the chat's revision moved (read the view again), or it was deleted.
public struct ThreadChanged: Codable, Sendable, Hashable {
    public let threadId: String
    public let revision: Int
    public let deleted: Bool

    enum CodingKeys: String, CodingKey {
        case revision, deleted
        case threadId = "thread_id"
    }
}

/// `synchronized`: every followed run is past its stored tail, but for the older events a `history_sent` before it says
/// are still to come; `runs` names the newest id sent of each.
public struct Synchronized: Codable, Sendable, Hashable {
    public let revision: Int
    public let runs: [String: Int]
}

/// `history_sent` (item 4445): the stream sent the older events of `runId` up to `sentTo` and goes on with them; `nil`
/// once nothing is missing.
public struct HistorySent: Codable, Sendable, Hashable {
    public let runId: String
    public let sentTo: Int?

    enum CodingKeys: String, CodingKey {
        case runId = "run_id"
        case sentTo = "sent_to"
    }
}

/// `POST /api/phone/pair`.
public struct PairedKey: Codable, Sendable {
    public let token: String
}

/// `GET /api/status`, the part the cache keys on: the version, and the id of the daemon's database (absent from a daemon
/// from before it), which a reset of the Mac's Dot changes.
public struct DaemonStatus: Codable, Sendable, Hashable {
    public let version: String
    public let storeId: String?

    public init(version: String, storeId: String?) {
        self.version = version
        self.storeId = storeId
    }

    enum CodingKeys: String, CodingKey {
        case version
        case storeId = "store_id"
    }

    public var identity: DaemonIdentity { DaemonIdentity(version: version, store: storeId) }
}

/// A model as the pickers show it (`GET /api/models`), the part the composer's chip reads.
public struct ModelOption: Codable, Sendable, Hashable {
    public let ref: String
    public let label: String
    public let efforts: [String]
    public let defaultEffort: String?
    /// It has fast mode (item 223); `nil` from a daemon that does not say.
    public let fastMode: Bool?
    /// It can call tools: a run needs them, so the picker leaves the others out (as the web's does).
    public let tools: Bool?
    /// The provider serves it at no cost.
    public let free: Bool?

    enum CodingKeys: String, CodingKey {
        case ref, label, efforts, tools, free
        case defaultEffort = "default_effort"
        case fastMode = "fast_mode"
    }
}

/// The models of one provider, or why it listed none.
public struct ProviderModels: Codable, Sendable, Hashable {
    public let provider: String
    public let models: [ModelOption]
    public let error: String?
    /// The Ollama on the Mac, which answered: models may be pulled into it from the phone (item 2203); `nil` from an
    /// older daemon or another provider.
    public let pull: Bool?
    /// The models the Mac's configuration names that its Ollama no longer has (item 2203); `nil` from an older daemon.
    public let missing: [String]?

    /// A provider as a list of models says it, with nothing of a pull.
    public init(provider: String, models: [ModelOption], error: String?) {
        self.init(provider: provider, models: models, error: error, pull: nil, missing: nil)
    }

    public init(provider: String, models: [ModelOption], error: String?, pull: Bool?, missing: [String]?) {
        self.provider = provider
        self.models = models
        self.error = error
        self.pull = pull
        self.missing = missing
    }
}

/// A pull into the Ollama on the Mac (item 2203, `GET /api/models/ollama/pulls`): the model, Ollama's last step, the
/// bytes of the part it downloads now, and how it ended.
public struct OllamaPull: Codable, Sendable, Hashable {
    public let model: String
    public let status: String
    public let completed: Int
    public let total: Int
    public let error: String?
    public let done: Bool

    public init(model: String, status: String, completed: Int, total: Int, error: String?, done: Bool) {
        self.model = model
        self.status = status
        self.completed = completed
        self.total = total
        self.error = error
        self.done = done
    }
}

/// `GET`/`POST /api/failsafe`.
public struct FailsafeState: Codable, Sendable, Hashable {
    public let engaged: Bool
}

/// One file a run changed, and whether one button takes the change back.
public struct FileEditView: Codable, Sendable, Hashable {
    public let path: String
    public let state: String
    public let changes: Int?
}

/// How many steps acted through a kind of tool no undo journal holds (item 1404).
public struct OutsideSteps: Codable, Sendable, Hashable {
    public let category: String
    public let steps: Int
}

/// `GET /api/runs/{id}/actions`, the part the inspector reads.
public struct RunActions: Codable, Sendable, Hashable {
    public let edits: [FileEditView]
    public let outside: [OutsideSteps]
    public let ended: Bool

    /// The steps no undo can take back, in all.
    public var unrecoverable: Int { outside.reduce(0) { $0 + $1.steps } }
}

/// A file the chat's runs changed, with its diff (`GET /api/runs/{id}/changes`).
public struct FileChange: Codable, Sendable, Hashable {
    public let path: String
    public let created: Bool
    public let gone: Bool
    public let added: Int
    public let removed: Int
    /// The unified diff's hunks; "" when there is none, and `note` says why (a binary file, one too large, one gone).
    public let diff: String
    public let note: String?
}

public struct RunChanges: Codable, Sendable, Hashable {
    public let files: [FileChange]
    public let added: Int
    public let removed: Int
}

/// A side question's answer (`POST /api/runs/{id}/btw`).
public struct AsideAnswer: Codable, Sendable, Hashable {
    public let question: String
    public let answer: String
}

public struct PaletteSkill: Codable, Sendable, Hashable {
    public let name: String
    public let description: String
    /// The skill's example prompt (item 2863, `example` of its SKILL.md): what Try puts in the new chat's box as a draft;
    /// `nil` for a skill without one, or from a daemon that has no such key.
    public let example: String?
}

public struct PaletteAccount: Codable, Sendable, Hashable {
    public let address: String
    public let providerName: String
    public let reads: String

    enum CodingKeys: String, CodingKey {
        case address, reads
        case providerName = "provider_name"
    }
}

/// The connected connector tools the daemon already offers in the composer palette.
public struct PaletteProfileServer: Codable, Sendable, Hashable {
    public struct Tool: Codable, Sendable, Hashable {
        public let name: String
    }
    public let name: String
    public let tools: [Tool]
}

/// `GET /api/palette`, the part the composer reads.
public struct PaletteView: Codable, Sendable, Hashable {
    public let skills: [PaletteSkill]
    public let accounts: [PaletteAccount]
    public let prompts: [PalettePrompt]?
    public let servers: [PaletteProfileServer]?

    enum CodingKeys: String, CodingKey {
        case skills, accounts, prompts, servers
    }
}

public struct NamedRecord: Codable, Sendable, Hashable {
    public let id: String
    public let name: String
    public let role: String?
    /// What a team is for (`TeamRecord.purpose`, item 2289); `nil` for an agent's record, which has a role instead.
    public let purpose: String?
    /// When the team was made (`TeamRecord.created_at`): where a group with no chat yet stands in the one list.
    public var createdAt: Double? = nil
    /// When the owner hid the team from the lists (`TeamRecord.hidden_at`, item 2882); `nil` while it is in sight, and from
    /// a Mac before it. An agent's record has its own flag (`AgentRecord.hiddenAt`).
    public var hiddenAt: Double? = nil

    enum CodingKeys: String, CodingKey {
        case id, name, role, purpose
        case createdAt = "created_at"
        case hiddenAt = "hidden_at"
    }
}

public struct TeamSummary: Codable, Sendable, Hashable {
    public let record: NamedRecord
    /// Its agents as they are now, in the team's order (item 2244): their faces and names on its row; absent from an
    /// older daemon.
    public let members: [TeamMember]?
    /// Its newest chat, even if it is outside the list's window.
    public let latest: ThreadSummary?
    /// Its main chat as the Mac lists it (item 2650, `home`): the chat the group opens on, found though the list's
    /// window left it out; `nil` when it has none, and from a Mac before item 2650.
    public let home: ThreadSummary?
    /// What the Mac says of its main chat (item 2650): `.chat` its id, `.none` when it has none (before its first chat
    /// with the owner, or after Start fresh), `.unread` from a Mac before item 2650, which sends no `home`.
    public let main: BotMain

    public init(record: NamedRecord, members: [TeamMember]?, home: ThreadSummary?, main: BotMain, latest: ThreadSummary? = nil) {
        self.record = record
        self.members = members
        self.home = home
        self.main = main
        self.latest = latest
    }

    enum CodingKeys: String, CodingKey {
        case record, members, home, latest
    }

    public init(from decoder: any Decoder) throws {
        let container: KeyedDecodingContainer<CodingKeys> = try decoder.container(keyedBy: CodingKeys.self)
        record = try container.decode(NamedRecord.self, forKey: .record)
        members = try container.decodeIfPresent([TeamMember].self, forKey: .members)
        home = try container.decodeIfPresent(ThreadSummary.self, forKey: .home)
        latest = try container.decodeIfPresent(ThreadSummary.self, forKey: .latest)
        main = !container.contains(.home) ? .unread : home.map { .chat($0.id) } ?? .none
    }

    public func encode(to encoder: any Encoder) throws {
        var container: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(record, forKey: .record)
        try container.encodeIfPresent(members, forKey: .members)
        try container.encodeIfPresent(latest, forKey: .latest)
        // A Mac that said nothing of the main chat is kept saying nothing; one that said none, none.
        if main != .unread { try container.encode(home, forKey: .home) }
    }

    /// The group as the phone keeps it for its next start (item 4485): its name, its bots' faces and its chats.
    public var face: TeamSummary {
        var name: NamedRecord = NamedRecord(id: record.id, name: record.name, role: nil, purpose: nil)
        (name.createdAt, name.hiddenAt) = (record.createdAt, record.hiddenAt)
        return TeamSummary(record: name, members: members, home: home, main: main, latest: latest)
    }
}

/// An agent of a team as the team's row draws it: its id, name and face.
public struct TeamMember: Codable, Sendable, Hashable {
    public let id: String
    public let name: String
    public let look: AgentLook?

    public init(id: String, name: String, look: AgentLook?) {
        self.id = id
        self.name = name
        self.look = look
    }
}

/// A schedule of a chat as its view lists it (the daemon's `ThreadAutomation`): its id, name and the message it sends.
public struct ChatSchedule: Codable, Sendable, Hashable {
    public let id: String
    public let name: String
    public let goal: String

    public init(id: String, name: String, goal: String) {
        self.id = id
        self.name = name
        self.goal = goal
    }

    private enum Outer: String, CodingKey { case schedule }
    private enum Inner: String, CodingKey { case record }
    private enum Fields: String, CodingKey { case id, name, goal }

    public init(from decoder: any Decoder) throws {
        let record = try decoder.container(keyedBy: Outer.self).nestedContainer(keyedBy: Inner.self, forKey: .schedule)
            .nestedContainer(keyedBy: Fields.self, forKey: .record)
        id = try record.decode(String.self, forKey: .id)
        name = try record.decode(String.self, forKey: .name)
        goal = try record.decode(String.self, forKey: .goal)
    }

    public func encode(to encoder: any Encoder) throws {
        var outer = encoder.container(keyedBy: Outer.self)
        var inner = outer.nestedContainer(keyedBy: Inner.self, forKey: .schedule)
        var record = inner.nestedContainer(keyedBy: Fields.self, forKey: .record)
        try record.encode(id, forKey: .id)
        try record.encode(name, forKey: .name)
        try record.encode(goal, forKey: .goal)
    }
}
