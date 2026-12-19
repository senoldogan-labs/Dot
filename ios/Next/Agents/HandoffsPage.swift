import DotEngine
import SwiftUI

/// The daily list returned to this phone by its paired Mac, not an aggregation of requests for individual teams.
struct HandoffsPage: View {
    static var title: String { String(localized: "Today's handoffs", comment: "Agents: today's handoffs between Dot and the bots") }
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<[TeamHandoff]> = .loading
    @State private var latestRead = UUID()

    var body: some View {
        SettingsScroll(title: Self.title) {
            LoadedPage(state: state, macPlace: Self.title, retry: { Task { await load() } }) { messages in
                GroupedSection(header: nil, footer: nil) {
                    if messages.isEmpty {
                        ListRow(systemImage: nil, title: String(localized: "No handoffs today", comment: "Agents: the Mac returned no handoffs for today"), description: nil, accessory: .none)
                    }
                    ForEach(Array(messages.reversed())) { handoff in
                        NavigationRow(
                            systemImage: nil,
                            title: String(localized: "\(handoff.fromName) to \(handoff.toName)", comment: "Agents: who sent a handoff and who received it"),
                            description: "\(Self.stateWord(handoff.status)) · \(handoff.message)",
                            detail: Date(timeIntervalSince1970: handoff.ts).formatted(date: .omitted, time: .shortened)
                        ) { HandoffChat(run: handoff.runId) }
                        .accessibilityIdentifier("handoff.\(handoff.id)")
                    }
                }
            }
        }
        .task { await load() }
        .refreshable { await load() }
    }

    private func load() async {
        let id = UUID()
        latestRead = id
        let next = await model.read { api throws(DaemonRequestError) in try await api.teamHandoffs() }
        if !Task.isCancelled && latestRead == id { state = next }
    }

    private static func stateWord(_ status: String) -> String {
        switch status {
        case "queued": ChatStatus.starting.word
        case "ending": String(localized: "Finishing", comment: "Plan sheet: every step is done and the run is ending")
        case "running", "blocked", "cancelled", "done", "failed": helperPhase(status).word
        default: status
        }
    }
}

/// Open the receiving run through the same resolver as Activity: a delegated run belongs in the root chat.
private struct HandoffChat: View {
    let run: String
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<RunTarget> = .loading

    var body: some View {
        LoadedPage(state: state, macPlace: HandoffsPage.title, retry: { Task { await resolve() } }) { target in
            ChatScreen(thread: target.thread, initialPanel: nil, editsFirstQueued: false, find: nil)
                .accessibilityIdentifier("handoff.chat.\(target.thread)")
        }
        .task { await resolve() }
    }

    private func resolve() async {
        state = .loading
        let result = await model.resolveRun(run, rootThread: nil)
        guard !Task.isCancelled else { return }
        switch result {
        case .success(let target): state = .loaded(target)
        case .failure(let box): state = .failed(box.failure)
        }
    }
}
