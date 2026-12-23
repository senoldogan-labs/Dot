import Foundation

// What Dot learned from its own work and which actions of a connected app it is offered (item 3858).

/// `GET /api/skills/learned`: the skills Dot and its bots wrote from their own work, those in use first.
public struct LearnedSkills: Codable, Sendable, Hashable {
    public let items: [LearnedSkill]
}

/// One of them: whose it is (`agentId`, `nil` for Dot's own) and whether a bot's is `shared` with every other. A
/// `resting` one is offered to no task until it is woken, a `retired` one to none at all.
public struct LearnedSkill: Codable, Sendable, Hashable, Identifiable {
    public let name: String
    public let description: String
    public let retired: Bool
    public let agentId: String?
    public let shared: Bool
    public let resting: Bool

    /// A retired skill may carry the name of one in use.
    public var id: String { retired ? "retired/\(name)" : name }

    enum CodingKeys: String, CodingKey {
        case name, description, retired, shared, resting
        case agentId = "agent_id"
    }
}

/// `PUT /api/skills/learned/{name}`.
struct LearnedSkillShare: Encodable, Sendable {
    let shared: Bool
}

/// `GET /api/mcp/servers/{name}/offered`: every action of a connected app, and those Dot is offered (`allow`, empty when
/// it is offered them all).
public struct OfferedActions: Codable, Sendable, Hashable {
    public struct Action: Codable, Sendable, Hashable, Identifiable {
        public let name: String
        public let description: String

        public var id: String { name }
    }

    public let server: String
    public let tools: [Action]
    public let allow: [String]
}

/// `PUT /api/mcp/servers/{name}/allow`.
struct ActionChoice: Encodable, Sendable {
    let tools: [String]
}

/// The actions the owner leaves on, as the page shows them before Save (pure).
public struct ActionPick: Sendable, Hashable {
    public let names: [String]
    public private(set) var on: Set<String>
    private let before: Set<String>

    /// No allow list means that all are offered; a name the app no longer has is passed over.
    public init(_ offered: OfferedActions) {
        names = offered.tools.map(\.name)
        on = offered.allow.isEmpty ? Set(names) : Set(offered.allow).intersection(names)
        before = on
    }

    public var all: Bool { on.count == names.count }
    /// Something changed and at least one is left: the Mac takes no empty choice.
    public var canSave: Bool { on != before && !on.isEmpty }
    /// What is sent, in the app's own order.
    public var chosen: [String] { names.filter(on.contains) }

    public mutating func set(_ name: String, _ isOn: Bool) {
        if isOn { on.insert(name) } else { on.remove(name) }
    }

    public mutating func setAll(_ isOn: Bool) { on = isOn ? Set(names) : [] }
}
