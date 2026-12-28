import DotEngine
import SwiftUI

/// The sites the owner gave Dot a free hand on (item 4371), from an ask's card: each is taken back here with one tap, from
/// Dot's next step on. Nothing stands while there is none, or on a Mac from before it; a list that could not be read says so,
/// as this is where the owner looks for what they gave.
struct OpenSitesSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var sites: [OpenSite] = []
    @State private var reads = PageReads()
    @State private var problem: SettingsFailure?
    @State private var unread: SettingsFailure?
    @State private var closing: String?

    var body: some View {
        // A stack, not a group: nothing stands in it until the read, and a group of nothing never starts its task.
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let unread { FailureBanner(failure: unread, retry: { Task { await load() } }) }
            if !sites.isEmpty {
                GroupedSection(
                    header: String(localized: "Sites where Dot asks nothing", comment: "Rules: header of the sites the owner gave Dot a free hand on"),
                    footer: String(
                        localized: "On these sites Dot sends, posts, puts live and deletes without asking, in every chat and in a task you started by voice. A payment still waits for your yes.",
                        comment: "Rules: what a free hand on a site means")
                ) {
                    ForEach(sites) { open in row(open) }
                }
            }
        }
        // With nothing to show, the page keeps the one gap it has between its sections.
        .padding(.top, sites.isEmpty && problem == nil && unread == nil ? -Space.groupedGutter : 0)
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func row(_ open: OpenSite) -> some View {
        HStack(spacing: Space.s) {
            ListRow(systemImage: "globe", title: open.site, description: nil, accessory: .none)
            Button(String(localized: "Ask again", comment: "Rules: takes back Dot's free hand on a site")) { Task { await close(open.site) } }
                .buttonStyle(.plain)
                .textRole(.body).fontWeight(.medium).foregroundStyle(Tone.action)
                .frame(minHeight: Metric.hit).padding(.trailing, Space.m)
                .contentShape(Rectangle())
                .disabled(closing != nil)
                .accessibilityLabel(String(localized: "Ask again on \(open.site)", comment: "VoiceOver, Rules: takes back Dot's free hand on the site; the argument is the site"))
                .accessibilityIdentifier("rules.site.\(open.site)")
        }
    }

    private func load() async {
        guard let fresh: Loadable<[OpenSite]?> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.openSites() }
        }) else { return }
        switch fresh {
        case .loaded(let open):
            unread = nil
            sites = open ?? []
        case .failed(let failure): unread = failure
        case .loading: break
        }
    }

    private func close(_ site: String) async {
        closing = site
        defer { closing = nil }
        switch await model.write({ api throws(DaemonRequestError) in try await api.closeSite(site) }) {
        case .success(let left):
            problem = nil
            sites = left
        case .failure(let box): problem = box.failure
        }
    }
}
