import Foundation

/// Dot's problem book, in the engine's order (open first, then most seen).
public struct RepairView: Decodable, Sendable {
    public let time: String
    public let leastSeen: Int
    public let lookedAt: TimeInterval?
    public let problems: [ProblemView]

    private enum CodingKeys: String, CodingKey {
        case time, problems
        case leastSeen = "least_seen", lookedAt = "looked_at"
    }
}

public struct ProblemView: Decodable, Identifiable, Sendable {
    public let id: String
    public let kind: String
    public let title: String
    public let evidence: [String]
    public let count: Int
    public let firstAt: TimeInterval
    public let lastAt: TimeInterval
    public let open: Bool
    public let note: String

    private enum CodingKeys: String, CodingKey {
        case id, kind, title, evidence, count, open, note
        case firstAt = "first_at", lastAt = "last_at"
    }
}

extension DaemonAPI {
    public func repair() async throws(DaemonRequestError) -> RepairView { try await get("/api/repair", query: []) }

    /// Checks the record without attempting any repairs. A non-2xx answer does not carry a replacement book.
    public func lookAtProblems() async throws(DaemonRequestError) -> RepairView {
        try await send("POST", "/api/repair/look", body: nil)
    }
}
