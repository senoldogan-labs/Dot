import DotEngine
import SwiftUI

/// The owner's "Always allow" yeses, each for one kind of step in one chat (item 4385): each is taken back here with one
/// tap, from Dot's next step on. Nothing stands while there is none, or on a Mac from before it; a list that could not be
/// read says so, as this is where the owner looks for what they gave.
struct StandingYesesSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var yeses: [StandingYes] = []
    @State private var reads = PageReads()
    @State private var problem: SettingsFailure?
    @State private var unread: SettingsFailure?
    @State private var takingBack: String?

    var body: some View {
        // A stack, not a group: nothing stands in it until the read, and a group of nothing never starts its task.
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let unread { FailureBanner(failure: unread, retry: { Task { await load() } }) }
            if !yeses.isEmpty {
                GroupedSection(
                    header: String(localized: "Always allowed in one chat", comment: "Rules: header of the kinds of step the owner chose Always allow for on a card"),
                    footer: String(
                        localized: "You chose Always allow for these on a card. Each holds in its chat alone. Take one back and Dot asks again from its next step.",
                        comment: "Rules: what an Always allow in a chat means")
                ) {
                    ForEach(yeses) { yes in row(yes) }
                }
            }
        }
        // With nothing to show, the page keeps the one gap it has between its sections.
        .padding(.top, yeses.isEmpty && problem == nil && unread == nil ? -Space.groupedGutter : 0)
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func row(_ yes: StandingYes) -> some View {
        HStack(spacing: Space.s) {
            ListRow(systemImage: yes.site == nil ? "checkmark.circle" : "globe", title: title(yes), description: place(yes), accessory: .none)
            Button(String(localized: "Ask again", comment: "Rules: takes back Dot's free hand on a site")) { Task { await takeBack(yes.id) } }
                .buttonStyle(.plain)
                .textRole(.body).fontWeight(.medium).foregroundStyle(Tone.action)
                .frame(minHeight: Metric.hit).padding(.trailing, Space.m)
                .contentShape(Rectangle())
                .disabled(takingBack != nil)
                .accessibilityLabel(String(localized: "Ask again for \(title(yes))", comment: "VoiceOver, Rules: takes back an Always allow; the argument is what the step does"))
                .accessibilityIdentifier("rules.yes.\(yes.id)")
        }
    }

    /// What the card asked, in the Mac's words; a record that is gone leaves the site, or no words of its own.
    private func title(_ yes: StandingYes) -> String {
        if !yes.summary.isEmpty { return yes.summary }
        return yes.site ?? String(localized: "A step", comment: "Rules: an Always allow whose card is no longer kept")
    }

    /// The chat it holds in, and the site its steps reach.
    private func place(_ yes: StandingYes) -> String {
        [yes.chat, yes.site ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private func load() async {
        guard let fresh: Loadable<[StandingYes]?> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.standingYeses() }
        }) else { return }
        switch fresh {
        case .loaded(let standing):
            unread = nil
            yeses = standing ?? []
        case .failed(let failure): unread = failure
        case .loading: break
        }
    }

    private func takeBack(_ id: String) async {
        takingBack = id
        defer { takingBack = nil }
        switch await model.write({ api throws(DaemonRequestError) in try await api.takeBackYes(id) }) {
        case .success(let left):
            problem = nil
            yeses = left
        case .failure(let box): problem = box.failure
        }
    }
}
