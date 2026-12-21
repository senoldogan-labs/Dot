import DotEngine
import SwiftUI

/// The settings pages (PLAN §27): grouped cards in the order of the owner's reference, the native pages inside:
/// every setting of the Mac's, shown read only where the daemon refuses a phone's key (owner's decision
/// 2026-11-29, items 2205-2214, which replaced §26). A search with synonyms finds any page. On the phone it is
/// the Settings root under the floating bar (item 3615), with no sheet and no close button; a card in a chat
/// that names a setting still opens it as a sheet, with its close button.
struct SettingsSheet: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var path: [SettingsPage]
    @State private var query: String
    @State private var failsafe: Loadable<FailsafeState> = .loading
    @State private var stopProblem: SettingsFailure?
    @State private var releasing: Bool = false
    @State private var owner: String = ""
    /// Why the owner's name could not be read (the card then says "You").
    @State private var ownerProblem: SettingsFailure?
    @State private var connectApps: ConnectAppsOpening
    /// How many notes about the owner wait for them to say whether they are right (item 2297), shown on Memory's row;
    /// 0 until read, and while the read fails (the Memory page says why).
    @State private var toCheck: Int = 0

    let start: SettingsStart
    let close: () -> Void
    /// The close button of the sheet form; the Settings root (item 3615) has none.
    let showsClose: Bool

    init(start: SettingsStart, close: @escaping () -> Void, showsClose: Bool) {
        self.start = start
        self.close = close
        self.showsClose = showsClose
        _path = State(initialValue: start.path)
        _query = State(initialValue: start.query)
        _connectApps = State(initialValue: start.connectApps)
    }

    private var navigationPath: Binding<[SettingsPage]> {
        #if DEBUG
            if VaultOpenMeter.enabled {
                return Binding(get: { path }, set: { next, transaction in
                    VaultOpenMeter.shared.transition(from: path, to: next)
                    $path.transaction(transaction).wrappedValue = next
                })
            }
        #endif
        return $path
    }

    var body: some View {
        NavigationStack(path: navigationPath) {
            Group {
                if query.trimmingCharacters(in: .whitespaces).isEmpty { root } else { results }
            }
            .clearHomeBarAtScrollEnd(!showsClose)
            .navigationDestination(for: SettingsPage.self) { page in
                SettingsDestination(page: page, start: start).pushedPageChrome(!showsClose)
            }
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: String(localized: "Search settings", comment: "Settings: the search field's placeholder"))
            .toolbar {
                if !showsClose {
                    RootTitle(title: String(localized: "Settings", comment: "Title of the settings tab"))
                } else {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(role: .close, action: close) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                            .accessibilityIdentifier("settings.close")
                    }
                }
            }
        }
        .environment(\.clearNestedPushes, !showsClose)
        #if DEBUG
            .overlay(alignment: .topTrailing) { if VaultOpenMeter.enabled { VaultOpenReadout() } }
        #endif
        .task { failsafe = await model.read { api throws(DaemonRequestError) in try await api.failsafe() } }
        .task { await readOwner() }
        .task { await readToCheck() }
        .onChange(of: path) { if path.isEmpty { Task { await readToCheck() } } }
        .sheet(isPresented: Binding(get: { connectApps != .closed }, set: { if !$0 { connectApps = .closed } })) {
            ConnectAppsSheet(opensDetail: connectApps.detail)
        }
    }

    private func readToCheck() async {
        if case .loaded(let page) = await model.read({ api throws(DaemonRequestError) in try await api.memories(limit: 1, offset: 0, order: .changed) }) {
            toCheck = page.toCheck ?? 0
        }
    }

    private func readOwner() async {
        switch await model.read({ api throws(DaemonRequestError) in try await api.assistant() }) {
        case .loaded(let assistant):
            owner = assistant.owner
            ownerProblem = nil
            model.keep(assistant)
        case .failed(let failure): ownerProblem = failure
        case .loading: break
        }
    }

    // MARK: The root list

    /// The one settings sheet of the owner's initials (PLAN §27, item 3617): a headerless group (the owner, Access,
    /// Usage, Saved), then General, Connections, Bots, Devices and System, and a footnote that the rest is on the Mac.
    /// Every row is one line — an outline symbol, the title, a short value the root already has (the Mac's name, the
    /// Access count) and a chevron; no subtitle lines, and no read of its own for a value.
    private var root: some View {
        SettingsScroll(title: String(localized: "Settings", comment: "Title of the settings tab")) {
            if let ownerProblem {
                FailureBanner(failure: ownerProblem, macPlace: String(localized: "Settings › General", comment: "Where on the Mac: the General page"), retry: { Task { await readOwner() } })
            }
            GroupedSection(header: nil, footer: nil) {
                PageRow(page: .profile, systemImage: "person.crop.circle", title: owner.isEmpty ? String(localized: "You", comment: "Settings: the owner's card before their name is read") : owner, description: nil, detail: model.macName)
                    .accessibilityIdentifier("settings.profile")
                // Access holds Permissions, Memory, the vault, the plugins, this Mac and the browser (item 2649): the
                // notes about the owner that wait for a look are counted here, as Memory's row did.
                PageRow(
                    page: .access, systemImage: "checkmark.shield", title: String(localized: "Access", comment: "Settings: the page of what Dot can reach (item 2623)"),
                    description: nil,
                    detail: toCheck == 0 ? nil : String(localized: "\(toCheck) to check", comment: "Settings: notes about the owner saved from a page that wait for them (item 2297)"))
                    .accessibilityIdentifier("settings.access")
                PageRow(page: .usage, systemImage: "chart.bar", title: String(localized: "Usage", comment: "Settings row: the tokens of the last days"), description: nil, detail: nil)
                PageRow(page: .saved, systemImage: "bookmark", title: String(localized: "Saved", comment: "Settings row and page: the pages the owner saved from a chat; also where on the Mac"), description: nil, detail: nil)
            }
            GroupedSection(header: SettingsSection.general.title, footer: nil) {
                PageRow(page: .notifications, systemImage: "bell", title: String(localized: "Notifications", comment: "Settings row"), description: nil, detail: nil)
                PageRow(page: .appearance, systemImage: "paintbrush", title: String(localized: "Appearance", comment: "Settings row"), description: nil, detail: nil)
                PageRow(page: .chat, systemImage: "bubble.left.and.bubble.right", title: String(localized: "Chat", comment: "Settings row: chat preferences"), description: nil, detail: nil)
                    .accessibilityIdentifier("settings.chat")
                PageRow(page: .voice, systemImage: "waveform", title: String(localized: "Voice", comment: "Settings row: voice typing"), description: nil, detail: nil)
                PageRow(page: .general, systemImage: "gearshape", title: String(localized: "General", comment: "Settings row"), description: nil, detail: nil)
            }
            GroupedSection(header: SettingsSection.connections.title, footer: nil) {
                Button { connectApps = .list } label: {
                    ListRow(
                        systemImage: "square.grid.2x2", title: String(localized: "Connect apps", comment: "Home: opens the sheet that connects apps"),
                        description: nil, accessory: .chevron)
                }
                .buttonStyle(RowPressStyle())
                PageRow(page: .channels, systemImage: "envelope", title: String(localized: "Channels", comment: "Settings row: the owner's messaging apps as ways to reach Dot"), description: nil, detail: nil)
                PageRow(page: .keys, systemImage: "key", title: String(localized: "AI services", comment: "Settings row: the model providers and their API keys"), description: nil, detail: nil)
                PageRow(page: .webSearch, systemImage: "magnifyingglass", title: String(localized: "Web search", comment: "Settings row: the engines Dot searches the web with"), description: nil, detail: nil)
            }
            GroupedSection(header: SettingsSection.bots.title, footer: nil) {
                PageRow(page: .schedules, systemImage: "clock", title: String(localized: "Scheduled tasks", comment: "Settings row"), description: nil, detail: nil)
                PageRow(page: .skillsElsewhere, systemImage: "book", title: String(localized: "Skills", comment: "Skills elsewhere: skills section"), description: nil, detail: nil)
                    .accessibilityIdentifier("settings.skills")
                PageRow(page: .agents, systemImage: "person.2", title: String(localized: "Agents", comment: "Title of the agents list"), description: nil, detail: nil)
            }
            GroupedSection(header: SettingsSection.devices.title, footer: nil) {
                PageRow(page: .mac, systemImage: "iphone", title: String(localized: "Devices", comment: "Access row: the phones paired with Dot"), description: nil, detail: nil)
                    .accessibilityIdentifier("settings.devices")
            }
            GroupedSection(header: SettingsSection.system.title, footer: nil) {
                PageRow(page: .maintenance, systemImage: "arrow.triangle.2.circlepath", title: String(localized: "Maintenance", comment: "Settings row: updates and what happens after a restart"), description: nil, detail: nil)
                PageRow(page: .backups, systemImage: "externaldrive", title: BackupsPage.title, description: nil, detail: nil)
                    .accessibilityIdentifier("settings.backups")
                // Health and version is developer mode's (item 3020); the emergency stop's release stays below.
                if model.developerMode {
                    PageRow(page: .system, systemImage: "heart.text.square", title: String(localized: "Health and version", comment: "Settings row: the daemon's health, version, emergency stop"), description: nil, detail: nil)
                    PageRow(page: .problems, systemImage: "exclamationmark.bubble", title: ProblemsPage.title, description: nil, detail: nil)
                        .accessibilityIdentifier("settings.problems")
                }
            }
            stopBlock
            Text(String(localized: "More settings are on your Mac.", comment: "Settings: the quiet footnote at the end; what is set up at the computer is done on the Mac"))
                .textRole(.footnote).foregroundStyle(Tone.tertiary)
                .frame(maxWidth: .infinity, alignment: .center)
            #if DEBUG
                GroupedSection(header: String(localized: "Design", comment: "Settings section of debug builds"), footer: String(localized: "Debug builds only.", comment: "Footer of the debug-only design section")) {
                    NavigationRow(systemImage: "square.grid.2x2", title: String(localized: "Gallery", comment: "Settings row of debug builds: the component gallery"), description: nil, detail: nil) {
                        GalleryIndex()
                    }
                    .accessibilityIdentifier("settings.gallery")
                }
            #endif
        }
    }

    /// While the Mac's emergency stop holds, what holds and how to release it. The phone does not engage it (owner's
    /// decision 2026-11-25): the Mac's own failsafe does.
    @ViewBuilder private var stopBlock: some View {
        if failsafe.value?.engaged == true {
            VStack(alignment: .leading, spacing: Space.s) {
                Notice(tone: .warn, message: String(localized: "Everything is stopped: no task starts, and schedules wait until you start tasks again.", comment: "Settings: the emergency stop holds"), dismiss: nil)
                Button {
                    Task {
                        releasing = true
                        switch await model.write({ api throws(DaemonRequestError) in try await api.releaseFailsafe() }) {
                        case .success(let state): failsafe = .loaded(state)
                        case .failure(let box): stopProblem = box.failure
                        }
                        releasing = false
                    }
                } label: { AppLabel(String(localized: "Release the stop", comment: "Settings: lets Dot work again after the emergency stop"), systemImage: "play.circle", textStyle: .body) }
                .buttonStyle(SecondaryButtonStyle())
                .disabled(releasing)
            }
        }
        if let stopProblem {
            FailureBanner(failure: stopProblem, macPlace: String(localized: "Settings › System", comment: "Where on the Mac: the System page"), retry: nil)
        }
    }

    // MARK: Search

    private var results: some View {
        let index: [(SettingsEntry, SettingsPage)] = settingsIndex(developerMode: model.developerMode).filter { listsPage($0.1, developerMode: model.developerMode) }
        let pages: [String: SettingsPage] = Dictionary(uniqueKeysWithValues: index.map { ($0.0.id, $0.1) })
        let found: [SettingsEntry] = searchSettings(query, in: index.map(\.0))
        return Group {
            if found.isEmpty {
                SearchEmptyState(query: query).background(Tone.ground)
            } else {
                SettingsScroll(title: String(localized: "Settings", comment: "Title of the settings tab")) {
                    GroupedSection(header: nil, footer: nil) {
                        ForEach(found) { entry in
                            if let page = pages[entry.id] {
                                Button {
                                    if page == .connectApps { connectApps = .list }
                                    else { path = settingsTrail(page) }
                                } label: {
                                    ListRow(systemImage: nil, title: entry.title, description: entry.path.isEmpty ? nil : entry.path, accessory: .chevron)
                                }
                                .buttonStyle(RowPressStyle())
                            }
                        }
                    }
                }
            }
        }
    }

}

/// The page of a Settings row, wherever a stack opens it (the settings sheet, a bot's profile).
struct SettingsDestination: View {
    let page: SettingsPage
    let start: SettingsStart

    var body: some View {
        switch page {
        case .access: AccessPage()
        case .mac: MacPage()
        case .notifications: NotificationsPage()
        case .profile: ProfilePage()
        case .general: GeneralPage()
        case .appearance: AppearancePage()
        case .chat: ChatSettingsPage(opensAtReactions: start.opensChatAtReactions)
        case .voice: VoicePage()
        case .schedules: SchedulesPage(editsFirst: start.editsFirstSchedule, createsNew: start.createsSchedule, scope: .all)
        case .unscheduled: UnscheduledPage()
        case .saved: SavedPage()
        case .savedOutput(let id): SavedViewerPage(id: id)
        case .rules: RulesPage()
        case .memory: MemoryPage()
        case .memoryTrash: MemoryTrashPage()
        case .vault: VaultPage()
        case .agents: AgentsHome()
        case .system: SystemPage()
        case .usage: UsagePage()
        case .backups: BackupsPage()
        case .maintenance: MaintenancePage()
        case .problems: ProblemsPage()
        case .keys: KeysPage()
        case .key(let name): KeyPage(name: name)
        case .channels: ChannelsPage()
        case .webSearch: WebSearchPage()
        case .skillsElsewhere: SkillsElsewherePage(opensFirstFold: start.opensSkillFold)
        case .snapshots: SnapshotsPage()
        case .speed: SpeedPage()
        case .licences: LicencesPage()
        case .connectApps: EmptyView()
        case .plugins: InstalledPluginsPage(startsOn: start.showsInstalledPlugins ? .installed : .all)
        case .plugin(let id): PluginPage(id: id)
        case .browser: BrowserSettingsPage()
        }
    }
}

/// Where Settings opens: its stack, its search, and (fixtures of debug builds) a sheet or a write made at once.
struct SettingsStart: Equatable, Sendable {
    let path: [SettingsPage]
    let query: String
    let editsFirstSchedule: Bool
    /// The debug scene opens the new-schedule sheet at once (item 3563).
    var createsSchedule: Bool = false
    /// The debug scene opens Chat scrolled to its Reactions section (item 3566).
    var opensChatAtReactions: Bool = false
    let connectApps: ConnectAppsOpening
    /// Opens the first skill's fold on Settings › Skills elsewhere, for its scene (item 3564).
    var opensSkillFold: Bool = false
    /// Opens the plugin gallery on the Installed filter, for its scene (item 3614).
    var showsInstalledPlugins: Bool = false
}

/// Whether Settings opens with Connect apps shown, and on which service's detail.
enum ConnectAppsOpening: Equatable, Sendable {
    case closed
    case list
    case detail(String)

    var detail: String? {
        if case .detail(let id) = self { return id }
        return nil
    }
}

/// How the link to the Mac stands, in one word.
func transportWord(_ transport: Transport) -> String {
    switch transport {
    case .up: String(localized: "Connected", comment: "Settings: the Mac answers")
    case .connecting: String(localized: "Connecting…", comment: "Settings: the link to the Mac is being opened")
    case .reconnecting: String(localized: "Reconnecting…", comment: "Chat subtitle: the link to the Mac broke and is being opened again")
    case .offline: String(localized: "Offline", comment: "Chat subtitle: the phone has no link")
    case .keyRefused: String(localized: "Key refused", comment: "Settings: the Mac no longer takes this phone's key")
    case .daemonTooOld: String(localized: "Update Dot on your Mac", comment: "Chat subtitle: the Mac runs a Dot too old for this app")
    case .notYourDot: String(localized: "This address did not prove this phone's key", comment: "The saved address did not prove it holds this phone's key, so the key was not sent: moved, or this phone was removed on the Mac")
    }
}

/// Every place the search finds, with the page it opens: the native pages, each with synonyms in English (whatever the
/// app's language, as the web's words) and in the app's language.
/// The pages only developer mode lists (item 3020): off, their rows and their search entries are left out. Diagnostics is
/// a row of Maintenance, which leaves it out itself.
let developerPages: Set<SettingsPage> = [.system, .speed, .problems]

/// Whether Settings lists `page` while developer mode is `developerMode`. Pure.
func listsPage(_ page: SettingsPage, developerMode: Bool) -> Bool {
    developerMode || !developerPages.contains(page)
}

/// The same localized headings are shown on the Settings root and under its search results.
enum SettingsSection {
    case general, connections, bots, devices, system

    var title: String {
        switch self {
        case .general: String(localized: "General", comment: "Settings section: this phone's preference pages")
        case .connections: String(localized: "Connections", comment: "Settings section: the apps, channels and services Dot connects to")
        case .bots: String(localized: "Bots", comment: "Settings section: schedules, skills and agents")
        case .devices: String(localized: "Devices", comment: "Settings section: the paired Mac and phones")
        case .system: String(localized: "System", comment: "Settings section: health, version")
        }
    }
}

/// The entries of the settings search. Off, developer mode (item 3020) leaves out of Maintenance's synonyms the words of
/// the pages it does not list there (versions, performance, battery, hangs, crashes).
func settingsIndex(developerMode: Bool) -> [(SettingsEntry, SettingsPage)] {
    // The headerless group's pages have no section label; their parent page names remain searchable.
    let access = String(localized: "Access", comment: "Settings: the page of what Dot can reach (item 2623)")
    func entry(_ id: String, _ title: String, _ section: SettingsSection?, _ english: String, _ local: String, _ page: SettingsPage) -> (SettingsEntry, SettingsPage) {
        let synonyms = accessPages.contains(page) ? [english, local, "access", access] : [english, local]
        return (SettingsEntry(id: id, title: title, path: section?.title ?? "", synonyms: synonyms), page)
    }
    // Plugin searches belong to the catalogue too; Access still shows plugin status.
    let connectWords: String = [
        String(localized: "connectors apps services accounts", comment: "Settings search synonyms of Connect apps (space separated)"),
        String(localized: "plugins installed versions revert", comment: "Settings search synonyms of Plugins (space separated)"),
        String(localized: "Install", comment: "Plugin proposal: installs it"),
        String(localized: "Manage plugins", comment: "Connect apps: opens plugin management"),
    ].joined(separator: " ")
    let scheduleTitle = String(localized: "Scheduled tasks", comment: "Settings row")
    var all: [(SettingsEntry, SettingsPage)] = [
        entry(
            "mac", String(localized: "Devices", comment: "Access row: the phones paired with Dot"), .devices, "devices phone this mac connection tailscale address key pair diagnose network status proof",
            String(localized: "connection tailscale address key pair diagnose network", comment: "Settings search synonyms of This Mac (space separated)"), .mac),
        entry(
            "notifications", String(localized: "Notifications", comment: "Settings row"), .general, "push alerts banner needs you done ready",
            String(localized: "push alerts banner", comment: "Settings search synonyms of Notifications (space separated)"), .notifications),
        entry(
            "profile", String(localized: "Profile", comment: "Settings: the owner’s profile page"), nil, "name owner assistant paired mac",
            String(localized: "name owner assistant paired mac", comment: "Settings search synonyms of Profile (space separated)"), .profile),
        entry(
            "general", String(localized: "General", comment: "Settings row"), .general,
            "language timestamps clock follow-up queue steer confirmations voice dictation messages send return enter keyboard newline",
            [
                String(localized: "language timestamps clock queue steer confirmations voice dictation", comment: "Settings search synonyms of General (space separated)"),
                String(localized: "messages send return enter keyboard newline", comment: "Settings search synonyms of General: the send key (space separated)"),
            ].joined(separator: " "), .general),
        entry(
            "appearance", String(localized: "Appearance", comment: "Settings row"), .general,
            "theme dark light mode text size font tool calls zen streaming reading width color palette bubble plain messages lists density compact comfortable rows spacing tight",
            [
                String(localized: "theme dark light mode text size font steps zen streaming", comment: "Settings search synonyms of Appearance (space separated)"),
                String(localized: "lists density compact comfortable rows spacing tight", comment: "Settings search synonyms of Appearance: the list density (space separated)"),
            ].joined(separator: " "), .appearance),
        entry(
            "chat", String(localized: "Chat", comment: "Settings row: chat preferences"), .general, "haptics vibration reactions follow ups",
            String(localized: "haptics vibration reactions", comment: "Settings search synonyms of Chat (space separated)"), .chat),
        entry(
            "voice", String(localized: "Voice", comment: "Settings row: voice typing"), .general, "voice dictation microphone transcribe speech bluetooth airpods carplay",
            String(localized: "voice dictation microphone transcribe speech", comment: "Settings search synonyms of Voice (space separated)"), .voice),
        entry(
            "schedules", scheduleTitle, .bots, "schedules cron repeat morning brief loops automations",
            String(localized: "schedules repeat morning brief", comment: "Settings search synonyms of Scheduled tasks (space separated)"), .schedules),
        entry(
            "rules", String(localized: "Permissions", comment: "Settings row: the approval mode and the rules"), nil, "rules permissions approvals policy ask safety allow deny sandbox checker judge typesafe free mode",
            String(localized: "permissions approvals policy ask safety safe box checker free mode", comment: "Settings search synonyms of Rules (space separated)"), .rules),
        entry(
            "memory", String(localized: "Memory", comment: "Settings row"), nil, "notes remember search proposals pin trash restore forget about me owner facts",
            String(localized: "notes remember proposals pin trash restore forget about me", comment: "Settings search synonyms of Memory (space separated)"), .memory),
        entry(
            "vault", String(localized: "Vault", comment: "Settings row: Dot's logins, cards and contact details"), nil,
            "vault passwords logins cards credit card contacts address keychain sign in",
            String(localized: "passwords logins cards contacts address keychain", comment: "Settings search synonyms of Vault (space separated)"), .vault),
        entry(
            "agents", String(localized: "Agents", comment: "Title of the agents list"), .bots, "agent agents helpers chat",
            String(localized: "agent agents bots bots helpers chat", comment: "Settings search synonyms of Agents (space separated)"), .agents),
        entry(
            "system", String(localized: "Health and version", comment: "Settings row: the daemon's health, version, emergency stop"), .system,
            "daemon health emergency stop version uptime failsafe", String(localized: "health emergency stop version", comment: "Settings search synonyms of System (space separated)"), .system),
        entry(
            "usage", String(localized: "Usage", comment: "Settings row: the tokens of the last days"), nil, "usage tokens days stats",
            String(localized: "usage word pieces tokens days", comment: "Settings search synonyms of Usage (space separated)"), .usage),
        entry(
            "backups", BackupsPage.title, .system, "backup copies restore recovery",
            String(localized: "backup copies restore recovery", comment: "Settings search synonyms of Backups (space separated)"), .backups),
        entry(
            "maintenance", String(localized: "Maintenance", comment: "Settings row: updates and what happens after a restart"), .system,
            developerMode
                ? "updates versions resume restart continue claude opencode cli performance battery hangs crashes data desktop app login menu language"
                : "updates resume restart continue claude opencode cli data desktop app login menu language",
            developerMode
                ? String(localized: "updates versions resume restart continue performance battery hangs crashes desktop app login language", comment: "Settings search synonyms of Maintenance (space separated)")
                : String(localized: "updates resume restart continue desktop app login language", comment: "Settings search synonyms of Maintenance (space separated), developer mode off"),
            .maintenance),
        entry(
            "channels", String(localized: "Channels", comment: "Settings row: the owner's messaging apps as ways to reach Dot"), .connections,
            "channels imessage messages sms progress check now paired number",
            String(localized: "channels imessage messages progress", comment: "Settings search synonyms of Channels (space separated)"), .channels),
        entry(
            "web-search", String(localized: "Web search", comment: "Settings row: the engines Dot searches the web with"), .connections,
            "web search engine google duckduckgo brave tavily exa serper searxng order key",
            String(localized: "web search engine order key", comment: "Settings search synonyms of Web search (space separated)"), .webSearch),
        entry(
            "skills-elsewhere", String(localized: "Skills", comment: "Skills elsewhere: skills section"), .bots,
            "skills other agents claude code codex import found elsewhere",
            String(localized: "skills other ai apps import", comment: "Settings search synonyms of From other agents (space separated)"), .skillsElsewhere),
        entry("problems", ProblemsPage.title, .system, "repair failures errors", "", .problems),
        entry(
            "snapshots", String(localized: "Snapshots", comment: "Settings: capturing a Mac window for a message (item 2213)"), .system,
            "snapshots capture screenshot window command double tap shortcut",
            String(localized: "snapshots capture screenshot window shortcut", comment: "Settings search synonyms of Snapshots (space separated)"), .snapshots),
        entry(
            "speed", String(localized: "Speed", comment: "Settings: how long Dot's work takes (item 2214)"), .system, "speed slow latency seconds performance stages",
            String(localized: "speed slow seconds", comment: "Settings search synonyms of Speed (space separated)"), .speed),
        entry(
            "licences", String(localized: "Open source licences", comment: "Settings: the licences of what Dot uses (item 2214)"), .system,
            "licences licenses open source packages about", String(localized: "licences open source packages", comment: "Settings search synonyms of Open source licences (space separated)"), .licences),
        entry(
            "browser", String(localized: "Browser", comment: "Access row: the Chrome Dot works in"), nil, "browser chrome profile sign in headless window pages site data",
            String(localized: "browser chrome profile sign in", comment: "Settings search synonyms of Browser (space separated)"), .browser),
        entry(
            "connect-apps", String(localized: "Connect apps", comment: "Title of the Connect apps sheet"), .connections, "connectors connect apps services mcp accounts google github slack notion plugins extensions gallery install versions revert remove trash",
            connectWords, .connectApps),
        // Access is an overview of the other pages (item 2623): listed last, so a word such as "passwords" finds
        // the page that holds them first, and Access after it.
        entry(
            "access", String(localized: "Access", comment: "Settings: the page of what Dot can reach (item 2623)"), nil,
            "access permissions connect contacts calendar location mail passwords devices browser",
            String(localized: "permissions connect contacts calendar location", comment: "Settings search synonyms of Access (space separated)"), .access),
    ]
    for link in ScheduleLink.links {
        all.append(entry(link.id, link.title, .bots, "scheduled tasks " + link.keywords, [scheduleTitle, ScheduleLink.heading].joined(separator: " "), link.page))
    }
    all.append(keysIndexEntry(section: .connections))
    return all
}
