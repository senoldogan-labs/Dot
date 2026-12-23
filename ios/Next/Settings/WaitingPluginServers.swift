import DotEngine
import DotLook
import SwiftUI

// A plugin's MCP server waits for the owner (item 3735): listed in Connect apps and in Activity, read and approved with
// Face ID in a sheet. Nothing of it runs, and it is given nothing, until then.

private var waitingOnTheMac: String { String(localized: "Settings › Connect apps", comment: "Where on the Mac: the Connect apps page") }

/// The servers that wait, a row each; nothing for none. `changed` reads them again once one was answered.
struct WaitingPluginServers: View {
    let servers: [McpWaitingView]
    let changed: () async -> Void
    @State private var shown: McpWaitingView?

    var body: some View {
        if !servers.isEmpty {
            GroupedSection(
                header: String(localized: "Waiting for your approval", comment: "Connect apps and Activity: the plugin servers the owner has not approved"),
                footer: String(localized: "Each stays off until you approve it.", comment: "Connect apps and Activity: what a waiting plugin server does")
            ) {
                ForEach(servers) { server in
                    ActivityItem(
                        symbol: "puzzlepiece.extension", title: server.server,
                        line: String(localized: "From the plugin \(server.plugin)", comment: "A waiting plugin server: the plugin that brings it; the argument is the plugin's name"),
                        tone: .warn, opens: true
                    ) { shown = server }
                    .accessibilityIdentifier("pluginServer.waiting")
                }
            }
            .sheet(item: $shown) { server in WaitingPluginServerSheet(server: server, changed: changed) }
        }
    }
}

/// What the waiting server runs or calls and what it is given, with Approve (after Face ID) and Not now.
private struct WaitingPluginServerSheet: View {
    let server: McpWaitingView
    let changed: () async -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var working: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                if let problem { FailureBanner(failure: problem, macPlace: waitingOnTheMac, retry: nil) }
                Text(verbatim: server.server).dotRole(.sheetTitle).foregroundStyle(Tone.text).fixedSize(horizontal: false, vertical: true)
                Text(String(localized: "From the plugin \(server.plugin)", comment: "A waiting plugin server: the plugin that brings it; the argument is the plugin's name"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
                Notice(tone: .warn, message: warning, dismiss: nil)
                GroupedSection(header: nil, footer: nil) {
                    VStack(alignment: .leading, spacing: Space.s) { facts }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(Space.groupedGutter)
                }
                VStack(spacing: Space.s) {
                    Button { Task { await approve() } } label: {
                        Text(String(localized: "Approve with Face ID", comment: "A waiting plugin server: approves it after Face ID")).frame(maxWidth: .infinity)
                    }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(working)
                    .accessibilityIdentifier("pluginServer.approve")
                    Button { dismiss() } label: {
                        Text(String(localized: "Not now", comment: "A waiting plugin server: leaves it off and closes the sheet")).frame(maxWidth: .infinity)
                    }
                    .buttonStyle(SecondaryButtonStyle())
                    .accessibilityIdentifier("pluginServer.notNow")
                    Text(String(localized: "Once you approve it, Dot starts it now.", comment: "A waiting plugin server: when an approval takes effect"))
                        .textRole(.footnote).foregroundStyle(Tone.secondary)
                }
            }
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.groupedGutter)
        }
        .fullSheet(title: String(localized: "Plugin server", comment: "Title of the sheet of a waiting plugin server"), busy: false) { dismiss() }
    }

    private var warning: String {
        server.url == nil
            ? String(
                localized: "This is a program that runs on your Mac and can reach your files and the network. Your yes covers what is shown here, not what its own files or downloads do.",
                comment: "A waiting plugin server that runs a command: what approving it means")
            : String(
                localized: "Dot connects to this address and sends it what is listed here. Your yes covers what is shown here, not what the server does.",
                comment: "A waiting plugin server at an address: what approving it means")
    }

    @ViewBuilder private var facts: some View {
        if let command = server.command {
            fact(String(localized: "Runs", comment: "A waiting plugin server: the command it runs"), command)
        }
        if let cwd = server.cwd {
            fact(String(localized: "Folder it runs in", comment: "A waiting plugin server: the folder its command starts in"), cwd)
        }
        if let url = server.url {
            fact(String(localized: "Calls", comment: "A waiting plugin server: the address Dot connects to"), url)
        }
        fact(
            String(localized: "Secrets it asks for", comment: "A waiting plugin server: the names of the secrets it would be given"),
            server.secrets.isEmpty
                ? String(localized: "None", comment: "A waiting plugin server asks for no secret")
                : server.secrets.joined(separator: ", "))
        if !server.env.isEmpty {
            fact(
                String(localized: "Settings it is given", comment: "A waiting plugin server: its environment values"),
                server.env.map { "\($0.name)=\($0.value)" }.joined(separator: "\n"))
        }
        if !server.headers.isEmpty {
            fact(
                String(localized: "Headers it sends", comment: "A waiting plugin server: the request headers Dot sends it"),
                server.headers.map { "\($0.name): \($0.value)" }.joined(separator: "\n"))
        }
        fact(String(localized: "Plugin folder", comment: "A waiting plugin server: where the plugin is on the Mac"), server.folder)
    }

    private func fact(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(label).textRole(.footnote).foregroundStyle(Tone.secondary)
            Text(verbatim: value).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func approve() async {
        working = true
        defer { working = false }
        problem = nil
        let at: Int = Int(Date.now.timeIntervalSince1970)
        let signature: String
        do throws(PaymentFaceError) {
            signature = try PaymentFace.sign(
                pluginServerApprovalMessage(at: at, digest: server.digest),
                reason: String(localized: "Approve this plugin server.", comment: "Face ID prompt: why approving a plugin server asks"))
        } catch {
            problem = .other(String(localized: "Face ID is needed to approve it; the passcode is not taken here.", comment: "A waiting plugin server: Face ID failed or is off"))
            return
        }
        let answered: McpWaitingView = server
        switch await model.write({ api throws(DaemonRequestError) in try await api.approvePluginServer(answered, at: at, signature: signature) }) {
        case .success:
            dismiss()
            await changed()
        case .failure(let box): problem = box.failure
        }
    }
}
