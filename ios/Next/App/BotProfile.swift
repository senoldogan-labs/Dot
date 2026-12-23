import DotEngine
import SwiftUI

// A bot's profile (PLAN §27, items 1884 and 2289): the one profile layout (`ProfileLayout`, as a group chat's) with the
// bot's face, name and role; its chats; its notices; its library and computer; under Advanced its routines, manager
// review and activity; below it an agent's approvals, reasoning effort, actions and instructions; its notifications. Dot's
// profile also holds the Mac (This Mac). No recent chats, model, connected apps or skills stand here (item 3505): a run
// takes the model chosen in the chat's composer, else Dot's main one. Every place that opens a bot's profile opens this
// one (item 3647): the chat's header here, and the lists through `PushedBotProfile`.

/// What a bot's profile holds that not every bot has, from the bot alone: never from where it was opened (item 3647).
struct BotProfileRows: Equatable {
    /// Chat with the bot: its main chat, else, for an agent that has no chat at all, its first meeting. Not after Start
    /// fresh, which leaves a bot with chats and no main one: the Mac greets nobody twice.
    let chat: Bool
    /// Approvals, reasoning effort, actions and instructions: an agent's. The Mac changes none of them for Dot.
    let agentSettings: Bool

    init(_ bot: Bot) {
        chat = bot.main != .none || (!bot.isDot && bot.chats.isEmpty)
        agentSettings = !bot.isDot
    }
}

/// A bot's profile pushed from a list, not from its chat (Settings › Agents, a new bot, a team's Bots; item 3647): the
/// one profile, whose chats open over it under the bot's header.
struct PushedBotProfile: View {
    let botId: String
    let clearPushes: Bool
    @Environment(AppModel.self) private var model: AppModel
    @State private var chat: BotRoute?

    var body: some View {
        BotProfile(botId: botId, open: { chat = model.route(for: $0, knownOwner: botId) }, startedFresh: {}, clearPushes: clearPushes)
            // Not under a group chat's header: what is opened from here is the bot's.
            .environment(\.botChat, nil)
            .navigationDestination(item: $chat) { route in PushedBotChat(route: route) { chat = nil } }
    }
}

/// The line under a bot's name on its profile: its role. Dot has none: the owner knows who Dot is (issue 2980).
func profileLine(_ bot: Bot) -> String? {
    if bot.isDot { return nil }
    return bot.record.role.isEmpty ? String(localized: "No role yet", comment: "Agents: an agent with no role") : bot.record.role
}

struct BotProfile: View {
    let botId: String
    /// Opens a chat of the bot in its chat screen (and closes the profile).
    let open: (String) -> Void
    /// Start fresh left the bot's main chat (item 2609): its chat screen shows the empty chat.
    let startedFresh: () -> Void
    var clearPushes: Bool = true
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    /// The bot's header, handed on to the pages pushed from here (a destination does not inherit it).
    @Environment(\.botChat) private var botChat: BotChat?
    @State private var schedules: Loadable<[ScheduleView]> = .loading
    @State private var scheduleReads = PageReads()
    @State private var editing: Bool = false
    @State private var pausing: Bool = false
    /// The manager review's settings (item 2068), for its row's detail; `nil` until read or when the read failed.
    @State private var review: TeamReviewView?
    @State private var reviewReads = PageReads()
    @State private var problem: SettingsFailure?
    /// Whether a Start fresh is on its way (item 4007): its offer stays on screen, and a second press does nothing.
    @State private var startingFresh: Bool = false
    /// An agent's saved record, for its settings' rows; `nil` until read, for Dot, and when the read failed.
    @State private var record: AgentRecordView?
    @State private var recordReads = PageReads()
    @State private var recordProblem: SettingsFailure?
    @State private var saving: Bool = false
    @State private var opening: Bool = false
    /// Dot's mascot session for its profile (item 3067); other bots keep their faces.
    @State private var mascot: MascotSession = MascotSession()
    @AppStorage(PrefKey.showMascot) private var showsMascot: Bool = true

    private var bot: Bot? { model.bots.first { $0.id == botId } }

    var body: some View {
        SettingsScroll(title: "") {
            if let bot {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                if let recordProblem { FailureBanner(failure: recordProblem, retry: { Task { await loadRecord() } }) }
                ProfileLayout(
                    name: bot.record.name, line: profileLine(bot), edit: bot.isDot ? nil : { editing = true },
                    chats: bot.chats.map(\.summary),
                    configureTitle: String(localized: "Advanced", comment: "Bot profile: technical settings"),
                    muteKey: bot.id,
                    notificationsFooter: String(
                        localized: "Count this bot's unread chats and what waits for you on the home. Push alerts follow Settings › Notifications.",
                        comment: "Bot profile: what the Notifications switch does"),
                    // Start fresh while the Mac has it and there is a chat to leave: a Mac from before it offers New chat in
                    // the chat's menu instead (issue 1861).
                    start: .startFresh(bot.canStartFresh && bot.opens != nil ? { startFresh(bot) } : nil),
                    botStatus: BotProfileStatus(connected: model.transport == .up, state: botState(bot)),
                    gallery: (bot.opens ?? bot.latest).map { ProfileGallery(thread: $0.summary.id, open: open) },
                    openChat: BotProfileRows(bot).chat
                        ? ProfileChatRow(
                            title: String(localized: "Chat with \(bot.record.name)", comment: "Agents: opens a chat with the agent; the argument is its name"),
                            busy: opening, open: { openChat(bot) })
                        : nil,
                    face: {
                        if bot.isDot && showsMascot {
                            DotMascot(
                                session: mascot, feed: MascotFeed(connected: model.transport == .up),
                                size: profileFaceSize)
                        } else {
                            LivingBotFace(id: bot.id, look: bot.record.look, size: profileFaceSize, alive: botState(bot).isLive)
                        }
                    },
                    notices: { notices(bot) },
                    configure: { configure(bot) },
                    chatsList: { BotChatsPage(scope: .botChats(bot: bot.id, agent: bot.isDot ? nil : bot.id), open: open).environment(\.botChat, botChat) },
                    more: { more(bot) })
            }
        }
        .pushedPageChrome(clearPushes)
        .navigationDestination(for: SettingsPage.self) { page in
            SettingsDestination(page: page, start: SettingsStart(path: [], query: "", editsFirstSchedule: false, connectApps: .closed))
                .pushedPageChrome(clearPushes)
        }
        .toolbar {
            if let bot, !bot.isDot {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        if bot.record.pausedAt == nil {
                            Button { setPaused(bot, true) } label: { AppMenuLabel(String(localized: "Pause bot", comment: "Bot profile menu: its routines stop starting by themselves"), systemImage: "pause.circle") }
                                .accessibilityIdentifier("profile.pause")
                        } else {
                            Button { setPaused(bot, false) } label: { AppMenuLabel(String(localized: "Resume bot", comment: "Bot profile menu: its routines start again"), systemImage: "play.circle") }
                                .accessibilityIdentifier("profile.resume")
                        }
                    } label: {
                        Image(systemName: "ellipsis")
                    }
                    .disabled(pausing)
                    .accessibilityLabel(String(localized: "More", comment: "VoiceOver: the ⋯ menu of a bot's chat"))
                    .accessibilityIdentifier("profile.menu")
                }
            }
        }
        .task { await loadSchedules() }
        // Read again on each return: the review's page changes its detail, the edit and actions pages the saved record.
        .onAppear {
            Task { await loadReview() }
            Task { await loadRecord() }
        }
        .pullsToRefresh {
            problem = nil
            await model.loadAgents()
            await loadSchedules()
            await loadReview()
            await loadRecord()
        }
        .navigationDestination(isPresented: $editing) { BotEditPage(botId: botId).pushedPageChrome(clearPushes) }
    }

    /// Start fresh with the bot (item 2609): its main chat stays among its chats, and its screen shows an empty chat.
    private func startFresh(_ bot: Bot) {
        guard !startingFresh else { return }
        startingFresh = true
        Task {
            defer { startingFresh = false }
            problem = await model.startFresh(bot.id)
            if problem == nil { startedFresh() }
        }
    }

    // MARK: Parts

    @ViewBuilder private func notices(_ bot: Bot) -> some View {
        if bot.record.pausedAt != nil {
            Notice(tone: .warn, message: String(localized: "Paused: its routines start nothing by themselves.", comment: "Bot profile: a paused bot"), dismiss: nil)
                .accessibilityIdentifier("profile.paused")
        }
        if bot.overloaded {
            Notice(
                tone: .info,
                message: String(localized: "Overloaded: \(overloadWords(bot.load))", comment: "Bot profile: a bot that carries too much; the argument is why"),
                dismiss: nil
            )
            .accessibilityIdentifier("profile.overloaded")
        }
    }

    @ViewBuilder private func configure(_ bot: Bot) -> some View {
        NavigationRow(
            systemImage: "clock", title: String(localized: "Routines", comment: "Bot profile: the bot's scheduled tasks"), description: nil,
            detail: routinesWords(bot)
        ) { SchedulesPage(editsFirst: false, scope: bot.isDot ? .dot : .agent(bot.id)) }
        .accessibilityIdentifier("profile.routines")
        NavigationRow(
            systemImage: "person.3", title: String(localized: "Manager review", comment: "Bot profile: the manager's review of the team"), description: nil,
            detail: review.map { reviewRowWords($0, botId: bot.id, names: Dictionary(model.bots.map { ($0.id, $0.record.name) }, uniquingKeysWith: { first, _ in first })) }
        ) { TeamReviewPage(botId: bot.id) }
        .accessibilityIdentifier("profile.review")
        NavigationRow(
            systemImage: "clock.arrow.circlepath", title: String(localized: "Activity", comment: "Bot profile: what Dot did while the owner was away"),
            description: bot.isDot ? nil : String(localized: "What \(bot.record.name) did", comment: "Bot profile: the Activity row of an agent; the argument is its name"),
            detail: nil
        ) { ActivityScreen(scope: bot.isDot ? .all : .agent(bot.id)) }
        .accessibilityIdentifier("profile.activity")
    }

    @ViewBuilder private func more(_ bot: Bot) -> some View {
        // A card of its own: these rows have no icons, and beside the ones above that have they would stand out of line.
        if BotProfileRows(bot).agentSettings, let record {
            GroupedSection(header: nil, footer: nil) {
                BotSettingsRows(record: record, saving: saving, saved: { Task { await loadRecord() } }) { approvals, effort in
                    change(record, approvals: approvals, effort: effort)
                }
            }
        }
        if bot.isDot {
            GroupedSection(header: String(localized: "Your Mac", comment: "Dot's profile: the section of the Mac"), footer: nil) {
                NavigationRow(
                    systemImage: "desktopcomputer", title: String(localized: "This Mac", comment: "Settings row: the paired Mac"), description: nil,
                    detail: transportWord(model.transport)
                ) { MacPage() }
            }
        }
    }

    /// "2 on": how many of the bot's routines are switched on.
    private func routinesWords(_ bot: Bot) -> String? {
        guard let all = schedules.value else { return nil }
        let own: [ScheduleView] = all.filter { ($0.agent?.id ?? dotAgentId) == bot.id }
        return routinesOnWords(own)
    }

    // MARK: Reads and writes

    private func loadRecord() async {
        guard botId != dotAgentId else { return }
        guard let answer: Loadable<AgentDetailView> = await $recordReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.agent(botId) }
        }) else { return }
        switch answer {
        case .loaded(let detail):
            record = detail.record
            recordProblem = nil
        case .failed(let failure):
            // A record that cannot be read again is not written back: its rows go until it is read.
            record = nil
            recordProblem = failure
        case .loading: break
        }
    }

    /// The bot's main chat as the Mac names it now; an agent that has none yet greets the owner in its first one
    /// (item 993).
    private func openChat(_ bot: Bot) {
        guard !opening else { return }
        opening = true
        Task {
            defer { opening = false }
            switch await model.read({ api throws(DaemonRequestError) in try await api.agent(bot.id) }) {
            case .loaded(let detail):
                if let home = detail.home {
                    problem = nil
                    open(home.id)
                    return
                }
                let language: String = welcomeLanguage(locale)
                switch await model.write({ api throws(DaemonRequestError) in try await api.welcome(agent: bot.id, language: language) }) {
                case .success(let run):
                    problem = nil
                    open(run.threadId)
                case .failure(let box): problem = box.failure
                }
            case .failed(let failure): problem = failure
            case .loading: break
            }
        }
    }

    /// Keeps a new approvals mode or reasoning effort on the Mac (item 3613): the whole record goes back with only
    /// that field changed (`AgentRequest.changing`), then the page reads it again. A refusal is said at the top and
    /// the row keeps the saved value, as the binding reads the record.
    private func change(_ record: AgentRecordView, approvals: String?, effort: String?) {
        guard !saving else { return }
        saving = true
        Task {
            defer { saving = false }
            let request: AgentRequest = AgentRequest.changing(record, approvals: approvals, effort: effort)
            switch await model.write({ api throws(DaemonRequestError) in try await api.updateAgent(record.id, request) }) {
            case .success:
                problem = nil
                await loadRecord()
                await model.loadAgents()
            case .failure(let box): problem = box.failure
            }
        }
    }

    private func loadSchedules() async {
        guard let fresh: Loadable<[ScheduleView]> = await $scheduleReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.schedules() }
        }) else { return }
        schedules = fresh
    }

    /// The review's settings, for its row; a read that fails leaves the row without its detail, and its page says why.
    private func loadReview() async {
        guard let answer: Loadable<TeamReviewView> = await $reviewReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.teamReview() }
        }), case .loaded(let view) = answer else { return }
        review = view
    }

    /// Pauses the bot or lets it go on (`POST /api/agents/{id}/pause|resume`), then reads the agents again; a refusal is said at the top.
    private func setPaused(_ bot: Bot, _ paused: Bool) {
        guard !pausing else { return }
        Task {
            pausing = true
            defer { pausing = false }
            let result: Result<AgentRecord, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) -> AgentRecord in
                if paused { return try await api.pauseAgent(bot.id) }
                return try await api.resumeAgent(bot.id)
            }
            switch result {
            case .success:
                problem = nil
                await model.loadAgents()
            case .failure(let box): problem = box.failure
            }
        }
    }
}

/// The chats list of a bot or a group chat, the page of its profile's Chats (item 2983): `ChatListView` (items 1800-1802:
/// Pinned, search, Select with Select all, Pin and Delete for several), as the sheet over the composer draws it; a chat
/// tapped opens in the bot's chat screen.
struct BotChatsPage: View {
    let scope: ChatListScope
    let open: (String) -> Void
    @State private var selection: String?

    var body: some View {
        ChatListView(scope: scope, selection: $selection)
            .textArea(.list)
            .onChange(of: selection) { _, thread in
                guard let thread else { return }
                open(thread)
                // Cleared, so the same chat opens again on the next tap, after back from a chat pushed over this list.
                selection = nil
            }
    }
}

/// The language an agent's first meeting is held in, by name in English as the web sends it ("Turkish").
func welcomeLanguage(_ locale: Locale) -> String {
    let code: String = locale.language.languageCode?.identifier ?? "en"
    return Locale(identifier: "en").localizedString(forLanguageCode: code) ?? "English"
}

/// A run's live picture opened from the profile.
struct LiveCover: Identifiable {
    let follow: LiveFollow
    let facts: LiveRunFacts
    var id: String { facts.run }
}

/// The run's live screen with Take over, reading the picture while it shows.
struct LiveCoverScreen: View {
    let follow: LiveFollow
    let facts: LiveRunFacts
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        RunLiveScreen(follow: follow, facts: facts, menu: [], close: close)
            .onAppear { if let api = model.settingsAPI { follow.start(api: api) } }
            .onDisappear { follow.stop() }
    }
}

// MARK: Edit

/// A bot's edit page (item 1963): its avatar, its name, its role, its instructions (item 3515) and what it never does
/// (item 3857); Done keeps them all on the Mac in the one update.
struct BotEditPage: View {
    let botId: String
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var name: String = ""
    @State private var role: String = ""
    @State private var instructions: String = ""
    @State private var refuses: String = ""
    @State private var look: AgentLook?
    @State private var seeded: Bool = false
    @State private var saving: Bool = false
    @State private var problem: SettingsFailure?

    private var bot: Bot? { model.bots.first { $0.id == botId } }

    private var trimmed: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var changed: Bool {
        guard let bot else { return false }
        let record: AgentRecord = bot.record
        return trimmed != record.name
            || role.trimmingCharacters(in: .whitespacesAndNewlines) != record.role.trimmingCharacters(in: .whitespacesAndNewlines)
            || instructions.trimmingCharacters(in: .whitespacesAndNewlines) != record.instructions.trimmingCharacters(in: .whitespacesAndNewlines)
            || refuses.trimmingCharacters(in: .whitespacesAndNewlines) != (record.refuses ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            || look != record.look
    }

    var body: some View {
        SettingsScroll(title: String(localized: "Edit bot", comment: "Bot edit page title")) {
            if let bot {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                BotFace(id: bot.id, look: look, size: 96).frame(maxWidth: .infinity).padding(.vertical, Space.s)
                GroupedSection(header: String(localized: "Name", comment: "Rename alert: the field of the chat's new name"), footer: nil) {
                    TextField(String(localized: "Name", comment: "Rename alert: the field of the chat's new name"), text: $name)
                        .textRole(.body).foregroundStyle(Tone.text)
                        .padding(.horizontal, Space.groupedGutter)
                        .frame(minHeight: Metric.row)
                        .accessibilityIdentifier("botEdit.name")
                }
                GroupedSection(header: String(localized: "Role", comment: "Bot edit page: the field of the bot's role"), footer: nil) {
                    TextField(String(localized: "Role", comment: "Bot edit page: the field of the bot's role"), text: $role)
                        .textRole(.body).foregroundStyle(Tone.text)
                        .padding(.horizontal, Space.groupedGutter)
                        .frame(minHeight: Metric.row)
                        .accessibilityIdentifier("botEdit.role")
                }
                GroupedSection(header: String(localized: "Instructions", comment: "New bot: the field of the bot's instructions"), footer: nil) {
                    TextField(
                        String(localized: "Instructions", comment: "New bot: the field of the bot's instructions"), text: $instructions, axis: .vertical
                    )
                    .textRole(.body).foregroundStyle(Tone.text)
                    .lineLimit(4...24)
                    .padding(Space.groupedGutter)
                    .accessibilityIdentifier("botEdit.instructions")
                }
                GroupedSection(
                    header: String(localized: "Never does", comment: "Bot edit page: the edges of the bot's job"),
                    footer: String(localized: "One a line. The bot stops there whoever asks, and says so.", comment: "Bot edit page: what the lines of Never does do")
                ) {
                    TextField(
                        String(localized: "Write to anyone but me", comment: "Bot edit page: an example of what a bot never does"), text: $refuses, axis: .vertical
                    )
                    .textRole(.body).foregroundStyle(Tone.text)
                    .lineLimit(2...12)
                    .padding(Space.groupedGutter)
                    .accessibilityLabel(String(localized: "Never does", comment: "Bot edit page: the edges of the bot's job"))
                    .accessibilityIdentifier("botEdit.refuses")
                }
                GroupedSection(header: String(localized: "Appearance", comment: "Bot edit page: the section of how the bot looks"), footer: nil) {
                    NavigationRow(systemImage: nil, title: String(localized: "Avatar", comment: "Bot edit page: opens the bot's shape and colour"), description: nil, detail: nil) {
                        BotAvatarPage(id: bot.id, look: $look)
                    }
                    .accessibilityIdentifier("botEdit.avatar")
                }
            }
        }
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button(String(localized: "Done", comment: "Find in chat: closes the bar")) { Task { await save() } }
                    .disabled(!changed || trimmed.isEmpty || saving)
                    .accessibilityIdentifier("botEdit.done")
            }
        }
        // The daemon's limits, kept in the fields themselves so a longer paste stops visibly instead of failing on Done.
        .onChange(of: role) { _, written in if written.count > AgentRequest.roleLimit { role = String(written.prefix(AgentRequest.roleLimit)) } }
        .onChange(of: instructions) { _, written in
            if written.count > AgentRequest.instructionsLimit { instructions = String(written.prefix(AgentRequest.instructionsLimit)) }
        }
        .onChange(of: refuses) { _, written in if written.count > AgentRequest.refusesLimit { refuses = String(written.prefix(AgentRequest.refusesLimit)) } }
        .onAppear {
            guard !seeded, let bot else { return }
            seeded = true
            name = bot.record.name
            role = bot.record.role
            instructions = bot.record.instructions
            refuses = bot.record.refuses ?? ""
            look = bot.record.look
        }
    }

    private func save() async {
        guard let bot, !trimmed.isEmpty else { return }
        saving = true
        let record: AgentRecord = bot.record
        let request: AgentRequest = AgentRequest.edited(record, name: name, role: role, instructions: instructions, refuses: refuses, look: look)
        switch await model.write({ api throws(DaemonRequestError) in try await api.updateAgent(record.id, request) }) {
        case .success:
            await model.loadAgents()
            dismiss()
        case .failure(let box):
            problem = box.failure
            saving = false
        }
    }
}

/// A bot's shape and colour (its face; the daemon keeps one more thing, its resting expression, which stays as it is).
struct BotAvatarPage: View {
    let id: String
    @Binding var look: AgentLook?

    private var current: (shape: BotShape, colour: BotColour) { botLook(id: id, look: look) }
    private var expression: String { look?.expression ?? "neutral" }
    private let columns: [GridItem] = [GridItem(.adaptive(minimum: 64), spacing: Space.s)]

    var body: some View {
        SettingsScroll(title: String(localized: "Avatar", comment: "Bot edit page: opens the bot's shape and colour")) {
            BotFace(id: id, look: look, size: 96).frame(maxWidth: .infinity).padding(.vertical, Space.s)
            GroupedSection(header: String(localized: "Shape", comment: "Bot avatar page: the section of body shapes"), footer: nil) {
                LazyVGrid(columns: columns, spacing: Space.s) {
                    ForEach(BotShape.allCases, id: \.self) { shape in
                        let chosen: Bool = current.shape == shape
                        Button { set(shape: shape, colour: current.colour) } label: {
                            BotFace(id: id, look: AgentLook(shape: shape.rawValue, expression: expression, colour: current.colour.rawValue), size: 40)
                                .frame(maxWidth: .infinity, minHeight: Metric.hit + Space.s)
                                .background(chosen ? Tone.nested : Color.clear, in: RoundedRectangle(cornerRadius: Radius.inner))
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(shape.title)
                        .accessibilityAddTraits(chosen ? [.isButton, .isSelected] : [.isButton])
                        .accessibilityIdentifier("avatar.shape." + shape.rawValue)
                    }
                }
                .padding(Space.groupedGutter)
            }
            GroupedSection(header: String(localized: "Colour", comment: "Bot avatar page: the section of body colours"), footer: nil) {
                LazyVGrid(columns: columns, spacing: Space.s) {
                    ForEach(BotColour.allCases, id: \.self) { colour in
                        let chosen: Bool = current.colour == colour
                        Button { set(shape: current.shape, colour: colour) } label: {
                            Circle().fill(colour.color).frame(width: 32, height: 32)
                                .overlay(Circle().stroke(Tone.text, lineWidth: chosen ? 2 : 0).padding(-4))
                                .frame(maxWidth: .infinity, minHeight: Metric.hit + Space.s)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(colour.title)
                        .accessibilityAddTraits(chosen ? [.isButton, .isSelected] : [.isButton])
                        .accessibilityIdentifier("avatar.colour." + colour.rawValue)
                    }
                }
                .padding(Space.groupedGutter)
            }
        }
    }

    private func set(shape: BotShape, colour: BotColour) {
        look = AgentLook(shape: shape.rawValue, expression: expression, colour: colour.rawValue)
    }
}

extension BotShape {
    var title: String {
        switch self {
        case .circle: String(localized: "Circle", comment: "Bot shape")
        case .pebble: String(localized: "Pebble", comment: "Bot shape")
        case .squircle: String(localized: "Squircle", comment: "Bot shape")
        case .capsule: String(localized: "Capsule", comment: "Bot shape")
        case .triangle: String(localized: "Triangle", comment: "Bot shape")
        case .hexagon: String(localized: "Hexagon", comment: "Bot shape")
        case .cloud: String(localized: "Cloud", comment: "Bot shape")
        case .droplet: String(localized: "Droplet", comment: "Bot shape")
        }
    }
}

extension BotColour {
    var title: String {
        switch self {
        case .ink: String(localized: "Ink", comment: "Bot colour")
        case .brown: String(localized: "Brown", comment: "Bot colour")
        case .red: String(localized: "Red", comment: "Bot colour")
        case .orange: String(localized: "Orange", comment: "Bot colour")
        case .amber: String(localized: "Amber", comment: "Bot colour")
        case .green: String(localized: "Green", comment: "Bot colour")
        case .teal: String(localized: "Teal", comment: "Bot colour")
        case .blue: String(localized: "Blue", comment: "Bot colour")
        case .violet: String(localized: "Violet", comment: "Bot colour")
        case .pink: String(localized: "Pink", comment: "Bot colour")
        case .grey: String(localized: "Grey", comment: "Bot colour")
        case .cream: String(localized: "Cream", comment: "Bot colour")
        }
    }
}
