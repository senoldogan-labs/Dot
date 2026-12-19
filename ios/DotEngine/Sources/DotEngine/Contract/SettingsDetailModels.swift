import Foundation

// The routes of the Settings pages made native in items 1770-1774, as the web's tabs read and write them, within what
// a phone is for (PLAN §26): Rules' free mode, Memory's notes, an agent's page and its model. Each type holds the part
// the phone shows; keys it does not name are ignored.

// MARK: Rules (item 1772)

/// `GET/PUT /api/policy/free`.
public struct FreeModeView: Codable, Sendable, Hashable {
    public let free: Bool

    public init(free: Bool) { self.free = free }
}

/// `PUT /api/policy/free`'s body (item 2125): `confirmed` says that this phone showed what free mode means and the owner
/// said yes to it, with Face ID or the passcode; the daemon takes a phone's switch on only with it.
public struct FreeModeSwitch: Codable, Sendable, Hashable {
    public let free: Bool
    public let confirmed: Bool

    public init(free: Bool, confirmed: Bool) {
        self.free = free
        self.confirmed = confirmed
    }
}

/// `GET/PUT /api/recon/runs-add-scopes` (item 2219): whether tasks register a bug bounty program's scope themselves.
public struct RunsAddScopesView: Codable, Sendable, Hashable {
    public let on: Bool

    public init(on: Bool) { self.on = on }
}

/// `POST /api/recon/scopes/remove-hosts`'s body (item 2215): Remove on a `scope_add`'s line.
public struct ScopeHostsRemoval: Codable, Sendable, Hashable {
    public let program: String
    public let hosts: [String]

    public init(program: String, hosts: [String]) {
        self.program = program
        self.hosts = hosts
    }
}

/// What Remove took out of the program's scope (item 2215).
public struct ScopeHostsRemoved: Codable, Sendable, Hashable {
    public let program: String
    public let removed: [String]

    enum CodingKeys: String, CodingKey {
        case program
        case removed
    }
}

// MARK: Memory (item 1773)

/// The order `GET /api/memories` lists the notes in.
public enum MemoryOrder: String, Codable, Sendable, CaseIterable {
    case changed
    case used
    case mostUsed = "most_used"
    case leastUsed = "least_used"
}

/// `GET /api/memories`: a page of the notes, and which of them rest.
/// The daemon's grouping of the notes, drawn in this same order on the web.
public enum MemorySection: String, CaseIterable, Hashable, Sendable {
    case facts, preferences, commitments, resting

    public func notes(in items: [MemoryNote], sections: [String: String], resting: Set<String>) -> [MemoryNote] {
        items.filter { note in
            let section = resting.contains(note.id) ? Self.resting : (sections[note.id].flatMap(Self.init(rawValue:)) ?? .facts)
            return section == self
        }
    }
}

public struct MemoryList: Codable, Sendable, Hashable {
    public let total: Int
    public let items: [MemoryNote]
    public let resting: [String]
    public let sections: [String: String]?
    /// How many notes about the owner wait for them to say whether they are right (item 2297); `nil` from a daemon
    /// older than it.
    public let toCheck: Int?

    public init(total: Int, items: [MemoryNote], resting: [String], toCheck: Int?, sections: [String: String]? = nil) {
        self.total = total
        self.items = items
        self.resting = resting
        self.sections = sections
        self.toCheck = toCheck
    }

    enum CodingKeys: String, CodingKey {
        case total, items, resting, sections
        case toCheck = "to_check"
    }
}

/// `GET /api/memories/about-you` (item 2297): the notes about the owner (kind `profile`, then `fact`, each the one
/// changed last first) and how many of them were saved from a page Dot read and wait for the owner to say they are right.
public struct AboutYouNotes: Codable, Sendable, Hashable {
    public let notes: [MemoryNote]
    public let toCheck: Int

    public init(notes: [MemoryNote], toCheck: Int) {
        self.notes = notes
        self.toCheck = toCheck
    }

    enum CodingKeys: String, CodingKey {
        case notes
        case toCheck = "to_check"
    }
}

/// The body of `POST /api/memories` and `PATCH /api/memories/{id}`.
public struct MemoryWrite: Codable, Sendable, Hashable {
    public let content: String
    public let tags: [String]

    public init(content: String, tags: [String]) {
        self.content = content
        self.tags = tags
    }
}

/// `POST /api/memories`: the note, and whether it is new (`false`: Dot already held a note with these words, and this is it).
public struct SavedNote: Codable, Sendable, Hashable {
    public let record: MemoryNote
    public let created: Bool

    public init(record: MemoryNote, created: Bool) {
        self.record = record
        self.created = created
    }
}

/// A note in the trash: when it went there and when it is deleted for good.
public struct TrashedNote: Codable, Sendable, Hashable, Identifiable {
    public let record: MemoryNote
    public let trashedAt: Double
    public let purgedAt: Double

    public var id: String { record.id }

    public init(record: MemoryNote, trashedAt: Double, purgedAt: Double) {
        self.record = record
        self.trashedAt = trashedAt
        self.purgedAt = purgedAt
    }

    enum CodingKeys: String, CodingKey {
        case record
        case trashedAt = "trashed_at"
        case purgedAt = "purged_at"
    }
}

/// `GET /api/memories/trash`: the newest forgotten notes (at most 200), how many the trash holds, and how many days one waits.
public struct MemoryTrash: Codable, Sendable, Hashable {
    public let items: [TrashedNote]
    public let total: Int
    public let trashDays: Int

    public init(items: [TrashedNote], total: Int, trashDays: Int) {
        self.items = items
        self.total = total
        self.trashDays = trashDays
    }

    enum CodingKeys: String, CodingKey {
        case items, total
        case trashDays = "trash_days"
    }
}

/// `GET/PUT /api/memories/embeddings` (item 3398): whether notes are embedded to be found by meaning in `config.toml`,
/// whether this running daemon embeds them now, and whether Dot needs a restart for a change to take effect.
public struct MemoryEmbeddingsView: Codable, Sendable, Hashable {
    public let embedEnabled: Bool
    public let active: Bool
    public let restartNeeded: Bool

    public init(embedEnabled: Bool, active: Bool, restartNeeded: Bool) {
        self.embedEnabled = embedEnabled
        self.active = active
        self.restartNeeded = restartNeeded
    }

    enum CodingKeys: String, CodingKey {
        case active
        case embedEnabled = "embed_enabled"
        case restartNeeded = "restart_needed"
    }
}

// MARK: Agents (item 1774)

/// An agent's face (item 102): kept as it is when the phone writes the agent back.
public struct AgentLook: Codable, Sendable, Hashable {
    public let shape: String
    public let expression: String
    public let colour: String

    public init(shape: String, expression: String, colour: String) {
        self.shape = shape
        self.expression = expression
        self.colour = colour
    }
}

/// An agent of `/api/agents` (`AgentRecord`): `tools` empty is every action.
public struct AgentRecordView: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let role: String
    public let instructions: String
    public let effort: String?
    public let approvals: String?
    public let tools: [String]
    public let madeBy: String?
    public let pausedAt: Double?
    public let refuses: String
    public let look: AgentLook?

    public init(
        id: String, name: String, role: String, instructions: String, effort: String?, approvals: String?, tools: [String], madeBy: String?,
        pausedAt: Double?, refuses: String, look: AgentLook?
    ) {
        self.id = id
        self.name = name
        self.role = role
        self.instructions = instructions
        self.effort = effort
        self.approvals = approvals
        self.tools = tools
        self.madeBy = madeBy
        self.pausedAt = pausedAt
        self.refuses = refuses
        self.look = look
    }

    enum CodingKeys: String, CodingKey {
        case id, name, role, instructions, effort, approvals, tools, refuses, look
        case madeBy = "made_by"
        case pausedAt = "paused_at"
    }
}

/// A chat as an agent's or a team's page names it.
public struct ChatLine: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let title: String
    public let updatedAt: Double
    public let latestStatus: String

    public init(id: String, title: String, updatedAt: Double, latestStatus: String) {
        self.id = id
        self.title = title
        self.updatedAt = updatedAt
        self.latestStatus = latestStatus
    }

    enum CodingKeys: String, CodingKey {
        case id, title
        case updatedAt = "updated_at"
        case latestStatus = "latest_status"
    }
}

/// `GET /api/agents`: an agent and its newest chat.
public struct AgentListItem: Codable, Sendable, Hashable, Identifiable {
    public let record: AgentRecordView
    public let latestTitle: String?
    public let home: ChatLine?

    public var id: String { record.id }

    public init(record: AgentRecordView, latestTitle: String?, home: ChatLine?) {
        self.record = record
        self.latestTitle = latestTitle
        self.home = home
    }

    enum CodingKeys: String, CodingKey {
        case record, home
        case latestTitle = "latest_title"
    }
}

/// The names a bot's profile shows from its existing learned skill records.
public struct ProfileLearning: Codable, Sendable, Hashable {
    public struct Skill: Codable, Sendable, Hashable {
        public let name: String
        public let retired: Bool
        public let resting: Bool?
    }
    public let skills: [Skill]

    public var activeNames: [String] { skills.filter { !$0.retired && $0.resting != true }.map(\.name) }
}

/// `GET /api/agents/{id}`: an agent and its own chat.
public struct AgentDetailView: Codable, Sendable, Hashable {
    public let record: AgentRecordView
    public let home: ChatLine?

    public let learned: ProfileLearning?

    public init(record: AgentRecordView, home: ChatLine?, learned: ProfileLearning? = nil) {
        self.record = record
        self.home = home
        self.learned = learned
    }
}

/// The body of `POST /api/agents/{id}/welcome`: the language the agent's first chat greets the owner in.
public struct AgentWelcome: Codable, Sendable, Hashable {
    public let language: String

    public init(language: String) { self.language = language }
}
