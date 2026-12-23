import DotEngine
import SwiftUI

/// Settings › Agents › Handoffs (item 3857; the web's `#/team`): what Dot and its bots asked each other today, the
/// newest first, each with its answer. A row opens the chat the work belongs to.
struct HandoffsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<[TeamHandoff]> = .loading
    @State private var chat: BotRoute?
    @State private var problem: SettingsFailure?
    @State private var opening: String?
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Handoffs", comment: "Agents: what Dot and its bots asked each other today")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: state, retry: { Task { await load() } }) { handoffs in
                if handoffs.isEmpty {
                    EmptyState(
                        title: String(localized: "No messages today", comment: "Handoffs: Dot and its bots asked each other nothing today"),
                        systemImage: "arrow.left.arrow.right",
                        detail: String(localized: "Ask Dot to bring one of your bots into a task, and what they say to each other shows here.", comment: "Handoffs: how one comes about"),
                        actionTitle: nil, action: {})
                } else {
                    GroupedSection(header: String(localized: "Today", comment: "Activity: the section of today's runs"), footer: nil) {
                        ForEach(handoffs.sorted { $0.ts > $1.ts }) { handoff in
                            Button { Task { await open(handoff) } } label: { HandoffRow(handoff: handoff, opening: opening == handoff.id) }
                                .buttonStyle(RowPressStyle())
                                .disabled(opening != nil)
                                .accessibilityIdentifier("handoffs.row.\(handoff.id)")
                        }
                    }
                }
            }
        }
        .navigationDestination(item: $chat) { route in PushedBotChat(route: route) { chat = nil } }
        .task(id: ActivityWake(heard: model.heard, live: model.transport == .up)) {
            if case .loaded = state { guard await ActivityWake.settled() else { return } }
            await load()
        }
        .pullsToRefresh { await load() }
    }

    private func load() async {
        let mine: Int = reads.begin()
        let fresh: Loadable<[TeamHandoff]> = await model.read { api throws(DaemonRequestError) in try await api.teamHandoffs() }
        // A read given up for a newer one says nothing (item 3990).
        guard reads.accepts(mine) else { return }
        state = state.keeping(fresh)
    }

    private func open(_ handoff: TeamHandoff) async {
        opening = handoff.id
        defer { opening = nil }
        switch await model.resolveRun(handoff.runId, rootThread: nil) {
        case .success(let target):
            problem = nil
            chat = model.route(for: target.thread, knownOwner: target.agent)
        case .failure(let box): problem = box.failure
        }
    }
}

/// Who asked whom and when, what was asked, and the answer or that there is none yet.
private struct HandoffRow: View {
    let handoff: TeamHandoff
    let opening: Bool
    @Environment(\.locale) private var locale: Locale
    @Environment(\.listDensity) private var density: ListDensity

    private var clock: String { clockWords(Date(timeIntervalSince1970: handoff.ts), format: TimestampFormat.current(.standard), locale: locale) }

    var body: some View {
        HStack(alignment: .top, spacing: Space.s) {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(verbatim: "\(handoff.fromName) → \(handoff.toName)").textRole(.body).foregroundStyle(Tone.text)
                Text(verbatim: plainWords(handoff.message)).textRole(.footnote).foregroundStyle(Tone.text).lineLimit(3)
                Text(verbatim: handoffAnswer(handoff)).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(3)
            }
            .multilineTextAlignment(.leading)
            Spacer(minLength: Space.s)
            if opening {
                ProgressView().controlSize(.small)
            } else {
                Text(verbatim: clock).textRole(.footnote).foregroundStyle(Tone.secondary)
            }
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, density.metrics.padding)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(
            [
                String(localized: "\(handoff.fromName) to \(handoff.toName)", comment: "VoiceOver: a handoff between bots, the arguments are who asked and who was asked"),
                clock, plainWords(handoff.message), handoffAnswer(handoff),
            ].joined(separator: ", "))
    }
}

/// The answer of a handoff in plain words, that its bot still works on it, or that none came (pure).
func handoffAnswer(_ handoff: TeamHandoff) -> String {
    if let reply = handoff.reply { return plainWords(reply) }
    return handoff.finishedAt == nil
        ? String(localized: "\(handoff.toName) is working on it", comment: "Handoffs: no answer yet, the argument is the bot asked")
        : String(localized: "No answer", comment: "Handoffs: the bot asked ended without one")
}
