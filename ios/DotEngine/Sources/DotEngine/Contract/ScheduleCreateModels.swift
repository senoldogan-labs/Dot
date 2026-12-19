import Foundation

/// When a new schedule runs, as the phone's form offers it: the web form's presets (every hour, daily, weekdays, one
/// weekday), a single time, or a cron form typed by hand.
public enum ScheduleRhythm: Sendable, Hashable {
    case hourly
    case daily(hour: Int, minute: Int)
    case weekdays(hour: Int, minute: Int)
    /// `weekday` is cron's: 0 Sunday … 6 Saturday.
    case weekly(weekday: Int, hour: Int, minute: Int)
    /// A single run at an exact moment.
    case once(Date)
    /// Five fields typed by hand; the daemon checks them (and refuses one too frequent).
    case custom(String)

    /// The cron form the daemon takes, `nil` for a single run (pure).
    public var cron: String? {
        switch self {
        case .hourly: "0 * * * *"
        case .daily(let hour, let minute): "\(minute) \(hour) * * *"
        case .weekdays(let hour, let minute): "\(minute) \(hour) * * 1-5"
        case .weekly(let weekday, let hour, let minute): "\(minute) \(hour) * * \(weekday)"
        case .once: nil
        case .custom(let text): text.split(separator: " ", omittingEmptySubsequences: true).joined(separator: " ")
        }
    }

    /// The daemon's `at` for a single run: ISO 8601 with the phone's offset, so the moment is the one the owner picked
    /// whatever the Mac's zone (the daemon reads a time without an offset in the Mac's zone); `nil` for a repeat (pure).
    public func at(in zone: TimeZone) -> String? {
        guard case .once(let date) = self else { return nil }
        return PhoneTimes.wire(date, zone: zone)
    }
}

/// A schedule's stored timing, and how the shared picker represents it.
public struct ScheduleEditTiming: Sendable {
    private let cron: String?
    private let runAt: Double?
    public let original: ScheduleRhythm?

    public init(cron: String?, runAt: Double?) {
        self.cron = cron
        self.runAt = runAt
        if let cron { original = Self.preset(cron) }
        else { original = runAt.map { .once(Date(timeIntervalSince1970: $0)) } }
    }

    /// Full PATCH takes both keys with one null. A new one-off uses the picker's wall clock; an untouched one keeps
    /// its exact instant, including the seconds, fraction and which side of a clock change it was on.
    public func values(for selection: ScheduleRhythm?, in zone: TimeZone) -> (cron: String?, at: String?) {
        guard let selection, selection != original else { return (cron, cron == nil ? runAt.map(Self.utc) : nil) }
        return (selection.cron, Self.wallTime(selection, in: zone))
    }

    /// Keep a one-off's saved clock fields for a deliberate zone change. An explicitly offset-bearing saved input
    /// keeps its instant. An edited date still uses the clock picked for it, without an offset.
    public func valuesAfterZoneChange(
        for selection: ScheduleRhythm?, in shownZone: TimeZone, keepingClock savedAt: String?
    ) -> (cron: String?, at: String?) {
        guard cron == nil, selection == nil || selection == original else { return values(for: selection, in: shownZone) }
        return (nil, savedAt ?? original.flatMap { Self.wallTime($0, in: shownZone) })
    }

    private static func wallTime(_ selection: ScheduleRhythm, in zone: TimeZone) -> String? {
        selection.at(in: zone).map { String($0.prefix(16)) }
    }

    private static func utc(_ timestamp: Double) -> String {
        let seconds = floor(timestamp)
        // The daemon's datetime stores microseconds; the shared ISO formatter only emits whole seconds.
        let micros = Int64(((timestamp - seconds) * 1_000_000).rounded())
        let iso = PhoneTimes.wire(Date(timeIntervalSince1970: seconds + Double(micros / 1_000_000)), zone: .gmt)
        let remainder = micros % 1_000_000
        return remainder == 0 ? iso : "\(iso.dropLast())\(String(format: ".%06lldZ", remainder))"
    }

    private static func preset(_ cron: String) -> ScheduleRhythm {
        let fields = cron.split(whereSeparator: \.isWhitespace)
        if fields == ["0", "*", "*", "*", "*"] { return .hourly }
        guard fields.count == 5, fields[2] == "*", fields[3] == "*",
              let minute = Int(fields[0]), (0...59).contains(minute), let hour = Int(fields[1]), (0...23).contains(hour)
        else { return .custom(cron) }
        if fields[4] == "*" { return .daily(hour: hour, minute: minute) }
        if fields[4] == "1-5" { return .weekdays(hour: hour, minute: minute) }
        if let weekday = Int(fields[4]), (0...6).contains(weekday) { return .weekly(weekday: weekday, hour: hour, minute: minute) }
        return .custom(cron)
    }
}

/// The body of `POST /api/schedules` (`ScheduleCreateRequest`): a key left `nil` is left out, and the daemon takes the
/// configured choice (or the agent's) when the schedule fires.
public struct ScheduleCreate: Codable, Sendable, Hashable {
    public let name: String
    public let goal: String
    public let cron: String?
    public let at: String?
    /// `task` or `research`.
    public let mode: String
    public let model: String?
    public let effort: String?
    public let approvals: String?
    public let goalMode: Bool?
    public let agentId: String?
    /// The four run choices (item 3436); each left `nil` is left out, and the daemon applies the configured choice.
    /// `false` and `0` are choices of their own and are sent.
    public let historyRuns: Int?
    public let sameChat: Bool?
    public let stopAfterFailures: Int?
    public let notify: String?
    /// The check file each firing runs first, and the sources it reads first (item 3516); each left `nil` is left out,
    /// so a schedule with neither sends neither. The daemon refuses the two together.
    public let precheck: String?
    public let watch: [String]?

    public init(
        name: String, goal: String, rhythm: ScheduleRhythm, zone: TimeZone, mode: String, model: String?, effort: String?, approvals: String?, goalMode: Bool?, agentId: String?,
        runChoices: ScheduleRunChoices = ScheduleRunChoices(), precheck: String? = nil, watch: [String]? = nil
    ) {
        self.name = name
        self.goal = goal
        self.cron = rhythm.cron
        self.at = rhythm.at(in: zone)
        self.mode = mode
        self.model = model
        self.effort = effort
        self.approvals = approvals
        self.goalMode = goalMode
        self.agentId = agentId
        self.historyRuns = runChoices.historyRuns
        self.sameChat = runChoices.sameChat
        self.stopAfterFailures = runChoices.stopAfterFailures
        self.notify = runChoices.notify
        self.precheck = precheck
        self.watch = watch
    }

    enum CodingKeys: String, CodingKey {
        case name, goal, cron, at, mode, model, effort, approvals, precheck, watch
        case goalMode = "goal_mode"
        case agentId = "agent_id"
        case historyRuns = "history_runs"
        case sameChat = "same_chat"
        case stopAfterFailures = "stop_after_failures"
        case notify
    }
}

/// `GET /api/schedules/{id}/firings`: a run the schedule started, at its time or by hand, and the title of its chat.
public struct ScheduleFiring: Codable, Sendable, Hashable, Identifiable {
    public let run: RunRecord
    public let chatTitle: String

    public var id: String { run.id }

    public init(run: RunRecord, chatTitle: String) {
        self.run = run
        self.chatTitle = chatTitle
    }

    enum CodingKeys: String, CodingKey {
        case run
        case chatTitle = "chat_title"
    }
}
