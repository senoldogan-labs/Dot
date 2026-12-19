import Foundation

// Settings › System › Maintenance (item 1790): the provider programs Dot starts on the Mac. Whether interrupted tasks
// continue after a restart is `StatusView.resume` (SettingsModels.swift), changed with `setResume`.

/// `GET /api/diagnostics/programs` (item 1794): the provider programs Dot starts on the Mac.
public struct ProgramsView: Codable, Sendable, Hashable {
    public let programs: [ProviderProgram]
    public let updates: UpdatesFreshness?

    public init(programs: [ProviderProgram], updates: UpdatesFreshness? = nil) { (self.programs, self.updates) = (programs, updates) }
}

/// What the daemon's daily program and pin check last recorded, plus whether a deferred restart waits (item 3394).
public struct UpdatesFreshness: Codable, Sendable, Hashable {
    public let scheduleTime: String, autoInstall: Bool, checkedAt: Double?, newerPrograms: [String]
    public let pinnedTotal: Int, pinnedNewer: Int, restartPending: Bool, stateProblem: String?

    public init(scheduleTime: String, autoInstall: Bool, checkedAt: Double?, newerPrograms: [String], pinnedTotal: Int, pinnedNewer: Int, restartPending: Bool = false, stateProblem: String? = nil) {
        (self.scheduleTime, self.autoInstall, self.checkedAt, self.newerPrograms) = (scheduleTime, autoInstall, checkedAt, newerPrograms)
        (self.pinnedTotal, self.pinnedNewer, self.restartPending, self.stateProblem) = (pinnedTotal, pinnedNewer, restartPending, stateProblem)
    }

    enum CodingKeys: String, CodingKey {
        case scheduleTime = "schedule_time", autoInstall = "auto_install", checkedAt = "checked_at", newerPrograms = "newer_programs"
        case pinnedTotal = "pinned_total", pinnedNewer = "pinned_newer", restartPending = "restart_pending", stateProblem = "state_problem"
    }
}

public enum UpdaterFreshnessState: Equatable, Sendable {
    case unavailable, off, unreadable(scheduleTime: String), notCheckedYet(scheduleTime: String)
    case checked(at: Double, scheduleTime: String, autoInstall: Bool, newerPrograms: [String])
}

public enum PinFreshnessState: Equatable, Sendable { case notCheckedYet, checked(newer: Int, total: Int) }

public struct MaintenanceFreshness: Equatable, Sendable {
    public let restartWaiting: Bool, updater: UpdaterFreshnessState, pins: PinFreshnessState
    public init(restartWaiting: Bool, updater: UpdaterFreshnessState, pins: PinFreshnessState) { (self.restartWaiting, self.updater, self.pins) = (restartWaiting, updater, pins) }
}

/// Pure state choice for Maintenance's update, pin and pending-restart rows (item 3394).
public func maintenanceFreshness(_ updates: UpdatesFreshness?) -> MaintenanceFreshness {
    guard let updates else { return MaintenanceFreshness(restartWaiting: false, updater: .unavailable, pins: .notCheckedYet) }
    let waiting: Bool = updates.restartPending
    let pins: PinFreshnessState = updates.checkedAt != nil && updates.pinnedTotal > 0 ? .checked(newer: updates.pinnedNewer, total: updates.pinnedTotal) : .notCheckedYet
    if updates.scheduleTime == "off" { return MaintenanceFreshness(restartWaiting: waiting, updater: .off, pins: pins) }
    if updates.stateProblem != nil { return MaintenanceFreshness(restartWaiting: waiting, updater: .unreadable(scheduleTime: updates.scheduleTime), pins: .notCheckedYet) }
    guard let checkedAt = updates.checkedAt else { return MaintenanceFreshness(restartWaiting: waiting, updater: .notCheckedYet(scheduleTime: updates.scheduleTime), pins: .notCheckedYet) }
    return MaintenanceFreshness(restartWaiting: waiting, updater: .checked(at: checkedAt, scheduleTime: updates.scheduleTime, autoInstall: updates.autoInstall, newerPrograms: updates.newerPrograms), pins: pins)
}

/// A provider's program: where it is (`nil`: not installed), the version it says, and how Dot fares on it
/// (`supported`, `graceful`, `broken`, `unknown`, `missing`) with the daemon's words why.
public struct ProviderProgram: Codable, Sendable, Hashable, Identifiable {
    public let name: String
    public let command: String
    public let path: String?
    public let version: String?
    public let support: String
    public let why: String

    public var id: String { name }

    public init(name: String, command: String, path: String?, version: String?, support: String, why: String) {
        self.name = name
        self.command = command
        self.path = path
        self.version = version
        self.support = support
        self.why = why
    }
}
