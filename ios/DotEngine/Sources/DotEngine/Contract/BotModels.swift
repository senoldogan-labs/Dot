import Foundation

// The bots of the phone's home (PLAN §27, item 1881): Dot and each of the owner's agents, as `GET /api/agents` lists
// them (`routes_agents.py`), with the shapes `POST /api/agents` and `PUT /api/agents/{id}` take.

/// The id the daemon gives Dot among the agents (`DOT_AGENT_ID`).
public let dotAgentId: String = "dot"

// `AgentLook`, an agent's face, is shared with Settings › Agents (`SettingsDetailModels.swift`).

/// An agent as the daemon keeps it (`AgentRecord`); Dot's own record has the id `dot`.
public struct AgentRecord: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let role: String
    public let instructions: String
    public let effort: String?
    public let approvals: String?
    public let tools: [String]
    public let createdAt: Double
    public let updatedAt: Double
    public let look: AgentLook?
    public let pausedAt: Double?
    public let refuses: String?
    /// When the owner hid the bot from the lists (item 2465, on any device); `nil` for one in sight and from an older
    /// daemon.
    public var hiddenAt: Double? = nil
    /// Whether this is the phone's own copy of the bot (`face`), which lacks what the bot is told and may do: it is drawn until
    /// the Mac has answered and never written back.
    public private(set) var isFace: Bool = false

    enum CodingKeys: String, CodingKey {
        case id, name, role, instructions, effort, approvals, tools, look, refuses
        case createdAt = "created_at"
        case updatedAt = "updated_at"
        case pausedAt = "paused_at"
        case hiddenAt = "hidden_at"
    }

    public init(
        id: String, name: String, role: String, instructions: String, effort: String?, approvals: String?, tools: [String],
        createdAt: Double, updatedAt: Double, look: AgentLook?, pausedAt: Double?, refuses: String?
    ) {
        self.id = id
        self.name = name
        self.role = role
        self.instructions = instructions
        self.effort = effort
        self.approvals = approvals
        self.tools = tools
        self.createdAt = createdAt
        self.updatedAt = updatedAt
        self.look = look
        self.pausedAt = pausedAt
        self.refuses = refuses
    }

    /// What a list's row and a chat's head draw of the bot, and nothing of what it is told or may do (item 4485).
    public var face: AgentRecord {
        var face: AgentRecord = AgentRecord(
            id: id, name: name, role: role, instructions: "", effort: nil, approvals: nil, tools: [], createdAt: createdAt, updatedAt: updatedAt,
            look: look, pausedAt: pausedAt, refuses: nil)
        face.hiddenAt = hiddenAt
        face.isFace = true
        return face
    }
}

/// One reason a bot is overloaded (item 2067, `OverloadReason`): `orders` and `routines` count against the most it
/// should hold; `done_share` is its done share this week against the week before's, in whole percent.
public struct OverloadReason: Codable, Sendable, Hashable {
    public let kind: String
    public let count: Int
    public let limit: Int

    public init(kind: String, count: Int, limit: Int) {
        self.kind = kind
        self.count = count
        self.limit = limit
    }
}

/// What a bot carries (item 2067, `BotLoad`): its open work orders, routines on, objectives, runs of the week, their
/// done share and average steps, and why it is overloaded (none: it is not).
public struct BotLoad: Codable, Sendable, Hashable {
    public let openOrders: Int
    public let activeRoutines: Int
    public let objectives: Int
    public let runs: Int
    public let doneShare: Double?
    public let steps: Double?
    public let reasons: [OverloadReason]

    enum CodingKeys: String, CodingKey {
        case objectives, runs, steps, reasons
        case openOrders = "open_orders"
        case activeRoutines = "active_routines"
        case doneShare = "done_share"
    }

    public init(openOrders: Int, activeRoutines: Int, objectives: Int, runs: Int, doneShare: Double?, steps: Double?, reasons: [OverloadReason]) {
        self.openOrders = openOrders
        self.activeRoutines = activeRoutines
        self.objectives = objectives
        self.runs = runs
        self.doneShare = doneShare
        self.steps = steps
        self.reasons = reasons
    }
}

/// What one agent's answer says of its Mac's main chats (items 2608 and 2650, issue 1861): the marker that tells a Mac
/// which has Start fresh from one from before it, whose route it lacks.
public enum MacMainChat: Sendable, Hashable {
    /// The answer names the bot's `home`, and the chat carries `main_of`, the key item 2608 added: a bot's id, or null
    /// on a current Mac's home kept from before it stored the bot's pointer. Either way the Mac keeps main chats and has
    /// Start fresh.
    case marked
    /// The answer names a `home` chat without `main_of` (item 1233's newest chat, from a Mac before item 2608), or names
    /// no `home` at all: a Mac from before Start fresh, which has no route for it.
    case unmarked
    /// The answer names no chat: `home` is `null`, which a Mac that keeps main chats says for a bot with none (none yet,
    /// or after Start fresh), and one from before it says for a bot with no chat. Another agent's answer says which.
    case noChat
}

/// An agent as `GET /api/agents` lists it: its record, its home chat, its conversation with the owner (items 1233,
/// 1245), and what it carries (item 2067; `nil` from a daemon before it); Dot first.
public struct AgentSummary: Codable, Sendable, Hashable {
    public let record: AgentRecord
    public let home: ThreadSummary?
    public let load: BotLoad?
    /// What the answer says of the Mac's main chats (items 2608 and 2650, issue 1861): its `home`, and on a named chat
    /// the `main_of` item 2608 added.
    public let mainChat: MacMainChat
    /// Whether the bot exists only as a member of its team (items 2892 and 3808, `team_only`): a team has it, and it
    /// has no chat of its own with the owner. The home's list leaves its row out (`listsAsRow`). `false` from a Mac
    /// before item 2892.
    public let teamOnly: Bool

    public init(record: AgentRecord, home: ThreadSummary?, load: BotLoad?, teamOnly: Bool = false) {
        self.record = record
        self.home = home
        self.load = load
        self.teamOnly = teamOnly
        // A home built here cannot say whether its `main_of` key was present: one with no value is taken as an older
        // Mac's named home (`.unmarked`). The daemon's answer is decoded by `init(from:)`, which reads the key itself, so
        // a current Mac's fallback home (`main_of: null`) is `.marked`.
        self.mainChat = home.map { $0.mainOf == nil ? .unmarked : .marked } ?? .noChat
    }

    private init(face record: AgentRecord, home: ThreadSummary?, mainChat: MacMainChat, teamOnly: Bool) {
        (self.record, self.home, self.load, self.mainChat, self.teamOnly) = (record, home, nil, mainChat, teamOnly)
    }

    /// The bot as the phone keeps it for its next start (item 4485): its face and its chat, without what it carries.
    public var face: AgentSummary { AgentSummary(face: record.face, home: home, mainChat: mainChat, teamOnly: teamOnly) }

    enum CodingKeys: String, CodingKey {
        case record, home, load
        case teamOnly = "team_only"
    }

    enum HomeKeys: String, CodingKey {
        case mainOf = "main_of"
    }

    public init(from decoder: any Decoder) throws {
        let container: KeyedDecodingContainer<CodingKeys> = try decoder.container(keyedBy: CodingKeys.self)
        record = try container.decode(AgentRecord.self, forKey: .record)
        load = try container.decodeIfPresent(BotLoad.self, forKey: .load)
        teamOnly = try container.decodeIfPresent(Bool.self, forKey: .teamOnly) ?? false
        guard container.contains(.home) else {
            home = nil
            mainChat = .unmarked
            return
        }
        home = try container.decodeIfPresent(ThreadSummary.self, forKey: .home)
        guard home != nil else {
            mainChat = .noChat
            return
        }
        let chat: KeyedDecodingContainer<HomeKeys>? = try? container.nestedContainer(keyedBy: HomeKeys.self, forKey: .home)
        mainChat = chat?.contains(.mainOf) == true ? .marked : .unmarked
    }

    public func encode(to encoder: any Encoder) throws {
        var container: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(record, forKey: .record)
        try container.encodeIfPresent(load, forKey: .load)
        if teamOnly { try container.encode(true, forKey: .teamOnly) }
        // A Mac that named no home is kept naming none; one that named it, as it named it. A marked home whose chat
        // carried `main_of: null` (a current Mac's home kept from before its pointer) is written with the bot's id, so
        // the key stays and the answer reads back as the Mac it came from; the phone never sends this form back.
        if mainChat != .unmarked || home != nil {
            if mainChat == .marked, var named = home, named.mainOf == nil {
                named.mainOf = record.id
                try container.encode(named, forKey: .home)
            } else {
                try container.encode(home, forKey: .home)
            }
        }
    }
}

/// What `POST /api/agents/{id}/fresh` did (item 2608, `FreshChat`): the bot (`dot` for Dot) has no main chat now, and the
/// chat it left (`nil` when it had none) stays as it was.
public struct FreshChat: Codable, Sendable, Hashable {
    public let agentId: String
    public let left: String?

    enum CodingKeys: String, CodingKey {
        case left
        case agentId = "agent_id"
    }
}

/// The body of `POST /api/agents` and `PUT /api/agents/{id}` (`AgentRequest`). `effort`/`approvals` `nil` take the
/// configured ones (an agent has no model of its own, item 2734); `tools` `nil` gives a new agent the daemon's own set.
public struct AgentRequest: Codable, Sendable, Hashable {
    public let name: String
    public let role: String
    public let instructions: String
    public let effort: String?
    public let approvals: String?
    public let tools: [String]?
    public let look: AgentLook?
    public let refuses: String?
    /// Where a new bot's words came from (item 2287): the address an import read; `nil` for none.
    public let source: String?

    public init(
        name: String, role: String, instructions: String, effort: String?, approvals: String?, tools: [String]?, look: AgentLook?,
        refuses: String?, source: String?
    ) {
        self.name = name
        self.role = role
        self.instructions = instructions
        self.effort = effort
        self.approvals = approvals
        self.tools = tools
        self.look = look
        self.refuses = refuses
        self.source = source
    }

    enum CodingKeys: String, CodingKey {
        case name, role, instructions, effort, approvals, tools, look, refuses, source
    }

    /// `effort` and `approvals` are required by the daemon, `null` for the configured ones, so they are written even
    /// when `nil`; `tools`, `look`, `refuses` and `source` are left out when `nil` (the daemon's own defaults).
    public func encode(to encoder: any Encoder) throws {
        var container: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(name, forKey: .name)
        try container.encode(role, forKey: .role)
        try container.encode(instructions, forKey: .instructions)
        try container.encode(effort, forKey: .effort)
        try container.encode(approvals, forKey: .approvals)
        try container.encodeIfPresent(tools, forKey: .tools)
        try container.encodeIfPresent(look, forKey: .look)
        try container.encodeIfPresent(refuses, forKey: .refuses)
        try container.encodeIfPresent(source, forKey: .source)
    }

    /// The longest name, role, instructions and "never does" list the daemon takes (`AgentRequest`: 60, 120, 50,000
    /// and 2,000 characters).
    public static let nameLimit: Int = 60
    public static let roleLimit: Int = 120
    public static let instructionsLimit: Int = 50_000
    public static let refusesLimit: Int = 2_000

    /// A new bot from what the phone asks: its name, what it should do (PLAN §27) and the instructions the owner read and
    /// edited (item 2150). The first line of what it does, cut to the role's limit, is its role; the instructions are
    /// saved as passed, trimmed. `nil` when the name is empty.
    public static func newBot(name: String, does: String, instructions: String) -> AgentRequest? {
        let trimmedName: String = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let job: String = does.trimmingCharacters(in: .whitespacesAndNewlines)
        let written: String = instructions.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedName.isEmpty else { return nil }
        let firstLine: String = job.split(whereSeparator: \.isNewline).first.map(String.init) ?? ""
        return AgentRequest(
            name: String(trimmedName.prefix(nameLimit)), role: String(firstLine.prefix(roleLimit)), instructions: written,
            effort: nil, approvals: nil, tools: nil, look: nil, refuses: nil, source: nil)
    }

    /// A new bot from an import's draft (item 2287), as the owner left the form: its name, what it does and its
    /// instructions as `newBot` reads them, what it never does, the actions it may use (`nil` for every action, the
    /// owner's choice; the draft's own otherwise) and where its words came from. `nil` when the name is empty.
    public static func drafted(
        name: String, does: String, instructions: String, refuses: [String], tools: [String]?, source: String
    ) -> AgentRequest? {
        guard let made: AgentRequest = newBot(name: name, does: does, instructions: instructions) else { return nil }
        return AgentRequest(
            name: made.name, role: made.role, instructions: made.instructions, effort: nil, approvals: nil, tools: tools, look: nil,
            refuses: refuses.joined(separator: "\n"), source: source.isEmpty ? nil : source)
    }

    /// The same agent under another name (Rename in a bot's menu): every other field as saved.
    /// `nil` for the phone's own copy of a bot: the whole record goes back, and what the copy lacks would be emptied.
    public static func renamed(_ record: AgentRecord, to name: String) -> AgentRequest? {
        record.isFace ? nil : AgentRequest(
            name: String(name.trimmingCharacters(in: .whitespacesAndNewlines).prefix(nameLimit)), role: record.role, instructions: record.instructions,
            effort: record.effort, approvals: record.approvals, tools: record.tools, look: record.look, refuses: record.refuses,
            source: nil)
    }

    /// The agent with new approvals and reasoning effort from its page (item 3613): every other field exactly as
    /// saved, so a change to one leaves the rest byte-identical. `tools` is never `nil`: the saved list goes back
    /// verbatim, and an empty one keeps the saved tools (every action) instead of naming none. `refuses` and `look`
    /// go back as saved too; `nil` effort or approvals take the configured ones.
    public static func changing(_ record: AgentRecordView, approvals: String?, effort: String?) -> AgentRequest {
        AgentRequest(
            name: record.name, role: record.role, instructions: record.instructions, effort: effort, approvals: approvals,
            tools: record.tools, look: record.look, refuses: record.refuses, source: nil)
    }

    /// The agent with new actions from its page (item 3628): every other field exactly as saved, so a change to the
    /// actions leaves the rest byte-identical. `tools` is what the picks say (`ToolPicksSave`): `nil` for every
    /// action, left out of the body as the daemon reads it, or the named ones; never an empty list, which would
    /// keep the saved actions instead of naming none.
    public static func changing(_ record: AgentRecordView, tools: [String]?) -> AgentRequest {
        AgentRequest(
            name: record.name, role: record.role, instructions: record.instructions, effort: record.effort,
            approvals: record.approvals, tools: tools, look: record.look, refuses: record.refuses, source: nil)
    }

    /// The agent as its edit page leaves it (items 3515 and 3857): name, role, instructions, what it never does (a line
    /// each) and look as written, trimmed and cut to the daemon's limits; effort, approvals and tools as saved; the
    /// actions are picked on the bot page (item 3628).
    public static func edited(
        _ record: AgentRecord, name: String, role: String, instructions: String, refuses: String, look: AgentLook?
    ) -> AgentRequest? {
        guard !record.isFace else { return nil }
        let roleLine: String = role.split(whereSeparator: \.isNewline).first.map(String.init) ?? ""
        return AgentRequest(
            name: String(name.trimmingCharacters(in: .whitespacesAndNewlines).prefix(nameLimit)),
            role: String(roleLine.trimmingCharacters(in: .whitespacesAndNewlines).prefix(roleLimit)),
            instructions: String(instructions.trimmingCharacters(in: .whitespacesAndNewlines).prefix(instructionsLimit)),
            effort: record.effort, approvals: record.approvals, tools: record.tools, look: look,
            refuses: String(refuses.trimmingCharacters(in: .whitespacesAndNewlines).prefix(refusesLimit)), source: nil)
    }
}

/// A bot as an import reads it (`POST /api/agent-templates/import`, `BotDraft`, item 2287): nothing of it is made until
/// the owner creates it.
public struct BotDraft: Codable, Sendable, Hashable {
    public let name: String
    public let role: String
    public let instructions: String
    public let refuses: [String]
    public let tools: [String]
    public let needs: String
    public let source: String
}

/// What the daemon's instructions writer is asked (`POST /api/agents/instructions`, item 2150): the bot's name, the
/// owner's role line and brief, the actions it may use (`nil` for every action) and the owner's language in English.
public struct InstructionsDraftRequest: Codable, Sendable, Hashable {
    public let name: String
    public let role: String
    public let brief: String
    public let tools: [String]?
    public let language: String

    public init(name: String, role: String, brief: String, tools: [String]?, language: String) {
        self.name = name
        self.role = role
        self.brief = brief
        self.tools = tools
        self.language = language
    }

    enum CodingKeys: String, CodingKey { case name, role, brief, tools, language }

    /// `tools` is sent as `null` for every action, not left out: the daemon's field has no default.
    public func encode(to encoder: Encoder) throws {
        var box: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try box.encode(name, forKey: .name)
        try box.encode(role, forKey: .role)
        try box.encode(brief, forKey: .brief)
        try box.encode(tools, forKey: .tools)
        try box.encode(language, forKey: .language)
    }
}

/// The writer's draft: the instructions, the model that wrote them, the prompt's version, what the check of the draft
/// still finds missing (empty when nothing) and the calls and tokens it took.
public struct WrittenInstructions: Codable, Sendable, Hashable {
    public let instructions: String
    public let model: String
    public let promptVersion: Int
    public let problems: [String]
    public let calls: Int
    public let inputTokens: Int
    public let outputTokens: Int

    enum CodingKeys: String, CodingKey {
        case instructions, model, problems, calls
        case promptVersion = "prompt_version"
        case inputTokens = "input_tokens"
        case outputTokens = "output_tokens"
    }
}

/// One find of the search's Files (`GET /api/threads/search/files`): a file the owner attached (`kind` "attachment") or
/// one a run of the chat wrote (`kind` "made"), in the chat the owner sees; `path` is where it is (`~/…`), an
/// attachment's own name for one attached.
public struct FileHit: Codable, Sendable, Hashable {
    public let threadId: String
    public let runId: String
    public let kind: String
    public let name: String
    public let path: String
    public let attachmentId: String?
    public let at: Double

    enum CodingKeys: String, CodingKey {
        case kind, name, path, at
        case threadId = "thread_id"
        case runId = "run_id"
        case attachmentId = "attachment_id"
    }

    public init(threadId: String, runId: String, kind: String, name: String, path: String, attachmentId: String?, at: Double) {
        self.threadId = threadId
        self.runId = runId
        self.kind = kind
        self.name = name
        self.path = path
        self.attachmentId = attachmentId
        self.at = at
    }
}

/// One find of the home search in what the chats say (`GET /api/threads/search`, item 1882): the chat it is in, and
/// the words around the match with the matched words in `[...]`.
public struct ChatHit: Codable, Sendable, Hashable {
    public let threadId: String
    public let seq: Int
    public let kind: String
    public let ref: String
    public let snippet: String

    enum CodingKeys: String, CodingKey {
        case seq, kind, ref, snippet
        case threadId = "thread_id"
    }

    public init(threadId: String, seq: Int, kind: String, ref: String, snippet: String) {
        self.threadId = threadId
        self.seq = seq
        self.kind = kind
        self.ref = ref
        self.snippet = snippet
    }
}

/// The exact addressed, unsent rows that deleting this bot would discard (item 4196).
public struct BotDeletionReview: Decodable, Sendable {
    public struct Message: Decodable, Sendable, Identifiable {
        public let id: String
        public let text: String
        public let attachments: Int

        /// An attachment-only row counts, but has no words to copy. Never trim or combine distinct messages.
        public var copyText: String? { text.isEmpty ? nil : text }
    }

    public let revision: String
    public let messages: [Message]
}
