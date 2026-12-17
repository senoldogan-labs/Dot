import Foundation

public struct SystemCheck: Decodable, Sendable {
    public let name: String
    public let ok: Bool
    public let required: Bool
    public let detail: String
}

/// `GET /api/desktop/permissions` whole (item 3285): what macOS granted the program it holds responsible for the
/// daemon, the Settings panes still missing (`panes`, in the daemon's order, with every pane's `titles`), and
/// whether a restart asked of the daemon brings it back (`service`, `serviceProblem`).
public struct PermissionsView: Decodable, Sendable {
    public let program: String
    public let accessibility: Bool
    public let inputEvents: Bool
    public let screenRecording: Bool
    public let panes: [String]
    public let titles: [String: String]
    public let service: Bool
    public let serviceProblem: String?

    private enum CodingKeys: String, CodingKey {
        case program, accessibility, panes, titles, service
        case inputEvents = "input_events"
        case screenRecording = "screen_recording"
        case serviceProblem = "service_problem"
    }
}

public struct RestartReceipt: Decodable, Sendable {
    public let restarting: Bool
}

extension DaemonAPI {
    public func systemChecks() async throws(DaemonRequestError) -> [SystemCheck] {
        try await get("/api/doctor", query: [])
    }

    /// Read only: the phone never calls the POST forms, which act on the Mac's screen (item 3285).
    public func desktopPermissions() async throws(DaemonRequestError) -> PermissionsView {
        try await get("/api/desktop/permissions", query: [])
    }

    public func restartDot() async throws(DaemonRequestError) -> RestartReceipt {
        try await send("POST", "/api/system/restart", body: nil)
    }
}
