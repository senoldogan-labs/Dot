import Foundation

// Settings › System › Maintenance (item 1790): the provider programs Dot starts on the Mac, and where the programs
// Dot updates stand. Whether interrupted tasks continue after a restart is `StatusView.resume`
// (SettingsModels.swift), changed with `setResume`; a restart that waits for Dot to be idle is that view's
// `restartPending`.

/// `GET /api/diagnostics/programs` (item 1794): the provider programs Dot starts on the Mac. Update freshness is
/// `UpdatesView` alone (item 3495).
public struct ProgramsView: Codable, Sendable, Hashable {
    public let programs: [ProviderProgram]

    public init(programs: [ProviderProgram]) { self.programs = programs }
}

/// `GET /api/updates` (item 3406): where each program Dot updates and each package it pins stands at the last
/// check, the updater's policy read only, and what the owner does on the Mac. The pins, the schedule and Dot's own
/// version are separate fields, never one number.
public struct UpdatesView: Codable, Sendable, Hashable {
    public let appVersion: String
    public let checkedAt: Double?
    public let policy: UpdaterPolicy
    public let programs: [ProgramUpdate]
    public let pinned: [PinnedUpdate]
    public let rows: [UpdateRow]
    public let macHandoff: String
    public let problem: String?

    public init(appVersion: String, checkedAt: Double?, policy: UpdaterPolicy, programs: [ProgramUpdate], pinned: [PinnedUpdate], rows: [UpdateRow] = [], macHandoff: String = "", problem: String? = nil) {
        (self.appVersion, self.checkedAt, self.policy, self.programs) = (appVersion, checkedAt, policy, programs)
        (self.pinned, self.rows, self.macHandoff, self.problem) = (pinned, rows, macHandoff, problem)
    }

    enum CodingKeys: String, CodingKey {
        case programs, pinned, rows, policy, problem
        case appVersion = "app_version", checkedAt = "checked_at", macHandoff = "mac_handoff"
    }
}

/// The updater's policy as `[updates]` stands, read only: whether it installs by itself, the time of day it
/// checks (`"off"`: never) and the programs it leaves alone.
public struct UpdaterPolicy: Codable, Sendable, Hashable {
    public let auto: Bool
    public let time: String
    public let skip: [String]

    public init(auto: Bool, time: String, skip: [String] = []) { (self.auto, self.time, self.skip) = (auto, time, skip) }
}

/// A program Dot updates: installed and newest known (`nil`: not read), its check's state, and whether a newer
/// version waits (`pending`).
public struct ProgramUpdate: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let installed: String?
    public let newest: String?
    public let state: String
    public let pending: Bool
    public let detail: String
    public let last: String?
    public let lastAt: Double?

    public init(id: String, name: String, installed: String? = nil, newest: String? = nil, state: String, pending: Bool, detail: String = "", last: String? = nil, lastAt: Double? = nil) {
        (self.id, self.name, self.installed, self.newest) = (id, name, installed, newest)
        (self.state, self.pending, self.detail, self.last, self.lastAt) = (state, pending, detail, last, lastAt)
    }

    enum CodingKeys: String, CodingKey {
        case id, name, installed, newest, state, pending, detail, last
        case lastAt = "last_at"
    }
}

/// A package Dot pins: the version pinned, the newest published (`nil`: not read), and whether a newer release
/// waits (`pending`).
public struct PinnedUpdate: Codable, Sendable, Hashable, Identifiable {
    public let name: String
    public let usedBy: String
    public let pinned: String
    public let newest: String?
    public let pending: Bool
    public let why: String

    public var id: String { name }

    public init(name: String, usedBy: String = "", pinned: String, newest: String? = nil, pending: Bool, why: String = "") {
        (self.name, self.usedBy, self.pinned, self.newest, self.pending, self.why) = (name, usedBy, pinned, newest, pending, why)
    }

    enum CodingKeys: String, CodingKey {
        case name, pinned, newest, pending, why
        case usedBy = "used_by"
    }
}

/// One of the doctor's update rows: its name, whether it is in order, and what it says.
public struct UpdateRow: Codable, Sendable, Hashable, Identifiable {
    public let name: String
    public let ok: Bool
    public let detail: String

    public var id: String { name }

    public init(name: String, ok: Bool, detail: String) { (self.name, self.ok, self.detail) = (name, ok, detail) }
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

/// Pure state choice for Maintenance's update, pin and pending-restart rows (items 3394, 3495): the update and pin
/// rows read `GET /api/updates`, and the restart that waits reads `GET /api/status` (`restartWaiting`).
public func maintenanceFreshness(_ updates: UpdatesView?, restartWaiting: Bool = false) -> MaintenanceFreshness {
    guard let updates else { return MaintenanceFreshness(restartWaiting: restartWaiting, updater: .unavailable, pins: .notCheckedYet) }
    let pins: PinFreshnessState = updates.checkedAt != nil && !updates.pinned.isEmpty
        ? .checked(newer: updates.pinned.filter(\.pending).count, total: updates.pinned.count) : .notCheckedYet
    if updates.policy.time == "off" { return MaintenanceFreshness(restartWaiting: restartWaiting, updater: .off, pins: pins) }
    if updates.problem != nil { return MaintenanceFreshness(restartWaiting: restartWaiting, updater: .unreadable(scheduleTime: updates.policy.time), pins: .notCheckedYet) }
    guard let checkedAt = updates.checkedAt else { return MaintenanceFreshness(restartWaiting: restartWaiting, updater: .notCheckedYet(scheduleTime: updates.policy.time), pins: .notCheckedYet) }
    let newer: [String] = updates.programs.filter(\.pending).map(\.name)
    return MaintenanceFreshness(restartWaiting: restartWaiting, updater: .checked(at: checkedAt, scheduleTime: updates.policy.time, autoInstall: updates.policy.auto, newerPrograms: newer), pins: pins)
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
