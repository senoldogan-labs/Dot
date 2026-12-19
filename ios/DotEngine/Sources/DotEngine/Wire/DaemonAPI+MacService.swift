/// The read-only launchd snapshot. When launchd cannot answer, running_as_service is a sentinel false,
/// not evidence that the Mac is running an unmanaged Dot.
public struct ServiceStatusView: Decodable, Sendable {
    public enum Ownership: Equatable, Sendable { case unknown, notInstalled, unmanaged, managed }
    public let state: String
    public let installed: Bool?
    public let runningAsService: Bool
    public let jobLabel: String
    public let jobLoaded: Bool?
    public let lastExit: String?
    public let watchdogLabel: String
    public let watchdogLoaded: Bool?
    public let watchdogState: String?
    public let restartWaiting: Bool?
    public let restartState: String?
    public let reason: String?

    public var ownership: Ownership {
        guard state != "unknown", let installed else { return .unknown }
        guard installed else { return .notInstalled }
        return runningAsService ? .managed : .unmanaged
    }

    private enum CodingKeys: String, CodingKey {
        case state, installed, reason
        case runningAsService = "running_as_service", jobLabel = "job_label", jobLoaded = "job_loaded"
        case lastExit = "last_exit", watchdogLabel = "watchdog_label", watchdogLoaded = "watchdog_loaded"
        case watchdogState = "watchdog_state", restartWaiting = "restart_waiting", restartState = "restart_state"
    }
}

extension DaemonAPI {
    /// An older Mac has no route; a refusal, unreadable reply or failed proof is not an absent feature.
    public func macServiceStatus() async throws(DaemonRequestError) -> ServiceStatusView? {
        let path = "/api/system/service"
        do throws(DaemonRequestError) {
            let status: ServiceStatusView = try await get(path, query: [])
            return status
        } catch {
            if case .status(let route, 404, _) = error, route == path, error.detail == "Not Found" { return nil }
            throw error
        }
    }
}
