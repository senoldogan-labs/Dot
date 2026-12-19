import Foundation

/// Read-only inventory of database copies on the Mac. Dates are Unix seconds; kept counts even the copies not shown.
public struct BackupsView: Decodable, Sendable {
    public enum State: String, Decodable, Sendable {
        case ok, noneYet = "none", unreadable
    }

    public struct Copy: Decodable, Sendable {
        public let name: String
        public let madeAt: TimeInterval
        public let size: Int64

        private enum CodingKeys: String, CodingKey {
            case name, madeAt = "made_at", size
        }
    }

    public let state: State
    public let lastMadeAt: TimeInterval?
    public let kept: Int?
    public let copies: [Copy]
    public let recovery: String
    public let problem: String?

    private enum CodingKeys: String, CodingKey {
        case state, lastMadeAt = "last_made_at", kept, copies, recovery, problem
    }
}

extension DaemonAPI {
    public func backups() async throws(DaemonRequestError) -> BackupsView {
        try await get("/api/system/backups", query: [])
    }
}
