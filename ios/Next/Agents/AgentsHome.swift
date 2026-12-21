import DotEngine
import DotLook
import SwiftUI

// The agents of Dot, native (item 1774; the web's `#/agents`), within what a phone is for (PLAN §26): the list, an
// agent's page to read and a chat with it. A bot's role and instructions are edited on its profile's edit page (item 3515); teams are the Mac's; an agent has no model
// of its own (item 2734): its runs take the model chosen in the chat's composer, else Dot's main one.
// Settings › Agents pushes `AgentsHome`; the Agents tab is to show the same screens.

private var agentsMacPlace: String { String(localized: "Agents", comment: "Where on the Mac: the Agents page") }

/// Dot, bots and group chats in Home's order, with their profiles and the ready-made bots below.
struct AgentsHome: View {
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<[AgentSummary]> = .loading
    /// A chat a team's page opened, under its team's header (item 3647).
    @State private var chat: BotRoute?
    /// The bot a ready-made one was made as, whose page opens over the templates.
    @State private var madeBot: String?
    /// Work orders that wait for the owner (item 3047), with the answer being written for each.
    @State private var waiting: [WorkOrderView] = []
    @State private var answers: [String: String] = [:]
    @State private var sendingAnswers: Set<String> = []
    /// Why the work orders could not be read or an answer could not be sent; the typed answer stays.
    @State private var orderProblem: SettingsFailure?

    var body: some View {
        SettingsScroll(title: String(localized: "Agents", comment: "Title of the agents list")) {
            LoadedPage(state: state, macPlace: agentsMacPlace, retry: { Task { await load() } }) { _ in
                GroupedSection(
                    header: nil,
                    footer: String(localized: "Dot delegates work to bots. To add one, long-press the write button on Chats and tap New bot.", comment: "Agents: what agents are for and how to create a bot from the write picker on iPhone (item 3615)")
                ) {
                    ForEach(model.agentList) { item in
                        switch item {
                        case .bot(let bot):
                            if bot.isDot {
                                FaceRow(title: bot.record.name, description: String(localized: "Leads every task", comment: "Agents: Dot's line"), chevron: false) {
                                    DotFace(size: agentFaceSize)
                                }
                            } else {
                                NavigationLink {
                                    AgentProfilePage(id: bot.id).pushedPageChrome(clearPushes)
                                } label: {
                                    FaceRow(title: bot.record.name, description: agentLine(bot.record), chevron: true) {
                                        BotFace(id: bot.id, look: bot.record.look, size: agentFaceSize)
                                            .opacity(bot.record.pausedAt == nil ? 1 : 0.5)
                                    }
                                }
                                .buttonStyle(RowPressStyle())
                            }
                        case .group(let group):
                            NavigationLink {
                                TeamProfile(id: group.id, open: { thread in chat = model.route(for: thread, knownOwner: group.id) }, startedFresh: {}, clearPushes: clearPushes)
                            } label: {
                                FaceRow(title: group.team.record.name, description: teamLine(group.team), chevron: true) {
                                    TeamFaces(members: group.team.members ?? [], size: agentFaceSize * 0.8, most: 2)
                                }
                            }
                            .buttonStyle(RowPressStyle())
                            .accessibilityIdentifier("agents.team.\(group.team.record.name)")
                        }
                    }
                }
                if !waiting.isEmpty || orderProblem != nil {
                    GroupedSection(
                        header: String(localized: "Waiting for you", comment: "Agents: work orders that wait for the owner"),
                        footer: nil
                    ) {
                        if let orderProblem {
                            FailureBanner(failure: orderProblem, macPlace: agentsMacPlace, retry: nil)
                                .accessibilityElement(children: .contain)
                                .accessibilityIdentifier("agents.workOrders.failure")
                        }
                        ForEach(waiting) { view in
                            VStack(alignment: .leading, spacing: Space.xs) {
                                Text(view.order.title).textRole(.body).foregroundStyle(Tone.text)
                                if !view.order.note.isEmpty {
                                    Text(view.order.note).textRole(.footnote).foregroundStyle(Tone.secondary)
                                }
                                TextField(
                                    String(localized: "Your answer", comment: "Agents: the owner's answer to a work order"),
                                    text: Binding(
                                        get: { answers[view.id] ?? "" },
                                        set: { answers[view.id] = $0 }
                                    )
                                )
                                .textRole(.body)
                                .accessibilityIdentifier("agents.workOrder.answer.\(view.id)")
                                HStack(spacing: Space.s) {
                                    Button(String(localized: "Answer", comment: "Agents: answer a work order")) {
                                        Task { await answer(view, drop: false) }
                                    }
                                    .accessibilityIdentifier("agents.workOrder.send.\(view.id)")
                                    Button(String(localized: "Drop", comment: "Agents: drop a work order"), role: .destructive) {
                                        Task { await answer(view, drop: true) }
                                    }
                                }
                                .disabled(sendingAnswers.contains(view.id))
                            }
                            .padding(.horizontal, Space.groupedGutter)
                            .padding(.vertical, Space.s)
                        }
                    }
                }
                GroupedSection(header: nil, footer: nil) {
                    NavigationRow(
                        systemImage: "square.on.square", title: String(localized: "Ready-made bots", comment: "Agents: opens the bots to start from (item 2327)"),
                        description: nil, detail: nil
                    ) {
                        BotTemplatesPage { record in
                            madeBot = record.id
                            Task { await load() }
                        }
                    }
                    .accessibilityIdentifier("agents.templates")
                }
            }
        }
        .navigationDestination(item: $chat) { route in PushedBotChat(route: route) { chat = nil } }
        .navigationDestination(item: $madeBot) { id in AgentProfilePage(id: id).pushedPageChrome(clearPushes) }
        .task { await load() }
        .refreshable { await load() }
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.agents() }
        if let agents = state.value { model.agents = agents }
        await model.loadTeams()
        switch await model.read({ api throws(DaemonRequestError) in try await api.workOrders() }) {
        case .loaded(let orders):
            waiting = orders.filter { $0.order.status == "escalated" }
            orderProblem = nil
        case .failed(let reason): orderProblem = reason
        case .loading: break
        }
    }

    /// The owner's answer to an order that waits for them (item 3047), or dropping it; the list is read again after.
    private func answer(_ view: WorkOrderView, drop: Bool) async {
        let id: String = view.id
        guard sendingAnswers.insert(id).inserted else { return }
        defer { sendingAnswers.remove(id) }
        let said: String = answers[id] ?? ""
        switch await model.write({ api throws(DaemonRequestError) in
            try await api.answerWorkOrder(id, answer: WorkOrderAnswer(answer: said, drop: drop))
        }) {
        case .success:
            if answers[id] == said { answers[id] = nil }
            orderProblem = nil
            await load()
        case .failure(let box): orderProblem = box.failure
        }
    }
}

/// A team's purpose (the daemon's `purpose`), else the names of its bots.
private func teamLine(_ team: TeamSummary) -> String {
    if let purpose = team.record.purpose, !purpose.isEmpty { return purpose }
    return (team.members ?? []).map(\.name).joined(separator: ", ")
}

/// The size of a face on the agents page (item 2285).
private let agentFaceSize: CGFloat = 32

/// A row of a bot or a group chat (item 2285): its face in a 32 pt slot, its name over its line, a chevron when it opens
/// a page; the list row's heights and gutters. VoiceOver reads the name and the line.
private struct FaceRow<Face: View>: View {
    let title: String
    let description: String
    let chevron: Bool
    @ViewBuilder let face: () -> Face
    @Environment(\.listDensity) private var density: ListDensity

    var body: some View {
        let row: ListRowMetrics = density.metrics
        HStack(spacing: Space.s) {
            // A group chat's two faces start where a bot's face does and run past its slot to the right.
            face().frame(width: agentFaceSize, height: agentFaceSize, alignment: .leading).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(title).textRole(.body).foregroundStyle(Tone.text)
                if !description.isEmpty {
                    Text(description).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(2)
                }
            }
            Spacer(minLength: Space.s)
            if chevron { Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph) }
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, row.padding)
        .frame(minHeight: row.describedHeight)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(description.isEmpty ? title : "\(title), \(description)")
    }
}

/// An agent's role, and whether it is paused, in one line.
private func agentLine(_ record: AgentRecord) -> String {
    var parts: [String] = [record.role.isEmpty ? String(localized: "No role yet", comment: "Agents: an agent with no role") : record.role]
    if record.pausedAt != nil { parts.append(String(localized: "Paused", comment: "Schedule: switched off")) }
    return parts.joined(separator: " · ")
}

/// The language a new agent greets the owner in, by name in English as the web sends it ("Turkish").
func welcomeLanguage(_ locale: Locale) -> String {
    let code: String = locale.language.languageCode?.identifier ?? "en"
    return Locale(identifier: "en").localizedString(forLanguageCode: code) ?? "English"
}

/// An agent's page: a chat with it (its own chat, or the first one, in which it greets the owner), and its role,
/// approvals, actions and instructions to read.
struct AgentProfilePage: View {
    let id: String
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var state: Loadable<AgentDetailView> = .loading
    @State private var chat: BotRoute?
    @State private var opening: Bool = false
    @State private var saving: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        SettingsScroll(title: state.value?.record.name ?? String(localized: "Agent", comment: "Agents: an agent's page")) {
            if let problem { FailureBanner(failure: problem, macPlace: agentsMacPlace, retry: nil) }
            LoadedPage(state: state, macPlace: agentsMacPlace, retry: { Task { await load() } }) { detail in
                let record: AgentRecordView = detail.record
                let bot = model.bots.first { $0.id == id }
                VStack(spacing: Space.s) {
                    LivingBotFace(id: id, look: record.look, size: profileFaceSize, alive: bot.map { botState($0).isLive } ?? false)
                    Text(record.name).dotRole(.profileName).foregroundStyle(Tone.text).multilineTextAlignment(.center)
                    Text(record.role.isEmpty ? String(localized: "No role yet", comment: "Agents: an agent with no role") : record.role)
                        .textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(1)
                    BotProfileStatusLabel(status: BotProfileStatus(connected: model.transport == .up, state: bot.map(botState) ?? .rest))
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, Space.s)
                if record.pausedAt != nil {
                    Notice(tone: .warn, message: String(localized: "Paused: its schedules start nothing by themselves.", comment: "Agents: a paused agent"), dismiss: nil)
                }
                Button { Task { await openChat(detail) } } label: {
                    AppLabel(String(localized: "Chat with \(record.name)", comment: "Agents: opens a chat with the agent; the argument is its name"), systemImage: "bubble.left.and.bubble.right", textStyle: .body)
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(opening)
                AgentAdvancedSection(record: record, saving: saving, saved: { Task { await load() } }) { approvals, effort in
                    Task { await change(record, approvals: approvals, effort: effort) }
                }
            }
        }
        .navigationDestination(item: $chat) { route in PushedBotChat(route: route) { chat = nil } }
        .task { await load() }
        .refreshable { await load() }
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.agent(id) }
    }

    /// Keeps a new approvals mode or reasoning effort on the Mac (item 3613): the whole record goes back with only
    /// that field changed (`AgentRequest.changing`), then the page reads it again. A refusal is said at the top and
    /// the row keeps the saved value, as the binding reads the record.
    private func change(_ record: AgentRecordView, approvals: String?, effort: String?) async {
        guard !saving else { return }
        saving = true
        defer { saving = false }
        let request: AgentRequest = AgentRequest.changing(record, approvals: approvals, effort: effort)
        switch await model.write({ api throws(DaemonRequestError) in try await api.updateAgent(record.id, request) }) {
        case .success:
            problem = nil
            await load()
            await model.loadAgents()
        case .failure(let box): problem = box.failure
        }
    }

    /// Opens the agent's own chat, or has the agent greet the owner in its first one and opens that.
    private func openChat(_ detail: AgentDetailView) async {
        if let home = detail.home {
            chat = model.route(for: home.id, knownOwner: id)
            return
        }
        opening = true
        let welcome: AgentWelcome = AgentWelcome(language: welcomeLanguage(locale))
        let id: String = id
        switch await model.write({ api throws(DaemonRequestError) in try await api.welcomeAgent(id, welcome: welcome) }) {
        case .success(let run):
            problem = nil
            chat = model.route(for: run.threadId, knownOwner: id)
        case .failure(let box): problem = box.failure
        }
        opening = false
    }
}

/// A bot page's Advanced section (items 3565 and 3613): its approvals and reasoning effort as menus the owner
/// picks from (the schedule approvals and the reasoning levels a bot without a model of its own is offered), its
/// actions to pick (item 3628) and its instructions. A pick hands both values to `change`, the one picked
/// new and the other as saved; while a save is under way the menus wait. A saved value outside the offered set
/// (a level the Mac set, say) stands among the choices, so the row never reads blank; picking away from it
/// cannot pick it back. The debug scene draws this section with a sample record.
struct AgentAdvancedSection: View {
    let record: AgentRecordView
    let saving: Bool
    var instructionsOpen: Bool = false
    /// The page reads itself again after the actions page saves (item 3628); the debug scene leaves it out.
    var saved: () -> Void = {}
    let change: (String?, String?) -> Void

    var body: some View {
        GroupedSection(
            header: String(localized: "Advanced", comment: "Bot profile: technical settings"),
            footer: nil
        ) {
            MenuPickerRow(
                title: String(localized: "Approvals", comment: "Schedule edit: the approval mode"),
                choices: approvalChoices,
                selection: Binding(get: { record.approvals }, set: { if $0 != record.approvals { change($0, record.effort) } }))
                .disabled(saving)
                .accessibilityIdentifier("agents.approvals")
            MenuPickerRow(
                title: String(localized: "Reasoning", comment: "Chat settings row: the model's reasoning level"),
                choices: effortChoices,
                selection: Binding(get: { record.effort }, set: { if $0 != record.effort { change(record.approvals, $0) } }))
                .disabled(saving)
                .accessibilityIdentifier("agents.reasoning")
            NavigationRow(
                systemImage: nil, title: String(localized: "Actions", comment: "Agents: the tools an agent may use"), description: nil,
                detail: record.tools.isEmpty ? String(localized: "All actions", comment: "Agents: every tool") : String(localized: "\(record.tools.count) actions", comment: "Agents: a number of tools")
            ) {
                BotActionsPage(record: record, saved: saved)
            }
            .accessibilityIdentifier("agents.actions")
            if !record.instructions.isEmpty {
                ListRow(systemImage: nil, title: String(localized: "Instructions", comment: "Agents: an agent's instructions"), description: nil, accessory: .none)
                AgentInstructions(text: record.instructions, startsOpen: instructionsOpen)
            }
        }
    }

    /// The approval modes a schedule is offered, with a saved mode outside them kept among the choices.
    private var approvalChoices: [MenuChoice<String?>] {
        var modes: [String?] = scheduleApprovals
        if let saved = record.approvals, !modes.contains(saved) { modes.append(saved) }
        return modes.map { MenuChoice(value: $0, title: approvalWords($0)) }
    }

    /// Default (the configured level) and the levels a bot is offered, with a saved level outside them kept.
    private var effortChoices: [MenuChoice<String?>] {
        var levels: [String?] = [nil, "low", "medium", "high", "xhigh", "max"]
        if let saved = record.effort, !levels.contains(saved) { levels.append(saved) }
        return levels.map { level in
            MenuChoice(value: level, title: level.map(effortTitle) ?? String(localized: "Default", comment: "Bot page: the configured reasoning level"))
        }
    }
}

/// An agent's instructions under Advanced (item 3565): long ones stand folded to their first four lines behind
/// **Show all**, so the page is not mostly that text; **Show less** folds them again. Whether they are long is
/// measured, not guessed: hidden copies at the same width give the folded and the whole height, and the control
/// stands only when the whole is taller, so short instructions show no control at any text size. VoiceOver reads
/// the whole text even while folded, and the control says whether it stands expanded or collapsed. Editing stays
/// on the profile's edit page (item 3515); this only reads.
struct AgentInstructions: View {
    let text: String
    @State private var open: Bool
    @State private var foldedHeight: CGFloat = 0
    @State private var wholeHeight: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    /// The lines shown while folded.
    static let foldedLines: Int = 4

    /// `startsOpen` is for the debug scene that draws the open state; the page itself always starts folded.
    init(text: String, startsOpen: Bool = false) {
        self.text = text
        _open = State(initialValue: startsOpen)
    }

    private var long: Bool { wholeHeight > foldedHeight + 1 }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Text(text).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled)
                .lineLimit(open ? nil : Self.foldedLines)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background { measures }
                .accessibilityLabel(text)
            if long {
                Button(
                    open
                        ? String(localized: "Show less", comment: "Agents: folds an agent's long instructions again")
                        : String(localized: "Show all", comment: "Agents: unfolds an agent's long instructions")
                ) { open.toggle() }
                .textRole(.label).fontWeight(.medium).foregroundStyle(Tone.secondary)
                .frame(minHeight: Metric.hit)
                .accessibilityValue(
                    open
                        ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure")
                        : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
                .accessibilityIdentifier("agents.instructions.toggle")
            }
        }
        .padding(Space.groupedGutter)
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
    }

    /// The folded and whole heights of the text at the width it is drawn, from hidden copies that take no room.
    private var measures: some View {
        ZStack {
            measure(lineLimit: Self.foldedLines) { foldedHeight = $0 }
            measure(lineLimit: nil) { wholeHeight = $0 }
        }
    }

    private func measure(lineLimit: Int?, height: @escaping (CGFloat) -> Void) -> some View {
        Text(text).textRole(.body).lineLimit(lineLimit)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .hidden()
            .accessibilityHidden(true)
            .onGeometryChange(for: CGFloat.self, of: { $0.size.height }, action: height)
    }
}
