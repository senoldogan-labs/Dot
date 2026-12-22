import DotEngine
import SwiftUI

/// Settings › Channels (item 2208), the phone's side of the web's Settings › Channels: the iMessage channel as it stands
/// (on or off, the numbers and addresses paired, what keeps it from working) with Check now, the switch that has a run
/// started from a channel tell its progress. The channel's switch and its numbers are a way into Dot,
/// which the daemon answers to the Mac's own token alone (item 670): the phone shows them and says where they are set.
/// Read once when the page opens and on pull to refresh; no polling.
struct ChannelsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<ChannelsView> = .loading
    @State private var problem: SettingsFailure?
    @State private var told: String?
    @State private var busy: Bool = false

    private let macPlace: String = String(localized: "Dot Pair", comment: "Where on the Mac: the app that sets iMessage up")

    var body: some View {
        SettingsScroll(title: String(localized: "Channels", comment: "Settings row: the owner's messaging apps as ways to reach Dot")) {
            if let problem { FailureBanner(failure: problem, macPlace: macPlace, retry: nil) }
            if let told { Notice(tone: .info, message: told, dismiss: { self.told = nil }) }
            LoadedPage(state: state, macPlace: macPlace, retry: { Task { await load() } }) { view in
                imessage(view.imessage)
                GroupedSection(
                    header: nil,
                    footer: String(
                        localized: "A task you start from a message tells what it does in a few messages while it works.",
                        comment: "Channels: what the progress switch does")
                ) {
                    ToggleRow(
                        systemImage: "text.bubble", title: String(localized: "Progress messages", comment: "Channels: the switch of a run's progress messages"),
                        description: nil, isOn: Binding(get: { view.progress }, set: { on in Task { await switchProgress(on) } }), footnote: nil
                    )
                    .disabled(busy)
                    .accessibilityIdentifier("channels.progress")
                }
            }
        }
        .task { await load() }
        .refreshable { await load() }
    }

    @ViewBuilder private func imessage(_ channel: ImessageSummary) -> some View {
        GroupedSection(
            header: "iMessage",
            footer: String(
                localized: "Switching iMessage on or off and pairing a number are done on your Mac, in Dot Pair: a paired number's messages run as your own words.",
                comment: "Channels: why the iMessage switch and numbers are read only on the phone")
        ) {
            ListRow(
                systemImage: "message", title: String(localized: "Messages to Dot", comment: "Channels: the iMessage channel's state"), description: channel.problem,
                accessory: .detail(channel.on ? String(localized: "On", comment: "A switch's on state") : String(localized: "Off", comment: "A switch's off state")))
                .accessibilityIdentifier("channels.imessage")
            ForEach(channel.handles, id: \.self) { handle in
                ListRow(systemImage: "person.crop.circle", title: handle, description: nil, accessory: .none)
            }
            Button {
                Task { await check() }
            } label: {
                ListRow(systemImage: "arrow.clockwise", title: String(localized: "Check now", comment: "Channels: looks at Messages at once"), description: nil, accessory: .none)
            }
            .buttonStyle(RowPressStyle())
            .disabled(busy || !channel.on)
            .accessibilityIdentifier("channels.check")
        }
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.channels() }
    }

    private func switchProgress(_ on: Bool) async {
        await write(told: nil) { api throws(DaemonRequestError) in try await api.setChannelProgress(on) }
    }

    private func check() async {
        await write(told: String(localized: "Messages checked.", comment: "Channels: Check now looked at Messages")) { api throws(DaemonRequestError) in
            try await api.checkImessage()
        }
    }

    private func write(told words: String?, _ call: (DaemonAPI) async throws(DaemonRequestError) -> ChannelsView) async {
        busy = true
        switch await model.write(call) {
        case .success(let view):
            state = .loaded(view)
            problem = nil
            told = words
        case .failure(let box): problem = box.failure
        }
        busy = false
    }
}
