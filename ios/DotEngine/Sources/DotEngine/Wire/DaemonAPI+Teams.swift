import Foundation

// The owner's teams (item 610, `routes_teams.py`) as group chats, and the bots and teams to start from (items 315 and 504,
// `routes_agents.py`), for the phone's "+" (PLAN §27: New bot, New group chat). Editing and removing a team stay on the
// Mac (PLAN §26).

/// A team as `POST /api/teams` and a team's page give it (`TeamRecord`): its name, what it is for and its bots' ids.
public struct TeamRecordView: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let purpose: String
    public let agents: [String]
}

/// `GET /api/teams/{id}`: the team, its bots as they are now, its chats, the newest activity first, and its main chat
/// (item 2650; `nil` when it has none, and from a Mac before item 2650).
public struct TeamDetail: Codable, Sendable, Hashable {
    public let record: TeamRecordView
    public let members: [AgentRecord]
    public let chats: [ThreadSummary]
    public let home: ThreadSummary?
    /// The ids of all the team's chats (item 4201); `nil` from a Mac before it.
    public let chatIds: [String]?

    enum CodingKeys: String, CodingKey {
        case record, members, chats, home
        case chatIds = "chat_ids"
    }

    /// The chats the team's Routines and Activity are counted over: all the Mac names, however old. A Mac before it
    /// names only the newest, the ones it lists. Pure.
    public var everyChatId: Set<String> { Set(chatIds ?? chats.map(\.id)) }
}

/// What `POST /api/teams/{id}/fresh` did (item 2650, `TeamFreshChat`): the team has no main chat now, and the chat it left
/// (`nil` when it had none) stays as it was.
public struct TeamFreshChat: Codable, Sendable, Hashable {
    public let teamId: String
    public let left: String?

    enum CodingKeys: String, CodingKey {
        case left
        case teamId = "team_id"
    }
}

extension DaemonAPI {
    /// Hides the team from the lists (`POST /api/teams/{id}/hide`, item 2882): its chats, runs and asks go on.
    public func hideTeam(_ id: String) async throws(DaemonRequestError) -> TeamRecordView {
        try await send("POST", "/api/teams/\(id)/hide", body: nil)
    }

    /// Brings a hidden team back into the lists (`POST /api/teams/{id}/unhide`).
    public func unhideTeam(_ id: String) async throws(DaemonRequestError) -> TeamRecordView {
        try await send("POST", "/api/teams/\(id)/unhide", body: nil)
    }
}

/// The body of `POST /api/teams` (`TeamRequest`); `TeamEdit.checked` makes one the daemon takes.
public struct TeamEdit: Codable, Sendable, Hashable {
    public let name: String
    public let purpose: String
    public let agents: [String]

    /// A team the daemon takes, or `nil`: a name of 1 to 60 code points once trimmed (as Python counts them), a purpose of
    /// at most 500, and 1 to 50 bots, each once (`TeamRequest`'s limits), in the order given.
    public static func checked(name: String, purpose: String, agents: [String]) -> TeamEdit? {
        let title: String = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let does: String = purpose.trimmingCharacters(in: .whitespacesAndNewlines)
        let unique: [String] = agents.reduce(into: [String]()) { kept, id in if !kept.contains(id) { kept.append(id) } }
        guard !title.isEmpty, title.unicodeScalars.count <= 60, does.unicodeScalars.count <= 500, (1...50).contains(unique.count) else { return nil }
        return TeamEdit(name: title, purpose: does, agents: unique)
    }
}

/// A bot to start from (`GET /api/agent-templates`, `AgentTemplate`): what its card shows, the questions its Use asks
/// first (three at most), and the schedule it suggests (`schedule` in words, `cron` and `task` as one is made; all
/// three empty for one that runs when asked). One of the catalogue (`GET /api/agent-templates/catalogue`, item 2286)
/// has its `category` and its `source` too, and its bot is made with its `tools` alone; one of Dot's own has neither,
/// and its bot gets every action.
public struct BotTemplate: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let role: String
    public let look: AgentLook
    public let needs: String
    public let schedule: String
    public let cron: String
    public let task: String
    public let questions: [String]
    public let tools: [String]
    public let category: String?
    public let source: TemplateSourceView?

    /// The template with what its page shows in the phone's language, by `words`. Its name stays, as its bot is called
    /// that, and so does the `task` its schedule runs.
    public func said(in words: (String) -> String) -> BotTemplate {
        BotTemplate(
            id: id, name: name, role: words(role), look: look, needs: words(needs), schedule: words(schedule), cron: cron, task: task,
            questions: questions.map(words), tools: tools, category: category, source: source)
    }
}

/// Where a catalogue template's words come from (`TemplateSource`): the collection, its repository, the file at a
/// pinned commit, its author and licence, and the file's address.
public struct TemplateSourceView: Codable, Sendable, Hashable {
    public let collection: String
    public let repo: String
    public let path: String
    public let commit: String
    public let author: String
    public let licence: String
    public let url: String
}

/// The gallery's templates (item 2286): Dot's own, then the catalogue's.
public struct TemplateShelf: Sendable, Hashable {
    public let own: [BotTemplate]
    public let catalogue: [BotTemplate]

    public init(own: [BotTemplate], catalogue: [BotTemplate]) {
        self.own = own
        self.catalogue = catalogue
    }
}

/// A group of the gallery: Dot's own (`category` `nil`) or a category of the catalogue, with the templates it shows.
public struct TemplateGroup: Sendable, Hashable, Identifiable {
    public let category: String?
    public let templates: [BotTemplate]
    public var id: String { category ?? "" }
}

/// The catalogue's categories in the gallery's order (`template_profile.CATEGORIES`).
public let templateCategories: [String] = [
    "productivity", "sales", "marketing", "support", "operations", "product", "engineering", "research", "personal",
]

/// The gallery's groups for `query` (the web's search of the ready-made bots): Dot's own first, then each category of
/// the catalogue in its order, each with the templates whose name, role, category (in the words `label` gives it) or
/// source holds the query, without regard to case; a group with none is left out, and an empty query keeps every one.
public func templateGroups(_ shelf: TemplateShelf, query: String, label: (String) -> String, own: String) -> [TemplateGroup] {
    let wanted: String = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    func matches(_ template: BotTemplate) -> Bool {
        if wanted.isEmpty { return true }
        let from: String = template.source.map { "\($0.collection) \($0.author)" } ?? own
        let words: String = "\(template.name) \(template.role) \(template.category.map(label) ?? "") \(from)".lowercased()
        return words.contains(wanted)
    }
    let mine: [BotTemplate] = shelf.own.filter(matches)
    let theirs: [TemplateGroup] = templateCategories.compactMap { category in
        let shown: [BotTemplate] = shelf.catalogue.filter { $0.category == category && matches($0) }
        return shown.isEmpty ? nil : TemplateGroup(category: category, templates: shown)
    }
    return (mine.isEmpty ? [] : [TemplateGroup(category: nil, templates: mine)]) + theirs
}

/// A ready-made bot recommended for the owner's need (item 2688, `POST /api/agent-templates/match`'s `picks`): its
/// template's id and, in a sentence, why it fits.
public struct TemplatePick: Codable, Sendable, Hashable {
    public let id: String
    public let why: String
}

/// What Dot's fast model answered a sentence with (item 2688; the web's `TemplateMatch`): the ready-made bots that fit,
/// best first (empty when none does), and a one-job bot for just that, its proposed `name` and the `questions` it asks
/// first (three at most); `model` answered, with prompt `promptVersion`. Nothing is made by it.
public struct TemplateMatch: Codable, Sendable, Hashable {
    public let picks: [TemplatePick]
    public let name: String
    public let questions: [String]
    public let model: String
    public let promptVersion: Int

    enum CodingKeys: String, CodingKey {
        case picks, name, questions, model
        case promptVersion = "prompt_version"
    }
}

/// A match's pick over the shelf's own row (item 2688): the template it names, already loaded, and its line on why, for
/// the gallery to draw.
public struct PickedTemplate: Sendable, Hashable, Identifiable {
    public let template: BotTemplate
    public let why: String
    public var id: String { template.id }
}

/// The match's picks over the shelf already loaded (item 2688): each pick's template with its line on why, in the
/// model's order (best first); a pick whose id the shelf does not hold is left out, as the web leaves it out (the Mac's
/// gallery may have changed under the answer).
public func pickedTemplates(_ match: TemplateMatch, shelf: TemplateShelf) -> [PickedTemplate] {
    var byId: [String: BotTemplate] = [:]
    for template in shelf.own + shelf.catalogue where byId[template.id] == nil { byId[template.id] = template }
    return match.picks.compactMap { pick in byId[pick.id].map { PickedTemplate(template: $0, why: pick.why) } }
}

/// What a one-job bot should do, as the new bot's form takes it (item 2688; the web's `oneJobBrief`): the owner's
/// sentence, then each question they answered with its answer on the line under it, a question left blank left out.
public func oneJobBrief(need: String, questions: [String], answers: [String]) -> String {
    let answered: [String] = questions.enumerated().compactMap { index, question in
        let answer: String = (answers.indices.contains(index) ? answers[index] : "").trimmingCharacters(in: .whitespacesAndNewlines)
        return answer.isEmpty ? nil : "\(question)\n\(answer)"
    }
    return ([need.trimmingCharacters(in: .whitespacesAndNewlines)] + answered).joined(separator: "\n\n")
}

/// A team to start from (`GET /api/agent-teams`, `AgentTeam`): `members` names its bots' templates.
public struct TeamTemplate: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let purpose: String
    public let members: [String]
}

/// `POST /api/agent-teams/{id}/use` (`TeamUse`): the team made, or found and completed with the bots it lacked.
public struct TeamUse: Codable, Sendable, Hashable {
    public let team: TeamRecordView
    public let made: [AgentRecord]
}

/// What the owner answered a template's questions, as `POST /api/agent-templates/{id}/use` takes them: the answers
/// trimmed, in order, or `nil` (no body) when every one was left empty.
public func templateAnswers(_ answers: [String]) -> [String]? {
    let trimmed: [String] = answers.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
    return trimmed.contains { !$0.isEmpty } ? trimmed : nil
}

private struct TemplateUseBody: Encodable { let answers: [String] }

/// The sentence the owner wrote of what they need a bot for, and the language they read it in (item 2688).
private struct TemplateMatchBody: Encodable {
    let need: String
    let language: String
}

/// What an import reads (item 2287): pasted text, or the address of a file; the other is empty.
private struct TemplateImportBody: Encodable {
    let text: String
    let url: String
}

/// The schedule a template suggests, added switched off (item 464), so the owner reads its goal before it runs.
private struct SuggestedSchedule: Encodable {
    let name: String
    let goal: String
    let cron: String
    let agentId: String
    let enabled: Bool

    enum CodingKeys: String, CodingKey {
        case name, goal, cron, enabled
        case agentId = "agent_id"
    }
}

extension DaemonAPI {
    /// Starts fresh with a team (`POST /api/teams/{id}/fresh`, item 2650), as with a bot: its main chat's pointer names no
    /// chat, and nothing is deleted. The group chat opens on an empty chat, whose first message starts its new main chat.
    public func startFreshTeam(_ id: String) async throws(DaemonRequestError) -> TeamFreshChat {
        try await send("POST", "/api/teams/\(id)/fresh", body: nil)
    }

    /// A team's page (`GET /api/teams/{id}`).
    public func team(_ id: String) async throws(DaemonRequestError) -> TeamDetail {
        try await get("/api/teams/\(id)", query: [])
    }

    /// Makes a team of the owner's bots (`POST /api/teams`).
    public func createTeam(_ edit: TeamEdit) async throws(DaemonRequestError) -> TeamRecordView {
        try await send("POST", "/api/teams", body: Self.json(edit))
    }

    /// Renames a team, says again what it is for and names its bots anew, in their order (`PUT /api/teams/{id}`, item
    /// 2289); its chats stay with it, and a bot it no longer names stays the owner's.
    public func updateTeam(_ id: String, _ edit: TeamEdit) async throws(DaemonRequestError) -> TeamRecordView {
        try await send("PUT", "/api/teams/\(id)", body: Self.json(edit))
    }

    /// Removes a team and nothing else (`DELETE /api/teams/{id}`, item 2326): its bots stay the owner's, and its chats
    /// stay, as Dot's.
    public func deleteTeam(_ id: String) async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/teams/\(id)", body: nil)
    }

    /// The bots to start from, in the gallery's order.
    public func botTemplates() async throws(DaemonRequestError) -> [BotTemplate] {
        try await get("/api/agent-templates", query: [])
    }

    /// The catalogue's bots to start from (item 2286), in the gallery's order.
    public func templateCatalogue() async throws(DaemonRequestError) -> [BotTemplate] {
        try await get("/api/agent-templates/catalogue", query: [])
    }

    /// The ready-made bots that fit what the owner needs, each with a line on why, and a one-job bot for just that
    /// (item 2688, `POST /api/agent-templates/match`): one call of Dot's fast model, the answer in `language` (its name
    /// in English, as the welcome and the instructions writer send it). Nothing is made.
    public func matchTemplates(need: String, language: String) async throws(DaemonRequestError) -> TemplateMatch {
        try await send("POST", "/api/agent-templates/match", body: Self.json(TemplateMatchBody(need: need, language: language)))
    }

    /// A draft of a bot from a profile's text or the address of its file (item 2287); nothing is made.
    public func importTemplate(text: String, url: String) async throws(DaemonRequestError) -> BotDraft {
        try await send("POST", "/api/agent-templates/import", body: Self.json(TemplateImportBody(text: text, url: url)))
    }

    /// A bot made from a template, with the owner's answers to its questions in its instructions.
    public func useBotTemplate(_ id: String, answers: [String]) async throws(DaemonRequestError) -> AgentRecord {
        try await send("POST", "/api/agent-templates/\(id)/use", body: templateAnswers(answers).map { Self.json(TemplateUseBody(answers: $0)) })
    }

    /// The teams to start from, in the gallery's order.
    public func teamTemplates() async throws(DaemonRequestError) -> [TeamTemplate] {
        try await get("/api/agent-teams", query: [])
    }

    /// A ready team's bots, made where the owner lacks them, and the owner's team of them.
    public func useTeamTemplate(_ id: String) async throws(DaemonRequestError) -> TeamUse {
        try await send("POST", "/api/agent-teams/\(id)/use", body: nil)
    }

    /// Adds the schedule `template` suggests for `bot`, switched off.
    public func addSuggestedSchedule(_ template: BotTemplate, bot: AgentRecord) async throws(DaemonRequestError) -> ScheduleView {
        let body: SuggestedSchedule = SuggestedSchedule(name: bot.name, goal: template.task, cron: template.cron, agentId: bot.id, enabled: false)
        return try await send("POST", "/api/schedules", body: Self.json(body))
    }
}

/// One message in the Mac's daily list of handoffs. The receiving run is its identity, not either agent.
public struct TeamHandoff: Decodable, Sendable, Identifiable {
    public let runId: String
    public let parentRunId: String
    public let fromId: String
    public let fromName: String
    public let toId: String
    public let toName: String
    public let message: String
    public let reply: String?
    public let status: String
    public let ts: Double
    public let finishedAt: Double?
    public var id: String { runId }

    enum CodingKeys: String, CodingKey {
        case runId = "run_id"
        case parentRunId = "parent_run_id"
        case fromId = "from_id"
        case fromName = "from_name"
        case toId = "to_id"
        case toName = "to_name"
        case message
        case reply
        case status
        case ts
        case finishedAt = "finished_at"
    }
}

private struct TeamHandoffsView: Decodable {
    let messages: [TeamHandoff]
}

extension DaemonAPI {
    /// Today's handoffs in the Mac's order (oldest first), through the paired read only.
    public func teamHandoffs() async throws(DaemonRequestError) -> [TeamHandoff] {
        let view: TeamHandoffsView = try await get("/api/team", query: [])
        return view.messages
    }
}
