import Foundation

// The composer's pickers (PLAN §22, the owner's shots): `/` commands and skills, `@` agents, teams, chats and accounts,
// `#` the files of this chat; one panel, filtered as the owner types. Pure: the app draws them and says their words.

/// What a picker row is.
public enum PickerKind: String, Sendable, Equatable {
    case command
    case skill
    case prompt
    case agent
    case team
    case chat
    case account
    case file
}

/// Whose a row is (items 2755 and 3508): a bot's (Dot's own among them, `dot`) or a group's, whose face the row wears —
/// a chat's owner, and the bot or group an `@` row itself names.
public enum PickerOwner: Sendable, Equatable {
    case bot(id: String)
    case group(id: String)
}

/// One row of the panel: the token it puts in the text, its name and a quiet description; whose face it wears, where it
/// has one.
public struct PickerItem: Sendable, Equatable, Identifiable {
    public let kind: PickerKind
    public let token: String
    public let name: String
    public let detail: String
    public let starter: PalettePrompt?
    public let owner: PickerOwner?
    /// A chat's row is its chat's: two chats may share a title, and so a token.
    public let chatId: String?
    public var id: String { kind.rawValue + ":" + (chatId ?? token) }

    public init(
        kind: PickerKind, token: String, name: String, detail: String, starter: PalettePrompt? = nil, owner: PickerOwner? = nil,
        chatId: String? = nil
    ) {
        self.kind = kind
        self.token = token
        self.name = name
        self.detail = detail
        self.starter = starter
        self.owner = owner
        self.chatId = chatId
    }
}

/// The `@` panel's chats (item 2755), as the web's `chatItems`: every chat of `chats` but `current`, in their order (the
/// newest first), each by its title, with the token the panel puts for a chat (`@"title"`, which a run finds by its
/// title with its `chats` tool), whose it is and its last time (`when`): a group's chat is the group's and says its name
/// (`groups`, by id), any other its bot's and says the bot's name (`bots`, by id). A chat of a group or a bot no longer
/// listed is its bot's and says only its time.
public func chatPickerItems(
    _ chats: [MentionChat], bots: [String: String], groups: [String: String], current: String, when: (Double) -> String
) -> [PickerItem] {
    chats.filter { $0.id != current }.map { chat in
        let group: (id: String, name: String)? = chat.teamId.flatMap { id in groups[id].map { (id, $0) } }
        let owner: PickerOwner = group.map { .group(id: $0.id) } ?? .bot(id: chat.agentId)
        let whose: String? = group?.name ?? bots[chat.agentId]
        let time: String = when(chat.latestAt)
        return PickerItem(
            kind: .chat, token: "@\"" + chat.title + "\"", name: chat.title, detail: whose.map { "\($0) · \(time)" } ?? time, owner: owner,
            chatId: chat.id)
    }
}

/// A section of the panel, under its quiet uppercase header (the app's words for `kind`).
public struct PickerSection: Sendable, Equatable, Identifiable {
    public let kind: PickerKind
    public let items: [PickerItem]
    public var id: String { kind.rawValue }
}

/// What the pickers offer besides Dot's own commands, read from the daemon (`/api/palette`, `/api/agents`,
/// `/api/teams`), the chat list and this chat's changed files.
public struct ComposerCatalog: Sendable, Equatable {
    public let skills: [PickerItem]
    public let prompts: [PickerItem]
    public let agents: [PickerItem]
    public let teams: [PickerItem]
    public let chats: [PickerItem]
    public let accounts: [PickerItem]
    public let files: [PickerItem]

    public init(skills: [PickerItem], prompts: [PickerItem] = [], agents: [PickerItem], teams: [PickerItem], chats: [PickerItem], accounts: [PickerItem], files: [PickerItem]) {
        self.skills = skills
        self.prompts = prompts
        self.agents = agents
        self.teams = teams
        self.chats = chats
        self.accounts = accounts
        self.files = files
    }

    public static let empty: ComposerCatalog = ComposerCatalog(skills: [], agents: [], teams: [], chats: [], accounts: [], files: [])
}

/// The word being typed after a trigger at the start of a word, at the end of the text.
public enum PickerTrigger: Sendable, Equatable {
    case slash(String)
    case at(String)
    case hash(String)
}

func pickerWord(in text: String) -> Substring {
    let start = text.lastIndex(where: { $0 == " " || $0.isNewline }).map { text.index(after: $0) } ?? text.startIndex
    return text[start...]
}

public func pickerTrigger(in text: String) -> PickerTrigger? {
    let word: Substring = pickerWord(in: text)
    guard let mark: Character = word.first else { return nil }
    // An account's token holds a second "@": the word stays open while it is typed.
    let typed: String = String(word.dropFirst())
    switch mark {
    case "/": return .slash(typed)
    case "@": return .at(typed)
    case "#": return .hash(typed)
    default: return nil
    }
}

/// The panel's sections for a trigger (§22): `/` Dot's commands then the skills; `@` agents and teams first, then
/// chats, then accounts; `#` the chat's files. A row shows when its name or token holds what was typed; empty sections
/// are left out; each section shows at most `limit` rows.
public func pickerSections(_ trigger: PickerTrigger, commands: [PickerItem], catalog: ComposerCatalog, limit: Int) -> [PickerSection] {
    let (typed, groups): (String, [(PickerKind, [PickerItem])]) =
        switch trigger {
        case .slash(let word): (word, [(.command, commands), (.skill, catalog.skills), (.prompt, catalog.prompts)])
        case .at(let word): (word, [(.agent, catalog.agents), (.team, catalog.teams), (.chat, catalog.chats), (.account, catalog.accounts)])
        case .hash(let word): (word, [(.file, catalog.files)])
        }
    return groups.compactMap { kind, items in
        let shown: [PickerItem] = items.filter { item in
            typed.isEmpty || item.name.localizedStandardContains(typed) || item.token.localizedStandardContains(typed)
        }
        return shown.isEmpty ? nil : PickerSection(kind: kind, items: Array(shown.prefix(limit)))
    }
}

/// What a message carries besides its words (`QueueMessageRequest`): the skills and accounts picked in the composer,
/// "plan first", and a choice for this message only (`once`, `ultrathink` or `ultracode`, item 251; `nil` for none,
/// and for a message an older app kept in the outbox).
public struct MessagePicks: Codable, Sendable, Equatable {
    public let skills: [String]
    public let accounts: [String]
    public let planFirst: Bool
    public let once: String?

    public init(skills: [String], accounts: [String], planFirst: Bool, once: String?) {
        self.skills = skills
        self.accounts = accounts
        self.planFirst = planFirst
        self.once = once
    }

    public static let none: MessagePicks = MessagePicks(skills: [], accounts: [], planFirst: false, once: nil)
}

/// The words of a message and what it picked: `/plan` as its first word asks for a plan first; a `/skill` or an
/// `@account` token of the catalog becomes a pick and leaves the words (the web shows them as chips), with the space or
/// line break after it, so that a token the panel put at the start of a line is a pick too. Other words stay as typed.
public func messagePicks(_ text: String, catalog: ComposerCatalog) -> (text: String, picks: MessagePicks) {
    // The words and the white space between them, each a part of its own, so that a line break stays where it was.
    var parts: [String] = text.matches(of: /\s+|\S+/).map { String($0.output) }
    var planFirst: Bool = false
    if let first = parts.firstIndex(where: { !$0.allSatisfy(\.isWhitespace) }), parts[first].lowercased() == ComposerWord.plan.token {
        planFirst = true
        let next: Int = first + 1
        parts.removeSubrange(first..<(next < parts.count && parts[next].allSatisfy(\.isWhitespace) ? next + 1 : next))
    }
    let skills: [String: String] = Dictionary(catalog.skills.map { ($0.token, $0.name) }, uniquingKeysWith: { first, _ in first })
    let accounts: [String: String] = Dictionary(catalog.accounts.map { ($0.token, $0.name) }, uniquingKeysWith: { first, _ in first })
    var pickedSkills: [String] = []
    var pickedAccounts: [String] = []
    var kept: [String] = []
    var dropSpace: Bool = false
    for part in parts {
        if part.allSatisfy(\.isWhitespace) {
            if !dropSpace { kept.append(part) }
            dropSpace = false
            continue
        }
        dropSpace = false
        if let skill: String = skills[part] {
            if !pickedSkills.contains(skill) { pickedSkills.append(skill) }
            dropSpace = true
            continue
        }
        if let account: String = accounts[part] {
            if !pickedAccounts.contains(account) { pickedAccounts.append(account) }
            dropSpace = true
            continue
        }
        kept.append(part)
    }
    let words: String = kept.joined().trimmingCharacters(in: .whitespacesAndNewlines)
    return (words, MessagePicks(skills: pickedSkills, accounts: pickedAccounts, planFirst: planFirst, once: nil))
}

/// The recognized words of the composer, in their picker order. The app supplies their local descriptions.
public enum ComposerWord: String, CaseIterable, Sendable {
    case btw, side, loop, plan, model, stop

    public var token: String { "/" + rawValue }
}

/// A command the composer does itself rather than send as words.
public enum ComposerCommand: Sendable, Equatable {
    /// `/btw` or `/side <question>`: a side question the run answers without seeing it.
    case aside(String)
    /// `/loop 30m <message>`: the message now and again on that rhythm.
    case loop(every: String, text: String)
    /// `/loop` without a rhythm or a message: the composer says how to write it.
    case loopHow
    case stop
    /// `/model`: the model and effort of the chat's next message.
    case model
    /// Words to send.
    case message
}

public func composerCommand(_ text: String) -> ComposerCommand {
    let trimmed: String = text.trimmingCharacters(in: .whitespacesAndNewlines)
    let lower: String = trimmed.lowercased()
    for prefix in [ComposerWord.btw.token, ComposerWord.side.token] where lower == prefix || lower.hasPrefix(prefix + " ") || lower.hasPrefix(prefix + "\n") {
        let question: String = String(trimmed.dropFirst(prefix.count)).trimmingCharacters(in: .whitespacesAndNewlines)
        return question.isEmpty ? .message : .aside(question)
    }
    let loop: String = ComposerWord.loop.token
    if lower == loop || lower.hasPrefix(loop + " ") {
        guard let match = trimmed.dropFirst(loop.count).firstMatch(of: /^\s+(\d+\s*[mhMH])\s+([\s\S]+)$/) else { return .loopHow }
        return .loop(every: String(match.1).replacingOccurrences(of: " ", with: "").lowercased(), text: String(match.2).trimmingCharacters(in: .whitespacesAndNewlines))
    }
    if lower == ComposerWord.stop.token { return .stop }
    if lower == ComposerWord.model.token { return .model }
    return .message
}
