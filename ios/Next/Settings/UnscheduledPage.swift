import DotEngine
import SwiftUI

// MARK: Unscheduled

/// Which list a row is on, in words (pure).
func unscheduledKindWords(_ kind: String) -> String {
    switch kind {
    case "todo": String(localized: "Dot's list", comment: "Unscheduled: the row is on Dot's own list of things to do")
    case "objective": String(localized: "Objective", comment: "Unscheduled: the row is an objective of the owner")
    default: kind
    }
}

/// Where a row stands, in words: a thing being done or to do, or an active objective (pure).
func unscheduledStatusWords(_ status: String) -> String {
    switch status {
    case "doing": String(localized: "Doing now", comment: "Own initiative: a thing being done")
    case "open": String(localized: "To do", comment: "Own initiative: a thing to do")
    case "active": String(localized: "Active", comment: "Unscheduled: an objective that is being worked on")
    default: status
    }
}

/// Who wrote a row: the owner, or Dot (pure).
func unscheduledWriterWords(_ writtenBy: String) -> String {
    writtenBy == "owner"
        ? String(localized: "You wrote it", comment: "Unscheduled: the owner put this on the list")
        : String(localized: "Dot wrote it", comment: "Unscheduled: Dot put this on the list on its own, or from content others can write")
}

/// The line under a row's title: which list, who wrote it, where it stands (pure).
func unscheduledLine(_ item: UnscheduledItem) -> String {
    [unscheduledKindWords(item.kind), unscheduledWriterWords(item.writtenBy), unscheduledStatusWords(item.status)].joined(separator: " · ")
}

/// Settings › Scheduled tasks › Unscheduled: what Dot keeps for you that no time or event starts, its own list and your objectives, each
/// saying who wrote it, as the web's section at the top of Scheduled tasks. Read-only: nothing here can be given a trigger.
struct UnscheduledPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<[UnscheduledItem]> = .loading
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Unscheduled", comment: "Settings row and page: what Dot keeps for the owner that no time or event starts")) {
            LoadedPage(state: state, retry: { Task { await load() } }) { items in
                if items.isEmpty {
                    EmptyState(
                        title: String(localized: "Nothing unscheduled", comment: "Unscheduled: empty"), systemImage: "tray",
                        detail: String(localized: "Nothing waits on Dot's list and no objective is active.", comment: "Unscheduled: empty"), actionTitle: nil, action: {}
                    ).fillsScrollPage()
                } else {
                    GroupedSection(
                        header: nil,
                        footer: String(localized: "What Dot keeps for you that no time or event starts: its own list and your objectives. Read-only.", comment: "Unscheduled: what the list is")
                    ) {
                        ForEach(items) { item in row(item) }
                    }
                }
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func row(_ item: UnscheduledItem) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(verbatim: item.title).textRole(.body).foregroundStyle(Tone.text).multilineTextAlignment(.leading)
            Text(verbatim: unscheduledLine(item)).textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.leading)
            if !item.why.isEmpty {
                Text(verbatim: item.why).textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.leading).lineLimit(3)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.leading, Space.groupedGutter).padding(.trailing, Space.xs).padding(.vertical, Space.s)
        .frame(minHeight: Metric.rowWithDescription)
        .accessibilityElement(children: .combine)
    }

    private func load() async {
        guard let fresh: Loadable<[UnscheduledItem]> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.unscheduled() }
        }) else { return }
        state = fresh
    }
}
