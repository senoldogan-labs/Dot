import DotEngine
import SwiftUI

/// An action card a run showed (`show_cards`, kind `action`, item 2942; the web's `actioncard.js`): a step only the owner
/// can take in Dot's own screens, as one compact card with the app's mark, its name, one line of what it is for and ONE
/// button. The run names only the action and the app or setting by its id: the mark, name and line come from the phone's
/// own lists (the Connect apps sheet's, the settings pages'), and the button opens the phone's own screen for it, the
/// Connect apps sheet at the app (its Connect takes the daemon's own step, and the daemon says what a phone may start)
/// or the settings page, never an address the run wrote.
///
/// The state is read where the card stands, not kept in it, so it says Connected once the owner is done and says so
/// again after a cold reopen: the daemon is asked as the card appears, when the sheet it opened closes, when the app comes
/// back to the front, and every five seconds while Dot connects the app.
struct ShownActionCard: View {
    let action: ShownAction
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @State private var apps: [ConnectApp] = []
    @State private var opened: Opened?

    private enum Opened: Identifiable {
        case app(String)
        case settings(SettingsPage)
        case apps

        var id: String {
            switch self {
            case .app(let id): "app:\(id)"
            case .settings: "settings"
            case .apps: "apps"
            }
        }
    }

    private var app: ConnectApp? { apps.first { $0.id == action.target } }
    private var setting: ActionSetting? { action.kind == .openSetting ? ActionSetting.of(action.target) : nil }
    private var standing: ActionCardStanding { setting == nil && action.kind == .openSetting ? .nothing : actionCardStanding(action, app: app) }

    var body: some View {
        // The reads hang on a view that is always there: an app's card has no face until its app is read, and the read
        // is what gives it one (a card that hung them on its face never read and never showed).
        Group {
            if action.kind == .turnOn { FreeSearchCard() } else if let face { card(face) } else { Color.clear.frame(height: 0).accessibilityHidden(true) }
        }
        .sheet(item: $opened, onDismiss: { Task { await read() } }) { place in sheet(place) }
        .task { await read() }
        .onChange(of: scenePhase) { if scenePhase == .active { Task { await read() } } }
        .task(id: standing) { if standing == .connecting { await keepReading() } }
    }

    private func card(_ face: ActionFace) -> some View {
        Group {
            if dynamicTypeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: Space.m) {
                    words(face)
                    pill
                }
            } else {
                HStack(spacing: Space.m) {
                    words(face)
                    pill
                }
            }
        }
        .padding(Space.l)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.chatCard, in: rounded(Radius.section - 4))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("shownAction")
    }

    /// The mark, name and line of what the card is about; `nil` until the app is read, and for one the list does not hold.
    private var face: ActionFace? {
        if let setting { return ActionFace(logo: nil, glyph: setting.symbol, name: setting.title, line: setting.line) }
        guard let app else { return nil }
        return ActionFace(logo: app.logo, glyph: app.glyph, name: app.name, line: app.does)
    }

    private func words(_ face: ActionFace) -> some View {
        HStack(alignment: dynamicTypeSize.isAccessibilitySize ? .top : .center, spacing: Space.m) {
            LogoTile(logo: face.logo, glyph: face.glyph, name: face.name, ground: Tone.card)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(face.name).textRole(.body).foregroundStyle(Tone.text).lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
                Text(face.line).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 2)
            }
            Spacer(minLength: 0)
        }
    }

    @ViewBuilder private var pill: some View {
        switch standing {
        case .connected: ConnectPill(title: String(localized: "Connected", comment: "Connect apps: the pill of a connected service"), style: .quiet, action: open)
        case .connecting: ConnectPill(title: String(localized: "Connecting", comment: "Connect apps: the pill of a service Dot is connecting or macOS asks about"), style: .working, action: open)
        case .authorize: ConnectPill(title: String(localized: "Authorize", comment: "Connect apps: the pill of a service whose sign-in ran out; signs in to it again"), style: .accent, action: open)
        case .connect: ConnectPill(title: String(localized: "Connect", comment: "Connect apps: the pill that starts connecting a service"), style: .ink, action: open)
        case .choose: ConnectPill(title: String(localized: "Choose", comment: "Action card: the button that opens a connected app's own page to choose what Dot may reach"), style: .ink, action: open)
        case .open: ConnectPill(title: String(localized: "Open page", comment: "Action card: the button that opens a page of Settings"), style: .ink, action: open)
        case .nothing: EmptyView()
        }
    }

    private func open() {
        if let setting {
            opened = setting.page.map { .settings($0) } ?? .apps
        } else {
            opened = .app(action.target)
        }
    }

    @ViewBuilder private func sheet(_ place: Opened) -> some View {
        switch place {
        case .app(let id): ConnectAppsSheet(opensDetail: id)
        case .apps: ConnectAppsSheet(opensDetail: nil)
        case .settings(let page):
            SettingsSheet(
                start: SettingsStart(path: settingsTrail(page), query: "", editsFirstSchedule: false, connectApps: .closed), close: { opened = nil },
                showsClose: true)
        }
    }

    private func read() async {
        guard action.kind == .connectConnector || action.kind == .chooseScope else { return }
        if case .loaded(let sources) = await model.read({ api throws(DaemonRequestError) in try await api.connectSources() }) { apps = connectApps(sources, words: macWords) }
    }

    /// Asks again every five seconds while Dot connects the app; the task ends with the card or with the state.
    private func keepReading() async {
        while !Task.isCancelled {
            do {
                try await Task.sleep(for: .seconds(5))
            } catch {
                return
            }
            await read()
        }
    }
}

/// What a card shows of its app or setting.
private struct ActionFace {
    let logo: String?
    let glyph: String?
    let name: String
    let line: String
}

/// A setting a card opens, in the phone's own words: its page (`nil` for Connectors, which is the Connect apps sheet).
struct ActionSetting: Equatable {
    let title: String
    let line: String
    let symbol: String
    let page: SettingsPage?

    /// The setting of the daemon's id (`ShownAction.settings`), or `nil` for any other (pure).
    static func of(_ id: String) -> ActionSetting? {
        switch id {
        case "access":
            ActionSetting(
                title: String(localized: "Access", comment: "Settings: the page of what Dot can reach (item 2623)"),
                line: String(localized: "What Dot can reach on your Mac and iPhone", comment: "Access: the line under its title"),
                symbol: "checkmark.shield", page: .access)
        case "browser":
            ActionSetting(
                title: String(localized: "Browser", comment: "Settings: Dot's browser"),
                line: String(localized: "Where Dot browses the web", comment: "Access: the line under Browser"), symbol: "globe", page: .browser)
        case "connectors":
            ActionSetting(
                title: String(localized: "Connect apps", comment: "Home: opens the sheet that connects apps"),
                line: String(localized: "The apps and services Dot works with", comment: "Action card: the line under Connect apps"),
                symbol: "square.grid.2x2", page: nil)
        case "keys":
            ActionSetting(
                title: String(localized: "AI services", comment: "Settings row: the model providers and their API keys"),
                line: String(localized: "The keys of the AI services", comment: "Action card: the line under AI services"), symbol: "key", page: .keys)
        case "schedules":
            ActionSetting(
                title: String(localized: "Scheduled tasks", comment: "Settings row"),
                line: String(localized: "Tasks Dot starts by itself", comment: "Action card: the line under Scheduled tasks"), symbol: "clock", page: .schedules)
        default:
            nil
        }
    }
}

/// Exa's search without a key, by name and in one line: the card in the chat and its switch in Settings › Web search.
let freeSearchName: String = String(localized: "Free Exa search", comment: "Web search: Exa's search without an account or a key")
let freeSearchLine: String = String(
    localized: "No account needed. What Dot searches for goes to Exa.", comment: "Web search: what turning on Exa's free search means")

/// The card Dot shows once, under the first search of a chat (item 4349): one tap turns on Exa's search without a key. It
/// asks the Mac how the switch stands, so a card read again later says so.
private struct FreeSearchCard: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @State private var on: Bool?
    @State private var working: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        let layout = dynamicTypeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: Space.m)) : AnyLayout(HStackLayout(spacing: Space.m))
        VStack(alignment: .leading, spacing: Space.xs) {
            layout {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(freeSearchName).textRole(.body).foregroundStyle(Tone.text)
                    Text(freeSearchLine).textRole(.footnote).foregroundStyle(Tone.secondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if let on {
                    if on {
                        Text(String(localized: "On", comment: "A switch's on state")).textRole(.footnote).foregroundStyle(Tone.secondary)
                    } else {
                        ConnectPill(
                            title: String(localized: "Turn on", comment: "Web search: asks this engine, last"), style: working ? .working : .accent,
                            action: { Task { await turnOn() } }
                        )
                        .disabled(working)
                        .accessibilityIdentifier("freeSearch.turnOn")
                    }
                }
            }
            if let problem { Text(failureWords(problem)).textRole(.footnote).foregroundStyle(Tone.failure) }
        }
        .padding(Space.l)
        .background(Tone.chatCard, in: rounded(Radius.section - 4))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("shownAction")
        .task { await read() }
    }

    private func read() async {
        switch await model.read({ api throws(DaemonRequestError) in try await api.webSearch() }) {
        case .loaded(let view): (on, problem) = (view.exaFree, nil)
        case .failed(let failure): problem = failure
        case .loading: break
        }
    }

    private func turnOn() async {
        working = true
        switch await model.write({ api throws(DaemonRequestError) in try await api.setExaFree(true) }) {
        case .success(let view):
            on = view.exaFree
            problem = nil
        case .failure(let box): problem = box.failure
        }
        working = false
    }
}
