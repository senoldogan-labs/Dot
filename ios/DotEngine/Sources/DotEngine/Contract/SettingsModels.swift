import Foundation

// The daemon's settings routes as Settings on the phone reads them (wave N3). Each type holds the part the phone
// shows; JSON keys the type does not name are ignored, so a daemon that adds a field breaks nothing.

/// `GET/PUT /api/assistant`: Dot's shown name and the owner's, and developer mode (item 3020): whether the phone shows
/// the technical controls too; `nil` from a daemon before it.
public struct AssistantView: Codable, Sendable, Hashable {
    public let name: String
    public let owner: String
    public let macName: String?
    public let developerMode: Bool?
    /// Whether a task says a first line before its own words (item 4411); a Mac before the switch says nothing.
    public let firstWords: Bool?

    public init(name: String, owner: String, macName: String?, developerMode: Bool?, firstWords: Bool?) {
        self.name = name
        self.owner = owner
        self.macName = macName
        self.developerMode = developerMode
        self.firstWords = firstWords
    }

    enum CodingKeys: String, CodingKey {
        case name, owner
        case macName = "mac_name"
        case developerMode = "developer_mode"
        case firstWords = "first_words"
    }
}

/// The body of `PUT /api/assistant` that switches a task's first line alone (item 4411); the rest stays as it is.
public struct FirstWordsChange: Codable, Sendable, Hashable {
    public let firstWords: Bool

    public init(firstWords: Bool) {
        self.firstWords = firstWords
    }

    enum CodingKeys: String, CodingKey {
        case firstWords = "first_words"
    }
}

/// The body of `PUT /api/assistant` that switches developer mode alone (item 3020); the names stay as they are.
public struct DeveloperModeChange: Codable, Sendable, Hashable {
    public let developerMode: Bool

    public init(developerMode: Bool) {
        self.developerMode = developerMode
    }

    enum CodingKeys: String, CodingKey {
        case developerMode = "developer_mode"
    }
}

/// `GET /api/assistant/first-steps` (item 3595): whether Dot is fresh (its first run not two weeks old) and which
/// of the first steps are done, by the server's id (`name`, `passwords`, `imessage`, `phone`, `apps`, `chat`).
public struct FirstStepsView: Codable, Sendable, Hashable {
    public struct Step: Codable, Sendable, Hashable {
        public let id: String
        public let done: Bool
        public init(id: String, done: Bool) { self.id = id; self.done = done }
    }
    public let fresh: Bool
    public let steps: [Step]
    public init(fresh: Bool, steps: [Step]) { self.fresh = fresh; self.steps = steps }
}

/// The body of `PUT /api/assistant`: what changes (the daemon updates only the fields sent).
public struct AssistantChange: Codable, Sendable, Hashable {
    public let name: String?
    public let owner: String?

    public init(name: String?, owner: String?) {
        self.name = name
        self.owner = owner
    }

    /// What a save of the Profile's two names sends (item 4200): only those edited since the page read them, so that a
    /// name another device changed meanwhile is not written back; `nil` when neither was. Pure.
    public static func edited(name: String, owner: String, since shown: AssistantView) -> AssistantChange? {
        let newName: String = name.trimmingCharacters(in: .whitespaces)
        let newOwner: String = owner.trimmingCharacters(in: .whitespaces)
        let change: AssistantChange = AssistantChange(
            name: newName == shown.name ? nil : newName, owner: newOwner == shown.owner ? nil : newOwner)
        return change.name == nil && change.owner == nil ? nil : change
    }
}

/// `GET /api/health` (public): whether Dot answers, its version, and its push and keep-awake state.
public struct HealthView: Codable, Sendable, Hashable {
    public let ok: Bool
    public let version: String
    public let notifications: String
    public let awake: String

    public init(ok: Bool, version: String, notifications: String, awake: String) {
        self.ok = ok
        self.version = version
        self.notifications = notifications
        self.awake = awake
    }
}

/// `GET /api/status`: the part System, Connections and the schedule editor show.
public struct StatusView: Codable, Sendable, Hashable {
    public let version: String
    public let uptimeS: Double
    public let activeRuns: [String]
    public let pendingApprovals: Int
    public let schedulerRunning: Bool
    public let failsafeEngaged: Bool
    public let approvals: String
    /// Whether a task or research run keeps working until its goal is reached when a chat leaves it to the daemon
    /// (`[agent] goal_mode`): what the chat's Goal mode switch shows until the owner turns it.
    public let goalMode: Bool
    public let models: ModelsConfig
    public let resume: ResumeConfig
    /// The restart of the daemon that waits for Dot to be idle (item 1310); `nil` when none does, or from a daemon
    /// before it. Maintenance's restart-waiting note reads it here (item 3495).
    public let restartPending: RestartPending?
    private let scheduleHistoryRuns: Int?
    private let scheduleSameChat: Bool?
    private let scheduleStopAfterFailures: Int?
    private let scheduleNotify: String?

    /// What a schedule uses when it leaves a run choice to the Mac.
    public var scheduleDefaults: ScheduleRunChoices {
        ScheduleRunChoices(historyRuns: scheduleHistoryRuns, sameChat: scheduleSameChat, stopAfterFailures: scheduleStopAfterFailures, notify: scheduleNotify)
    }

    public init(
        version: String, uptimeS: Double, activeRuns: [String], pendingApprovals: Int, schedulerRunning: Bool, failsafeEngaged: Bool,
        approvals: String, goalMode: Bool, models: ModelsConfig, resume: ResumeConfig, restartPending: RestartPending? = nil,
        scheduleHistoryRuns: Int? = nil, scheduleSameChat: Bool? = nil, scheduleStopAfterFailures: Int? = nil, scheduleNotify: String? = nil
    ) {
        self.version = version
        self.uptimeS = uptimeS
        self.activeRuns = activeRuns
        self.pendingApprovals = pendingApprovals
        self.schedulerRunning = schedulerRunning
        self.failsafeEngaged = failsafeEngaged
        self.approvals = approvals
        self.goalMode = goalMode
        self.models = models
        self.resume = resume
        self.restartPending = restartPending
        self.scheduleHistoryRuns = scheduleHistoryRuns
        self.scheduleSameChat = scheduleSameChat
        self.scheduleStopAfterFailures = scheduleStopAfterFailures
        self.scheduleNotify = scheduleNotify
    }

    enum CodingKeys: String, CodingKey {
        case version, approvals, models, resume
        case goalMode = "goal_mode"
        case uptimeS = "uptime_s"
        case activeRuns = "active_runs"
        case pendingApprovals = "pending_approvals"
        case schedulerRunning = "scheduler_running"
        case failsafeEngaged = "failsafe_engaged"
        case scheduleHistoryRuns = "schedule_history_runs"
        case scheduleSameChat = "schedule_same_chat"
        case scheduleStopAfterFailures = "schedule_stop_after_failures"
        case scheduleNotify = "schedule_notify"
        case restartPending = "restart_pending"
    }
}

/// A restart of the daemon that waits for Dot to be idle (item 1310): since when, the run that asked for it (empty
/// when a person did), the run it waits for now (empty when it waits for background work), and whether the two
/// hours it waits for runs at work are over.
public struct RestartPending: Codable, Sendable, Hashable {
    public let since: Double
    public let askedBy: String
    public let waitingFor: String
    public let gaveUp: Bool

    public init(since: Double, askedBy: String, waitingFor: String, gaveUp: Bool) {
        (self.since, self.askedBy, self.waitingFor, self.gaveUp) = (since, askedBy, waitingFor, gaveUp)
    }

    enum CodingKeys: String, CodingKey {
        case since
        case askedBy = "asked_by", waitingFor = "waiting_for", gaveUp = "gave_up"
    }
}

/// Whether runs a restart cut resume (`[agent] resume`).
public struct ResumeConfig: Codable, Sendable, Hashable {
    public let resume: String
    public let resumeWithinS: Int

    public init(resume: String, resumeWithinS: Int) {
        self.resume = resume
        self.resumeWithinS = resumeWithinS
    }

    enum CodingKeys: String, CodingKey {
        case resume
        case resumeWithinS = "resume_within_s"
    }
}

/// `[models]` as the daemon holds it, the part the phone reads: the main model, the default of every task.
public struct ModelsConfig: Codable, Sendable, Hashable {
    public let main: String
}

/// `GET /api/usage`: the days' tokens and the plan's windows (item 1403), and what the period's runs came to (item
/// 2139; `nil` from a Mac before it).
public struct UsageView: Codable, Sendable, Hashable {
    public let days: [UsageDay]
    public let windows: [UsageWindow]
    public let results: RunResults?

    public init(days: [UsageDay], windows: [UsageWindow], results: RunResults?) {
        self.days = days
        self.windows = windows
        self.results = results
    }
}

/// The offer to run a schedule only when something changed (item 2362), of `GET /api/schedule-offers`: `quiet` of its
/// last `looked` runs found nothing new, and `sources` would wake it: `mail` (`kind` `mail`) or the pages its runs
/// opened (`kind` `page`).
public struct IdleSchedule: Codable, Sendable, Hashable, Identifiable {
    public let scheduleId: String
    public let name: String
    public let quiet: Int
    public let looked: Int
    public let sources: [String]
    public let kind: String

    public var id: String { scheduleId }

    public init(scheduleId: String, name: String, quiet: Int, looked: Int, sources: [String], kind: String) {
        self.scheduleId = scheduleId
        self.name = name
        self.quiet = quiet
        self.looked = looked
        self.sources = sources
        self.kind = kind
    }

    enum CodingKeys: String, CodingKey {
        case name, quiet, looked, sources, kind
        case scheduleId = "schedule_id"
    }
}

/// What runs came to beside what they cost (item 2139): `results` of `GET /api/usage` (no `scheduleId`) or a schedule's
/// of `GET /api/schedules/results`. `verified` ended done; `quiet` firings started no run, their watched sources
/// unchanged (item 2138), and `savedTokens` is what those would have spent at the runs' mean.
public struct RunResults: Codable, Sendable, Hashable {
    public let scheduleId: String?
    public let runs: Int
    public let verified: Int
    public let tokens: Int
    public let quiet: Int
    public let savedTokens: Int
    public let cost: CostEstimate?

    public init(scheduleId: String?, runs: Int, verified: Int, tokens: Int, quiet: Int, savedTokens: Int, cost: CostEstimate?) {
        self.scheduleId = scheduleId
        self.runs = runs
        self.verified = verified
        self.tokens = tokens
        self.quiet = quiet
        self.savedTokens = savedTokens
        self.cost = cost
    }

    enum CodingKeys: String, CodingKey {
        case runs, verified, tokens, quiet, cost
        case scheduleId = "schedule_id"
        case savedTokens = "saved_tokens"
    }
}

public struct UsageDay: Codable, Sendable, Hashable {
    public let day: String
    public let runs: Int
    public let inputTokens: Int
    public let outputTokens: Int

    public init(day: String, runs: Int, inputTokens: Int, outputTokens: Int) {
        self.day = day
        self.runs = runs
        self.inputTokens = inputTokens
        self.outputTokens = outputTokens
    }

    enum CodingKeys: String, CodingKey {
        case day, runs
        case inputTokens = "input_tokens"
        case outputTokens = "output_tokens"
    }
}

/// A usage window of a plan (`five_hour`, `seven_day`): how much is used and when it resets.
public struct UsageWindow: Codable, Sendable, Hashable {
    public let kind: String
    public let status: String
    public let utilization: Double?
    public let resetsAt: Double?

    public init(kind: String, status: String, utilization: Double?, resetsAt: Double?) {
        self.kind = kind
        self.status = status
        self.utilization = utilization
        self.resetsAt = resetsAt
    }

    enum CodingKeys: String, CodingKey {
        case kind, status, utilization
        case resetsAt = "resets_at"
    }
}

/// `GET /api/phone`: the Mac's addresses and its tailnet.
public struct PhoneSetupView: Codable, Sendable, Hashable {
    public let addresses: [String]
    public let tailnet: TailnetState
    public let keepAwake: Bool

    public init(addresses: [String], tailnet: TailnetState, keepAwake: Bool) {
        self.addresses = addresses
        self.tailnet = tailnet
        self.keepAwake = keepAwake
    }

    enum CodingKeys: String, CodingKey {
        case addresses, tailnet
        case keepAwake = "keep_awake"
    }
}

public struct TailnetState: Codable, Sendable, Hashable {
    public let installed: Bool
    public let running: Bool
    public let name: String?
    public let served: Bool
    public let reached: Bool
    public let problem: String?

    public init(installed: Bool, running: Bool, name: String?, served: Bool, reached: Bool, problem: String?) {
        self.installed = installed
        self.running = running
        self.name = name
        self.served = served
        self.reached = reached
        self.problem = problem
    }
}

/// `GET/PUT /api/phone/push-settings` (a phone's key only): which kinds of push this phone gets.
public struct PushSettings: Codable, Sendable, Hashable {
    public var needsYou: Bool
    public var ready: Bool
    public var done: Bool

    public init(needsYou: Bool, ready: Bool, done: Bool) {
        self.needsYou = needsYou
        self.ready = ready
        self.done = done
    }

    enum CodingKeys: String, CodingKey {
        case ready, done
        case needsYou = "needs_you"
    }
}

/// `GET /api/standing-orders/unscheduled` (item 2851): a thing with no trigger, as a row: on Dot's list (`todo`) or an
/// objective, with `status` (`open` or `doing` for a thing, `active` for an objective) and who wrote it (`written_by`:
/// `owner` or `dot`). Read-only.
public struct UnscheduledItem: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let kind: String
    public let title: String
    public let why: String
    public let status: String
    public let writtenBy: String
    public let updatedAt: Double

    public init(id: String, kind: String, title: String, why: String, status: String, writtenBy: String, updatedAt: Double) {
        self.id = id
        self.kind = kind
        self.title = title
        self.why = why
        self.status = status
        self.writtenBy = writtenBy
        self.updatedAt = updatedAt
    }

    enum CodingKeys: String, CodingKey {
        case id, kind, title, why, status
        case writtenBy = "written_by"
        case updatedAt = "updated_at"
    }
}

/// One thing a schedule's History holds beside its runs (item 3732): a firing it skipped, its switch-off or a task not
/// tried again, with when and the Mac's words for it.
public struct ScheduleNote: Codable, Sendable, Hashable {
    public let at: Double
    public let status: String

    public init(at: Double, status: String) {
        self.at = at
        self.status = status
    }
}

/// `GET /api/schedules`: a schedule and its times in the Mac's zone.
public struct ScheduleView: Codable, Sendable, Hashable, Identifiable {
    public let record: ScheduleRecord
    public let when: String
    public let nextLocal: String?
    public let lastLocal: String?
    public let runAtInput: String?
    public let zone: String
    public let agent: ScheduleAgent?
    /// A command schedule's newest ended firing (item 2323): its exit line and the end of its output; `nil` for a
    /// schedule of a model's runs, before its first firing ended, and from a Mac before it.
    public let lastResult: String?
    /// What its History holds beside its runs, newest first; `nil` from a Mac before it.
    public let notes: [ScheduleNote]?
    /// A one-time schedule that ran at its moment and has no run left, not one switched off by hand; `nil` from a Mac
    /// before it.
    public let ranOnce: Bool?
    /// The state an edit was made on, sent back with it (item 3662); `nil` from a Mac before it.
    public let revision: String?

    public var id: String { record.id }
    /// The stored owner still exists as an ID when its entry is missing from the Mac's agent list.
    public var agentId: String? { record.options.agentId ?? agent?.id }

    public init(
        record: ScheduleRecord, when: String, nextLocal: String?, lastLocal: String?, runAtInput: String?, zone: String, agent: ScheduleAgent?,
        lastResult: String?, notes: [ScheduleNote]?, ranOnce: Bool?, revision: String?
    ) {
        self.record = record
        self.when = when
        self.nextLocal = nextLocal
        self.lastLocal = lastLocal
        self.runAtInput = runAtInput
        self.zone = zone
        self.agent = agent
        self.lastResult = lastResult
        self.notes = notes
        self.ranOnce = ranOnce
        self.revision = revision
    }

    enum CodingKeys: String, CodingKey {
        case record, when, zone, agent, notes, revision
        case nextLocal = "next_local"
        case lastLocal = "last_local"
        case runAtInput = "run_at_input"
        case lastResult = "last_result"
        case ranOnce = "ran_once"
    }
}

public struct ScheduleRecord: Codable, Sendable, Hashable {
    public let id: String
    public let name: String
    public let cron: String?
    public let runAt: Double?
    public let goal: String
    public let mode: String
    public let enabled: Bool
    public let lastRunAt: Double?
    public let nextRunAt: Double?
    public let lastStatus: String
    public let options: ScheduleOptions
    public let runsFailedInRow: Int
    /// The chat its runs go on in, once it has one (a group chat's routines are those of its team's chats, item 2289).
    public let threadId: String?

    public init(
        id: String, name: String, cron: String?, runAt: Double?, goal: String, mode: String, enabled: Bool, lastRunAt: Double?, nextRunAt: Double?,
        lastStatus: String, options: ScheduleOptions, runsFailedInRow: Int, threadId: String?
    ) {
        self.id = id
        self.name = name
        self.cron = cron
        self.runAt = runAt
        self.goal = goal
        self.mode = mode
        self.enabled = enabled
        self.lastRunAt = lastRunAt
        self.nextRunAt = nextRunAt
        self.lastStatus = lastStatus
        self.options = options
        self.runsFailedInRow = runsFailedInRow
        self.threadId = threadId
    }

    enum CodingKeys: String, CodingKey {
        case id, name, cron, goal, mode, enabled, options
        case runAt = "run_at"
        case threadId = "thread_id"
        case lastRunAt = "last_run_at"
        case nextRunAt = "next_run_at"
        case lastStatus = "last_status"
        case runsFailedInRow = "runs_failed_in_row"
    }
}

public struct ScheduleOptions: Codable, Sendable, Hashable {
    public let model: String?
    public let effort: String?
    public let approvals: String?
    public let goalMode: Bool?
    public let timezone: String?
    public let agentId: String?
    public let historyRuns: Int?
    public let sameChat: Bool?
    public let stopAfterFailures: Int?
    public let notify: String?
    /// The sources each firing reads first, without a model (item 2138); `nil` from a Mac before it.
    public let watch: [String]?
    /// The check file each firing runs first, without a model (item 3516); `nil` for none and from a Mac before it.
    public let precheck: String?
    /// The command each firing runs with no model, in place of a model's run of the goal (item 2323); `nil` for a goal's
    /// schedule and from a Mac before it.
    public let command: ScheduleCommand?

    public var runChoices: ScheduleRunChoices {
        ScheduleRunChoices(historyRuns: historyRuns, sameChat: sameChat, stopAfterFailures: stopAfterFailures, notify: notify)
    }

    public init(
        model: String?, effort: String?, approvals: String?, goalMode: Bool?, timezone: String?, watch: [String]?, command: ScheduleCommand?,
        historyRuns: Int? = nil, sameChat: Bool? = nil, stopAfterFailures: Int? = nil, notify: String? = nil, agentId: String? = nil, precheck: String? = nil
    ) {
        self.model = model
        self.effort = effort
        self.approvals = approvals
        self.goalMode = goalMode
        self.timezone = timezone
        self.agentId = agentId
        self.watch = watch
        self.precheck = precheck
        self.command = command
        self.historyRuns = historyRuns
        self.sameChat = sameChat
        self.stopAfterFailures = stopAfterFailures
        self.notify = notify
    }

    enum CodingKeys: String, CodingKey {
        case model, effort, approvals, timezone, watch, command, notify, precheck
        case agentId = "agent_id"
        case goalMode = "goal_mode"
        case historyRuns = "history_runs"
        case sameChat = "same_chat"
        case stopAfterFailures = "stop_after_failures"
    }
}

/// The settings of each firing. An absent override takes the configured choice; false and zero are choices of their own.
public struct ScheduleRunChoices: Sendable, Hashable {
    public var historyRuns: Int?
    public var sameChat: Bool?
    public var stopAfterFailures: Int?
    public var notify: String?

    public init(historyRuns: Int? = nil, sameChat: Bool? = nil, stopAfterFailures: Int? = nil, notify: String? = nil) {
        self.historyRuns = historyRuns
        self.sameChat = sameChat
        self.stopAfterFailures = stopAfterFailures
        self.notify = notify
    }
}

/// What a command schedule runs each time (item 2323): the zsh line, its folder (`nil`: Dot's workspace) and the
/// seconds after which it is killed.
public struct ScheduleCommand: Codable, Sendable, Hashable {
    public let command: String
    public let cwd: String?
    public let timeoutS: Int

    public init(command: String, cwd: String?, timeoutS: Int) {
        self.command = command
        self.cwd = cwd
        self.timeoutS = timeoutS
    }

    enum CodingKeys: String, CodingKey {
        case command, cwd
        case timeoutS = "timeout_s"
    }
}

public struct ScheduleAgent: Codable, Sendable, Hashable {
    public let id: String
    public let name: String
    public let pausedAt: Double?

    public init(id: String, name: String, pausedAt: Double?) {
        self.id = id
        self.name = name
        self.pausedAt = pausedAt
    }

    enum CodingKeys: String, CodingKey {
        case id, name
        case pausedAt = "paused_at"
    }
}

/// The body of `PATCH /api/schedules/{id}`. The required fields are written even when null. Enabled and
/// unchanged agent, watch, check and run choices are left out; an explicit null run choice or check clears it
/// (items 3407 and 3516). A Mac that gave the schedule's revision refuses the edit with a 409 once the schedule changed
/// since; one that gave none is sent none, as it knows no such key (item 3662).
public struct ScheduleEdit: Encodable, Sendable, Hashable {
    public let name: String
    public let goal: String
    public let cron: String?
    public let at: String?
    public let mode: String
    public let model: String?
    public let effort: String?
    public let approvals: String?
    public let goalMode: Bool?
    public let timezone: String?
    public let watch: [String]?
    private let precheck: String?
    private let originalPrecheck: String?
    private let agentId: String?
    private let originalAgentId: String?
    private let runChoices: ScheduleRunChoices
    private let originalRunChoices: ScheduleRunChoices
    private let revision: String?

    public init(
        name: String, goal: String, cron: String?, at: String?, mode: String, model: String?, effort: String?, approvals: String?, goalMode: Bool?, timezone: String?,
        watch: [String]?, runChoices: ScheduleRunChoices = ScheduleRunChoices(), originalRunChoices: ScheduleRunChoices = ScheduleRunChoices(),
        agentId: String? = nil, originalAgentId: String? = nil, precheck: String? = nil, originalPrecheck: String? = nil,
        revision: String? = nil
    ) {
        self.name = name
        self.goal = goal
        self.cron = cron
        self.at = at
        self.mode = mode
        self.model = model
        self.effort = effort
        self.approvals = approvals
        self.goalMode = goalMode
        self.timezone = timezone
        self.watch = watch
        self.precheck = precheck
        self.originalPrecheck = originalPrecheck
        self.runChoices = runChoices
        self.originalRunChoices = originalRunChoices
        self.agentId = agentId
        self.originalAgentId = originalAgentId
        self.revision = revision
    }

    enum CodingKeys: String, CodingKey {
        case name, goal, cron, at, mode, model, effort, approvals, timezone, watch, notify, precheck, revision
        case agentId = "agent_id"
        case goalMode = "goal_mode"
        case historyRuns = "history_runs"
        case sameChat = "same_chat"
        case stopAfterFailures = "stop_after_failures"
    }

    public func encode(to encoder: any Encoder) throws {
        var container: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(name, forKey: .name)
        try container.encode(goal, forKey: .goal)
        try container.encode(cron, forKey: .cron)
        try container.encode(at, forKey: .at)
        try container.encode(mode, forKey: .mode)
        try container.encode(model, forKey: .model)
        try container.encode(effort, forKey: .effort)
        try container.encode(approvals, forKey: .approvals)
        try container.encode(goalMode, forKey: .goalMode)
        try container.encode(timezone, forKey: .timezone)
        if agentId != originalAgentId { try container.encode(agentId, forKey: .agentId) }
        try container.encodeIfPresent(watch, forKey: .watch)
        if precheck != originalPrecheck { try container.encode(precheck, forKey: .precheck) }
        if runChoices.historyRuns != originalRunChoices.historyRuns { try container.encode(runChoices.historyRuns, forKey: .historyRuns) }
        if runChoices.sameChat != originalRunChoices.sameChat { try container.encode(runChoices.sameChat, forKey: .sameChat) }
        if runChoices.stopAfterFailures != originalRunChoices.stopAfterFailures { try container.encode(runChoices.stopAfterFailures, forKey: .stopAfterFailures) }
        if runChoices.notify != originalRunChoices.notify { try container.encode(runChoices.notify, forKey: .notify) }
        try container.encodeIfPresent(revision, forKey: .revision)
    }
}

/// `GET /api/rules`: a rule of what Dot may do.
public struct RuleView: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let position: Int
    public let enabled: Bool
    public let behavior: String
    public let toolGlob: String
    public let matchRegex: String
    public let description: String

    public init(id: String, position: Int, enabled: Bool, behavior: String, toolGlob: String, matchRegex: String, description: String) {
        self.id = id
        self.position = position
        self.enabled = enabled
        self.behavior = behavior
        self.toolGlob = toolGlob
        self.matchRegex = matchRegex
        self.description = description
    }

    enum CodingKeys: String, CodingKey {
        case id, position, enabled, behavior, description
        case toolGlob = "tool_glob"
        case matchRegex = "match_regex"
    }
}

/// `GET /api/memories/waiting`: a note a scheduled task, a watcher's task or a helper held back for the owner to save
/// or dismiss (item 1865), with the run's goal and origin (`schedule`, `watcher` or `helper`).
public struct WaitingNote: Codable, Sendable, Hashable, Identifiable {
    public let runId: String
    public let goal: String
    public let origin: String
    public let index: Int
    public let text: String
    public let at: Double
    /// The run had read content third parties can author when it proposed it.
    public let tainted: Bool

    public var id: String { "\(runId):\(index)" }

    enum CodingKeys: String, CodingKey {
        case runId = "run_id"
        case goal, origin, index, text, at, tainted
    }
}

/// A memory note, the part Settings shows.
public struct MemoryNote: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let content: String
    public let tags: [String]
    public let updatedAt: Double
    public let pinnedAt: Double?
    public let tainted: Bool
    public let replacedBy: String?
    public let restedAt: Double?
    public let proposed: ProposedChange?
    /// What the note is (item 1975): `profile`, `people`, `workflow`, `rule`, `fact` or `lesson`; `nil` while untold.
    public let kind: String?

    public init(id: String, content: String, tags: [String], updatedAt: Double, pinnedAt: Double?, tainted: Bool, proposed: ProposedChange?, kind: String?,
                replacedBy: String? = nil, restedAt: Double? = nil) {
        self.id = id
        self.content = content
        self.tags = tags
        self.updatedAt = updatedAt
        self.pinnedAt = pinnedAt
        self.tainted = tainted
        self.proposed = proposed
        self.replacedBy = replacedBy
        self.restedAt = restedAt
        self.kind = kind
    }

    enum CodingKeys: String, CodingKey {
        case id, content, tags, tainted, proposed, kind
        case updatedAt = "updated_at"
        case pinnedAt = "pinned_at"
        case replacedBy = "replaced_by"
        case restedAt = "rested_at"
    }
}

/// A run's rewrite of a note the owner wrote or approved, waiting for the owner (item 1711).
public struct ProposedChange: Codable, Sendable, Hashable {
    public let content: String
    public let runId: String
    public let tainted: Bool
    public let at: Double

    public init(content: String, runId: String, tainted: Bool, at: Double) {
        self.content = content
        self.runId = runId
        self.tainted = tainted
        self.at = at
    }

    enum CodingKeys: String, CodingKey {
        case content, tainted, at
        case runId = "run_id"
    }
}

/// One hit of `GET /api/memories/search`.
public struct MemoryHit: Codable, Sendable, Hashable {
    public let record: MemoryNote
    public let similarity: Double?

    public init(record: MemoryNote, similarity: Double?) {
        self.record = record
        self.similarity = similarity
    }
}

/// The reaction settings the daemon allows a phone to change. Pinning is not configurable.
public enum ReactionSettingsKey: String, CaseIterable, Sendable {
    case good, love, wrong, again, explain, hold
}

public enum ReactionAfterRun: String, CaseIterable, Sendable {
    case followUp = "follow_up"
    case feedback
}

/// `GET/POST /api/reactions/settings`: what each reaction does.
public struct ReactionsConfig: Codable, Sendable, Hashable {
    public private(set) var followUps: Bool
    public private(set) var good: String
    public private(set) var love: String
    public private(set) var wrong: String
    public private(set) var again: String
    public private(set) var explain: String
    public private(set) var hold: String

    public init(followUps: Bool, good: String, love: String, wrong: String, again: String, explain: String, hold: String) {
        self.followUps = followUps
        self.good = good
        self.love = love
        self.wrong = wrong
        self.again = again
        self.explain = explain
        self.hold = hold
    }

    public subscript(_ key: ReactionSettingsKey) -> String { self[keyPath: path(for: key)] }

    public func with(followUps value: Bool) -> Self {
        var next: Self = self
        next.followUps = value
        return next
    }

    public func with(_ key: ReactionSettingsKey, after value: ReactionAfterRun) -> Self {
        var next: Self = self
        next[keyPath: path(for: key)] = value.rawValue
        return next
    }

    private func path(for key: ReactionSettingsKey) -> WritableKeyPath<Self, String> {
        switch key {
        case .good: \.good
        case .love: \.love
        case .wrong: \.wrong
        case .again: \.again
        case .explain: \.explain
        case .hold: \.hold
        }
    }

    enum CodingKeys: String, CodingKey {
        case good, love, wrong, again, explain, hold
        case followUps = "follow_ups"
    }
}

/// `GET /api/proof`: the daemon's proof that it holds this phone's key.
public struct ProofAnswer: Codable, Sendable, Hashable {
    public let proof: String

    public init(proof: String) { self.proof = proof }
}

