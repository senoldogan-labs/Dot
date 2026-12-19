import Foundation

public struct DiagnosticProcesses: Decodable, Sendable {
    public let processes: [DiagnosticProcess]
}

public struct DiagnosticProcess: Decodable, Identifiable, Sendable {
    public let pid: Int
    public let name: String
    public let cpuPercent: Double
    public let memoryBytes: Int
    public let runningSeconds: Double

    public var id: Int { pid }

    private enum CodingKeys: String, CodingKey {
        case pid, name
        case cpuPercent = "cpu_percent"
        case memoryBytes = "memory_bytes"
        case runningSeconds = "running_s"
    }
}

public struct DiagnosticDisk: Decodable, Sendable {
    public let folders: [DiagnosticFolder]
}

public struct DiagnosticFolder: Decodable, Identifiable, Sendable {
    public let name: String
    public let paths: [String]
    public let bytes: Int

    public var id: String { name }
}

public struct DiagnosticLogs: Decodable, Sendable {
    public let files: [DiagnosticLogFile]
}

public struct DiagnosticLogFile: Decodable, Identifiable, Sendable {
    public let name: String
    public let bytes: Int
    public var id: String { name }
}

public struct DiagnosticLogTail: Decodable, Sendable {
    public let lines: [String]
}

public struct DiagnosticPauses: Decodable, Sendable {
    public let stalls: [DiagnosticPause]
    public let threshold: Double

    private enum CodingKeys: String, CodingKey {
        case stalls
        case threshold = "stall_s"
    }
}

public struct DiagnosticPause: Decodable, Sendable {
    public let beganAt: Double
    public let seconds: Double
    public let ongoing: Bool
    public let stack: String

    private enum CodingKeys: String, CodingKey {
        case seconds, ongoing, stack
        case beganAt = "began_at"
    }
}

public struct DiagnosticHealth: Decodable, Equatable, Sendable {
    public let readAt: Double
    public let started, done, failed, toolCalls, toolErrors: Int
    public let scheduleFailures, skippingSchedules: Int
    public let stalls, stuck, uncleanStarts, watchdogRestarts: Int
    public let logErrors, outliers, worseCount: Int

    private enum CodingKeys: String, CodingKey {
        case started, done, failed, stalls, stuck, outliers
        case readAt = "read_at"
        case toolCalls = "tool_calls", toolErrors = "tool_errors"
        case scheduleFailures = "schedule_failures", skippingSchedules = "skipping_schedules"
        case uncleanStarts = "unclean_starts", watchdogRestarts = "watchdog_restarts"
        case logErrors = "log_errors", worseCount = "worse_count"
    }
}

public enum DiagnosticFinding: Equatable, Sendable {
    case healthy, unexpectedRestarts, stalledTasks, scheduleTrouble, failedTasks, errorsOrHighUse
}

/// Picks the single worst finding of the rolling 24-hour window so Diagnostics leads with one concrete next step. Pure.
public func diagnosticWorstFinding(_ health: DiagnosticHealth) -> DiagnosticFinding {
    if health.uncleanStarts > 0 || health.watchdogRestarts > 0 { return .unexpectedRestarts }
    if health.stuck > 0 || health.stalls > 0 { return .stalledTasks }
    if health.scheduleFailures > 0 || health.skippingSchedules > 0 { return .scheduleTrouble }
    if health.failed > 0 { return .failedTasks }
    if health.toolErrors >= 5 || health.logErrors > 0 || health.outliers > 0 || health.worseCount > 0 {
        return .errorsOrHighUse
    }
    return .healthy
}

extension DaemonAPI {
    public func diagnosticHealth() async throws(DaemonRequestError) -> DiagnosticHealth {
        try await get("/api/diagnostics/health", query: [])
    }

    public func diagnosticProcesses() async throws(DaemonRequestError) -> DiagnosticProcesses {
        try await get("/api/diagnostics/processes", query: [])
    }

    public func diagnosticDisk() async throws(DaemonRequestError) -> DiagnosticDisk {
        try await get("/api/diagnostics/disk", query: [])
    }

    public func diagnosticLogs() async throws(DaemonRequestError) -> DiagnosticLogs {
        try await get("/api/diagnostics/logs", query: [])
    }

    public func diagnosticLog(_ name: String, lines: Int) async throws(DaemonRequestError) -> DiagnosticLogTail {
        try await get("/api/diagnostics/logs/\(name)", query: [URLQueryItem(name: "lines", value: String(lines))])
    }

    public func diagnosticPauses() async throws(DaemonRequestError) -> DiagnosticPauses {
        try await get("/api/diagnostics/stalls", query: [])
    }
}
