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

    public init(name: String, owner: String, macName: String?, developerMode: Bool?) {
        self.name = name
        self.owner = owner
        self.macName = macName
        self.developerMode = developerMode
    }

    enum CodingKeys: String, CodingKey {
        case name, owner
        case macName = "mac_name"
        case developerMode = "developer_mode"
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

/// The body of `PUT /api/assistant`: what changes (the daemon updates only the fields sent).
public struct AssistantChange: Codable, Sendable, Hashable {
    public let name: String
    public let owner: String

    public init(name: String, owner: String) {
        self.name = name
        self.owner = owner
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
        approvals: String, goalMode: Bool, models: ModelsConfig, resume: ResumeConfig,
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

/// `GET /api/standing-orders` (item 2848): something Dot was told to do later or when something happens, as a row: a
/// schedule, a loop, the morning brief, the evening check-in, a watcher or a hook (never one for a phone's key). `ref` is
/// the id of its record in its own list; `kind`, `trigger`, `action` and `state` are the daemon's words (`schedule`,
/// `web_change`, `tell` or `run`, `on`, `paused` or `failing`). Read-only.
public struct StandingOrder: Codable, Sendable, Hashable, Identifiable {
    public let ref: String
    public let kind: String
    public let name: String
    public let trigger: String
    public let cron: String?
    public let runAt: Double?
    public let minutes: Int?
    public let action: String
    public let bot: String?
    public let state: String
    public let lastAt: Double?
    public let nextAt: Double?
    public let note: String

    public var id: String { "\(kind):\(ref)" }

    public init(
        ref: String, kind: String, name: String, trigger: String, cron: String?, runAt: Double?, minutes: Int?, action: String, bot: String?,
        state: String, lastAt: Double?, nextAt: Double?, note: String
    ) {
        self.ref = ref
        self.kind = kind
        self.name = name
        self.trigger = trigger
        self.cron = cron
        self.runAt = runAt
        self.minutes = minutes
        self.action = action
        self.bot = bot
        self.state = state
        self.lastAt = lastAt
        self.nextAt = nextAt
        self.note = note
    }

    enum CodingKeys: String, CodingKey {
        case kind, name, trigger, cron, minutes, action, bot, state, note
        case ref = "id"
        case runAt = "run_at"
        case lastAt = "last_at"
        case nextAt = "next_at"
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

/// A run to come in the routine agenda (items 2859 and 2875): a schedule's firing time, with its bot (`nil` is Dot) and clock time
/// in the agenda's zone. `state` is the daemon's word (`scheduled`), `cautions` what may stop it starting (`watch`,
/// `check`, `asleep`) and `overlaps` the names of the other schedules with a run within `overlapS` seconds of it.
public struct AgendaRun: Codable, Sendable, Hashable, Identifiable {
    public let scheduleId: String
    public let name: String
    public let bot: String?
    public let at: Double
    public let time: String
    public let state: String
    public let cautions: [String]
    public let overlaps: [String]

    public var id: String { "\(scheduleId)@\(at)" }

    public init(scheduleId: String, name: String, bot: String?, at: Double, time: String, state: String, cautions: [String], overlaps: [String]) {
        self.scheduleId = scheduleId
        self.name = name
        self.bot = bot
        self.at = at
        self.time = time
        self.state = state
        self.cautions = cautions
        self.overlaps = overlaps
    }

    enum CodingKeys: String, CodingKey {
        case name, bot, at, time, state, cautions, overlaps
        case scheduleId = "schedule_id"
    }
}

/// The runs of one day of the routine agenda: `date` is `YYYY-MM-DD` in the agenda's zone.
public struct AgendaDay: Codable, Sendable, Hashable, Identifiable {
    public let date: String
    public let runs: [AgendaRun]

    public var id: String { date }

    public init(date: String, runs: [AgendaRun]) {
        self.date = date
        self.runs = runs
    }
}

/// `GET /api/standing-orders/agenda` (items 2859 and 2875): the coming week's runs of every enabled schedule, grouped by day,
/// read-only. `more` names the schedules with more runs than the daemon lists, `heldAwake` says whether Dot keeps the Mac
/// awake around its work and `catchUpS` how late a firing missed while it slept may still start.
public struct RoutineAgenda: Codable, Sendable, Hashable {
    public let zone: String
    public let days: [AgendaDay]
    public let more: [String]
    public let heldAwake: Bool
    public let catchUpS: Int
    public let overlapS: Int

    public init(zone: String, days: [AgendaDay], more: [String], heldAwake: Bool, catchUpS: Int, overlapS: Int) {
        self.zone = zone
        self.days = days
        self.more = more
        self.heldAwake = heldAwake
        self.catchUpS = catchUpS
        self.overlapS = overlapS
    }

    enum CodingKeys: String, CodingKey {
        case zone, days, more
        case heldAwake = "held_awake"
        case catchUpS = "catch_up_s"
        case overlapS = "overlap_s"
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

    public var id: String { record.id }
    /// The stored owner still exists as an ID when its entry is missing from the Mac's agent list.
    public var agentId: String? { record.options.agentId ?? agent?.id }

    public init(
        record: ScheduleRecord, when: String, nextLocal: String?, lastLocal: String?, runAtInput: String?, zone: String, agent: ScheduleAgent?,
        lastResult: String?
    ) {
        self.record = record
        self.when = when
        self.nextLocal = nextLocal
        self.lastLocal = lastLocal
        self.runAtInput = runAtInput
        self.zone = zone
        self.agent = agent
        self.lastResult = lastResult
    }

    enum CodingKeys: String, CodingKey {
        case record, when, zone, agent
        case nextLocal = "next_local"
        case lastLocal = "last_local"
        case runAtInput = "run_at_input"
        case lastResult = "last_result"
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
    /// The command each firing runs with no model, in place of a model's run of the goal (item 2323); `nil` for a goal's
    /// schedule and from a Mac before it.
    public let command: ScheduleCommand?

    public var runChoices: ScheduleRunChoices {
        ScheduleRunChoices(historyRuns: historyRuns, sameChat: sameChat, stopAfterFailures: stopAfterFailures, notify: notify)
    }

    public init(
        model: String?, effort: String?, approvals: String?, goalMode: Bool?, timezone: String?, watch: [String]?, command: ScheduleCommand?,
        historyRuns: Int? = nil, sameChat: Bool? = nil, stopAfterFailures: Int? = nil, notify: String? = nil, agentId: String? = nil
    ) {
        self.model = model
        self.effort = effort
        self.approvals = approvals
        self.goalMode = goalMode
        self.timezone = timezone
        self.agentId = agentId
        self.watch = watch
        self.command = command
        self.historyRuns = historyRuns
        self.sameChat = sameChat
        self.stopAfterFailures = stopAfterFailures
        self.notify = notify
    }

    enum CodingKeys: String, CodingKey {
        case model, effort, approvals, timezone, watch, command, notify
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
/// unchanged agent, watch and run choices are left out; an explicit null run choice clears its override (item 3407).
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
    private let agentId: String?
    private let originalAgentId: String?
    private let runChoices: ScheduleRunChoices
    private let originalRunChoices: ScheduleRunChoices

    public init(
        name: String, goal: String, cron: String?, at: String?, mode: String, model: String?, effort: String?, approvals: String?, goalMode: Bool?, timezone: String?,
        watch: [String]?, runChoices: ScheduleRunChoices = ScheduleRunChoices(), originalRunChoices: ScheduleRunChoices = ScheduleRunChoices(),
        agentId: String? = nil, originalAgentId: String? = nil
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
        self.runChoices = runChoices
        self.originalRunChoices = originalRunChoices
        self.agentId = agentId
        self.originalAgentId = originalAgentId
    }

    enum CodingKeys: String, CodingKey {
        case name, goal, cron, at, mode, model, effort, approvals, timezone, watch, notify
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
        if runChoices.historyRuns != originalRunChoices.historyRuns { try container.encode(runChoices.historyRuns, forKey: .historyRuns) }
        if runChoices.sameChat != originalRunChoices.sameChat { try container.encode(runChoices.sameChat, forKey: .sameChat) }
        if runChoices.stopAfterFailures != originalRunChoices.stopAfterFailures { try container.encode(runChoices.stopAfterFailures, forKey: .stopAfterFailures) }
        if runChoices.notify != originalRunChoices.notify { try container.encode(runChoices.notify, forKey: .notify) }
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

/// A memory note, the part Settings shows.
public struct MemoryNote: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let content: String
    public let tags: [String]
    public let updatedAt: Double
    public let pinnedAt: Double?
    public let tainted: Bool
    public let proposed: ProposedChange?
    /// What the note is (item 1975): `profile`, `people`, `workflow`, `rule`, `fact` or `lesson`; `nil` while untold.
    public let kind: String?

    public init(id: String, content: String, tags: [String], updatedAt: Double, pinnedAt: Double?, tainted: Bool, proposed: ProposedChange?, kind: String?) {
        self.id = id
        self.content = content
        self.tags = tags
        self.updatedAt = updatedAt
        self.pinnedAt = pinnedAt
        self.tainted = tainted
        self.proposed = proposed
        self.kind = kind
    }

    enum CodingKeys: String, CodingKey {
        case id, content, tags, tainted, proposed, kind
        case updatedAt = "updated_at"
        case pinnedAt = "pinned_at"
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

