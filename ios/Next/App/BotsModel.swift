import DotEngine
import Foundation

// The bots of the home (PLAN §27, items 1881-1884) on the app's one adapter: the list read from the Mac, and the
// owner's doings on a bot (make one and let it greet, rename, delete, share as a template, mark read).

enum ChatListItem: Identifiable {
    case bot(Bot)
    case group(GroupChat)

    var id: String {
        switch self {
        case .bot(let bot): bot.id
        case .group(let group): group.id
        }
    }
}

extension AppModel {
    /// Dot's record before `GET /api/agents` answered (its chats are drawn under it meanwhile).
    static let fallbackDot: AgentRecord = AgentRecord(
        id: dotAgentId, name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
        pausedAt: nil, refuses: nil)

    /// The home's bots, Dot first, from the agents and the chat list as they stand: built again only when one of those
    /// changed (item 2239). The inputs are read first in any case, so a screen that reads the bots is drawn again when
    /// they change.
    var bots: [Bot] { homeMemo.bots }

    /// The owner's group chats (item 2277): each team with the chats it leads, built with the bots and only when one
    /// of their inputs changed.
    var groups: [GroupChat] { homeMemo.groups }

    /// One order for Home and Settings › Agents, with their own row views; Home's leaves out the bots that exist only
    /// inside their team (item 2892).
    var chatList: [ChatListItem] { homeMemo.chatList }

    /// Every bot and group chat in that order, for Settings › Agents.
    var agentList: [ChatListItem] { homeMemo.agentList }

    /// The bots and the group chats as the agents, the teams and the chat list stand.
    private var homeMemo: BotsMemo {
        let agents: [AgentSummary] = agents
        let rows: [ThreadRow] = list.rows
        let pinned: [String] = pinnedBots
        let gone: Set<String> = goneChats
        let teams: [TeamSummary] = teams
        if let memo = botsMemo, memo.agents == agents, memo.rows == rows, memo.pinned == pinned, memo.gone == gone, memo.teams == teams { return memo }
        let bots: [Bot] = DotEngine.bots(
            agents: agents, rows: rows, pinned: pinned, fallbackDot: Self.fallbackDot, gone: gone, teams: Set(teams.map(\.record.id)))
        let groups: [GroupChat] = DotEngine.groupChats(teams: teams, rows: rows, gone: gone, pinned: pinned)
        let entries: [ChatListItem] = bots.map(ChatListItem.bot) + groups.map(ChatListItem.group)
        let byID: [String: ChatListItem] = Dictionary(entries.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        // The home's list leaves out a bot that exists only inside its team (item 2892, `listsAsRow`); Settings › Agents,
        // where the owner manages the bots, lists every one.
        let built: BotsMemo = BotsMemo(
            agents: agents, rows: rows, pinned: pinned, gone: gone, teams: teams, bots: bots, groups: groups,
            chatList: orderedChatIDs(bots: bots.filter { listsAsRow($0, pinned: pinned) }, groups: groups, pinned: pinned).compactMap { byID[$0] },
            agentList: orderedChatIDs(bots: bots, groups: groups, pinned: pinned).compactMap { byID[$0] })
        botsMemo = built
        return built
    }

    /// The bot a chat belongs to.
    func bot(of thread: String) -> Bot? {
        bots.first { bot in bot.chats.contains { $0.summary.id == thread } }
    }

    /// The group chat a chat belongs to (item 2277): the team that leads it; `nil` for a bot's chat.
    func group(of thread: String) -> GroupChat? {
        groups.first { group in group.chats.contains { $0.summary.id == thread } }
    }

    /// The route a chat pushed from outside the home opens by (item 3647): its owner resolved once, at the tap
    /// (`routedOwner`), so a later read never moves the open screen to another bot.
    func route(for thread: String, knownOwner: String?) -> BotRoute {
        BotRoute(
            bot: routedOwner(
                thread: thread, known: knownOwner, bots: Set(bots.map(\.id)), groups: Set(groups.map(\.id)),
                botOf: { bot(of: $0)?.id }, groupOf: { group(of: $0)?.id }),
            thread: thread, find: nil)
    }

    /// The chat a run opens (`resolveRun`), at its task's line when the run was a task's (item 4046).
    func route(to target: RunTarget) -> BotRoute {
        route(for: target.thread, knownOwner: target.agent).atTask(target.task)
    }

    /// The look of an agent. Dot's is known before the agents are read, from the last time they were (item 3698): a chat
    /// opened at a cold launch would else change Dot's shape and colour under the owner's eyes.
    func look(of id: String) -> AgentLook? {
        if let agent = agents.first(where: { $0.record.id == id }) { return agent.record.look }
        return id == dotAgentId && fixtureMac == nil ? DotLookStore.read(.standard) : nil
    }

    /// Reads Dot and the agents again; a failure keeps what was read and is said on the home (`agentsProblem`).
    func loadAgents() async {
        let read = await readPaired(.agents, { api throws(DaemonRequestError) in try await api.agents() })
        keepAgentsRead(read)
    }

    func keepAgentsRead(_ read: Loadable<[AgentSummary]>) {
        switch read {
        case .loaded(let records):
            agents = records
            // The next start draws them before the Mac has answered (item 4485).
            if let store: SyncStore = engine?.store { Task { await store.keep(agents: records) } }
            if fixtureMac == nil { DotLookStore.write(lookOf(dotAgentId, in: records), .standard) }
            agentsProblem = nil
            agentsReadForStart = .loaded
        case .failed(let failure):
            agentsProblem = failure
            agentsReadForStart = .failed
        case .loading: break  // The pairing changed while the read was in flight.
        }
    }

    var botsReadyForStart: Bool { agentsReadForStart != .waiting || !agents.isEmpty }

    /// The bots or the groups could not be read at the start and the Mac answers now: the chat that opened without them
    /// waits for its header.
    var missesBotsItCanRead: Bool { missesBots(list.freshness, agents: agentsReadForStart, teams: teamsReadForStart) }

    func readMissedBots() async {
        if agentsReadForStart == .failed { await loadAgents() }
        if teamsReadForStart == .failed { await loadTeams() }
    }

    var canConfirmLastChatOwner: Bool {
        agentsReadForStart == .loaded && teamsReadForStart == .loaded && agents.contains { $0.record.id == dotAgentId }
    }

    /// Reads the agents again after deletions: one read at a time, and one more after it when more were asked for
    /// meanwhile, so twenty chats deleted at once are not twenty reads (the review of item 1965).
    func rereadAgents() {
        if agentsReread.running {
            agentsReread.owed = true
            return
        }
        agentsReread = (true, false)
        Task {
            await loadAgents()
            let again: Bool = agentsReread.owed
            agentsReread = (false, false)
            if again { rereadAgents() }
        }
    }

    /// Makes a bot from the new bot's form (`AgentRequest.newBot`, or `drafted` for an import, item 2287; `nil` when its
    /// name was left empty), then starts its first meeting (item 993): it greets the owner in its role and asks one
    /// question. The new agent's record, or why it could not be made; a meeting that could not
    /// start leaves the agent made, and its chat says why (`welcomeProblems`).
    func createBot(_ request: AgentRequest?) async -> Result<AgentRecord, SettingsFailureBox> {
        guard let request else {
            return .failure(SettingsFailureBox(failure: .other(String(localized: "A bot needs a name.", comment: "New bot: the name was left empty"))))
        }
        let made: Result<AgentRecord, SettingsFailureBox> = await write { api throws(DaemonRequestError) in try await api.createAgent(request) }
        guard case .success(let record) = made else { return made }
        await welcome(record)
        await loadAgents()
        return .success(record)
    }

    /// Makes a bot from a template with the owner's answers to its questions, then starts its first meeting as
    /// `createBot` does; with `schedule`, adds the schedule the template suggests, switched off (item 464). A meeting or a
    /// schedule that could not be added leaves the bot made, and its chat says why (`welcomeProblems`).
    func createBot(from template: BotTemplate, answers: [String], schedule: Bool) async -> Result<AgentRecord, SettingsFailureBox> {
        let made: Result<AgentRecord, SettingsFailureBox> = await write { api throws(DaemonRequestError) in try await api.useBotTemplate(template.id, answers: answers) }
        guard case .success(let record) = made else { return made }
        await welcome(record)
        if schedule, !template.cron.isEmpty,
            case .failure(let box) = await write({ api throws(DaemonRequestError) in try await api.addSuggestedSchedule(template, bot: record) })
        {
            welcomeProblems[record.id] = .other(
                String(
                    localized: "Its schedule was not added: \(failureWords(box.failure))",
                    comment: "New bot from a template: the suggested schedule could not be added; the argument is why"))
        }
        await loadAgents()
        return .success(record)
    }

    /// Starts a new bot's first meeting (item 993) in the phone's language; a meeting that could not start is said in its
    /// chat (`welcomeProblems`).
    private func welcome(_ record: AgentRecord) async {
        let language: String = Self.ownerLanguage
        if case .failure(let box) = await write({ api throws(DaemonRequestError) in try await api.welcome(agent: record.id, language: language) }) {
            welcomeProblems[record.id] = box.failure
        }
    }

    /// Reads the owner's teams again, for the home's group chats; a failure keeps what was read and is said on the home
    /// (`agentsProblem`, whose Try again reads both).
    func loadTeams() async {
        let read = await readPaired(.teams, { api throws(DaemonRequestError) in try await api.teams() })
        keepTeamsRead(read)
    }

    func keepTeamsRead(_ read: Loadable<[TeamSummary]>) {
        switch read {
        case .loaded(let records):
            teams = records
            teamsAreKept = false
            if let store: SyncStore = engine?.store { Task { await store.keep(teams: records) } }
            teamsReadForStart = .loaded
        case .failed(let failure):
            agentsProblem = failure
            teamsReadForStart = .failed
        case .loading: break
        }
    }

    /// The language the owner reads, named in English for a model ("Turkish"): the phone's own.
    static var ownerLanguage: String {
        Locale(identifier: "en").localizedString(forLanguageCode: Locale.current.language.languageCode?.identifier ?? "en") ?? "English"
    }

    /// A new bot's instructions written by the Mac's bot instructions writer (item 2150) from its name and what it should
    /// do, for every action (a bot made here has them all); nothing is saved until the owner creates the bot.
    func writeInstructions(name: String, does: String) async -> Result<WrittenInstructions, SettingsFailureBox> {
        let request: InstructionsDraftRequest = InstructionsDraftRequest(
            name: name.trimmingCharacters(in: .whitespacesAndNewlines), role: "", brief: does.trimmingCharacters(in: .whitespacesAndNewlines), tools: nil,
            language: Self.ownerLanguage)
        return await write { api throws(DaemonRequestError) in try await api.writeInstructions(request) }
    }

    func renameBot(_ record: AgentRecord, to name: String) async -> SettingsFailure? {
        // A rename sends the whole record back, and the phone's own copy, which stands until the Mac has answered, is not whole.
        if record.isFace { await loadAgents() }
        guard let whole: AgentRecord = record.isFace ? agents.first(where: { $0.record.id == record.id })?.record : record,
            let request: AgentRequest = AgentRequest.renamed(whole, to: name)
        else { return agentsProblem ?? .unreachable }
        switch await write({ api throws(DaemonRequestError) in try await api.updateAgent(record.id, request) }) {
        case .success:
            await loadAgents()
            return nil
        case .failure(let box): return box.failure
        }
    }

    /// Hides the bot from the lists, or brings it back (item 2465): a flag on the Mac, the same on every device; its
    /// schedules, watchers and runs go on. Why not, when the Mac refused.
    func hideBot(_ id: String, hidden: Bool) async -> SettingsFailure? {
        let result: Result<AgentRecord, SettingsFailureBox> = await write { api throws(DaemonRequestError) in
            if hidden { return try await api.hideAgent(id) }
            return try await api.unhideAgent(id)
        }
        switch result {
        case .success:
            await loadAgents()
            return nil
        case .failure(let box): return box.failure
        }
    }

    /// Hides the group chat from the lists, or brings it back (item 2882): a flag on the team on the Mac, the same on every
    /// device; its chats and runs go on. Why not, when the Mac refused.
    func hideGroup(_ id: String, hidden: Bool) async -> SettingsFailure? {
        let result: Result<TeamRecordView, SettingsFailureBox> = await write { api throws(DaemonRequestError) in
            if hidden { return try await api.hideTeam(id) }
            return try await api.unhideTeam(id)
        }
        switch result {
        case .success:
            await loadTeams()
            return nil
        case .failure(let box): return box.failure
        }
    }

    /// Starts fresh with the bot `id` (item 2609; Dot's id for Dot): the Mac's pointer to its main chat names none, and
    /// nothing is deleted; the agents are read again, so the bot opens on an empty chat. Why not, when the Mac refused.
    func startFresh(_ id: String) async -> SettingsFailure? {
        await freshStart("bot:\(id)") {
            switch await self.write({ api throws(DaemonRequestError) in try await api.startFresh(id) }) {
            case .success:
                await self.loadAgents()
                return nil
            case .failure(let box): return box.failure
            }
        }
    }

    /// Starts fresh with the team `id` (item 2650), as with a bot: the Mac's pointer to its main chat names none, and
    /// nothing is deleted; the teams are read again, so the group chat opens on an empty chat. Why not, when the Mac
    /// refused.
    func startFreshTeam(_ id: String) async -> SettingsFailure? {
        await freshStart("team:\(id)") {
            switch await self.write({ api throws(DaemonRequestError) in try await api.startFreshTeam(id) }) {
            case .success:
                await self.loadTeams()
                return nil
            case .failure(let box): return box.failure
            }
        }
    }

    /// One Start fresh at a time for a bot or a team (item 4009), held here and not in each screen: its offer
    /// stays on screen while a press is on its way, and the same bot's chat and profile (a team's group chat
    /// and its profile) can both be open. A press while one is on its way waits on that press and takes its
    /// answer, so no screen shows the empty chat before the Mac has said, or a refusal the Mac never gave it.
    func freshStart(_ key: String, _ press: @escaping @MainActor () async -> SettingsFailure?) async -> SettingsFailure? {
        if let running = freshStarts[key] { return await running.task.value }
        let turn: UUID = UUID()
        let task: Task<SettingsFailure?, Never> = Task { () -> SettingsFailure? in
            let failure: SettingsFailure? = await press()
            if freshStarts[key]?.turn == turn { freshStarts[key] = nil }
            return failure
        }
        freshStarts[key] = (turn, task)
        return await task.value
    }

    /// The chats whose Hide or Unhide is on its way to the Mac (item 2465): the lists show it at once.
    var hidesOnTheirWay: [String: Bool] { hidesUnderWay(outbox) }

    func deleteBot(_ id: String, revision: String) async -> SettingsFailure? {
        switch await write({ api throws(DaemonRequestError) in try await api.deleteAgent(id, revision: revision) }) {
        case .success:
            pinnedBots.removeAll { $0 == id }
            mutedBots.remove(id)
            await loadAgents()
            await loadTeams()
            return nil
        case .failure(let box): return box.failure
        }
    }

    /// The agent as a file to share (`<name>.dot-agent.json` in the temporary folder), or why not.
    func exportBot(_ record: AgentRecord) async -> Result<URL, SettingsFailureBox> {
        switch await write({ api throws(DaemonRequestError) in try await api.exportAgent(record.id) }) {
        case .success(let data):
            let safe: String = record.name.components(separatedBy: CharacterSet.alphanumerics.inverted).filter { !$0.isEmpty }.joined(separator: "-")
            let file: URL = FileManager.default.temporaryDirectory.appending(path: "\(safe.isEmpty ? "agent" : safe).dot-agent.json")
            do {
                try data.write(to: file, options: .atomic)
            } catch {
                return .failure(SettingsFailureBox(failure: .other(String(describing: error))))
            }
            return .success(file)
        case .failure(let box): return .failure(box)
        }
    }

    /// Marks every unread chat of a bot seen; the first refusal, or `nil` when every chat was marked.
    func markRead(_ bot: Bot) async -> SettingsFailure? {
        if let failure = await markSeen(threadsToMarkRead(bot.chats, group: false)) { return failure }
        // A home chat outside the list's window is the agents list's copy: read it again so its dot goes.
        await loadAgents()
        return nil
    }

    /// Marks every unread chat of a group chat seen (item 2326); the first refusal, or `nil` when every chat was marked.
    func markRead(_ group: GroupChat) async -> SettingsFailure? {
        if let failure = await markSeen(threadsToMarkRead(group.chats, group: true)) { return failure }
        // A group home outside the list's window comes from the teams response, not the live list.
        if let home = group.team.home, home.hasUnread, !list.rows.contains(where: { $0.summary.id == home.id }) {
            await loadTeams()
        }
        return nil
    }

    /// Marks the selected parents and tasks seen, one by one; the first refusal stops it.
    private func markSeen(_ threads: [String]) async -> SettingsFailure? {
        for id in threads {
            if case .failure(let box) = await write({ api throws(DaemonRequestError) in try await api.markSeen(thread: id) }) {
                return box.failure
            }
        }
        return nil
    }

    /// Removes a team (item 2326): its bots stay the owner's, and its chats stay, as Dot's.
    func deleteTeam(_ id: String) async -> SettingsFailure? {
        switch await write({ api throws(DaemonRequestError) in try await api.deleteTeam(id) }) {
        case .success:
            pinnedBots.removeAll { $0 == id }
            mutedBots.remove(id)
            await loadTeams()
            // A bot it leaves in no team has a row of its own again (item 4201).
            await loadAgents()
            return nil
        case .failure(let box): return box.failure
        }
    }

    func togglePin(_ id: String) {
        if pinnedBots.contains(id) { pinnedBots.removeAll { $0 == id } } else { pinnedBots.append(id) }
    }

    func toggleMute(_ id: String) {
        if mutedBots.contains(id) { mutedBots.remove(id) } else { mutedBots.insert(id) }
    }

    /// What the chats say that holds the words (the Mac's index), or why it could not be asked.
    func searchChats(_ query: String) async -> Loadable<[ChatHit]> {
        await read { api throws(DaemonRequestError) in try await api.searchChats(query, limit: 20) }
    }

    /// The files of the chats whose name holds the words (what the owner attached, what the runs wrote), or why it
    /// could not be asked.
    func searchFiles(_ query: String) async -> Loadable<[FileHit]> {
        await read { api throws(DaemonRequestError) in try await api.searchFiles(query, limit: 30) }
    }
}

/// What a bot does, as its profile and the home say it: Dot's built-in role (the daemon's own English default,
/// `store/models.py`) in the app's language, any other role as its owner wrote it (item 1966).
func shownRole(_ record: AgentRecord) -> String {
    record.id == dotAgentId && record.role == "Your assistant"
        ? String(localized: "Your assistant", comment: "Dot's built-in role, under its name on its profile")
        : record.role
}

/// Dot's look as the Mac last said it, for the moments before the agents are read. It goes with the pairing.
enum DotLookStore {
    private static let key: String = "dotLook"

    static func read(_ defaults: UserDefaults) -> AgentLook? {
        guard let kept = defaults.dictionary(forKey: key) as? [String: String],
              let shape = kept["shape"], let expression = kept["expression"], let colour = kept["colour"] else { return nil }
        return AgentLook(shape: shape, expression: expression, colour: colour)
    }

    static func write(_ look: AgentLook?, _ defaults: UserDefaults) {
        guard let look else { return defaults.removeObject(forKey: key) }
        guard read(defaults) != look else { return }
        defaults.set(["shape": look.shape, "expression": look.expression, "colour": look.colour], forKey: key)
    }
}
