import DotEngine
import SwiftUI

/// The view is paged. Earlier records follow the transcript's own-run rule.
func inspectorRunHistory(thread: String, earlier: [RunRecord], window: [RunRecord], helpers: [String]) -> [RunRecord] {
    let own = ownRuns(in: earlier.filter { $0.parentRunId == nil } + window, helperRunIds: helpers)
    // The engine breaks ties in insertion order. Reverse that order before the stable date sort.
    return own.filter { $0.threadId == thread }.reversed().sorted { $0.createdAt > $1.createdAt }
}

func inspectorRunHistory(thread: String, chat: ChatProjection?) -> [RunRecord] {
    inspectorRunHistory(thread: thread, earlier: chat?.earlier ?? [], window: chat?.view?.runs ?? [], helpers: chat?.view?.helpers.map(\.runId) ?? [])
}

func inspectorSelectedRun(in history: [RunRecord], picked: RunRecord?) -> RunRecord? {
    guard let picked else { return history.first }
    return history.first { $0.id == picked.id } ?? picked
}

func inspectorOffersRunPicker(_ runs: [RunRecord], selection: RunRecord) -> Bool {
    runs.count > 1 || !runs.contains { $0.id == selection.id }
}
func inspectorRunOutcome(_ run: RunRecord) -> String {
    if endedPartial(status: run.status, endReason: run.endReason) { return ChatStatus.partlyDone.word }
    switch run.status {
    case "running", "ending": return ChatStatus.working.word
    case "queued": return ChatStatus.starting.word
    case "blocked": return ChatStatus.waitingOnYou.word
    case "failed": return ChatStatus.failed.word
    case "cancelled": return String(localized: "Stopped", comment: "Helper state: the helper was stopped")
    case "done": return ChatStatus.done.word
    default: return String(localized: "Status unknown", comment: "Inspector: the selected run has an unrecognized status")
    }
}

func inspectorRunLabel(_ run: RunRecord, locale: Locale) -> String {
    let start = Date(timeIntervalSince1970: run.createdAt).formatted(Date.FormatStyle(date: .abbreviated, time: .standard).locale(locale))
    return "\(start), \(inspectorRunOutcome(run))"
}

var inspectorHistoryTitle: String {
    String(localized: "Task history", comment: "Inspector: opens the picker of this chat’s own runs")
}

struct InspectorRunHistorySheet: View {
    let thread: String
    let picked: RunRecord?
    let choose: (RunRecord) -> Void
    let close: () -> Void
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @State private var earlier: EarlierLoad = .idle

    var body: some View {
        let chat = model.chat(thread)
        let runs = inspectorRunHistory(thread: thread, chat: chat)
        let selected = inspectorSelectedRun(in: runs, picked: picked)?.id
        List {
            ForEach(runs, id: \.id) { run in
                let label = inspectorRunLabel(run, locale: locale)
                Button { choose(run) } label: {
                    ListRow(systemImage: run.id == selected ? "checkmark" : nil, title: label, description: nil, accessory: .none)
                }
                .buttonStyle(RowPressStyle())
                .accessibilityLabel(label)
                .accessibilityAddTraits(run.id == selected ? .isSelected : [])
                .accessibilityIdentifier("inspector.runChoice.\(run.id)")
            }
            if chat?.hasEarlier == true {
                LoadEarlierPill(state: earlier) {
                    earlier = .loading
                    Task { earlier = await model.loadEarlier(thread) ? .idle : .failed }
                }
            }
        }
        .inspectorSheet(title: inspectorHistoryTitle, close: close)
    }
}
