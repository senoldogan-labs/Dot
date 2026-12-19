import Foundation

public struct SystemCheck: Decodable, Sendable {
    public let name: String
    public let ok: Bool
    public let required: Bool
    public let detail: String
}

/// The paired Mac's read-only permissions report. An older response can contain only the service fields.
public struct MacPermissions: Decodable, Sendable {
    private let program: String?
    public var programName: String? { program?.split(separator: "/").last.map(String.init) }
    public let accessibility: Bool?
    public let inputEvents: Bool?
    public let screenRecording: Bool?
    public let panes: [String]?
    public let titles: [String: String]?
    public let service: Bool
    public let serviceProblem: String?

    private enum CodingKeys: String, CodingKey {
        case program, accessibility, panes, titles, service
        case inputEvents = "input_events"
        case screenRecording = "screen_recording"
        case serviceProblem = "service_problem"
    }
}

public typealias RestartAvailability = MacPermissions

public struct RestartReceipt: Decodable, Sendable {
    public let restarting: Bool
}

/// Whether a restart waits, whether it was already waiting before a POST, and the engine's service message.
public struct RestartWhenIdleView: Decodable, Sendable {
    public let waiting: Bool
    public let already: Bool
    public let message: String
}

extension DaemonAPI {
    public func systemChecks() async throws(DaemonRequestError) -> [SystemCheck] {
        try await get("/api/doctor", query: [])
    }

    public func restartAvailability() async throws(DaemonRequestError) -> RestartAvailability {
        try await get("/api/desktop/permissions", query: [])
    }

    public func restartWhenIdleState() async throws(DaemonRequestError) -> RestartWhenIdleView {
        try await get("/api/system/restart/when-idle", query: [])
    }

    public func requestRestartWhenIdle() async throws(DaemonRequestError) -> RestartWhenIdleView {
        try await send("POST", "/api/system/restart/when-idle", body: nil)
    }

    public func restartDot() async throws(DaemonRequestError) -> RestartReceipt {
        try await send("POST", "/api/system/restart", body: nil)
    }
}
