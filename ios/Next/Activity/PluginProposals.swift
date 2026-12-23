import DotEngine
import DotLook
import SwiftUI

// Activity's plugin proposals (PLAN §26: Dot's proposals reach the owner through Activity; the Installed plugins page of
// Settings manages what is already there): a plugin the nightly scout found to install or skip (item 712), read and
// answered in a sheet; above them, the servers of installed plugins that wait for the owner's approval (item 3735).

private var proposalsOnTheMac: String {
    String(localized: "Settings › Plugins", comment: "Where on the Mac: installed plugins")
}

/// What makes the section read again: a run or a lifecycle event heard, the connection back, the page read again.
struct PluginProposalsWake: Equatable {
    let heard: Int
    let live: Bool
    let readAgain: Int
}

/// The section, above what is in motion; it reads again when `wake` changes.
struct PluginProposalsSection: View {
    let wake: PluginProposalsWake
    /// What the page above already says of the connection to the Mac: the same is not said again here.
    let saidByThePage: SettingsFailure?
    let say: (_ words: String, _ symbol: String) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var proposals: Loadable<ScoutProposals> = .loading
    @State private var servers: Loadable<McpServersView> = .loading
    @State private var plugin: PluginProposal?
    @State private var failures: [ActivityPart: SettingsFailure] = [:]
    @State private var latest: [ActivityPart: UUID] = [:]

    var body: some View {
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            if case .loading = proposals {
                ProgressView().frame(maxWidth: .infinity, minHeight: Metric.hit)
                    .accessibilityLabel(ActivityPart.proposals.title)
            }
            if let failure = failures[.servers], failure != saidByThePage {
                ActivityReadIssueCard(part: .servers, failure: failure) { Task { await readServers() } }
            }
            WaitingPluginServers(servers: servers.value?.waiting ?? []) { await load() }
            if let failure = failures[.proposals], failure != saidByThePage {
                ActivityReadIssueCard(part: .proposals, failure: failure) { Task { await readProposals() } }
            }
            if !(proposals.value?.proposals.isEmpty ?? true) {
                GroupedSection(
                    header: String(localized: "Plugins", comment: "Activity: the plugin proposals"),
                    footer: String(localized: "Dot proposes; nothing changes until you choose.", comment: "Activity: what the plugin proposals do")
                ) {
                    ForEach(proposals.value?.proposals ?? [], id: \.key) { shown in
                        ActivityItem(
                            symbol: "puzzlepiece.extension", title: pluginTitle(shown), line: shown.does,
                            tone: shown.risk == "medium" || shown.risk == "high" ? .warn : .neutral, opens: true
                        ) { plugin = shown }
                        .accessibilityIdentifier("proposal.plugin")
                    }
                }
            }
        }
        .task(id: wake) { await load() }
        .sheet(item: $plugin) { shown in PluginProposalSheet(shown: shown, done: settled) }
    }

    private func settled(_ words: String) {
        say(words, "checkmark")
        Task { await load() }
    }

    private func load() async {
        async let proposed: Void = readProposals()
        async let listed: Void = readServers()
        _ = await (proposed, listed)
    }

    private func readProposals() async {
        let request = UUID()
        latest[.proposals] = request
        let result = await model.read { api throws(DaemonRequestError) in try await api.pluginProposals() }
        guard !Task.isCancelled, latest[.proposals] == request else { return }
        failures[.proposals] = result.failure
        proposals = proposals.keeping(result)
    }

    private func readServers() async {
        let request = UUID()
        latest[.servers] = request
        let result = await model.read { api throws(DaemonRequestError) in try await api.mcpServers() }
        guard !Task.isCancelled, latest[.servers] == request else { return }
        failures[.servers] = result.failure
        servers = servers.keeping(result)
    }
}

/// "Plugin: Browser tools" or "Update: Browser tools".
func pluginTitle(_ proposal: PluginProposal) -> String {
    proposal.kind == "update"
        ? String(localized: "Update: \(proposal.name)", comment: "Activity: the scout proposes an update of a plugin; the argument is its name")
        : String(localized: "Plugin: \(proposal.name)", comment: "Activity: the scout proposes a new plugin; the argument is its name")
}

/// How far the scout trusts a publisher, in the web's words: Anthropic's own or the maker of what its skills are about
/// (`a`), or the community (`b`).
func tierWords(_ tier: String) -> String {
    tier == "a"
        ? String(localized: "Anthropic or its maker", comment: "Plugin proposal: the publisher is Anthropic or the maker of what its skills are about")
        : String(localized: "Community", comment: "Plugin proposal: a community publisher")
}

/// A plugin proposal: what it does, why it fits, what it needs, its review and skills, and Install or Skip.
private struct PluginProposalSheet: View {
    let shown: PluginProposal
    let done: (String) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var askingInstall: Bool = false
    @State private var working: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                if let problem { FailureBanner(failure: problem, macPlace: proposalsOnTheMac, retry: nil) }
                Text(pluginTitle(shown)).dotRole(.sheetTitle).foregroundStyle(Tone.text).fixedSize(horizontal: false, vertical: true)
                Text(String(localized: "By \(shown.publisher) · \(tierWords(shown.tier))", comment: "Plugin proposal: its publisher and how far it is trusted"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
                if risky {
                    Notice(
                        tone: .warn,
                        message: shown.risk == "high"
                            ? String(localized: "The review rates its risk high. Read it before you install it.", comment: "Plugin proposal: the review's risk is high")
                            : String(localized: "The review rates its risk medium. Read it before you install it.", comment: "Plugin proposal: the review's risk is medium"),
                        dismiss: nil)
                }
                GroupedSection(header: nil, footer: nil) {
                    VStack(alignment: .leading, spacing: Space.s) {
                        fact(String(localized: "What it does", comment: "Plugin proposal: what it does"), shown.does)
                        fact(String(localized: "Why it fits", comment: "Plugin proposal: why the scout proposes it"), shown.why)
                        if !shown.needs.isEmpty { fact(String(localized: "What it needs", comment: "Plugin proposal: what its skills need"), shown.needs) }
                        if !shown.skills.isEmpty { fact(String(localized: "Skills", comment: "Plugin proposal: the skills it brings"), shown.skills.joined(separator: ", ")) }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(Space.groupedGutter)
                }
                VStack(spacing: Space.s) {
                    Button {
                        if risky { askingInstall = true } else { Task { await answer(install: true) } }
                    } label: {
                        Text(String(localized: "Install", comment: "Plugin proposal: installs it")).frame(maxWidth: .infinity)
                    }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(working)
                    .accessibilityIdentifier("proposal.install")
                    Button { Task { await answer(install: false) } } label: {
                        Text(String(localized: "Skip", comment: "Plugin proposal: skips it")).frame(maxWidth: .infinity)
                    }
                    .buttonStyle(SecondaryButtonStyle())
                    .disabled(working)
                    .accessibilityIdentifier("proposal.skip")
                }
            }
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.groupedGutter)
        }
        .fullSheet(title: String(localized: "Plugin proposal", comment: "Activity: the sheet of a plugin proposal"), busy: false) { dismiss() }
        .confirmationDialog(
            String(localized: "Install a plugin the review rates risky?", comment: "Plugin proposal: asks before installing one of medium or high risk"),
            isPresented: $askingInstall, titleVisibility: .visible
        ) {
            Button(String(localized: "Install", comment: "Plugin proposal: installs it")) { Task { await answer(install: true) } }
        }
    }

    private var risky: Bool { shown.risk == "medium" || shown.risk == "high" }

    private func fact(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(label).textRole(.footnote).foregroundStyle(Tone.secondary)
            Text(value).textRole(.body).foregroundStyle(Tone.text).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func answer(install: Bool) async {
        working = true
        defer { working = false }
        let proposal: PluginProposal = shown
        let result: Result<Void, SettingsFailureBox> = install
            ? await model.write { api throws(DaemonRequestError) in try await api.installPluginProposal(proposal) }
            : await model.write { api throws(DaemonRequestError) in try await api.skipPluginProposal(proposal) }
        switch result {
        case .success:
            done(
                install
                    ? String(localized: "Installed: the tasks that start from now on are offered its skills.", comment: "Plugin proposal: it was installed")
                    : String(localized: "Skipped: the scout will not propose it again.", comment: "Plugin proposal: it was skipped"))
            dismiss()
        case .failure(let box): problem = box.failure
        }
    }
}
