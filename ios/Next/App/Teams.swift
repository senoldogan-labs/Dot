import DotEngine
import SwiftUI

// The home's "+" (PLAN §27): a group chat with some of the owner's bots (a team, item 610, where Dot leads them and hands
// each its part), and a bot or a team made from the ready ones (items 315 and 504). A group chat's profile is the one
// profile a bot has (`ProfileLayout`, item 2289), and its Edit renames the team, says again what it is for and names its
// bots in their order (`PUT /api/teams/{id}`); a team is removed on the Mac.
// The group chat itself is `GroupChat.swift`'s.

/// A team's bots as faces and names (`TeamFaces` draws `TeamMember`s).
func teamMembers(_ team: TeamDetail) -> [TeamMember] {
    team.members.map { TeamMember(id: $0.id, name: $0.name, look: $0.look) }
}

/// The one line under a group chat's name: what it is for, else that it is a group chat of so many bots.
func groupLine(_ team: TeamDetail) -> String {
    if !team.record.purpose.isEmpty { return team.record.purpose }
    return String(localized: "Group chat · \(team.members.count) bots", comment: "Group profile: the line under its name when it has no purpose; the argument is how many bots")
}

/// A group chat's profile (item 2289), in the one profile layout a bot's has: its bots' faces, its name and purpose; a
/// notice when no bot is left; the latest chat's library and the Mac its runs use; its bots, routines (those of its
/// chats) and its activity; its notifications; its chats. Dot leads every chat of it, so what a bot's profile has of one
/// bot alone (its pause, the manager review of all the bots, its instructions) is not a group's; and a group has no
/// model of its own (item 2734): its chats take the model chosen in the composer, else Dot's main one.
struct GroupProfile: View {
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    let team: TeamDetail
    /// Opens a chat of the team.
    let open: (String) -> Void
    /// Its Start fresh left the main chat (item 2650): the group chat beneath shows the empty chat.
    let startedFresh: () -> Void
    /// Reads the team again (after an edit).
    let reload: () async -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var schedules: Loadable<[ScheduleView]> = .loading
    @State private var reads = PageReads()
    @State private var editing: Bool = false
    @State private var problem: SettingsFailure?
    /// Whether a Start fresh is on its way (item 4007): its offer stays on screen, and a second press does nothing.
    @State private var startingFresh: Bool = false

    private var chatIds: Set<String> { Set(team.chats.map(\.id)) }

    var body: some View {
        SettingsScroll(title: "") {
            ProfileLayout(
                name: team.record.name, line: groupLine(team), edit: { editing = true }, chats: team.chats,
                configureTitle: String(localized: "Set up the group", comment: "Group profile: the section of what the group is and runs on"),
                muteKey: team.record.id,
                notificationsFooter: String(
                    localized: "Count this group's unread chats and what waits for you on the home. Push alerts follow Settings › Notifications.",
                    comment: "Group profile: what the Notifications switch does"),
                // A team has one main chat (item 2650): Start fresh, there while it has one to leave.
                start: .startFresh(team.home == nil ? nil : { startFresh() }),
                face: { TeamFaces(members: teamMembers(team), size: profileFaceSize, most: 3) },
                notices: { notices },
                configure: { configure },
                chatsList: { BotChatsPage(scope: .groupChats(team: team.record.id), open: open) },
                more: { EmptyView() })
        }
        .task { await loadSchedules() }
        .pullsToRefresh {
            await reload()
            await loadSchedules()
        }
        .navigationDestination(isPresented: $editing) { TeamEditPage(team: team, saved: reload).pushedPageChrome(clearPushes) }
    }

    /// Start fresh with the team (item 2650): its main chat stays among its chats, and its group chat shows an empty chat.
    private func startFresh() {
        guard !startingFresh else { return }
        startingFresh = true
        Task {
            defer { startingFresh = false }
            problem = await model.startFreshTeam(team.record.id)
            if problem == nil {
                await reload()
                startedFresh()
            }
        }
    }

    @ViewBuilder private var notices: some View {
        if let problem { FailureBanner(failure: problem, retry: nil) }
        if team.members.isEmpty {
            Notice(
                tone: .warn,
                message: String(localized: "No bots in this group. Tap Edit to add one.", comment: "Group profile: a team whose bots were all deleted or taken out"),
                dismiss: nil
            )
            .accessibilityIdentifier("profile.noBots")
        }
    }

    @ViewBuilder private var configure: some View {
        NavigationRow(
            systemImage: "person.2", title: String(localized: "Bots", comment: "Group chat: the bots of the team"), description: nil,
            detail: String(team.members.count)
        ) { TeamBotsPage(team: team) }
        .accessibilityIdentifier("profile.bots")
        NavigationRow(
            systemImage: "clock", title: String(localized: "Routines", comment: "Bot profile: the bot's scheduled tasks"), description: nil,
            detail: schedules.value.map { all in routinesOnWords(all.filter(ScheduleScope.chats(chatIds).holds)) }
        ) { SchedulesPage(editsFirst: false, scope: .chats(chatIds)) }
        .accessibilityIdentifier("profile.routines")
        NavigationRow(
            systemImage: "clock.arrow.circlepath", title: String(localized: "Activity", comment: "Group profile: what its chats did while the owner was away"),
            description: String(localized: "What its chats did", comment: "Group profile: the Activity row"), detail: nil
        ) { ActivityScreen(scope: .chats(chatIds)) }
        .accessibilityIdentifier("profile.activity")
    }

    private func loadSchedules() async {
        guard let fresh: Loadable<[ScheduleView]> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.schedules() }
        }) else { return }
        schedules = fresh
    }
}

/// A group chat's bots, in its order, each with its face, name and role; one opens its own profile, whose chats open here.
struct TeamBotsPage: View {
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    let team: TeamDetail

    var body: some View {
        SettingsScroll(title: String(localized: "Bots", comment: "Group chat: the bots of the team")) {
            GroupedSection(
                header: nil,
                footer: String(localized: "Dot assigns work by role in group chats.", comment: "Group profile: what the group's bots do")
            ) {
                ForEach(team.members) { agent in
                    NavigationLink {
                        PushedBotProfile(botId: agent.id, clearPushes: clearPushes)
                    } label: {
                        HStack(spacing: Space.s) {
                            BotFace(id: agent.id, look: agent.look, size: 32).accessibilityHidden(true)
                            ListRow(systemImage: nil, title: agent.name, description: agent.role.isEmpty ? nil : agent.role, accessory: .chevron)
                        }
                        .padding(.leading, Space.groupedGutter)
                    }
                    .buttonStyle(RowPressStyle())
                    .accessibilityIdentifier("team.bot")
                }
            }
        }
    }
}

/// A group chat's edit page (item 2289): its name, what it is for, and its bots in the order Dot names them, dragged into
/// place, taken out or put in. Save keeps it on the Mac (`PUT /api/teams/{id}`, which takes the owner's bots only, each
/// once); its chats stay with it, and a bot taken out stays the owner's.
struct TeamEditPage: View {
    let team: TeamDetail
    let saved: () async -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var name: String
    @State private var purpose: String
    @State private var chosen: [String]
    @State private var saving: Bool = false
    @State private var problem: SettingsFailure?

    init(team: TeamDetail, saved: @escaping () async -> Void) {
        self.team = team
        self.saved = saved
        self._name = State(initialValue: team.record.name)
        self._purpose = State(initialValue: team.record.purpose)
        self._chosen = State(initialValue: team.members.map(\.id))
    }

    private var edit: TeamEdit? { TeamEdit.checked(name: name, purpose: purpose, agents: chosen) }
    private var bots: [AgentRecord] { model.bots.dropFirst().map(\.record) }
    private var others: [AgentRecord] { bots.filter { !chosen.contains($0.id) } }

    private func record(_ id: String) -> AgentRecord? { bots.first { $0.id == id } ?? team.members.first { $0.id == id } }

    var body: some View {
        List {
            if let problem {
                Section { FailureBanner(failure: problem, retry: nil) }.listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            }
            Section(String(localized: "Name", comment: "New group chat: the field of its name")) {
                TextField(String(localized: "Launch, Research desk…", comment: "New group chat: example names"), text: $name)
                    .textRole(.body)
                    .accessibilityIdentifier("teamEdit.name")
            }
            Section(String(localized: "What is it for?", comment: "Group edit: the field of its purpose")) {
                TextField(String(localized: "What is it for? (optional)", comment: "New group chat: the field of its purpose"), text: $purpose, axis: .vertical)
                    .textRole(.body)
                    .lineLimit(1...4)
                    .accessibilityIdentifier("teamEdit.purpose")
            }
            Section {
                ForEach(chosen, id: \.self) { id in
                    HStack(spacing: Space.s) {
                        BotFace(id: id, look: record(id)?.look, size: 28).accessibilityHidden(true)
                        Text(record(id)?.name ?? id).textRole(.body).foregroundStyle(Tone.text)
                    }
                    .accessibilityIdentifier("teamEdit.member")
                }
                .onMove { chosen.move(fromOffsets: $0, toOffset: $1) }
                .onDelete { chosen.remove(atOffsets: $0) }
            } header: {
                Text(String(localized: "Bots", comment: "Group chat: the bots of the team"))
            } footer: {
                Text(String(localized: "Dot names them in this order. Drag one to move it; a bot taken out stays yours.", comment: "Group edit: what the order and taking a bot out do"))
            }
            if !others.isEmpty {
                Section(String(localized: "Add a bot", comment: "Group edit: the owner's bots not in the group")) {
                    ForEach(others) { bot in
                        Button { chosen.append(bot.id) } label: {
                            HStack(spacing: Space.s) {
                                BotFace(id: bot.id, look: bot.look, size: 28).accessibilityHidden(true)
                                Text(bot.name).textRole(.body).foregroundStyle(Tone.text)
                                Spacer(minLength: Space.s)
                                Image(systemName: "plus.circle.fill").foregroundStyle(Tone.action)
                            }
                        }
                        .accessibilityIdentifier("teamEdit.add.\(bot.name)")
                    }
                }
            }
        }
        .environment(\.editMode, .constant(.active))
        .scrollContentBackground(.hidden)
        .background(Tone.ground)
        .disabled(saving)
        .navigationTitle(String(localized: "Edit group", comment: "Title of a group chat's edit page"))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if saving {
                    ProgressView()
                } else {
                    Button(role: .confirm) { save() } label: { AppLabel(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "checkmark", textStyle: .body) }
                        .disabled(edit == nil)
                        .accessibilityIdentifier("teamEdit.save")
                }
            }
        }
    }

    private func save() {
        guard let edit, !saving else { return }
        saving = true
        Task {
            switch await model.write({ api throws(DaemonRequestError) in try await api.updateTeam(team.record.id, edit) }) {
            case .success:
                problem = nil
                await model.loadTeams()
                await saved()
                dismiss()
            case .failure(let box): problem = box.failure
            }
            saving = false
        }
    }
}

/// A new group chat: a name, what it is for and the bots in it; or a ready team, its bots made where the owner lacks them.
struct NewTeamSheet: View {
    let made: (TeamRecordView) -> Void
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var name: String = ""
    @State private var purpose: String = ""
    @State private var chosen: [String] = []
    @State private var ready: Loadable<[TeamTemplate]> = .loading
    @State private var making: Bool = false
    @State private var problem: SettingsFailure?

    private var bots: [AgentRecord] { model.bots.dropFirst().map(\.record) }
    private var edit: TeamEdit? { TeamEdit.checked(name: name, purpose: purpose, agents: chosen) }

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "New group chat", comment: "Home: makes a group chat with some bots")) {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                GroupedSection(header: String(localized: "Name", comment: "New group chat: the field of its name"), footer: nil) {
                    TextField(String(localized: "Launch, Research desk…", comment: "New group chat: example names"), text: $name)
                        .textRole(.body)
                        .padding(.horizontal, Space.groupedGutter)
                        .frame(minHeight: Metric.row)
                        .accessibilityIdentifier("newTeam.name")
                    TextField(String(localized: "What is it for? (optional)", comment: "New group chat: the field of its purpose"), text: $purpose, axis: .vertical)
                        .textRole(.body)
                        .lineLimit(1...4)
                        .padding(Space.groupedGutter)
                }
                GroupedSection(
                    header: String(localized: "Bots", comment: "Group chat: the bots of the team"),
                    footer: bots.isEmpty
                        ? (readyTeamsShown
                            ? String(localized: "Create a bot or choose a ready team below.", comment: "New group chat: the owner has no bot yet, and ready teams are offered below")
                            : String(localized: "Create a bot first.", comment: "New group chat: the owner has no bot yet, and no ready team is offered"))
                        : nil
                ) {
                    ForEach(bots) { bot in
                        ToggleRow(systemImage: nil, title: bot.name, description: bot.role.isEmpty ? nil : bot.role, isOn: member(bot.id), footnote: nil)
                            .accessibilityIdentifier("newTeam.bot.\(bot.name)")
                    }
                }
                readyTeams
            }
            .disabled(making)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(role: .close, action: close) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if making {
                        ProgressView()
                    } else {
                        Button(role: .confirm) { create() } label: { AppLabel(String(localized: "Create", comment: "New bot: makes it"), systemImage: "checkmark", textStyle: .body) }
                            .disabled(edit == nil)
                            .accessibilityIdentifier("newTeam.create")
                    }
                }
            }
            .task { ready = await model.read { api throws(DaemonRequestError) in try await api.teamTemplates() } }
        }
        .interactiveDismissDisabled(making)
    }

    /// Whether the ready teams are on screen, so the zero-bots footer only points below when there is something below.
    private var readyTeamsShown: Bool {
        if case .loaded(let teams) = ready { !teams.isEmpty } else { false }
    }

    @ViewBuilder private var readyTeams: some View {
        if case .loaded(let teams) = ready, !teams.isEmpty {
            GroupedSection(
                header: String(localized: "Ready teams", comment: "New group chat: the teams to start from"),
                footer: String(localized: "Existing bots with matching names join unchanged. Missing bots are created.", comment: "New group chat: what a ready team's Use does")
            ) {
                ForEach(teams) { team in
                    Button { use(team) } label: {
                        ListRow(systemImage: "person.3", title: team.name, description: team.purpose, accessory: .none)
                    }
                    .buttonStyle(RowPressStyle())
                }
            }
        }
    }

    private func member(_ id: String) -> Binding<Bool> {
        Binding(
            get: { chosen.contains(id) },
            set: { on in chosen = on ? chosen.filter { $0 != id } + [id] : chosen.filter { $0 != id } })
    }

    private func create() {
        guard let edit, !making else { return }
        finish { api throws(DaemonRequestError) in try await api.createTeam(edit) }
    }

    private func use(_ team: TeamTemplate) {
        guard !making else { return }
        finish { api throws(DaemonRequestError) in try await api.useTeamTemplate(team.id).team }
    }

    private func finish(_ call: @escaping @Sendable (DaemonAPI) async throws(DaemonRequestError) -> TeamRecordView) {
        making = true
        Task {
            switch await model.write(call) {
            case .success(let team):
                await model.loadTeams()
                await model.loadAgents()
                made(team)
            case .failure(let box): problem = box.failure
            }
            making = false
        }
    }
}

/// A catalogue category's name on the screen (item 2286), the web's `views.agents.category.*`.
func templateCategoryName(_ category: String) -> String {
    switch category {
    case "productivity": String(localized: "Productivity", comment: "Template category: bots for the owner's own day")
    case "sales": String(localized: "Sales", comment: "Template category")
    case "marketing": String(localized: "Marketing", comment: "Template category")
    case "support": String(localized: "Customer support", comment: "Template category")
    case "operations": String(localized: "Operations", comment: "Template category: running a company")
    case "product": String(localized: "Product", comment: "Template category: product management")
    case "engineering": String(localized: "Engineering", comment: "Template category: software engineering")
    case "research": String(localized: "Research", comment: "Template category")
    case "personal": String(localized: "Personal", comment: "Template category: the owner's private life")
    default: category
    }
}

/// The bots to start from (item 2286): Dot's own first, then the catalogue's by category, with a search over both; each
/// with its face, name and job, and a catalogue bot with where it comes from; one opens its page.
struct BotTemplatesPage: View {
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    let made: (AgentRecord) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var templates: Loadable<TemplateShelf> = .loading
    @State private var reads = PageReads()
    @State private var query: String = ""

    private var ownWords: String { String(localized: "Dot's own", comment: "Templates: the group of the bots Dot ships") }

    var body: some View {
        SettingsScroll(title: String(localized: "Templates", comment: "New bot: the bots to start from")) {
            LoadedPage(state: templates, retry: { Task { await load() } }) { shelf in
                // Item 2688: a sentence picks the bots that fit, or a bot is made for just that job, at the head of them.
                NeedBox(shelf: shelf, made: made)
                let groups: [TemplateGroup] = templateGroups(shelf, query: query, label: templateCategoryName, own: ownWords)
                if groups.isEmpty {
                    Text(String(localized: "No ready-made bot matches “\(query)”.", comment: "Templates: a search found nothing; the argument is the search"))
                        .textRole(.footnote).foregroundStyle(Tone.secondary).padding(.horizontal, Space.xs)
                }
                ForEach(groups) { group in
                    GroupedSection(header: group.category.map(templateCategoryName) ?? ownWords, footer: footer(of: group, in: groups)) {
                        ForEach(group.templates) { template in row(template) }
                    }
                }
            }
        }
        .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: String(localized: "Search the ready-made bots", comment: "Templates: the search field's placeholder"))
        .task { await load() }
    }

    /// Under the first group of the catalogue: what its bots are and what they start with.
    private func footer(of group: TemplateGroup, in groups: [TemplateGroup]) -> String? {
        guard group.category != nil, groups.first(where: { $0.category != nil }) == group else { return nil }
        return String(
            localized: "Bots other people wrote for Grok Bot and shared under an open licence, in Dot's words. Each starts with only the actions its page lists.",
            comment: "Templates: what the catalogue's bots are (item 2286)")
    }

    private func row(_ template: BotTemplate) -> some View {
        NavigationLink {
            BotTemplatePage(template: template, made: made).pushedPageChrome(clearPushes)
        } label: {
            HStack(spacing: Space.s) {
                BotFace(id: template.id, look: template.look, size: 32).accessibilityHidden(true)
                ListRow(
                    systemImage: nil, title: template.name,
                    description: template.source.map { "\(template.role) · \($0.collection)" } ?? template.role, accessory: .chevron)
            }
            .padding(.leading, Space.groupedGutter)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("template.\(template.id)")
    }

    private func load() async {
        guard let fresh: Loadable<TemplateShelf> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in
                TemplateShelf(
                    own: try await api.botTemplates().map { $0.said(in: macWords) },
                    catalogue: try await api.templateCatalogue().map { $0.said(in: macWords) })
            }
        }) else { return }
        templates = fresh
    }
}

/// One template: what its bot does and needs, its questions to answer first, and its schedule, added switched off.
/// Opened from the gallery's rows, and from a match's picks (item 2688).
struct BotTemplatePage: View {
    let template: BotTemplate
    let made: (AgentRecord) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.openURL) private var openURL: OpenURLAction
    @State private var answers: [String]
    @State private var schedule: Bool = false
    @State private var making: Bool = false
    @State private var problem: SettingsFailure?

    init(template: BotTemplate, made: @escaping (AgentRecord) -> Void) {
        self.template = template
        self.made = made
        self._answers = State(initialValue: template.questions.map { _ in "" })
    }

    var body: some View {
        SettingsScroll(title: template.name) {
            BotFace(id: template.id, look: template.look, size: 72).frame(maxWidth: .infinity).padding(.vertical, Space.s)
            if let problem { FailureBanner(failure: problem, retry: nil) }
            GroupedSection(header: nil, footer: template.needs.isEmpty ? nil : String(localized: "Needs: \(template.needs)", comment: "Template: what its bot needs of the Mac; the argument is that")) {
                Text(template.role).textRole(.body).foregroundStyle(Tone.text).padding(Space.groupedGutter).frame(maxWidth: .infinity, alignment: .leading)
            }
            if !template.questions.isEmpty {
                GroupedSection(
                    header: String(localized: "First, a few answers", comment: "Template: its questions to answer before the bot is made"),
                    footer: String(localized: "Your answers go into its instructions. Leave one empty to skip it.", comment: "Template: what the answers do")
                ) {
                    ForEach(template.questions.indices, id: \.self) { index in
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(template.questions[index]).textRole(.footnote).foregroundStyle(Tone.secondary)
                            TextField(String(localized: "Your answer", comment: "Template: the field of an answer"), text: $answers[index], axis: .vertical)
                                .textRole(.body)
                                .lineLimit(1...4)
                        }
                        .padding(Space.groupedGutter)
                    }
                }
            }
            if let source = template.source {
                GroupedSection(
                    header: String(localized: "Where it comes from", comment: "Template: the source of a catalogue bot's words (item 2286)"),
                    footer: String(
                        localized: "Its words are someone else's, so it starts with only these actions: \(template.tools.joined(separator: ", ")). Give it more on its Actions page.",
                        comment: "Template: a catalogue bot's actions; the argument is their list")
                ) {
                    Button {
                        if let link = URL(string: source.url), link.scheme == "https" { openURL(link) }
                    } label: {
                        ListRow(
                            systemImage: "link", title: source.collection,
                            description: String(localized: "By \(source.author), \(source.licence)", comment: "Template: a catalogue bot's author and licence"),
                            accessory: .chevron)
                    }
                    .buttonStyle(RowPressStyle())
                    .accessibilityIdentifier("template.source")
                }
            }
            if !template.schedule.isEmpty {
                GroupedSection(header: nil, footer: String(localized: "Added switched off: read its goal, then switch it on.", comment: "Template: the suggested schedule starts off")) {
                    ToggleRow(
                        systemImage: "calendar",
                        title: String(localized: "Add its schedule", comment: "Template: also adds the schedule it suggests"),
                        description: template.schedule, isOn: $schedule, footnote: nil)
                }
            }
            Button(String(localized: "Make this bot", comment: "Template: makes the bot")) { make() }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(making)
                .frame(maxWidth: .infinity)
                .accessibilityIdentifier("template.make")
        }
    }

    private func make() {
        guard !making else { return }
        making = true
        Task {
            switch await model.createBot(from: template, answers: answers, schedule: schedule) {
            case .success(let record): made(record)
            case .failure(let box): problem = box.failure
            }
            making = false
        }
    }
}

/// Import from text or a link (item 2287): a profile's text pasted, or the address of its file; the Mac reads it into a
/// draft, which fills the new bot's form for the owner to check. Nothing is made here, and the Mac's refusal (a web
/// page, a key in the text, an address it cannot reach) is said on this page.
struct ImportBotPage: View {
    let read: (BotDraft) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var text: String = ""
    @State private var address: String = ""
    @State private var reading: Bool = false
    @State private var problem: SettingsFailure?

    /// An address's form, the same in every language.
    private let addressExample: String = "https://github.com/…/PROFILE.md"

    private var given: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty != address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    var body: some View {
        SettingsScroll(title: String(localized: "Import from text or a link", comment: "New bot: reads a shared profile into the form (item 2287)")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            GroupedSection(
                header: String(localized: "Profile or instructions", comment: "Import: the field of a pasted profile"),
                footer: String(
                    localized: "Paste a bot's profile (a PROFILE.md, Markdown with its --- header), the text of a file a bot was shared as, or plain instructions.",
                    comment: "Import: what the text field takes")
            ) {
                TextField(String(localized: "Profile or instructions", comment: "Import: the field of a pasted profile"), text: $text, axis: .vertical)
                    .textRole(.body)
                    .lineLimit(6...16)
                    .padding(Space.groupedGutter)
                    .accessibilityIdentifier("import.text")
            }
            GroupedSection(
                header: String(localized: "Or the address of its file", comment: "Import: the field of a profile's address"),
                footer: String(
                    localized: "A file's page on GitHub is read as its raw file; a web page is not read. Nothing is made until you press Create.",
                    comment: "Import: what the address field takes")
            ) {
                TextField(addressExample, text: $address)
                    .textRole(.body)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .padding(.horizontal, Space.groupedGutter)
                    .frame(minHeight: Metric.row)
                    .accessibilityIdentifier("import.address")
            }
            Button(String(localized: "Read it", comment: "Import: reads the profile into the new bot's form")) { readIt() }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(!given || reading)
                .frame(maxWidth: .infinity)
                .accessibilityIdentifier("import.read")
        }
    }

    private func readIt() {
        guard given, !reading else { return }
        reading = true
        problem = nil
        let pasted: String = text
        let link: String = address.trimmingCharacters(in: .whitespacesAndNewlines)
        Task {
            switch await model.write({ api throws(DaemonRequestError) in
                try await api.importTemplate(text: link.isEmpty ? pasted : "", url: link)
            }) {
            case .success(let draft):
                read(draft)
                dismiss()
            case .failure(let box): problem = box.failure
            }
            reading = false
        }
    }
}
