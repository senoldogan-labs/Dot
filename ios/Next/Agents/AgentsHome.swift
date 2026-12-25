import DotEngine
import DotLook
import SwiftUI

// The agents of Dot, native (item 1774; the web's `#/agents`), within what a phone is for (PLAN §26): the list. A bot's
// row opens its one profile (`BotProfile`, item 3647), a group chat's row its own; teams are made on Chats.
// Settings › Agents pushes `AgentsHome`; the Agents tab is to show the same screens.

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
    @State private var dropping: WorkOrderView?
    @State private var answers: [String: String] = [:]
    @State private var sendingAnswers: Set<String> = []
    /// Why the work orders could not be read.
    @State private var orderProblem: SettingsFailure?
    /// Why the last answer to an order could not be sent; the typed answer stays. It is apart from a read's
    /// `orderProblem`, so no read clears it (item 4007).
    @State private var orderRefused: SettingsFailure?
    /// Which load's work orders may land: only the newest asked for (item 3995). The agents list itself is kept by
    /// the model, whose own read order already says which answer stands.
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Agents", comment: "Title of the agents list")) {
            // The bots the phone holds stand at once (item 4259), under a read that failed; the spinner is for a phone
            // with none.
            if !model.agents.isEmpty, case .failed(let failure) = state {
                FailureBanner(failure: failure, retry: { Task { await load() } })
            }
            LoadedPage(state: model.agents.isEmpty ? state : .loaded(model.agents), retry: { Task { await load() } }) { _ in
                GroupedSection(
                    header: nil,
                    footer: String(
                        localized: "Dot delegates work to bots. To add one, tap the \(newChatWords) button on Chats, then \(newBotWords).",
                        comment: "Agents: what agents are for and how to create a bot from the write picker on iPhone (item 3615); the arguments are the write button's own words and the sheet's tile that makes a bot")
                ) {
                    ForEach(model.agentList) { item in
                        switch item {
                        case .bot(let bot):
                            NavigationLink {
                                PushedBotProfile(botId: bot.id, clearPushes: clearPushes)
                            } label: {
                                FaceRow(title: bot.record.name, description: bot.isDot ? String(localized: "Leads every task", comment: "Agents: Dot's line") : agentLine(bot.record)) {
                                    if bot.isDot {
                                        DotFace(size: agentFaceSize)
                                    } else {
                                        BotFace(id: bot.id, look: bot.record.look, size: agentFaceSize)
                                            .opacity(bot.record.pausedAt == nil ? 1 : 0.5)
                                    }
                                }
                            }
                            .buttonStyle(RowPressStyle())
                        case .group(let group):
                            NavigationLink {
                                TeamProfile(id: group.id, open: { thread in chat = model.route(for: thread, knownOwner: group.id) }, startedFresh: {}, clearPushes: clearPushes)
                            } label: {
                                FaceRow(title: group.team.record.name, description: teamLine(group.team)) {
                                    TeamFaces(members: group.team.members ?? [], size: agentFaceSize * 0.8, most: 2)
                                }
                            }
                            .buttonStyle(RowPressStyle())
                            .accessibilityIdentifier("agents.team.\(group.team.record.name)")
                        }
                    }
                }
                if !waiting.isEmpty || orderRefused != nil || orderProblem != nil {
                    GroupedSection(
                        header: String(localized: "Waiting for you", comment: "Agents: work orders that wait for the owner"),
                        footer: nil
                    ) {
                        // Both stand at once (item 4009): why the last answer was refused, over why the orders
                        // could not be read.
                        if orderRefused != nil || orderProblem != nil {
                            VStack(alignment: .leading, spacing: Space.xs) {
                                if let orderRefused { FailureBanner(failure: orderRefused, retry: nil) }
                                if let orderProblem { FailureBanner(failure: orderProblem, retry: nil) }
                            }
                            .padding([.top, .horizontal], Space.xs)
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
                                    ), axis: .vertical
                                )
                                .textRole(.body)
                                .lineLimit(1...5)
                                .padding(.horizontal, Space.s).padding(.vertical, Space.xs)
                                .frame(minHeight: Metric.hit)
                                .background(Tone.nested, in: rounded(Radius.inner))
                                .accessibilityIdentifier("agents.workOrder.answer.\(view.id)")
                                HStack(spacing: Space.s) {
                                    Button(String(localized: "Answer", comment: "Agents: answer a work order")) {
                                        Task { await answer(view, drop: false) }
                                    }
                                    .buttonStyle(PrimaryButtonStyle())
                                    .disabled(!canAnswer(answers[view.id] ?? ""))
                                    .accessibilityIdentifier("agents.workOrder.send.\(view.id)")
                                    Button(String(localized: "Drop", comment: "Agents: drop a work order"), role: .destructive) {
                                        dropping = view
                                    }
                                    .buttonStyle(DestructiveButtonStyle())
                                    .accessibilityIdentifier("agents.workOrder.drop.\(view.id)")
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
                    NavigationRow(
                        systemImage: "arrow.left.arrow.right", title: String(localized: "Handoffs", comment: "Agents: what Dot and its bots asked each other today"),
                        description: nil, detail: nil
                    ) { HandoffsPage() }
                    .accessibilityIdentifier("agents.handoffs")
                }
            }
        }
        .navigationDestination(item: $chat) { route in PushedBotChat(route: route) { chat = nil } }
        .navigationDestination(item: $madeBot) { id in PushedBotProfile(botId: id, clearPushes: clearPushes) }
        .confirmationDialog(
            String(localized: "Drop this work order?", comment: "Agents: confirms dropping an order"),
            isPresented: Binding(get: { dropping != nil }, set: { if !$0 { dropping = nil } }),
            titleVisibility: .visible, presenting: dropping
        ) { order in
            Button(String(localized: "Drop work order", comment: "Agents: confirms dropping the selected order"), role: .destructive) {
                Task { await answer(order, drop: true) }
            }
            Button(String(localized: "Cancel", comment: "Agents: keep the order"), role: .cancel) {}
        } message: { order in
            Text(verbatim: order.order.title)
        }
        // In a task of their own: a row is there to tap while the reads are on the way, and a read cancelled by the page
        // it opens would say the Mac cannot be reached (item 4259).
        .task { await Task { await load() }.value }
        .pullsToRefresh {
            orderRefused = nil
            await load()
        }
    }

    private func load() async {
        let mine: Int = reads.begin()
        let read: Loadable<[AgentSummary]> = await model.readPaired(.agents) { api throws(DaemonRequestError) in try await api.agents() }
        model.keepAgentsRead(read)
        // A read overtaken by a later one says nothing: what the later one brought stands.
        if case .loading = read { state = .loaded(model.agents) } else { state = read }
        await model.loadTeams()
        // Only the newest load's work orders land (item 3995): an older load still on its way — a pull is never
        // cancelled — must not put back what a later pull, or an answer just sent, already replaced.
        guard reads.accepts(mine) else { return }
        let orders = await model.read { api throws(DaemonRequestError) in try await api.workOrders() }
        guard reads.accepts(mine) else { return }
        switch orders {
        case .loaded(let orders):
            waiting = orders.filter { $0.order.status == "escalated" }
            orderProblem = nil
        case .failed(let reason): orderProblem = reason
        case .loading: break
        }
    }

    private func canAnswer(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// The owner's answer to an order that waits for them (item 3047), or dropping it; the list is read again after.
    private func answer(_ view: WorkOrderView, drop: Bool) async {
        let id: String = view.id
        let said: String = answers[id] ?? ""
        guard drop || canAnswer(said) else { return }
        guard waiting.contains(where: { $0.id == id }), sendingAnswers.insert(id).inserted else { return }
        defer { sendingAnswers.remove(id) }
        switch await model.write({ api throws(DaemonRequestError) in
            try await api.answerWorkOrder(id, answer: WorkOrderAnswer(answer: drop ? "" : said, drop: drop))
        }) {
        case .success:
            if answers[id] == said { answers[id] = nil }
            orderRefused = nil
            await load()
        case .failure(let box): orderRefused = box.failure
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

/// A row of a bot or a group chat (item 2285): its face in a 32 pt slot, its name over its line, and a chevron, as it
/// opens a page; the list row's heights and gutters. VoiceOver reads the name and the line.
private struct FaceRow<Face: View>: View {
    let title: String
    let description: String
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
            Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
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
