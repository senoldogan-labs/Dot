import Foundation

/// `GET /api/desktop/permissions`: what macOS has granted the program it holds responsible for Dot's engine, and the
/// System Settings panes that grant the rest.
public struct GrantFacts: Decodable, Equatable, Sendable {
    public let accessibility: Bool
    public let screenRecording: Bool
    public let panes: [String]

    /// Count the same ordered panes the engine offers to open.
    public var missingCount: Int { panes.count }

    enum CodingKeys: String, CodingKey {
        case accessibility
        case screenRecording = "screen_recording"
        case panes
    }

    public init(accessibility: Bool, screenRecording: Bool, panes: [String]) {
        self.accessibility = accessibility
        self.screenRecording = screenRecording
        self.panes = panes
    }
}

/// The pane to open first for what is missing, the one the engine lists first; `nil` when nothing is.
public func firstMissingPane(_ grants: GrantFacts?) -> String? {
    grants?.panes.first
}
