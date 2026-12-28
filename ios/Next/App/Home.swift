import DotEngine
import SwiftUI
import UIKit

// The home (PLAN §27, item 1881; item 3615): two roots under a floating glass bar — Chats (Dot's plain row
// pinned at the top, then one row per agent, item 3625) and Settings as a root of its own, no sheet and no close
// button; between them the way to the Mac's screen (item 4131). At the bottom of Chats the search of bots, chats and
// words; beside the bar the
// round write button, a long press opening the picker of bots (item 3573), whose foot makes a bot or a group
// chat (a team) — the top-right "+" of before slice 2 stands there now.

/// The app's shell: the home, a bot's chat pushed from it (the iPad: the home as the sidebar, the chat as the detail),
/// and the sheets the home opens.
struct HomeShell: View {
    let opensFirstChat: Bool
    /// A cold launch with no scene named: the chat last open comes back once (item 3444). A named scene shows what
    /// it names and restores nothing; a chat it opens is still noted as the last one.
    let restoresLastChat: Bool
    /// Settings alone at launch (the screenshot harness and the Settings UI tests, debug scenes), at this start.
    let settings: SettingsStart?
    /// The search a debug scene opens with (item 3577), nil in the app.
    var startsSearch: String? = nil
    /// The root a debug scene opens on (item 3615); the app opens on Chats.
    let initialTab: HomeTab
    /// Where the Settings root opens for a debug scene (item 3615), its root in the app.
    let initialSettings: SettingsStart?
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.horizontalSizeClass) private var sizeClass: UserInterfaceSizeClass?
    @State private var selection: BotRoute?
    /// The root standing (item 3615): Chats or Settings.
    @State private var tab: HomeTab
    /// The Mac's screen stands over the home (item 4131): only the bar's tap opens it, never a launch.
    @State private var watchesMac: Bool = false
    /// Where the Settings root stands (item 3615): a first step or ⌥⌘A names its page, counted so naming the
    /// same page again retargets the root as ⌥⌘A retargeted the sheet (item 3556).
    @State private var settingsStart: SettingsStart
    @State private var settingsEpoch: Int = 0
    /// The chat a notification or a link opened while Settings stood (item 3648): Back from it returns there.
    @State private var openedOverSettings: BotRoute?
    /// Returns from the Settings root, counted (item 3595): Home's first steps card reads again on each return.
    @State private var settingsReturns: Int = 0
    /// Times something the owner tapped closed what stands over the home, counted, for the list's own sheet (item 3932).
    @State private var sheetsClosed: Int = 0
    /// The keyboard stands (item 3615): the floating bar hides while it does.
    @State private var keyboardUp: Bool = false
    /// The chats pushed inside the Settings root (item 3669): the floating bar hides over them, as it does over
    /// a chat pushed from Chats.
    @State private var settingsChatPush: SettingsChatPush = SettingsChatPush()
    /// ⌘K asked HomeList for its search field, counted so a repeat asks again (item 3556).
    @State private var searchFocusRequest: Int = 0
    /// ⇧⌘O asked Dot's screen for its empty new chat, counted the same way (item 3556).
    @State private var newChatRequest: NewChatRequest = NewChatRequest(bot: dotAgentId, count: 0)
    /// The colour scheme ⇧⌥⌘A cycles, kept where Appearance keeps it (item 3556).
    @AppStorage(PrefKey.colorScheme) private var schemeRaw: String = ColorSchemeChoice.system.rawValue
    @State private var showsNewBot: Bool = false
    /// The write picker Home's write button opens (items 3573 and 3951).
    @State private var showsWritePicker: Bool = false
    @State private var showsNewTeam: Bool = false
    /// The run a push or a link named that the Mac could not be asked for, and the toast that offers to try again.
    @State private var openFailed: RunRequest?
    @State private var toast: ToastMessage?
    /// A toast said while a sheet stood over the shell.
    @State private var toastUnderSheet: ToastMessage?
    /// Dot's welcome streamed once for an empty Dot (item 2185): forgotten once a chat exists, so an empty Dot again streams it again.
    @AppStorage(PrefKey.welcomeStreamed) private var welcomeStreamed: Bool = false
    /// The cold launch's one restore (item 3444) has been settled: opened, refused, or overtaken by the owner's own
    /// tap or a push. Until then the empty selection is the launch's, not the owner leaving to Home.
    @State private var lastChatGate = LastChatGate()
    /// The start screen choice (item 3619): with nothing to restore it picks the root this launch stands on
    /// (item 3615's tab), or pushes Dot's chat.
    @AppStorage(PrefKey.startScreen) private var startScreenRaw: String = StartScreenChoice.chats.rawValue

    init(
        opensFirstChat: Bool, restoresLastChat: Bool, settings: SettingsStart?, startsSearch: String? = nil,
        initialTab: HomeTab, initialSettings: SettingsStart?
    ) {
        self.opensFirstChat = opensFirstChat
        self.restoresLastChat = restoresLastChat
        self.settings = settings
        self.startsSearch = startsSearch
        self.initialTab = initialTab
        self.initialSettings = initialSettings
        _tab = State(initialValue: initialTab)
        _settingsStart = State(
            initialValue: initialSettings ?? SettingsStart(path: [], query: "", editsFirstSchedule: false, connectApps: .closed))
    }

    var body: some View {
        if let settings {
            SettingsSheet(start: settings, close: {}, showsClose: true)
        } else {
            home
        }
    }

    private var home: some View {
        shell
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in keyboardUp = true }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in keyboardUp = false }
        .onChange(of: tab) { old, new in
            if old == .settings, new != .settings { settingsReturns += 1 }
            settingsStart = settingsStartAfterSwitch(from: old, to: new, start: settingsStart)
        }
        .onChange(of: settingsEpoch) { settingsChatPush.reset() }
        .onChange(of: selection) { old, new in
            if new == nil, let old, old == openedOverSettings { tab = .settings }
            if new != openedOverSettings { openedOverSettings = nil }
        }
        .focusedSceneValue(\.phoneKeys, PhoneKeyActions(
            search: { keySearch() }, newChat: { keyNewChat() }, appearance: { keyAppearance() }, cycleScheme: { keyCycleScheme() }))
        .fullScreenCover(isPresented: $watchesMac) { WatchMacScreen(close: { watchesMac = false }) }
        .sheet(isPresented: $showsNewBot) {
            NewBotSheet(
                made: { record in
                    showsNewBot = false
                    tab = .chats
                    selection = BotRoute(bot: record.id, thread: nil, find: nil)
                }, close: { showsNewBot = false })
        }
        .sheet(isPresented: $showsWritePicker) {
            WritePickerSheet(
                openMain: { bot in openWrite(bot, newChat: false) }, openNew: { bot in openWrite(bot, newChat: true) },
                newBot: { showsWritePicker = false; afterGoing { showsNewBot = true } },
                newTeam: { showsWritePicker = false; afterGoing { showsNewTeam = true } },
                close: { showsWritePicker = false })
        }
        .onChange(of: model.list.ordered.isEmpty, initial: true) { _, empty in
            if !empty && welcomeStreamed { welcomeStreamed = false }
        }
        .sheet(isPresented: $showsNewTeam) {
            NewTeamSheet(
                made: { team in
                    showsNewTeam = false
                    tab = .chats
                    // The new group chat opens as a new bot's chat does (item 2277): its empty chat, under its own header.
                    selection = BotRoute(bot: team.id, thread: nil, find: nil)
                }, close: { showsNewTeam = false })
        }
        .task { await model.loadAgents() }
        .task { await model.loadTeams() }
        // Once for each time the Mac comes back: a read that fails again leaves the value as it is.
        .onChange(of: model.missesBotsItCanRead) { _, missed in
            if missed { Task { await model.readMissedBots() } }
        }
        .task(id: model.requestedRun) { [request = model.requestedRun] in
            guard let request, !Task.isCancelled, model.requestedRun == request, model.settingsAPI != nil else { return }
            let run: String = request.run
            let stoodOn: HomePlace = place
            // A push, a link and Activity open a run through one resolver (item 2845): the chat at the top of its
            // delegations; an older payload with only the run's id is enough.
            switch await model.resolveRun(run, rootThread: nil) {
            case .success(let target):
                guard !Task.isCancelled, model.requestedRun == request else { return }
                if model.goneChats.contains(target.thread) {
                    say(ToastMessage(
                        id: UUID(), text: String(localized: "This chat was deleted", comment: "Chat subtitle: the chat was deleted on the Mac or the web"),
                        systemImage: "exclamationmark.triangle", actionTitle: nil))
                } else if !place.ownerMoved(from: stoodOn) {
                    // A tap is a new arrival even at the chat already open (item 4038): its screen is made again.
                    let route: BotRoute = model.route(forRunOf: target.agent, in: target.thread).arriving(request.id).atTask(target.task)
                    openedOverSettings = tab == .settings && sizeClass != .regular ? route : nil
                    tab = .chats
                    closeSheets()
                    selection = route
                }
            case .failure(let box):
                guard !Task.isCancelled, model.requestedRun == request else { return }
                PhonePush.log.warning("Could not open the notified run run=\(run, privacy: .public) failure=\(String(describing: box.failure), privacy: .private)")
                // A link whose chat is gone lands on Home (item 3450); a push's failure leaves the screen as it is.
                if !place.ownerMoved(from: stoodOn) { selection = request.selectionOnFailure(selection) }
                // The Mac out of reach says so, with a Retry that opens the run again; other refusals say why.
                openFailed = request
                say(ToastMessage(
                    id: UUID(), text: failureWords(box.failure), systemImage: "exclamationmark.triangle",
                    actionTitle: box.failure == .unreachable ? String(localized: "Retry", comment: "Toast action: tries again to open the run that could not be reached") : nil))
            }
            model.finishRunRequest(request)
        }
        // A notification about no chat (item 3930): the page the Mac names. It waits for the paired Mac as a run does.
        .onChange(of: placeAsked, initial: true) { _, request in
            guard let request else { return }
            model.finishPlaceRequest(request)
            open(request.place)
        }
        // The app icon's number is how many chats wait, while the list is the Mac's own: an alert sets it, nothing took it back.
        .onChange(of: model.iconCount, initial: true) { _, count in
            if let count { DeliveredNotices.setIconCount(count) }
        }
        // A chat link or a notification of another Mac (items 3450 and 3657): Home, and words that name the other Mac, not this phone's pairing.
        .onChange(of: model.anotherMacLink, initial: true) { _, link in
            guard let link, model.anotherMacLink == link else { return }
            model.finishAnotherMacLink(link)
            tab = .chats
            selection = nil
            say(ToastMessage(
                id: UUID(),
                text: String(
                    localized: "This is for a different Mac than the one paired with this phone.",
                    comment: "Toast: a chat link or a notification opened on the phone belongs to a Mac this phone is not paired with"),
                systemImage: "exclamationmark.triangle", actionTitle: nil))
        }
        .onChange(of: sheetOpen) { _, open in
            guard !open, let held = toastUnderSheet else { return }
            toastUnderSheet = nil
            toast = held
        }
        .toastHost($toast, seconds: 8) { _ in
            if let request = openFailed { model.requestRun(request.run, source: request.source) }
        }
        // Files a whole-phone rewind recovery could not put back, named once (item 3578); their notes stay held.
        .onChange(of: model.rewindLeftNotice, initial: true) { _, notice in
            guard let notice else { return }
            model.rewindLeftNotice = nil
            toast = ToastMessage(id: UUID(), text: notice, systemImage: "arrow.uturn.backward", actionTitle: nil)
        }
        // Back on the home: the agents' home chats (outside the list's window) are read again, so a chat read stops
        // counting as unread.
        // The teams too (item 2244): a team Dot made in a chat showed only after the app was opened again.
        .onChange(of: selection == nil) { _, home in
            if home {
                Task {
                    await model.loadAgents()
                    await model.loadTeams()
                }
            }
        }
        // `initial`: the rows may be read before the home is first drawn, and the first chat opens then too.
        .onChange(of: model.list.rows.count, initial: true) { _, count in
            if opensFirstChat, selection == nil, count > 0 { selection = BotRoute(bot: dotAgentId, thread: model.list.ordered.first?.summary.id, find: nil) }
        }
        // The chat last open, once the list as first read (the cache, or the Mac's answer) can say whether it is
        // still there (item 3444). A push or a link that opened the app is already asking by then, and wins.
        .onChange(of: launchSignal, initial: true) { _, signal in
            if restoresLastChat, lastChatGate.take(signal) { restoreLastChat() }
        }
        .onChange(of: selection) { _, route in
            if route == nil, restoresLastChat, lastChatGate.settled {
                // Back on Home: the owner left the chat, so the next launch lands here too.
                LastChatStore.clear()
            }
        }
    }

    /// The root standing (item 3615), each owning its stack: Settings is the settings pages themselves, their own
    /// stack with its title and search, no sheet and no close button. Chats is the home list, in the split whose detail
    /// is a bot's chat. The system's tab view keeps the two stacks as they were
    /// left (item 3648: the open page, the search, the scroll) and tells each when it leaves the screen; its own bar
    /// is hidden for the floating bar, each root's bottom inset over the home indicator: a chat pushed over the root
    /// covers it, and the keyboard hides it (`homeTabBarShows`).
    private var shell: some View {
        TabView(selection: .constant(tab == .settings)) {
            Tab(value: false) {
                chatsRoot.toolbar(.hidden, for: .tabBar)
            } label: { EmptyView() }
            Tab(value: true) {
                settingsRoot.toolbar(.hidden, for: .tabBar)
            } label: { EmptyView() }
        }
    }

    private var settingsRoot: some View {
        SettingsSheet(start: settingsStart, close: {}, showsClose: false)
            .id(settingsEpoch)
            .environment(\.settingsChatPush, settingsChatPush)
            .floatingHomeBar(visible: homeTabBarShows(chatPushed: settingsChatPush.chatPushed, keyboardUp: keyboardUp)) {
                // A tap on Settings while it stands opens its own page, as a tap on a standing tab does everywhere.
                HomeTabBar(tab: Binding(get: { tab }, set: { asked in
                    if asked == .settings { openSettings(SettingsStart(path: [], query: "", editsFirstSchedule: false, connectApps: .closed)) } else { tab = asked }
                }), watchMac: { watchesMac = true }) { writeButton }
            }
    }

    private var chatsRoot: some View {
        AdaptiveSplit(selection: $selection) {
            HomeList(
                selection: $selection, searchFocusRequest: searchFocusRequest, ownerNavigated: { lastChatGate.ownerNavigated() },
                slashFocusesSearch: tab != .settings && selection == nil && !sheetOpen,
                openSettings: openSettings, settingsReturns: settingsReturns, sheetsClosed: sheetsClosed,
                startsSearch: startsSearch)
                .textArea(.list)
                .floatingHomeBar(visible: homeTabBarShows(chatPushed: sizeClass != .regular && selection != nil, keyboardUp: keyboardUp)) {
                    HomeTabBar(tab: $tab, watchMac: { watchesMac = true }) { writeButton }
                }
        } detail: { route in
            // One screen per route, as the phone's push makes it: a bot's held and chosen chats never carry to another
            // bot on the iPad's detail column (item 1923's review).
            BotChatScreen(
                route: route, back: { selection = nil },
                // The chat on screen is the one a cold launch comes back to (item 3444); the empty chat, none.
                noteShown: { owner, thread in
                    if let thread { model.noteLastChat(bot: owner, thread: thread) } else { model.noteNoChatOpen() }
                },
                newChatRequest: newChatRequest)
                .id(route)
        } placeholder: {
            EmptyState(
                title: String(localized: "No chat open", comment: "iPad detail column when no chat is selected"), systemImage: "bubble.left.and.bubble.right",
                detail: String(localized: "Pick a bot on the left, or make a new one.", comment: "iPad detail column when no bot is selected"), actionTitle: nil,
                action: {}
            )
            .background(Tone.ground)
        }
    }

    /// The round write button beside the bar (items 3573 and 3615), on every root.
    private var writeButton: some View {
        let dot: Bot? = model.bots.first { $0.isDot }
        return WriteButton(dotName: dot?.record.name, openDot: {
            tab = .chats
            if let dot {
                selection = BotRoute(bot: dot.id, thread: dot.rowChat(muted: model.mutedBots.contains(dot.id)).thread, find: nil)
            } else {
                selection = BotRoute(bot: dotAgentId, thread: nil, find: nil)
            }
        }, openPicker: {
            showsWritePicker = true
            Task { await model.loadAgents() }
        })
    }

    /// Opens the Settings root at a start (items 3556, 3595 and 3615): a first step names its page, ⌥⌘A
    /// Appearance; naming a page again retargets the root there.
    private func openSettings(_ start: SettingsStart) {
        settingsStart = start
        settingsEpoch += 1
        tab = .settings
    }

    private var placeAsked: PlaceRequest? { model.settingsAPI == nil ? nil : model.requestedPlace }

    @MainActor private func open(_ place: PlaceRequest.Place) {
        let going: Bool = sheetOpen
        closeSheets()
        switch place {
        case .chats:
            openedOverSettings = nil
            tab = .chats
            selection = nil
        case .settings(let path):
            let start: SettingsStart = SettingsStart(path: path, query: "", editsFirstSchedule: false, connectApps: .closed)
            if going { afterGoing { openSettings(start) } } else { openSettings(start) }
        }
    }

    private var launchSignal: LastChatStartSignal {
        lastChatStartSignal(
            tab: tab, sheetOpen: sheetOpen,
            otherDestination: selection != nil || model.requestedRun != nil || model.pairingStartWaiting != nil || model.anotherMacLink != nil
                || model.requestedPlace != nil,
            listRead: model.list.revision != nil, choice: StartScreenChoice.chosen(startScreenRaw),
            botsRead: model.botsReadyForStart)
    }

    /// Opens the chat last open on a cold launch (item 3444), or settles the start screen (item 3619): a push or
    /// link wins, and with nothing to restore the owner's choice decides.
    private func restoreLastChat() {
        let choice: StartScreenChoice = StartScreenChoice.chosen(startScreenRaw)
        let saved: LastChat? = LastChatStore.load()
        let row: ThreadRow? = saved.flatMap { last in model.list.rows.first { $0.summary.id == last.thread } }
        let seen: LastChatSeen = lastChatSeen(
            inList: row != nil, hidden: row?.summary.hiddenAt != nil,
            deleted: saved.map { model.goneChats.contains($0.thread) } ?? false, mayHaveMore: model.mayHaveMoreChats)
        let restores: Bool = saved.map { lastChatOpens(saved: $0, mac: model.host?.name, launch: .ordinary, seen: seen) } ?? false
        guard restores, let saved else {
            if saved != nil { LastChatStore.clear() }
            let dotChat: String? = model.agentsProblem != nil && model.agents.isEmpty ? nil : model.bots.first { $0.id == dotAgentId }?.opens?.summary.id
            switch startScreen(choice: choice, pendingLink: false, restoringLastChat: false, dotChatExists: dotChat != nil) {
            case .chats: tab = .chats
            case .dotChat: if let dotChat { tab = .chats; selection = BotRoute(bot: dotAgentId, thread: dotChat, find: nil) }
            }
            return
        }
        tab = .chats
        selection = BotRoute(restoring: saved, confirmedOwner: model.lastChatOwner(savedBot: saved.bot, thread: saved.thread))
    }

    // MARK: The hardware keyboard (item 3556)

    /// Whether a sheet of the shell or the Mac's screen stands over the home, which a key or a link first closes.
    private var sheetOpen: Bool { showsNewBot || showsNewTeam || showsWritePicker || watchesMac }

    private var place: HomePlace { HomePlace(tab: tab, chat: selection, sheet: sheetOpen) }

    /// Says a toast of the shell. A sheet covers it, so its seconds start once the sheet is gone (item 3743).
    private func say(_ message: ToastMessage) {
        if sheetOpen { toastUnderSheet = message } else { toast = message }
    }

    private func closeSheets() {
        sheetsClosed += 1
        showsNewBot = false
        showsNewTeam = false
        showsWritePicker = false
        watchesMac = false
    }

    /// After a sheet or a pushed chat has had its moment to go, so the ask lands on the screen it names.
    @MainActor private func afterGoing(_ act: @escaping () -> Void) {
        Task {
            try? await Task.sleep(for: .milliseconds(400))
            act()
        }
    }

    /// ⌘K: Chats (the iPad's sidebar stays beside its chat), its sheets closed, the search field focused.
    @MainActor private func keySearch() {
        lastChatGate.ownerNavigated()
        openedOverSettings = nil
        let going: Bool = sheetOpen || tab == .settings || (sizeClass != .regular && selection != nil)
        closeSheets()
        tab = .chats
        if sizeClass != .regular { selection = nil }
        if going { afterGoing { searchFocusRequest += 1 } } else { searchFocusRequest += 1 }
    }

    /// ⇧⌘O: Dot's empty new chat (item 3556), from Home, a bot or group chat, or a sheet: sheets close, the
    /// selection moves to Dot, and its screen pushes the empty chat (`newChatRequest`). The key makes nothing on
    /// the Mac and moves no main chat — no Start fresh; sending in the empty chat is what starts the chat.
    @MainActor private func keyNewChat() {
        askNewChat(bot: dotAgentId, route: BotRoute(bot: dotAgentId, thread: nil, find: nil))
    }

    /// The write picker's choice (item 3573): the bot's main chat (its empty chat when it has none, its latest on a
    /// Mac that names none), or that screen with its empty new chat pushed above it, as ⇧⌘O does for Dot. The main
    /// chat is named outright, so an ask or an unread chat never takes its place here.
    @MainActor private func openWrite(_ bot: Bot, newChat: Bool) {
        let route: BotRoute = BotRoute(bot: bot.id, thread: bot.opens?.summary.id, find: nil)
        if newChat { askNewChat(bot: bot.id, route: route) } else { closeSheets(); tab = .chats; selection = route }
    }

    /// An empty new chat with `bot` over `route` (items 3556 and 3573): sheets close, the selection moves there, and
    /// its screen pushes the empty chat (`newChatRequest`). Nothing is made on the Mac and no main chat moves until
    /// a send there.
    @MainActor private func askNewChat(bot: String, route: BotRoute) {
        let going: Bool = sheetOpen || selection != route
        closeSheets()
        tab = .chats
        selection = route
        if going {
            afterGoing { if selection == route { newChatRequest = NewChatRequest(bot: bot, count: newChatRequest.count + 1) } }
        } else {
            newChatRequest = NewChatRequest(bot: bot, count: newChatRequest.count + 1)
        }
    }

    /// ⌥⌘A: the Settings root at Appearance, retargeted there when it already stands open (item 3615).
    @MainActor private func keyAppearance() {
        let otherSheet: Bool = sheetOpen
        closeSheets()
        let start: SettingsStart = SettingsStart(path: [.appearance], query: "", editsFirstSchedule: false, connectApps: .closed)
        if otherSheet { afterGoing { openSettings(start) } } else { openSettings(start) }
    }

    /// ⇧⌥⌘A: the next colour scheme, written where Appearance writes it, and said in a toast as the web says it.
    @MainActor private func keyCycleScheme() {
        let next: ColorSchemeChoice = ColorSchemeChoice.chosen(schemeRaw).next
        schemeRaw = next.rawValue
        toast = ToastMessage(
            id: UUID(),
            text: String(localized: "Color scheme: \(next.title)", comment: "Toast: the colour scheme ⇧⌥⌘A moved to (item 3556)"),
            systemImage: "paintbrush", actionTitle: nil)
    }
}

/// Which rows the home lists. A narrower view opens each matching chat, not just its bot. There is one Unread list
/// (item 3127): the Unread chip opens the chats that need the owner or hold something unread (`unreadChats`).
enum HomeFilter: String, Sendable {
    case all
    case needsYou
    case working
    case unread

    static let choices: [Self] = [.all, .needsYou, .working, .unread]

    var title: String {
        switch self {
        case .all: String(localized: "All", comment: "Chat list filter: shows the whole chat list")
        case .needsYou: String(localized: "Needs you", comment: "Chat list filter: chats that wait on the owner")
        case .working: String(localized: "Working", comment: "Chat list filter: chats with work going on")
        case .unread: String(localized: "Unread", comment: "Chat list filter: chats with something unread")
        }
    }

    /// The glyph of Home's empty state for this filter (item 3562), from the app's own symbol table.
    var emptySymbol: String {
        switch self {
        case .all: "bubble.left.and.bubble.right"
        case .needsYou: "hand.raised"
        case .working: "arrow.triangle.2.circlepath"
        case .unread: "circle.fill"
        }
    }

    /// The short title of Home's empty state for this filter (item 3562).
    var emptyTitle: String {
        switch self {
        case .all: String(localized: "No chats yet", comment: "Home: the empty state title of the All filter")
        case .needsYou: String(localized: "No chats need you.", comment: "Home: the empty state title of the Needs you filter")
        case .working: String(localized: "No chats are working.", comment: "Home: the empty state title of the Working filter")
        case .unread: String(localized: "No unread chats", comment: "Home: the empty state title of the Unread filter")
        }
    }

    /// The one calm sentence under Home's empty state title for this filter (item 3562).
    var emptySentence: String {
        switch self {
        case .all: String(localized: "Start a chat with Dot, or make a bot to begin.", comment: "Home: the empty state's line when the All filter has no chats")
        case .needsYou: String(localized: "Chats that wait for your answer or approval show here.", comment: "Home: the empty state's line when the Needs you filter has no chats")
        case .working: String(localized: "Chats that are running show here while Dot works.", comment: "Home: the empty state's line when the Working filter has no chats")
        case .unread: String(localized: "New replies show here when a chat has something you have not read.", comment: "Home: the empty state's line when the Unread filter has no chats")
        }
    }
}

/// The chats at work (pure): a run, helpers, a task of the chat (item 4244) or background work, and nothing waiting
/// on the owner; each once, pinned first. The one rule of the Working filter, with Stop everything under it, and
/// the write picker's count (item 3891).
func homeChatsAtWork(bots: [Bot], groups: [GroupChat]) -> [UnreadChat] {
    func working(_ chat: ThreadRow) -> Bool {
        chat.summary.hiddenAt == nil && !needsOwner(chat) &&
            (chatHoldsWork(chat) || (chat.helpers ?? 0) > 0 || (chat.summary.workingTasks ?? 0) > 0 ||
                !(chat.background?.isEmpty ?? true))
    }
    let botChats: [UnreadChat] = bots.flatMap { bot in
        bot.chats.filter(working).map { UnreadChat(owner: bot.id, row: $0) }
    }
    let groupChats: [UnreadChat] = groups.flatMap { group in
        group.chats.filter(working).map { UnreadChat(owner: group.id, row: $0) }
    }
    var seen: Set<String> = []
    return (botChats + groupChats).filter { seen.insert($0.id).inserted }.sorted { left, right in
        let leftPin: Double = left.row.summary.pinnedAt ?? -.infinity
        let rightPin: Double = right.row.summary.pinnedAt ?? -.infinity
        if leftPin != rightPin { return leftPin > rightPin }
        return (left.row.summary.updatedAt, left.id) > (right.row.summary.updatedAt, right.id)
    }
}

/// The chats a narrower home filter lists (pure, item 3127): Needs you is the chats that wait on the owner,
/// Working the chats at work, and Unread the one unread list (`unreadChats`: needs-you and ordinary unread
/// together, each chat once) that the Unread chip counts and opens. `nil` for All, which lists bots and
/// group chats, not chats.
func homeFilteredChats(_ filter: HomeFilter, bots: [Bot], groups: [GroupChat], muted: Set<String>) -> [UnreadChat]? {
    switch filter {
    case .all: nil
    case .needsYou: waitingChats(bots: bots, groups: groups)
    case .working: homeChatsAtWork(bots: bots, groups: groups)
    case .unread: unreadChats(bots: bots, groups: groups, muted: muted, except: nil)
    }
}

/// How many chats a home filter word counts (pure, item 3519): the chats its own list holds, from the one waiting and
/// unread counts (`waitingCount`, `unreadCount`), so the Needs you word, the waiting rows and the Chats badge
/// always agree. `nil` for All, which lists bots and group chats, not chats.
func homeFilterCount(_ filter: HomeFilter, bots: [Bot], groups: [GroupChat], muted: Set<String>) -> Int? {
    switch filter {
    case .all: nil
    case .needsYou: waitingCount(bots: bots, groups: groups)
    case .working: homeChatsAtWork(bots: bots, groups: groups).count
    case .unread: unreadCount(bots: bots, groups: groups, muted: muted)
    }
}

/// Home's rows with the chats that wait on the owner first (pure, item 3624): the waiting chats, the one that moved
/// last first, each once, then the other rows in the order they came in. Home's All list draws the waiting chats
/// directly under Dot's row (item 3625), Needs you lists them alone and the Unread filter lists them before
/// ordinary unread chats.
func homeRowsWaitingFirst(_ rows: [UnreadChat]) -> [UnreadChat] {
    var seen: Set<String> = []
    let unique: [UnreadChat] = rows.filter { seen.insert($0.id).inserted }
    let waiting: [UnreadChat] = unique.filter { needsOwner($0.row) }
        .sorted { ($0.row.summary.updatedAt, $0.id) > ($1.row.summary.updatedAt, $1.id) }
    return waiting + unique.filter { !needsOwner($0.row) }
}

/// What a waiting chat asks of the owner (pure, item 3590): a question says it is one, then its topic ("Question ·
/// Pick a day", item 3895), else the kind's word; with no preview (an older Mac, or previews off) only the kind and
/// how many asks wait in the chat.
func waitingWords(_ row: ThreadRow) -> String {
    let count: Int = max(row.asks, 1)
    if let ask = row.ask {
        if ask.kind != "question" { return waitingKind(approval: true) }
        let topic: String = (ask.topic ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if !topic.isEmpty { return "\(waitingKind(approval: false)) · \(topic)" }
        return "\(waitingKind(approval: false)) · \(count)"
    }
    return "\(waitingKind(approval: row.summary.latestStatus == "blocked")) · \(count)"
}

private func waitingKind(approval: Bool) -> String {
    approval
        ? String(localized: "Approval needed", comment: "Ask dock title: an approval")
        : String(localized: "Question", comment: "Status word: Dot asked the owner a question")
}

/// A home filter word with its count beside it (pure, item 3519): the count stands only when there is one.
func homeFilterLabel(title: String, count: Int?) -> String {
    guard let count, count > 0 else { return title }
    return "\(title) \(count)"
}

/// How many rows a section of Home or the chats list shows at rest before its "Show more" (item 3572): the web
/// sidebar's three (`sidecap.js`).
let sectionFoldRows: Int = 3

/// The rows a section shows while closed, and how many stand behind "Show more" (pure, item 3572). The rows `kept`
/// names (running, waiting or unread) and the row open on the screen count first and never fold, then the rest fill up
/// to `sectionFoldRows`; the shown rows keep their order. Open, or with no more than the cap, every row shows.
func foldedSection<Item>(_ items: [Item], open: Bool, kept: (Item) -> Bool, current: (Item) -> Bool) -> (shown: [Item], hidden: Int) {
    if open || items.count <= sectionFoldRows { return (items, 0) }
    let first: Int = items.filter { kept($0) || current($0) }.count
    var room: Int = max(0, sectionFoldRows - first)
    var shown: [Item] = []
    for item in items {
        if kept(item) || current(item) {
            shown.append(item)
        } else if room > 0 {
            shown.append(item)
            room -= 1
        }
    }
    return (shown, items.count - shown.count)
}

/// One section's rows, capped at `sectionFoldRows` while closed with a quiet "Show more (N)" row under them, and
/// "Show less" when open (item 3572). The choice stays on this phone for each section, under its AppStorage key
/// (`PrefKey.sectionOpened`). Rows running, waiting or unread, and the row open on screen, count first and never
/// fold. `showsAll` (a search or choosing chats) draws every row with no button, as the web sidebar opens its sections
/// then. The row view is the caller's, so each list keeps its own rows and only the cap and its button are shared.
struct FoldedRows<Item, ID: Hashable, Row: View>: View {
    let section: String
    let items: [Item]
    let id: KeyPath<Item, ID>
    let kept: (Item) -> Bool
    let current: (Item) -> Bool
    var showsAll: Bool = false
    @ViewBuilder let row: (Item) -> Row
    @AppStorage private var open: Bool

    init(
        section: String, items: [Item], id: KeyPath<Item, ID>, kept: @escaping (Item) -> Bool, current: @escaping (Item) -> Bool,
        showsAll: Bool = false, @ViewBuilder row: @escaping (Item) -> Row
    ) {
        self.section = section
        self.items = items
        self.id = id
        self.kept = kept
        self.current = current
        self.showsAll = showsAll
        self.row = row
        _open = AppStorage(wrappedValue: false, PrefKey.sectionOpened(section))
    }

    var body: some View {
        let folded = foldedSection(items, open: open || showsAll, kept: kept, current: current)
        ForEach(folded.shown, id: id) { item in row(item) }
        if !showsAll, folded.hidden > 0 || (open && items.count > sectionFoldRows) {
            Button { open.toggle() } label: {
                Text(
                    open
                        ? String(localized: "Show less", comment: "Chats list and Home: folds a section's rows behind Show more again")
                        : String(localized: "Show more (\(folded.hidden))", comment: "Chats list and Home: shows the rest of a section's rows; the argument is how many are hidden")
                )
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .center)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .listRowBackground(Tone.ground)
            .listRowSeparatorTint(Tone.separator)
            // The list starts a row's line at its first words, which stand in the middle here.
            .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }
            .listRowInsets(EdgeInsets(top: Space.xs, leading: Space.gutter, bottom: Space.xs, trailing: Space.gutter))
            .accessibilityIdentifier("\(section).more")
        }
    }
}

/// Home's one empty state for every filter (item 3562): the shared empty state, so a filter with nothing to show
/// looks like every other empty list. VoiceOver reads it as a single element.
struct HomeFilterEmptyState: View {
    let filter: HomeFilter

    var body: some View {
        EmptyStateWords(
            title: filter.emptyTitle, systemImage: filter.emptySymbol, detail: filter.emptySentence, actionTitle: nil,
            action: {})
            // The element wraps the words, before the frame centres it in the room the list leaves (item 3562).
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("home.filter.empty")
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// The mark at the end of a row with something unread (item 2731): "Done" in the accent when the work of its newest chat
/// ended and the owner has not read it, else the dot; either is large enough to see.
struct UnreadMark: View {
    let ended: Bool

    var body: some View {
        if ended {
            Text(String(localized: "Done", comment: "Status word: the run finished"))
                .textRole(.footnote).fontWeight(.semibold)
                .foregroundStyle(Tone.onAction)
                .padding(.horizontal, Space.s)
                .frame(minHeight: 22)
                .background(Tone.action, in: Capsule())
                .accessibilityHidden(true)
        } else {
            Circle().fill(Tone.action).frame(width: 12, height: 12).accessibilityHidden(true)
        }
    }
}

/// The round button beside the floating bar (items 3573 and 3615): a tap opens the New chat sheet, with New bot, New
/// group chat and every bot (item 3951: under a long press the owner could not find them); a long press opens Dot at
/// once, as its row does (an ask or an unread chat before its main chat). VoiceOver gets the long press as an action.
struct WriteButton: View {
    let dotName: String?
    let openDot: () -> Void
    let openPicker: () -> Void
    /// When the long press last opened Dot, so the tap that ends it does not also open the sheet.
    @State private var pressedAt: Date?
    /// The bar's own height (item 3948): its 44 pt roots and the inset round them, so the two stand level.
    private static let side: CGFloat = Metric.hit + 2 * Space.xxs
    /// The one size of the bar's icons and of this one beside them.
    static let icon: CGFloat = 22

    var body: some View {
        Button {
            if let pressedAt, Date().timeIntervalSince(pressedAt) < 1 { return }
            openPicker()
        } label: {
            Image(pen: "square.and.pencil")
                // The bar's icons' own size and weight (items 3948 and 4312); as theirs, it does not grow with the text.
                .font(.system(size: Self.icon, weight: .medium))
                .foregroundStyle(Tone.text)
                .frame(width: Self.side, height: Self.side)
                .interactiveGlass(in: Circle())
                // Without it VoiceOver and Voice Control take the sign alone, 18 points wide, for the button.
                .contentShape([.interaction, .accessibility], Circle())
        }
        .buttonStyle(.plain)
        // Beside the button's own tap, not instead of it: a Button keeps `onLongPressGesture` from ever firing, and the
        // tap that ends a long press is dropped by `pressedAt` above.
        .simultaneousGesture(
            LongPressGesture(minimumDuration: 0.5).onEnded { _ in
                pressedAt = .now
                openDot()
            })
        .accessibilityLabel(newChatWords)
        .accessibilityShowsLargeContentViewer { Label(newChatWords, pen: "square.and.pencil") }
        .accessibilityAction(named: Text(String(localized: "Write to \(dotName ?? "Dot")", comment: "Home: the write button, opens Dot as its row does; the argument is Dot's name"))) {
            openDot()
        }
        .accessibilityIdentifier("home.write")
    }
}

/// Dot, the owner's group chats, then the bots.
struct HomeList: View {
    @Binding var selection: BotRoute?
    /// ⌘K asked for the search field, counted (item 3556).
    let searchFocusRequest: Int
    let ownerNavigated: () -> Void
    @State private var searching = false
    @State private var profileOf: String?
    var branchActions = ChatRowActions()
    /// Select on a branch opens its owner's list with that chat checked.
    @State private var chatsOf: ChatsOf?
    @State private var showsHidden = false
    /// The Mac's emergency stop as last read, for Stop everything and its release at the top (items 3905 and 4131).
    @State private var failsafe: FailsafeRead = FailsafeRead()
    /// "/" searches here (item 3556): Home alone on screen, no chat or sheet over it.
    let slashFocusesSearch: Bool
    /// Opens the Settings root at a start (items 3595 and 3615: a first step names its page).
    let openSettings: (SettingsStart) -> Void
    /// Returns from the Settings root, counted, for the first steps card's fresh read (items 3595 and 3615).
    let settingsReturns: Int
    /// Asks for the sheet of hidden chats to go, counted: a tapped notice opens under it otherwise (item 3932).
    let sheetsClosed: Int
    /// The search a debug scene opens with (item 3577), nil in the app.
    var startsSearch: String? = nil
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.listDensity) private var density: ListDensity
    @State private var query: String = ""
    @State private var hits: Loadable<[ChatHit]> = .loaded([])
    @State private var files: Loadable<[FileHit]> = .loaded([])
    /// The words the Mac was last asked for (item 3674): it is asked once the typing pauses.
    @State private var asked: String = ""
    /// The chip the search shows (All, Messages, Bots, Files); All again each time the search opens.
    @State private var scope: SearchScope = .all
    @State private var deleting: Bot?
    /// The group chat whose Remove… asks first (item 2326).
    @State private var deletingGroup: GroupChat?
    @State private var problem: SettingsFailure?
    /// A bot just hidden, said with its Undo (item 2465), and the bot each toast brings back.
    @State private var toast: ToastMessage?
    @State private var undoHides: [UUID: String] = [:]
    /// When a bot's row last moved under a swipe (`swipedJustNow`).
    @State private var swipedAt: Date?
    /// The height the page shows of its list: a shorter list fills it, with Hidden at its foot (item 4166).
    @State private var pageRoom: CGFloat = 0
    @FocusState private var searchFocused: Bool
    private var bots: [Bot] { model.bots }

    var body: some View { branchActions.presenting(home) }

    private var home: some View {
        ScrollView {
            VStack(spacing: 0) {
                if let problem = problem ?? model.agentsProblem,
                    homeLink.bannerShows || (searching && !query.trimmingCharacters(in: .whitespaces).isEmpty)
                {
                    FailureBanner(failure: problem, retry: retryHome)
                        .padding(.horizontal, Space.gutter)
                }
                if searching, !query.trimmingCharacters(in: .whitespaces).isEmpty {
                    let words: String = query.trimmingCharacters(in: .whitespaces)
                    let found: HomeFinds = homeFinds(query, bots: bots, groups: model.groups, hits: hits.value ?? [], files: files.value ?? [])
                    HomeResults(
                        finds: scopedFinds(found, scope: scope), seeAll: scope == .all ? cutShort(found) : [], scope: scope,
                        query: words, unasked: words != asked, hits: hits, files: files,
                        bots: bots, groups: model.groups, muted: model.mutedBots, open: open, pick: { scope = $0 })
                } else {
                    chats
                }
            }
            .frame(minHeight: pageRoom, alignment: .top)
            .readableColumn()
        }
        // The container's size is what the bars leave of the page: taking its insets off again left Hidden in mid-page.
        .onScrollGeometryChange(for: CGFloat.self) { $0.containerSize.height } action: { _, room in pageRoom = room }
        .scrollDismissesKeyboard(.interactively)
        .onChange(of: searchFocusRequest) { _, _ in focusSearch() }
        // Read again when what works changes or the Mac tells of a change, and on each return from Settings, where
        // the stop may have been pressed.
        .task(id: failsafeWake) { readFailsafe($failsafe, on: model) }
        // "/" on Home while its search field is unfocused (item 3556); elsewhere it types, or is the composer's.
        .background {
            if slashFocusesSearch, !searchFocused, profileOf == nil, !showsHidden {
                Button { focusSearch() } label: { Color.clear.frame(width: 1, height: 1) }
                    .keyboardShortcut("/", modifiers: [])
                    .opacity(0).allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
        }
        .pullsToRefresh {
            await model.loadAgents()
            await model.loadTeams()
        }
        .background(Tone.ground)
        .overlay {
            if bots.count == 1, bots[0].chats.isEmpty, model.list.freshness == .empty, model.transport == .connecting {
                LoadingState(message: String(localized: "Reaching your Mac…", comment: "Chat list while the first list read is under way"))
            }
        }
        .safeAreaInset(edge: .top, spacing: 0) {
            if searching { SearchChips(scope: $scope) }
        }
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: Space.s) {
                if searching { searchBar }
            }
        }
        .clearHomeBarAtScrollEnd()
        // No filter sticks (item 3127): the Unread list is left for every chat once nothing is unread (item 2840),
        // and every narrower filter is left when the app comes back from the background (`AppModel.scene`), so the
        // home the owner returns to is every chat, never a narrowed list left behind. Within one stay, opening a chat
        // and coming back keeps the filter, so a triage pass through the list is not broken.
        .onChange(of: model.homeFilter == .unread && !staysNarrowed(unreadChats: unreadCount(bots: bots, groups: model.groups, muted: model.mutedBots), cameToFront: false), initial: true) { _, leaves in
            if leaves { model.homeFilter = .all }
        }
        .navigationTitle(String(localized: "Chats", comment: "Title of the chat list"))
        .toolbar(.visible, for: .navigationBar)
        .toolbarTitleDisplayMode(.inline)
        .toolbar { rootHead }
        .onAppear {
            guard let startsSearch, !startsSearch.isEmpty, query.isEmpty else { return }
            query = startsSearch
            searching = true
        }
        .task(id: query) {
            let words: String = query.trimmingCharacters(in: .whitespaces)
            guard !words.isEmpty else {
                asked = ""
                hits = .loaded([])
                files = .loaded([])
                return
            }
            do { try await Task.sleep(for: .milliseconds(300)) } catch { return }
            asked = words
            hits = .loading
            files = .loading
            async let said: Loadable<[ChatHit]> = model.searchChats(words)
            async let named: Loadable<[FileHit]> = model.searchFiles(words)
            // Left for other words, the read ends as a failure that is nobody's.
            let messages: Loadable<[ChatHit]> = await said
            guard !Task.isCancelled else { return }
            hits = messages
            let found: Loadable<[FileHit]> = await named
            guard !Task.isCancelled else { return }
            files = found
        }
        .sheet(item: $chatsOf) { of in
            BotChatsSheet(
                chatSwitch: ChatSwitch(
                    open: "",
                    scope: model.groups.contains { $0.id == of.owner }
                        ? .groupChats(team: of.owner) : .botChats(bot: of.owner, agent: of.owner == dotAgentId ? nil : of.owner),
                    select: { open(BotRoute(bot: of.owner, thread: $0, find: nil)) }),
                close: { chatsOf = nil }, initiallyPicked: of.picked)
        }
        .sheet(item: $deleting) { bot in
            BotDeletionSheet(record: bot.record, deleted: {})
        }
        // A group chat's removal asks as a bot's deletion does (item 2326): only the team goes, so it is Remove, as on the
        // web's team page and sidebar menu.
        .confirmationDialog(
            String(localized: "Remove \(deletingGroup?.team.record.name ?? "")?", comment: "Confirmation of removing a group chat; the argument is its name"),
            isPresented: Binding(get: { deletingGroup != nil }, set: { if !$0 { deletingGroup = nil } }), titleVisibility: .visible
        ) {
            Button(String(localized: "Remove", comment: "Confirmation button that removes a group chat"), role: .destructive) {
                if let group = deletingGroup { Task { problem = await model.deleteTeam(group.id) } }
                deletingGroup = nil
            }
        } message: {
            Text(String(
                localized: "Only the group is removed. You keep its bots and chats with Dot.",
                comment: "Confirmation of deleting a group chat: what happens"))
        }
        .toastHost($toast, seconds: 5) { message in
            if let id = undoHides.removeValue(forKey: message.id) {
                // The id is a bot's or a group chat's team's (item 2882).
                if model.groups.contains(where: { $0.id == id }) { Task { problem = await model.hideGroup(id, hidden: false) } } else { Task { problem = await model.hideBot(id, hidden: false) } }
            }
        }
        .onChange(of: sheetsClosed) { showsHidden = false }
        .sheet(isPresented: $showsHidden) {
            HiddenBotsSheet(open: { route in
                showsHidden = false
                open(route)
            }, close: { showsHidden = false })
            // A sheet takes the app's text size, not its presenter's: the chat list's is set again (item 3854).
            .textArea(.list)
        }
        .navigationDestination(item: $profileOf) { id in
            TeamProfile(
                id: id,
                open: { thread in
                    profileOf = nil
                    open(BotRoute(bot: id, thread: thread, find: nil))
                },
                // Start fresh from the profile (item 2650): the group opens on its empty chat.
                startedFresh: {
                    profileOf = nil
                    open(BotRoute(bot: id, thread: nil, find: nil))
                })
        }
    }

    // MARK: The list

    /// The Chats root's full list (items 3604, 3615, 3616, 3624 and 3625), under its head (`rootHead`): the filter
    /// chips, then in All Dot's row pinned at the top with the waiting rows
    /// directly under it, the first steps and every other row, as they stand (`everyRow`).
    @ViewBuilder private var chats: some View {
        offlineLine
        emergencyStop
        if !searching { filterChips }
        if emptyFilter == .all {
            // Dot's row is the way into a chat with Dot on a fresh home: it stays, and All's words stand under it.
            everyRow
            HomeFilterEmptyState(filter: .all).padding(.top, Space.xl)
        } else if let filter = emptyFilter {
            // It takes the room the page has left, so its words stand in the middle, as a whole page's do (item 3562).
            HomeFilterEmptyState(filter: filter)
        } else if let chats = homeFilteredChats(shownFilter, bots: bots, groups: model.groups, muted: model.mutedBots) {
            filteredChats(chats, filter: shownFilter)
            if shownFilter == .working { stopEverything }
            Spacer(minLength: 0)
        } else {
            everyRow
            Spacer(minLength: 0)
        }
        hiddenRow
    }

    /// Hidden, which stands at the very foot of the page, whatever the filter and however few rows are over it (item 4166):
    /// what stands over it, the words of an empty filter among them, takes the room that is left.
    @ViewBuilder private var hiddenRow: some View {
        let hidden: Int = bots.filter(standsHidden).count + model.groups.filter(standsHidden).count
        if hidden > 0 {
            // A swipe that hid the row above moves this one under the finger: its release opens nothing.
            Button { if !swipedJustNow(swipedAt, now: .now) { ownerNavigated(); showsHidden = true } } label: {
                HiddenRowLabel(count: hidden, face: 44, spacing: Space.m).padding(.horizontal, Space.gutter)
            }
            .buttonStyle(RowPressStyle())
            // Clear of the fade over the floating bar, which took the foot of large letters.
            .padding(.bottom, FootFade.rise)
            .accessibilityIdentifier("home.hidden")
        }
    }

    private var failsafeWake: FailsafeWake {
        FailsafeWake(
            working: homeChatsAtWork(bots: bots, groups: model.groups).map(\.id),
            wake: ActivityWake(heard: model.heard, live: model.transport == .up), returns: settingsReturns)
    }

    /// While the Mac's emergency stop holds, what holds and its release, whatever the filter (items 3905 and 4131).
    @ViewBuilder private var emergencyStop: some View {
        if failsafe.state.value?.engaged == true {
            EverythingStopped(failsafe: $failsafe.state)
                .padding(.horizontal, Space.gutter).padding(.vertical, Space.s)
        }
    }

    /// Stop everything under the chats of the Working filter: over All it would stand red on the list all day.
    @ViewBuilder private var stopEverything: some View {
        if failsafe.state.value?.engaged != true {
            StopEverythingButton(failsafe: $failsafe.state)
                .padding(.horizontal, Space.gutter).padding(.vertical, Space.m)
        }
    }

    /// The one quiet line while the Mac is out of reach (item 3593), under the title in every filter state,
    /// and whether the failure banner shows instead: `homeLinkLine` decides both. While the line takes the
    /// banner's place it keeps the banner's one small Try again; Diagnose stays in Settings › Devices.
    private var homeLink: HomeLinkLine {
        homeLinkLine(
            transport: model.transport, visibleLink: model.visibleLink, lastContact: model.lastContact,
            failure: problem ?? model.agentsProblem)
    }

    /// The banner's retry, kept by the line while it stands in the banner's place (item 3593).
    private func retryHome() {
        problem = nil
        Task {
            await model.loadAgents()
            await model.loadTeams()
        }
    }

    @ViewBuilder private var offlineLine: some View {
        if let line = homeLink.words {
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(line)
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
                    .accessibilityIdentifier("home.linkLine")
                if !homeLink.bannerShows, problem ?? model.agentsProblem != nil {
                    Button(
                        String(localized: "Try again", comment: "Settings: repeats a read or write that failed"),
                        action: retryHome)
                        .textRole(.footnote).fontWeight(.medium)
                        .buttonStyle(.plain)
                        .frame(minHeight: Metric.hit, alignment: .leading)
                        .accessibilityIdentifier("home.linkLine.retry")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Space.gutter).padding(.top, Space.s)
        }
    }

    /// The filter the list stands under. While the search is open its own chips take the filters' place (item 4405), and
    /// the list under them is every chat: no filter narrows it unseen. The chosen one is back as the search closes.
    private var shownFilter: HomeFilter { searching ? .all : model.homeFilter }

    /// The filter whose list has nothing to show (item 3562): a narrower filter with no chats, or All when the home has
    /// no chats at all, only Dot stands and nothing waits in the outbox or an odd hidden row.
    private var emptyFilter: HomeFilter? {
        let filter: HomeFilter = shownFilter
        if let chats = homeFilteredChats(filter, bots: bots, groups: model.groups, muted: model.mutedBots) {
            return chats.isEmpty ? filter : nil
        }
        let noChats: Bool = bots.allSatisfy { $0.chats.isEmpty } && model.groups.allSatisfy { $0.chats.isEmpty }
        let onlyDot: Bool = model.chatList.allSatisfy { item in
            guard case .bot(let bot) = item else { return false }
            return bot.isDot
        }
        let hidden: Bool = bots.contains(where: standsHidden) || model.groups.contains(where: standsHidden)
        let linked: Bool = model.list.freshness == .live && listStatus(model) == nil
        return linked && noChats && onlyDot && !hidden && model.pendingChats.isEmpty ? .all : nil
    }

    /// The head of the Chats root (items 3616, 3810 and 4405): the word Dot at the left. The round
    /// search button stands at the right, which opens the search field at the foot and focuses it (`focusSearch`, as ⌘K
    /// does). Both stand in the navigation bar itself: drawn in the list, they left the bar empty above them.
    @ToolbarContentBuilder private var rootHead: some ToolbarContent {
        RootTitle(title: String(localized: "Dot", comment: "The assistant's name in a chat's subtitle"))
        ToolbarItem(placement: .topBarTrailing) {
            Button { focusSearch() } label: {
                AppLabel(String(localized: "Search", comment: "Home: the search of bots, chats and messages"), systemImage: "magnifyingglass", textStyle: .body)
            }
            .accessibilityIdentifier("home.searchButton")
        }
    }

    /// The home's filters as Liquid Glass capsules under the title (item 4065): the chosen chip filled, each
    /// narrower chip's count inside it, on one line that scrolls sideways, so no chip stands alone on a second row.
    /// Each chip is a 44 pt target (`Chip`).
    private var filterChips: some View {
        ScrollView(.horizontal) {
            HStack(spacing: Space.xs) {
                ForEach(HomeFilter.choices, id: \.self) { filter in
                    // Each count is said here alone (item 3907): no pill floats over the list with the unread one again.
                    let count: Int? = homeFilterCount(filter, bots: bots, groups: model.groups, muted: model.mutedBots)
                    Chip(title: filter.title, systemImage: nil, isSelected: model.homeFilter == filter, count: count, ground: .glass) {
                        model.homeFilter = filter
                    }
                    .accessibilityLabel(homeFilterLabel(title: filter.title, count: count))
                    .accessibilityIdentifier("home.filter.\(filter.rawValue)")
                }
            }
            .floatingControlGroup(spacing: Space.xs)
        }
        .scrollIndicators(.hidden)
        .contentMargins(.horizontal, Space.gutter, for: .scrollContent)
    }

    /// The filtered rows carry each chat's exact route, not a shortcut to its bot. A chat waiting on the owner is
    /// a waiting row (item 3624), opening the chat on its ask; the rest keep their filter's
    /// route. The waiting rows stand first.
    @ViewBuilder private func filteredChats(_ chats: [UnreadChat], filter: HomeFilter) -> some View {
        LazyVStack(spacing: 0) {
            ForEach(homeRowsWaitingFirst(chats)) { chat in
                if needsOwner(chat.row) {
                    waitingRow(chat).id(chat.id)
                } else {
                    Button { open(BotRoute(bot: chat.owner, thread: chat.id, find: nil)) } label: {
                        ChatRow(chat: ChatRowModel(row: chat.row, now: .now, bots: bots, owner: chat.owner, groups: model.groups, draft: model.draftMark(of: chat.row.summary.id)), onHome: true)
                    }
                    .buttonStyle(RowPressStyle())
                    .background(selection?.thread == chat.id ? Tone.nested : Color.clear)
                    .id(chat.id)
                    .accessibilityIdentifier(filter == .unread ? "home.unreadChat" : "home.filteredChat")
                }
            }
        }
    }

    /// Every bot and group chat in All (item 3625): Dot's plain row pinned at the top, above every other row, then the first
    /// steps of a fresh Dot, the outbox and the rest. Each row has its live chats as branches under it (item 4373), what
    /// waits on the owner first.
    @ViewBuilder private var everyRow: some View {
        if let dot = bots.first(where: { $0.isDot }) {
            dotRow(dot)
            branches(dot.branches(muted: model.mutedBots.contains(dot.id)), owner: dot.id, name: dot.record.name)
        }
        // Below Dot's row: the first steps of a fresh Dot (item 3595).
        if model.homeFilter == .all, !searching {
            FirstStepsCard(
                settingsReturns: settingsReturns, openSettings: openSettings,
                openChat: { open(BotRoute(bot: dotAgentId, thread: nil, find: nil)) })
        }
        // A new chat still in the outbox (not yet taken by the Mac) shows at once, with where it stands.
        ForEach(model.pendingChats) { pending in
            PendingChatRow(pending: pending, retry: model.retry, dismiss: model.release)
                .frame(maxWidth: .infinity, minHeight: density.metrics.describedHeight, alignment: .leading)
                .padding(.horizontal, Space.gutter)
        }
        let sections: (pinned: [ChatListItem], rest: [ChatListItem]) = homeSections
        LazyVStack(spacing: 0) {
            // A row is known by its place in one of the two lists, never by an id of its own: with one, a chat that was
            // pinned or unpinned moved to the other list with its old mark and its old menu.
            FoldedRows(
                section: "home.pinned", items: sections.pinned, id: \.id, kept: { homeRowKept($0) },
                current: { selection?.bot == $0.id }
            ) { item in homeRow(item) }
            FoldedRows(
                section: "home.rest", items: sections.rest, id: \.id, kept: { homeRowKept($0) },
                current: { selection?.bot == $0.id }
            ) { item in homeRow(item) }
        }
        let end: ChatListFooter = chatListFooter(
            query: "", hidden: 0, hiddenMatches: 0, shown: model.list.rows.count, limit: model.chatLimit, selecting: false)
        if end.showsMoreChats || end.showsCapNote { ChatListEnd(footer: end, prefix: "home") }
        if bots.count == 1, model.groups.isEmpty, model.list.freshness == .live {
            Text(homeNoBotHint(button: newChatWords))
                .textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
                .padding(Space.xl)
        }
    }

    /// Home's rows apart from Dot, split at the pinned tier (item 3572): the pinned ones and the rest, each in the
    /// order `chatList` gives them (rows needing attention first in the rest). Hidden ones stand in the Hidden sheet.
    private var homeSections: (pinned: [ChatListItem], rest: [ChatListItem]) {
        let rows: [ChatListItem] = model.chatList.filter { item in
            switch item {
            case .group(let group): !standsHidden(group)
            case .bot(let bot): !bot.isDot && !standsHidden(bot)
            }
        }
        return (rows.filter { model.pinnedBots.contains($0.id) }, rows.filter { !model.pinnedBots.contains($0.id) })
    }

    /// One row of Home's list below Dot's, a group chat's or a bot's.
    @ViewBuilder private func homeRow(_ item: ChatListItem) -> some View {
        switch item {
        case .group(let group):
            // A hidden group chat stays in the foot section unless one of its chats waits on the owner (item 2882).
            if !standsHidden(group) {
                groupRow(group)
                branches(group.branches(muted: model.mutedBots.contains(group.id)), owner: group.id, name: group.team.record.name)
            }
        case .bot(let bot):
            // A hidden bot stays in the foot section unless it waits on the owner.
            if !bot.isDot, !standsHidden(bot) {
                botRow(bot)
                branches(bot.branches(muted: model.mutedBots.contains(bot.id)), owner: bot.id, name: bot.record.name)
            }
        }
    }

    /// Whether a Home row runs, waits or holds something unread (item 3572): it counts first and never folds behind
    /// Show more, so nothing that needs the owner is hidden.
    private func homeRowKept(_ item: ChatListItem) -> Bool {
        switch item {
        case .bot(let bot): botState(bot) != .rest || bot.unread > 0
        case .group(let group): groupState(group) != .rest || group.unread > 0
        }
    }

    @ViewBuilder private func branches(_ branches: HomeBranches, owner: String, name: String) -> some View {
        let pending: [String: Bool] = model.hidesOnTheirWay
        let live: [ThreadRow] = branches.shown.filter { !standsHidden($0, pending: pending) }
        let others: [ThreadRow] = branches.remaining.filter { !standsHidden($0, pending: pending) }
        if !live.isEmpty || !others.isEmpty {
            ChatBranches(
                live: live, others: others, selected: selection?.thread,
                open: { open(BotRoute(bot: owner, thread: $0, find: nil)) },
                describe: { row in
                    ChatRowModel(row: row, now: .now, bots: bots, owner: owner, groups: model.groups, draft: model.draftMark(of: row.summary.id))
                },
                menu: { row in
                    let notice: String = String(
                        localized: "Chat hidden. Find it in \(name) › Chats › Hidden.",
                        comment: "Home: where to find a hidden chat in its bot or group. The argument is the name of the bot or group")
                    branchActions.menu(row, hiddenNotice: notice) { chatsOf = ChatsOf(owner: owner, picked: row.summary.id) }
                })
                .id(owner)
        }
    }

    private func groupRow(_ group: GroupChat) -> some View {
        let muted: Bool = model.mutedBots.contains(group.id)
        let stand: RowStand = group.standOnHome(muted: muted)
        return Button {
            // The release of a swipe reaches the Button too: it opens nothing then.
            guard !swipedJustNow(swipedAt, now: .now) else { return }
            open(BotRoute(bot: group.id, thread: stand.chat.thread, find: nil))
        } label: {
            TeamRowView(group: group, stand: stand, muted: muted, pinned: model.pinnedBots.contains(group.id), now: .now)
                .swipeToHide(
                    String(localized: "Hide", comment: "Swipe and context action: hides a chat or a bot from the list"), systemImage: "eye.slash",
                    moved: { swipedAt = .now }
                ) { hide(group) }
        }
        .buttonStyle(RowPressStyle())
        .background(selection?.bot == group.id ? Tone.nested : Color.clear)
        .contextMenu { groupMenu(group) }
        .accessibilityIdentifier("home.team.\(group.team.record.name)")
    }

    private func botRow(_ bot: Bot) -> some View {
        let muted: Bool = model.mutedBots.contains(bot.id)
        let stand: RowStand = bot.standOnHome(muted: muted)
        return Button {
            // The release of a swipe reaches the Button too: it opens nothing then.
            guard !swipedJustNow(swipedAt, now: .now) else { return }
            // The chat the row describes (items 2840 and 4373): its main chat over its branches, else where something waits
            // or is unread.
            open(BotRoute(bot: bot.id, thread: stand.chat.thread, find: nil))
        } label: {
            BotRowView(bot: bot, stand: stand, muted: muted, pinned: model.pinnedBots.contains(bot.id), now: .now)
                .swipeToHide(
                    String(localized: "Hide", comment: "Swipe and context action: hides a chat or a bot from the list"), systemImage: "eye.slash",
                    moved: { swipedAt = .now }
                ) { hide(bot) }
        }
        .buttonStyle(RowPressStyle())
        .background(selection?.bot == bot.id ? Tone.nested : Color.clear)
        .contextMenu { menu(bot) }
    }

    /// Dot's row (item 3625): an ordinary plain chat row, like the other bots' (`BotRowView`, whose
    /// `home.bot.dot` identifier and `botLabel` it keeps), pinned at the top of All for good — no swipe to hide
    /// it, and its menu (`menu(dot)`) offers no pin, hide or delete, so it wears no pin mark either: one kept from when
    /// it could be pinned could never be taken off. A tap opens the chat the row describes,
    /// as the large centred face it replaces did.
    private func dotRow(_ dot: Bot) -> some View {
        let muted: Bool = model.mutedBots.contains(dot.id)
        let stand: RowStand = dot.standOnHome(muted: muted)
        return Button {
            open(BotRoute(bot: dot.id, thread: stand.chat.thread, find: nil))
        } label: {
            BotRowView(bot: dot, stand: stand, muted: muted, pinned: false, now: .now)
        }
        .buttonStyle(RowPressStyle())
        .background(selection?.bot == dot.id ? Tone.nested : Color.clear)
        .contextMenu { menu(dot) }
        .id(dot.id)
    }

    @ViewBuilder private func menu(_ bot: Bot) -> some View {
        if !bot.isDot {
            Button { model.togglePin(bot.id) } label: { AppMenuLabel(model.pinnedBots.contains(bot.id)
                    ? String(localized: "Unpin", comment: "Swipe and context action on a pinned chat")
                    : String(localized: "Pin", comment: "Swipe and context action: keeps a chat at the top"), systemImage: model.pinnedBots.contains(bot.id) ? "pin.slash" : "pin") }
        }
        Button { model.toggleMute(bot.id) } label: { AppMenuLabel(model.mutedBots.contains(bot.id)
                ? String(localized: "Unmute", comment: "Home: a bot's unread count counts again")
                : String(localized: "Mute", comment: "Home: a bot's unread chats are not counted"), systemImage: model.mutedBots.contains(bot.id) ? "bell" : "bell.slash") }
        if bot.unread > 0 {
            Button { Task { problem = await model.markRead(bot) } } label: { AppMenuLabel(String(localized: "Mark as read", comment: "Home: marks every chat of a bot read"), systemImage: "checkmark.message") }
        }
        if !bot.isDot {
            if bot.record.hiddenAt == nil {
                Button { hide(bot) } label: { AppMenuLabel(String(localized: "Hide", comment: "Swipe and context action: hides a chat or a bot from the list"), systemImage: "eye.slash") }
            } else {
                Button {
                    Task { problem = await model.hideBot(bot.id, hidden: false) }
                } label: { AppMenuLabel(String(localized: "Unhide", comment: "Swipe, menu and button: brings a hidden chat or bot back into the list"), systemImage: "eye") }
            }
            Divider()
            Button(role: .destructive) {
                // A bot's deletion always asks: the switch of Settings › General is about chats, and an agent goes for good.
                deleting = bot
            } label: { AppMenuLabel(String(localized: "Delete…", comment: "Context menu of a chat: asks before deleting"), systemImage: "trash") }
        }
    }

    /// A group chat's menu (item 2326): a bot's, keyed by its team's id, with Group settings for its profile.
    @ViewBuilder private func groupMenu(_ group: GroupChat) -> some View {
        Button { model.togglePin(group.id) } label: { AppMenuLabel(model.pinnedBots.contains(group.id)
                ? String(localized: "Unpin", comment: "Swipe and context action on a pinned chat")
                : String(localized: "Pin", comment: "Swipe and context action: keeps a chat at the top"), systemImage: model.pinnedBots.contains(group.id) ? "pin.slash" : "pin") }
        Button { model.toggleMute(group.id) } label: { AppMenuLabel(model.mutedBots.contains(group.id)
                ? String(localized: "Unmute", comment: "Home: a bot's unread count counts again")
                : String(localized: "Mute", comment: "Home: a bot's unread chats are not counted"), systemImage: model.mutedBots.contains(group.id) ? "bell" : "bell.slash") }
        if group.unread > 0 {
            Button {
                Task { problem = await model.markRead(group) }
            } label: { AppMenuLabel(String(localized: "Mark as read", comment: "Home: marks every chat of a bot read"), systemImage: "checkmark.message") }
        }
        Button { ownerNavigated(); profileOf = group.id } label: { AppMenuLabel(String(localized: "Group settings", comment: "Home: a group chat's menu, opens its profile"), systemImage: "gearshape") }
        if group.team.record.hiddenAt == nil {
            Button { hide(group) } label: { AppMenuLabel(String(localized: "Hide", comment: "Swipe and context action: hides a chat or a bot from the list"), systemImage: "eye.slash") }
        } else {
            Button {
                Task { problem = await model.hideGroup(group.id, hidden: false) }
            } label: { AppMenuLabel(String(localized: "Unhide", comment: "Swipe, menu and button: brings a hidden chat or bot back into the list"), systemImage: "eye") }
        }
        Divider()
        Button(role: .destructive) {
            deletingGroup = group
        } label: { AppMenuLabel(String(localized: "Remove…", comment: "Home: a group chat's menu, asks before removing it"), systemImage: "trash") }
    }

    /// One chat that waits on the owner (item 3624): an ordinary chat row — its owner's face, its title, what it
    /// wants in `Tone.warn` on the second line and an accent dot where the time stands — a tap opening the chat on
    /// its ask. `home.waiting.<thread>` names the row for VoiceOver and the UI tests; no band stands around it.
    private func waitingRow(_ chat: UnreadChat) -> some View {
        Button { open(BotRoute(bot: chat.owner, thread: chat.id, find: nil)) } label: {
            ChatRow(
                chat: ChatRowModel(row: chat.row, now: .now, bots: bots, owner: chat.owner, groups: model.groups, draft: model.draftMark(of: chat.row.summary.id)),
                onHome: true, waitingWords: waitingWords(chat.row))
        }
        .buttonStyle(RowPressStyle())
        .background(selection?.thread == chat.id ? Tone.nested : Color.clear)
        .accessibilityIdentifier("home.waiting.\(chat.id)")
    }

    // MARK: The bottom

    /// The search's field, under the thumb while the search is open (item 3804, the owner's shake report): at rest no
    /// field stands at the foot, and the round button beside the title opens it (`focusSearch`). The field takes the
    /// focus as it appears, since a field that is not on the screen yet cannot be focused.
    private var searchBar: some View {
        HStack(spacing: Space.xs) {
            Image(pen: "magnifyingglass").font(.system(.body, weight: .medium)).foregroundStyle(Tone.secondary)
            TextField(String(localized: "Search", comment: "Home: the search of bots, chats and messages"), text: $query)
                .textRole(.body)
                .focused($searchFocused)
                .submitLabel(.search)
                .accessibilityIdentifier("home.search")
            Button(action: closeSearch) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark.circle.fill", textStyle: .body).frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle()) }
            .labelStyle(.iconOnly)
            .accessibilityLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"))
            .accessibilityIdentifier("home.search.close")
            .foregroundStyle(Tone.tertiary)
        }
        .padding(.leading, Space.m)
        .frame(minHeight: 48)
        .interactiveGlass(in: Capsule())
        .padding(.horizontal, Space.gutter)
        .padding(.bottom, Space.xs)
        // Rows fade into the ground before they reach the field, as under the floating bar (item 4013): no chat
        // shows through the glass, beside it or under it, and where nothing scrolls the fade is the ground itself,
        // so no band stands. Drawn above the field's own top, so the list keeps its room.
        .background { FootFade(ground: Tone.ground).padding(.top, -FootFade.rise) }
        // A debug scene that opens on finds shows them without the keyboard over them.
        .onAppear { if startsSearch == nil { searchFocused = true } }
    }

    private func closeSearch() {
        query = ""
        searchFocused = false
        searching = false
        scope = .all
    }

    private func open(_ route: BotRoute) {
        searchFocused = false
        selection = route
    }

    /// ⌘K or "/" (item 3556): the search of everything, its field focused.
    private func focusSearch() {
        ownerNavigated()
        scope = .all
        searching = true
        searchFocused = true
    }

    /// Hides the bot (item 2465): a flag on the Mac, and the toast says its work goes on, with an Undo.
    private func hide(_ bot: Bot) {
        Task {
            problem = await model.hideBot(bot.id, hidden: true)
            guard problem == nil else { return }
            let message: ToastMessage = ToastMessage(
                id: UUID(),
                text: String(localized: "\(bot.record.name) is hidden. Its schedules and watchers keep running.", comment: "Toast: a bot was hidden; the argument is its name"),
                systemImage: "eye.slash", actionTitle: String(localized: "Undo", comment: "Toast action: takes back what was just done"))
            undoHides = [message.id: bot.id]
            toast = message
        }
    }

    /// Hides the group chat (item 2882): a flag on its team on the Mac, and the toast says its chats go on, with an Undo.
    private func hide(_ group: GroupChat) {
        Task {
            problem = await model.hideGroup(group.id, hidden: true)
            guard problem == nil else { return }
            let message: ToastMessage = ToastMessage(
                id: UUID(),
                text: String(localized: "\(group.team.record.name) is hidden. Its chats keep running.", comment: "Toast: a group chat was hidden; the argument is its name"),
                systemImage: "eye.slash", actionTitle: String(localized: "Undo", comment: "Toast action: takes back what was just done"))
            undoHides = [message.id: group.id]
            toast = message
        }
    }
}

/// The bots the owner hid (item 2465), each with Unhide (its button, a swipe or its menu); a tap opens its chat. A
/// hidden bot works on: its schedules, watchers and runs go on, and its questions and notifications still come.
struct HiddenBotsSheet: View {
    let open: (BotRoute) -> Void
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var problem: SettingsFailure?

    private var hidden: [Bot] { model.bots.filter(standsHidden) }
    /// The group chats the owner hid (item 2882), listed under the bots.
    private var hiddenGroups: [GroupChat] { model.groups.filter(standsHidden) }

    var body: some View {
        NavigationStack {
            List {
                if let problem {
                    FailureBanner(failure: problem, retry: nil).listRowBackground(Tone.ground)
                }
                Text(String(localized: "Hidden bots keep working: their schedules and watchers run, and their questions reach you.", comment: "Hidden bots list: what hiding does"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary)
                    .listRowBackground(Tone.ground).listRowSeparator(.hidden)
                ForEach(hidden) { bot in
                    HStack(spacing: 0) {
                        // The chat the row describes (item 2840), as a group chat's row here opens: not the main chat
                        // when an unread chat is what the row's last line and mark say (item 3080).
                        Button {
                            open(BotRoute(bot: bot.id, thread: bot.rowChat(muted: model.mutedBots.contains(bot.id)).thread, find: nil))
                        } label: {
                            BotRowView(bot: bot, stand: bot.stand(muted: model.mutedBots.contains(bot.id)), muted: model.mutedBots.contains(bot.id), pinned: false, now: .now)
                        }
                        .buttonStyle(.plain)
                        UnhideButton(name: bot.record.name) { unhide(bot) }
                            .accessibilityIdentifier("hidden.unhide." + bot.id)
                    }
                    .listRowBackground(Tone.ground)
                    .listRowSeparator(.hidden)
                    .listRowInsets(EdgeInsets(top: 0, leading: 0, bottom: 0, trailing: Space.gutter))
                    .swipeActions(edge: .trailing) {
                        Button { unhide(bot) } label: { AppMenuLabel(String(localized: "Unhide", comment: "Swipe, menu and button: brings a hidden chat or bot back into the list"), systemImage: "eye") }
                            .tint(Tone.glyph)
                    }
                }
                ForEach(hiddenGroups) { group in
                    HStack(spacing: 0) {
                        Button {
                            open(BotRoute(bot: group.id, thread: group.rowChat(muted: model.mutedBots.contains(group.id)).thread, find: nil))
                        } label: {
                            TeamRowView(group: group, stand: group.stand(muted: model.mutedBots.contains(group.id)), muted: model.mutedBots.contains(group.id), pinned: false, now: .now)
                        }
                        .buttonStyle(.plain)
                        UnhideButton(name: group.team.record.name) { unhide(group) }
                            .accessibilityIdentifier("hidden.unhide." + group.id)
                    }
                    .listRowBackground(Tone.ground)
                    .listRowSeparator(.hidden)
                    .listRowInsets(EdgeInsets(top: 0, leading: 0, bottom: 0, trailing: Space.gutter))
                    .swipeActions(edge: .trailing) {
                        Button { unhide(group) } label: { AppMenuLabel(String(localized: "Unhide", comment: "Swipe, menu and button: brings a hidden chat or bot back into the list"), systemImage: "eye") }
                            .tint(Tone.glyph)
                    }
                }
            }
            .listStyle(.plain)
            .pageGround()
            .overlay {
                if hidden.isEmpty, hiddenGroups.isEmpty {
                    EmptyState(
                        title: String(localized: "Nothing hidden", comment: "Hidden chats list: empty state title"), systemImage: "eye",
                        detail: String(localized: "Swipe left to hide a bot or group.", comment: "Hidden bots list: empty state detail"),
                        actionTitle: nil, action: {})
                }
            }
            .navigationTitle(String(localized: "Hidden", comment: "Title of the list of hidden chats or bots"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button(role: .confirm, action: close) { AppLabel(String(localized: "Done", comment: "Hidden bots sheet: closes it"), systemImage: "checkmark", textStyle: .body) }
                }
            }
        }
    }

    private func unhide(_ bot: Bot) {
        Task { problem = await model.hideBot(bot.id, hidden: false) }
    }

    private func unhide(_ group: GroupChat) {
        Task { problem = await model.hideGroup(group.id, hidden: false) }
    }
}

/// What the write button and the sheet it opens are called. The Agents hint names the button and the sheet's tile by
/// these same words, so the hint cannot drift from what they carry (item 3995).
var newChatWords: String { String(localized: "New chat", comment: "Write picker: opens a new empty chat with the bot") }

/// The sheet's tile that makes a bot, named as the Agents hint names it.
var newBotWords: String { String(localized: "New bot", comment: "Home: makes a new bot") }

/// Home's hint when the owner has no bot yet (pure, item 3990): it names the button by the words VoiceOver
/// says for it (`newChatWords`, the write button's accessibility label), not by a name no element carries.
func homeNoBotHint(button: String) -> String {
    String(localized: "Tap \(button) to create a bot.", comment: "Home: the hint when the owner has no agent yet; the argument is the button's name, as VoiceOver says it")
}

/// The New chat sheet (items 3573, 3951 and 3966), a tap on Home's write button. What makes something new stands first,
/// as two tiles side by side; under them the bots of Home's list in its order, each one row: its face, its name and
/// what it is for. Where a bot stands is Home's to say. A tap opens its chat, a long press offers an empty one.
/// Hidden bots and bots that exist only inside a team stand where Home leaves them.
struct WritePickerSheet: View {
    let openMain: (Bot) -> Void
    let openNew: (Bot) -> Void
    let newBot: () -> Void
    let newTeam: () -> Void
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @State private var words: String = ""

    /// A list shorter than this is read at a glance and needs no search.
    private static let searchFrom: Int = 6

    private var bots: [Bot] { model.bots.filter { listsAsRow($0, pinned: model.pinnedBots) && !standsHidden($0) } }
    private var shown: [Bot] { pickerBots(bots, matching: words) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.xl) {
                if words.isEmpty { tiles }
                if shown.isEmpty, !words.isEmpty {
                    SearchEmptyState(query: words)
                } else if !shown.isEmpty {
                    // With every bot hidden the two tiles stand alone: no heading over an empty card (item 4003).
                    GroupedSection(header: String(localized: "Bots", comment: "Group chat: the bots of the team"), footer: nil) {
                        ForEach(shown) { row($0) }
                    }
                }
            }
            .padding(.horizontal, Space.groupedGutter)
            .padding(.vertical, Space.s)
            .readableColumn()
        }
        .scrollDismissesKeyboard(.immediately)
        .modifier(PickerSearch(words: $words, offered: bots.count >= Self.searchFrom))
        .inspectorSheet(title: newChatWords, close: close)
    }

    private var tiles: some View {
        let layout: AnyLayout = dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(spacing: Space.s)) : AnyLayout(HStackLayout(spacing: Space.s))
        return layout {
            MakeTile(
                title: newBotWords,
                faces: [MakeTile.unborn], action: newBot)
                .accessibilityIdentifier("home.newBot")
            MakeTile(
                title: String(localized: "New group chat", comment: "Home: makes a group chat with some bots"),
                faces: MakeTile.company, action: newTeam)
                .accessibilityIdentifier("home.newTeam")
        }
    }

    private func row(_ bot: Bot) -> some View {
        let role: String = shownRole(bot.record)
        let spoken: String = [bot.record.name, role].filter { !$0.isEmpty }.joined(separator: ", ")
        return Button { openMain(bot) } label: {
            HStack(spacing: Space.m) {
                BotFace(id: bot.id, look: bot.record.look, size: 40)
                VStack(alignment: .leading, spacing: 2) {
                    Text(bot.record.name).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                    if !role.isEmpty {
                        Text(role).textRole(.footnote).foregroundStyle(Tone.secondary)
                            .lineLimit(dynamicTypeSize.isAccessibilitySize ? 3 : 1)
                    }
                }
                Spacer(minLength: 0)
            }
            .padding(.horizontal, Space.groupedGutter)
            .frame(minHeight: Metric.rowWithDescription)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .contextMenu {
            Button { openNew(bot) } label: { AppMenuLabel(newChatWords, systemImage: "square.and.pencil") }
                .accessibilityIdentifier("writePicker.new.\(bot.id)")
        }
        .accessibilityElement(children: .ignore)
        .accessibilityAddTraits(.isButton)
        .accessibilityLabel(spoken)
        .accessibilityAction { openMain(bot) }
        .accessibilityAction(named: Text(newChatWords)) { openNew(bot) }
        .accessibilityIdentifier("writePicker.bot.\(bot.id)")
    }
}

/// The bots whose name or purpose holds each of the written words, whatever their case and accents; all of them for no
/// words.
func pickerBots(_ bots: [Bot], matching words: String) -> [Bot] {
    let parts: [Substring] = words.split(whereSeparator: \.isWhitespace)
    return bots.filter { bot in
        let text: String = bot.record.name + " " + shownRole(bot.record)
        return parts.allSatisfy { text.localizedStandardContains($0) }
    }
}

/// The search field of the New chat sheet, where the list is long enough to want one.
private struct PickerSearch: ViewModifier {
    @Binding var words: String
    let offered: Bool

    func body(content: Content) -> some View {
        if offered {
            content.searchable(
                text: $words, placement: .navigationBarDrawer(displayMode: .always),
                prompt: Text(String(localized: "Search bots", comment: "New chat sheet: the search field over the bots")))
        } else {
            content
        }
    }
}

/// A tile that makes something new: its icon over its words, half the sheet's width (item 3966).
private struct MakeTile: View {
    let title: String
    let faces: [AgentLook]
    let action: () -> Void
    @ScaledMetric(relativeTo: .body) private var scaledSide: CGFloat = 40

    /// The faces grow with the text up to the size at which three of them still fit beside the plus on the narrowest
    /// iPhone (item 4003); the words under them grow on.
    private var side: CGFloat { min(scaledSide, 72) }

    /// The face of a bot still to be made, and the faces of a group: of the bots' own family, no bot's own.
    static let unborn: AgentLook = AgentLook(shape: BotShape.cloud.rawValue, expression: "calm", colour: BotColour.green.rawValue)
    static let company: [AgentLook] = [(BotShape.squircle, BotColour.orange), (.pebble, .pink), (.droplet, .blue)].map {
        AgentLook(shape: $0.0.rawValue, expression: "calm", colour: $0.1.rawValue)
    }

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: Space.s) {
                HStack(spacing: -side * 0.2) {
                    ForEach(faces, id: \.self) { BotFace(id: "", look: $0, size: side) }
                }
                Text(title).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                    .multilineTextAlignment(.leading)
            }
            .padding(Space.m)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(alignment: .topTrailing) {
                AppGlyph(name: "plus", size: 20).foregroundStyle(Tone.secondary)
                    .padding(Space.m)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .background(Tone.card, in: RoundedRectangle(cornerRadius: Radius.section, style: .continuous))
        .clipShape(RoundedRectangle(cornerRadius: Radius.section, style: .continuous))
    }
}

/// A bot or a group whose chats a sheet of the home lists.
private struct ChatsOf: Identifiable {
    let owner: String
    let picked: String
    var id: String { owner }
}

/// One bot of the home: its face, its name, where it stands (item 1920: what waits on the owner, its work, what it
/// waits on) or else the last line of its latest chat, the day, always shown, and the unread dot.
struct BotRowView: View {
    let bot: Bot
    /// Where it stands, and the chat a tap opens (item 2840): the row's last line, its time and its mark are that chat's.
    let stand: RowStand
    let muted: Bool
    let pinned: Bool
    let now: Date
    @Environment(\.textFace) private var face: TextFace
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.listDensity) private var density: ListDensity

    /// The name's and the line's styles follow the owner's text size (item 4268), measured in `AnswerBubbleTests`.
    static func titleFont(_ face: TextFace) -> Font { .system(.callout, design: face.design, weight: .medium) }
    static func lineFont(_ face: TextFace) -> Font { .system(.subheadline, design: face.design).scaled(by: 14.0 / 15.0) }

    var body: some View {
        let row: ListRowMetrics = density.metrics
        HStack(alignment: .center, spacing: Space.m) {
            LivingBotFace(id: bot.id, look: bot.record.look, size: 44, alive: stand.state.isLive)
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                    Text(bot.record.name)
                        .font(Self.titleFont(face))
                        .lineSpacing(ResolvedTypeRole(.body, size: dynamicTypeSize, face: face).leading)
                        .foregroundStyle(Tone.text)
                        .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
                        .fixedSize(horizontal: false, vertical: dynamicTypeSize.isAccessibilitySize)
                        .layoutPriority(dynamicTypeSize.isAccessibilitySize ? 1 : 0)
                        .accessibilityIdentifier("home.botRowTitle")
                    if pinned { Image(pen: "pin.fill").font(.system(.caption2, weight: .semibold)).foregroundStyle(Tone.tertiary) }
                    if muted { Image(pen: "bell.slash").font(.system(.caption2, weight: .semibold)).foregroundStyle(Tone.tertiary) }
                    // A bot that carries too much (item 2067), quietly: its reasons are on its profile.
                    if bot.overloaded {
                        Image(pen: "gauge.with.dots.needle.100percent").font(.system(.caption2, weight: .semibold)).foregroundStyle(Tone.tertiary)
                            .accessibilityIdentifier("home.bot.overloaded")
                    }
                    Spacer(minLength: Space.xs)
                    if !dynamicTypeSize.isAccessibilitySize, let shown = stand.chat.row {
                        RowTrailing(time: rowTime(shown.summary.updatedAt, now: now))
                    }
                }
                HStack(alignment: .center, spacing: Space.xs) {
                    RowStateLine(state: stand.state, preview: preview, lineLimit: dynamicTypeSize.isAccessibilitySize ? nil : 1)
                        .accessibilityIdentifier("home.botRowLine")
                        .font(Self.lineFont(face))
                        .lineSpacing(ResolvedTypeRole(.footnote, size: dynamicTypeSize, face: face).leading)
                        .fixedSize(horizontal: false, vertical: dynamicTypeSize.isAccessibilitySize)
                    Spacer(minLength: Space.xs)
                    if stand.marked {
                        UnreadMark(ended: endedUnread(state: stand.state, latest: stand.chat.row, unread: stand.unread))
                    }
                }
                if dynamicTypeSize.isAccessibilitySize, let shown = stand.chat.row {
                    RowTrailing(time: rowTime(shown.summary.updatedAt, now: now))
                }
            }
        }
        .padding(.horizontal, Space.gutter)
        .frame(minHeight: row.homeHeight)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(botLabel(bot, stand: stand, pinned: pinned, muted: muted))
        .accessibilityIdentifier("home.bot.\(bot.id)")
    }

    private var preview: String {
        if let shown = stand.chat.row, !shown.summary.lastMessage.isEmpty { return shown.summary.lastMessage }
        if !bot.record.role.isEmpty { return shownRole(bot.record) }
        if bot.chats.isEmpty { return String(localized: "No chat yet", comment: "Home: a bot that has no chat") }
        // It opens on an empty chat (after Start fresh), and its other chats have rows of their own.
        return String(localized: "New chat", comment: "Write picker: opens a new empty chat with the bot")
    }
}

/// What VoiceOver reads for a bot: its name, what waits, its last line.
func botLabel(_ bot: Bot, stand: RowStand, pinned: Bool, muted: Bool) -> String {
    var parts: [String] = [bot.record.name]
    if let words = rowStateWords(stand.state) { parts.append(words) }
    if bot.overloaded { parts.append(String(localized: "Overloaded", comment: "VoiceOver: a bot that carries too much")) }
    parts += rowMarks(pinned: pinned, muted: muted).map(rowMarkWords)
    if stand.unread { parts.append(String(localized: "Unread", comment: "VoiceOver: a bot has unread chats")) }
    if let shown = stand.chat.row, !shown.summary.lastMessage.isEmpty { parts.append(shown.summary.lastMessage) }
    return parts.joined(separator: ", ")
}

/// What VoiceOver says for a mark a chat's row draws (item 4204).
private func rowMarkWords(_ mark: RowMark) -> String {
    switch mark {
    case .pinned: String(localized: "Pinned", comment: "VoiceOver: a chat's row is pinned")
    case .muted: String(localized: "Muted", comment: "VoiceOver: a chat's row is muted")
    }
}

/// The chips over the search: All, Messages, Bots, Files, in a row that scrolls sideways when the words are large.
/// They are the same `Chip` as Home's filters, so a chosen chip is one look everywhere.
struct SearchChips: View {
    @Binding var scope: SearchScope

    var body: some View {
        ScrollView(.horizontal) {
            HStack(spacing: Space.xs) {
                ForEach(SearchScope.allCases, id: \.self) { chip in
                    let on: Bool = chip == scope
                    Chip(title: searchScopeTitle(chip), systemImage: nil, isSelected: on) { scope = chip }
                        .haptic(.selection, trigger: on)
                        .accessibilityIdentifier("search.chip.\(chip.rawValue)")
                }
            }
            .padding(.horizontal, Space.gutter)
        }
        .scrollIndicators(.hidden)
        .background(Tone.ground)
    }
}

/// A chip's word.
func searchScopeTitle(_ scope: SearchScope) -> String {
    switch scope {
    case .all: String(localized: "All", comment: "Search chip: every kind of find")
    case .messages: String(localized: "Messages", comment: "Home search: finds in what the chats say")
    case .bots: String(localized: "Bots", comment: "Title of the home: the list of bots")
    case .files: String(localized: "Files", comment: "Search chip and section: the files attached to the chats or made by their runs")
    }
}

/// The finds of the home's search under its chip: bots, chats, what the chats say and their files, each kind under its
/// heading; under All a few of each, with "See all" for a kind it cut short. A find in a message opens its chat at that
/// message with Find in chat on the search's words, ringed for a moment; a file opens the chat carrying it at its
/// message, also ringed; a message no longer loaded opens its chat and says so calmly (item 3577).
struct HomeResults: View {
    let finds: HomeFinds
    /// The kinds All cut short (`cutShort`), each with its "See all".
    let seeAll: Set<SearchScope>
    let scope: SearchScope
    /// The search's words, which Find in chat opens with.
    let query: String
    /// The Mac was not asked for these words yet: what `hits` and `files` hold answers other words.
    let unasked: Bool
    let hits: Loadable<[ChatHit]>
    let files: Loadable<[FileHit]>
    let bots: [Bot]
    /// The owner's group chats: a find in one of their chats opens under its team's header.
    let groups: [GroupChat]
    /// The muted bots and group chats: a row's mark and the chat it opens count unread as the home's do (item 3080).
    let muted: Set<String>
    let open: (BotRoute) -> Void
    let pick: (SearchScope) -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            // A group chat found by its name, under the home's own heading for them (item 2277); the Bots chip shows all.
            if !finds.groups.isEmpty {
                section(String(localized: "Group chats", comment: "Home: the header of the owner's teams"), more: finds.bots.isEmpty ? .bots : nil) {
                    ForEach(finds.groups) { group in
                        // The chat the row describes (item 2840), as on the home (item 3080).
                        Button {
                            open(BotRoute(bot: group.id, thread: group.rowChat(muted: muted.contains(group.id)).thread, find: nil))
                        } label: { TeamRowView(group: group, stand: group.stand(muted: muted.contains(group.id)), muted: muted.contains(group.id), pinned: false, now: .now) }
                            .buttonStyle(RowPressStyle())
                    }
                }
            }
            if !finds.bots.isEmpty {
                section(String(localized: "Bots", comment: "Title of the home: the list of bots"), more: .bots) {
                    ForEach(finds.bots) { bot in
                        Button {
                            open(BotRoute(bot: bot.id, thread: bot.rowChat(muted: muted.contains(bot.id)).thread, find: nil))
                        } label: { BotRowView(bot: bot, stand: bot.stand(muted: muted.contains(bot.id)), muted: muted.contains(bot.id), pinned: false, now: .now) }
                            .buttonStyle(RowPressStyle())
                    }
                }
            }
            if !finds.chats.isEmpty {
                section(String(localized: "Chats", comment: "Title of the chat list"), more: .messages) {
                    ForEach(finds.chats, id: \.summary.id) { row in
                        Button { open(BotRoute(bot: owner(of: row.summary.id), thread: row.summary.id, find: nil)) } label: {
                            ListRow(systemImage: nil, title: row.summary.title, description: row.summary.lastMessage, accessory: .detail(rowTime(row.summary.updatedAt, now: .now)))
                                .padding(.horizontal, Space.gutter)
                        }
                        .buttonStyle(RowPressStyle())
                        .accessibilityIdentifier("search.chat")
                    }
                }
            }
            if !finds.messages.isEmpty {
                section(String(localized: "Messages", comment: "Home search: finds in what the chats say"), more: finds.chats.isEmpty ? .messages : nil) {
                    ForEach(finds.messages, id: \.self) { hit in
                        Button {
                            let find = ChatFind(query: query, word: markedWord(hit.snippet) ?? query, snippet: hit.snippet)
                            open(BotRoute(bot: owner(of: hit.threadId), thread: hit.threadId, find: find))
                        } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                // A chat older than the ones the phone holds has no title here (the search names none).
                                if !title(of: hit.threadId).isEmpty {
                                    Text(title(of: hit.threadId)).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                                        .lineLimit(dynamicTypeSize.isAccessibilitySize ? 3 : 1)
                                }
                                Text(snippetText(hit.snippet)).textRole(.footnote).foregroundStyle(Tone.secondary)
                                    .lineLimit(dynamicTypeSize.isAccessibilitySize ? 4 : 2)
                            }
                            .frame(maxWidth: .infinity, minHeight: Metric.rowWithDescription, alignment: .leading)
                            .padding(.horizontal, Space.gutter)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(RowPressStyle())
                        .accessibilityLabel(
                            String(localized: "Message", comment: "Home search: a result is a message in a chat")
                                + (title(of: hit.threadId).isEmpty ? "" : ", " + title(of: hit.threadId)) + ": " + snippetPlain(hit.snippet))
                        .accessibilityIdentifier("search.message")
                    }
                }
            }
            if !finds.files.isEmpty {
                section(searchScopeTitle(.files), more: .files) {
                    ForEach(finds.files, id: \.self) { file in
                        Button {
                            let find = ChatFind(
                                query: "", word: "", snippet: "",
                                file: ChatFind.FileFind(runId: file.runId, attachmentId: file.attachmentId, name: file.name))
                            open(BotRoute(bot: owner(of: file.threadId), thread: file.threadId, find: find))
                        } label: {
                            ListRow(
                                systemImage: file.kind == "attachment" ? "paperclip" : "doc.text", title: file.name, description: fileLine(file),
                                accessory: .detail(rowTime(file.at, now: .now)))
                            .padding(.horizontal, Space.gutter)
                        }
                        .buttonStyle(RowPressStyle())
                        .accessibilityLabel(
                            String(localized: "File", comment: "Home search: a result is a file in a chat") + ", " + file.name + ", " + fileLine(file))
                        .accessibilityIdentifier("search.file")
                    }
                }
            }
            if let failure = messagesFailure {
                problem(String(
                    localized: "Messages could not be searched: \(failureWords(failure))",
                    comment: "Home search: the Mac's search of messages failed; the argument is why"))
            }
            if let failure = filesFailure {
                problem(String(
                    localized: "Files could not be searched: \(failureWords(failure))",
                    comment: "Home search: the Mac's search of files failed; the argument is why"))
            }
            switch searchFoot(found: !finds.isEmpty, searching: loading, failed: messagesFailure != nil || filesFailure != nil) {
            case .searching:
                HStack(spacing: Space.xs) {
                    ProgressView()
                    Text(String(localized: "Searching…", comment: "Home search: the Mac is asked for the messages and files that hold the words"))
                        .textRole(.body).foregroundStyle(Tone.secondary)
                }
                .frame(maxWidth: .infinity)
                .padding(Space.l)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("search.searching")
            case .nothing:
                Text(String(localized: "Nothing found", comment: "Home search: no bot, chat, message or file under the chosen chip holds the words"))
                    .textRole(.body).foregroundStyle(Tone.secondary).frame(maxWidth: .infinity).padding(Space.xl)
                    .accessibilityIdentifier("search.nothing")
            case .none: EmptyView()
            }
        }
        .padding(.vertical, Space.s)
    }

    /// Whether a search this chip shows is still under way (Bots needs none of the Mac's).
    private var loading: Bool {
        switch scope {
        case .bots: false
        case .messages: unasked || isLoading(hits)
        case .files: unasked || isLoading(files)
        case .all: unasked || isLoading(hits) || isLoading(files)
        }
    }

    /// Why the messages could not be searched, under the chips that show them.
    private var messagesFailure: SettingsFailure? {
        guard !unasked, scope == .all || scope == .messages, case .failed(let failure) = hits else { return nil }
        return failure
    }

    private var filesFailure: SettingsFailure? {
        guard !unasked, scope == .all || scope == .files, case .failed(let failure) = files else { return nil }
        return failure
    }

    private func isLoading<Value: Sendable>(_ state: Loadable<Value>) -> Bool {
        if case .loading = state { return true }
        return false
    }

    private func problem(_ words: String) -> some View {
        Text(words).textRole(.footnote).foregroundStyle(Tone.secondary).padding(.horizontal, Space.gutter)
    }

    /// A file's second line: where it is and the chat it is in.
    private func fileLine(_ file: FileHit) -> String {
        let chat: String = title(of: file.threadId)
        let place: String = file.kind == "attachment" ? String(localized: "Attached", comment: "Search: a file the owner attached to a message") : file.path
        return chat.isEmpty ? place : "\(place) · \(chat)"
    }

    private func section<Content: View>(_ title: String, more: SearchScope?, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                Text(title).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.secondary)
                Spacer(minLength: Space.xs)
                if let more, seeAll.contains(more) {
                    Button(String(localized: "See all", comment: "Search: shows every find of a kind, under its chip")) { pick(more) }
                        .textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text)
                        .frame(minHeight: Metric.hit)
                        .accessibilityIdentifier("search.seeAll.\(more.rawValue)")
                }
            }
            .padding(.horizontal, Space.gutter)
            .padding(.bottom, Space.xxs)
            content()
        }
    }

    private func owner(of thread: String) -> String {
        bots.first { bot in bot.chats.contains { $0.summary.id == thread } }?.id
            ?? groups.first { group in group.chats.contains { $0.summary.id == thread } }?.id ?? dotAgentId
    }

    private func title(of thread: String) -> String {
        (bots.flatMap(\.chats) + groups.flatMap(\.chats)).first { $0.summary.id == thread }?.summary.title ?? ""
    }
}

/// What stands under the finds of the home search.
enum SearchFoot { case searching, nothing, none }

/// The foot of the finds (pure, item 3674): "Nothing found" is said once the Mac answered for these words, and never
/// beside a search that failed, which found nothing because it did not look.
func searchFoot(found: Bool, searching: Bool, failed: Bool) -> SearchFoot {
    if searching { return .searching }
    return found || failed ? .none : .nothing
}

/// A search snippet's words without the daemon's marks (`[...]`), for VoiceOver.
func snippetPlain(_ snippet: String) -> String {
    snippet.replacingOccurrences(of: "[", with: "").replacingOccurrences(of: "]", with: "")
}

/// A search snippet with its matched words (the daemon's `[...]`) in bold.
func snippetText(_ snippet: String) -> AttributedString {
    var out: AttributedString = AttributedString()
    var rest: Substring = snippet[...]
    while let open = rest.firstIndex(of: "["), let close = rest[open...].firstIndex(of: "]") {
        out += AttributedString(String(rest[..<open]))
        var bold: AttributedString = AttributedString(String(rest[rest.index(after: open)..<close]))
        bold.inlinePresentationIntent = .stronglyEmphasized
        out += bold
        rest = rest[rest.index(after: close)...]
    }
    out += AttributedString(String(rest))
    return out
}

/// A new bot (PLAN §27): its name, what it should do and its instructions, which the Mac's bot instructions writer
/// writes (item 2150) with Write instructions, or on Create when they are left empty, and which the owner reads and
/// edits before a second Create saves the bot; the daemon makes it and it greets the owner in its chat.
struct NewBotSheet: View {
    let made: (AgentRecord) -> Void
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var name: String
    @State private var does: String
    @State private var instructions: String = ""
    @State private var making: Bool = false
    @State private var writing: Bool = false
    @State private var lacking: Bool = false
    @State private var written: Bool = false
    @State private var problem: SettingsFailure?
    /// What an import read (item 2287), filling the fields; its actions are the bot's unless the owner gives it every one.
    @State private var draft: BotDraft?
    @State private var everyAction: Bool = false
    /// What an imported bot never does, a line each, for the owner to read and change (item 3941).
    @State private var refuses: String = ""
    @FocusState private var instructionsFocused: Bool

    /// `name` and `does` are what the form opens with (item 2688): a one-job bot of Describe what you need comes with
    /// the model's proposed name and its brief; the home's "+" opens it empty.
    init(name: String = "", does: String = "", made: @escaping (AgentRecord) -> Void, close: @escaping () -> Void) {
        self.made = made
        self.close = close
        _name = State(initialValue: name)
        _does = State(initialValue: does)
    }

    private var named: Bool { !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    private var ready: Bool { named && !making && !writing }
    private var instructionsEmpty: Bool { instructions.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    private var instructionsFooter: String {
        if writing { return String(localized: "Writing the instructions…", comment: "New bot: the instructions writer is at work") }
        if lacking {
            return String(
                localized: "Some steps lack a check or the failures table is missing: edit them or write again.",
                comment: "New bot: the check of the written instructions found a part missing")
        }
        if written { return String(localized: "Read and edit them, then save.", comment: "New bot: the instructions were written") }
        return String(
            localized: "Leave empty and Dot writes them from the name and the job when you press Create.", comment: "New bot: what an empty instructions field does")
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Space.groupedGutter) {
                    BotFace(id: name.isEmpty ? "new" : name, look: nil, size: 72).frame(maxWidth: .infinity).padding(.vertical, Space.s)
                    if let problem {
                        FailureBanner(failure: problem, retry: nil)
                    }
                    GroupedSection(header: nil, footer: nil) {
                        NavigationRow(
                            systemImage: "square.on.square", title: String(localized: "Start from a template", comment: "New bot: opens the bots to start from"),
                            description: nil, detail: nil
                        ) { BotTemplatesPage(made: made) }
                        .accessibilityIdentifier("newBot.templates")
                        NavigationRow(
                            systemImage: "square.and.arrow.down",
                            title: String(localized: "Import from text or a link", comment: "New bot: reads a shared profile into the form (item 2287)"),
                            description: nil, detail: nil
                        ) { ImportBotPage { read in fill(read) } }
                        .accessibilityIdentifier("newBot.import")
                    }
                    if let draft {
                        GroupedSection(
                            header: String(localized: "Imported", comment: "New bot: the section of what an import read"),
                            footer: String(
                                localized: "Its words are someone else's: read them, change what you like. Nothing is made and nothing runs until you press Create.",
                                comment: "New bot: what an imported draft is (item 2287)")
                        ) {
                            ListRow(
                                systemImage: "doc.text",
                                title: draft.source.isEmpty
                                    ? String(localized: "From the text you pasted", comment: "New bot: an import of pasted text") : draft.source,
                                description: String(localized: "It needs: \(draft.needs)", comment: "New bot: what an imported bot needs; the argument is that"),
                                accessory: .none)
                        }
                        GroupedSection(
                            header: String(localized: "Actions", comment: "New bot: the actions an imported bot may use"),
                            footer: everyAction
                                ? String(localized: "It gets every action, as a bot you write does.", comment: "New bot: an imported bot given every action")
                                : String(
                                    localized: "It starts with only these actions: \(draft.tools.joined(separator: ", ")).",
                                    comment: "New bot: an imported bot's actions; the argument is their list")
                        ) {
                            ToggleRow(
                                systemImage: "bolt",
                                title: String(localized: "Give it every action", comment: "New bot: lifts an imported bot's bounds"),
                                description: nil, isOn: $everyAction, footnote: nil)
                            .accessibilityIdentifier("newBot.everyAction")
                        }
                        GroupedSection(
                            header: String(localized: "Never does", comment: "Bot edit page: the edges of the bot's job"),
                            footer: String(localized: "One a line. The bot stops there whoever asks, and says so.", comment: "Bot edit page: what the lines of Never does do")
                        ) {
                            TextField(
                                String(localized: "Write to anyone but me", comment: "Bot edit page: an example of what a bot never does"), text: $refuses, axis: .vertical
                            )
                            .textRole(.body)
                            .lineLimit(2...12)
                            .padding(Space.groupedGutter)
                            .accessibilityLabel(String(localized: "Never does", comment: "Bot edit page: the edges of the bot's job"))
                            .accessibilityIdentifier("newBot.refuses")
                        }
                    }
                    GroupedSection(header: String(localized: "Name", comment: "Rename alert: the field of the chat's new name"), footer: nil) {
                        TextField(String(localized: "Researcher, Editor, Trader…", comment: "New bot: example names in the name field"), text: $name)
                            .textRole(.body)
                            .submitLabel(.next)
                            .padding(.horizontal, Space.groupedGutter)
                            .frame(minHeight: Metric.row)
                            .accessibilityIdentifier("newBot.name")
                    }
                    GroupedSection(
                        header: String(localized: "What should it do?", comment: "New bot: the field of the bot's job"),
                        footer: String(localized: "It greets you in its chat and asks what you want first.", comment: "New bot: what happens once it is made")
                    ) {
                        TextField(
                            String(localized: "Watch my inbox each morning and tell me what needs an answer", comment: "New bot: an example job"), text: $does,
                            axis: .vertical
                        )
                        .textRole(.body)
                        .lineLimit(3...8)
                        .padding(Space.groupedGutter)
                        .accessibilityIdentifier("newBot.does")
                    }
                    GroupedSection(header: String(localized: "Instructions", comment: "New bot: the field of the bot's instructions"), footer: instructionsFooter) {
                        VStack(alignment: .leading, spacing: 0) {
                            TextField(
                                String(localized: "Instructions", comment: "New bot: the field of the bot's instructions"), text: $instructions, axis: .vertical
                            )
                            .textRole(.body)
                            .lineLimit(4...24)
                            .focused($instructionsFocused)
                            .disabled(writing)
                            .padding(Space.groupedGutter)
                            .accessibilityIdentifier("newBot.instructions")
                            Button { write() } label: {
                                HStack(spacing: Space.xs) {
                                    if writing { ProgressView() } else { Image(pen: "sparkles") }
                                    Text(
                                        instructionsEmpty
                                            ? String(localized: "Write instructions", comment: "New bot: has the Mac write the instructions")
                                            : String(localized: "Write again", comment: "New bot: has the Mac write the instructions again"))
                                }
                                .textRole(.body)
                                .frame(maxWidth: .infinity, minHeight: Metric.row, alignment: .leading)
                                .padding(.horizontal, Space.groupedGutter)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(RowPressStyle())
                            .foregroundStyle(Tone.text)
                            .disabled(!ready)
                            .accessibilityIdentifier("newBot.write")
                        }
                    }
                }
                .padding(.horizontal, Space.gutter)
                .readableColumn()
            }
            .background(Tone.sheet)
            .navigationTitle(String(localized: "New bot", comment: "Home: makes a new bot"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(role: .close, action: close) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if making {
                        ProgressView()
                    } else {
                        Button(role: .confirm) { create() } label: { AppLabel(String(localized: "Create", comment: "New bot: makes it"), systemImage: "checkmark", textStyle: .body) }
                            .disabled(!ready)
                            .accessibilityIdentifier("newBot.create")
                    }
                }
            }
        }
        .presentationDetents([.large])
    }

    /// Create: instructions left empty are written first and shown; the next Create saves the bot with them as edited.
    private func create() {
        guard ready else { return }
        if instructionsEmpty {
            write()
            return
        }
        making = true
        let request: AgentRequest? =
            draft.map { read in
                AgentRequest.drafted(
                    name: name, does: does, instructions: instructions, refuses: ownLines(refuses), tools: everyAction ? nil : read.tools,
                    // Pasted text keeps that it was (item 2619); a link keeps its address.
                    source: read.source.isEmpty ? "import:text" : read.source)
            } ?? AgentRequest.newBot(name: name, does: does, instructions: instructions)
        Task {
            switch await model.createBot(request) {
            case .success(let record): made(record)
            case .failure(let box): problem = box.failure
            }
            making = false
        }
    }

    /// The fields as an import read them (item 2287), its actions the bot's until the owner gives it every one.
    private func fill(_ read: BotDraft) {
        draft = read
        everyAction = false
        refuses = read.refuses.joined(separator: "\n")
        name = read.name
        does = read.role
        instructions = read.instructions
        written = false
        lacking = false
        problem = nil
    }

    private func write() {
        guard ready else { return }
        writing = true
        problem = nil
        Task {
            switch await model.writeInstructions(name: name, does: does) {
            case .success(let draft):
                instructions = draft.instructions
                lacking = !draft.problems.isEmpty
                written = true
                instructionsFocused = true
            case .failure(let box): problem = box.failure
            }
            writing = false
        }
    }
}

/// A group chat's row on the home (items 2244 and 2277): its bots' faces overlapping, its name, where it stands (what
/// waits on the owner, its work) or else the last line of its latest chat, or who is in it while it has no chat; the
/// day, always shown, and the unread dot.
struct TeamRowView: View {
    let group: GroupChat
    /// Where it stands and the chat a tap opens, as a bot's row.
    let stand: RowStand
    /// Its profile's Notifications switched off (item 2289): no unread dot, and the bell crossed out, as a bot's row.
    let muted: Bool
    /// Pinned to the top of the group chats (item 2326), marked as a bot's row is.
    let pinned: Bool
    let now: Date
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.listDensity) private var density: ListDensity

    private var members: [TeamMember] { group.team.members ?? [] }

    var body: some View {
        let row: ListRowMetrics = density.metrics
        HStack(alignment: .center, spacing: Space.m) {
            // Two faces in the square a bot's face takes, so that every row's name starts in one column.
            TeamFaces(members: members, size: 27, most: 2)
                .frame(width: 44, height: 44)
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                    Text(group.team.record.name).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                        .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
                        .fixedSize(horizontal: false, vertical: dynamicTypeSize.isAccessibilitySize)
                        .layoutPriority(dynamicTypeSize.isAccessibilitySize ? 1 : 0)
                        .accessibilityIdentifier("home.teamRowTitle")
                    if pinned { Image(pen: "pin.fill").font(.system(.caption2, weight: .semibold)).foregroundStyle(Tone.tertiary) }
                    if muted { Image(pen: "bell.slash").font(.system(.caption2, weight: .semibold)).foregroundStyle(Tone.tertiary) }
                    Spacer(minLength: Space.xs)
                    if !dynamicTypeSize.isAccessibilitySize, let shown = stand.chat.row {
                        RowTrailing(time: rowTime(shown.summary.updatedAt, now: now))
                    }
                }
                HStack(alignment: .center, spacing: Space.xs) {
                    RowStateLine(state: stand.state, preview: preview, lineLimit: dynamicTypeSize.isAccessibilitySize ? nil : 1)
                        .textRole(.footnote)
                        .fixedSize(horizontal: false, vertical: dynamicTypeSize.isAccessibilitySize)
                    Spacer(minLength: Space.xs)
                    if stand.marked {
                        UnreadMark(ended: endedUnread(state: stand.state, latest: stand.chat.row, unread: stand.unread))
                    }
                }
                if dynamicTypeSize.isAccessibilitySize, let shown = stand.chat.row {
                    RowTrailing(time: rowTime(shown.summary.updatedAt, now: now))
                }
            }
        }
        .padding(.horizontal, Space.gutter)
        .frame(minHeight: row.homeHeight)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(groupLabel(group, stand: stand, pinned: pinned, muted: muted))
    }

    private var preview: String {
        if let shown = stand.chat.row, !shown.summary.lastMessage.isEmpty { return shown.summary.lastMessage }
        return members.map(\.name).formatted(.list(type: .and))
    }
}

/// What VoiceOver reads for a group chat: its name, what waits, its last line or who is in it.
func groupLabel(_ group: GroupChat, stand: RowStand, pinned: Bool, muted: Bool) -> String {
    var parts: [String] = [group.team.record.name]
    if let words = rowStateWords(stand.state) { parts.append(words) }
    parts += rowMarks(pinned: pinned, muted: muted).map(rowMarkWords)
    if stand.unread { parts.append(String(localized: "Unread", comment: "VoiceOver: a bot has unread chats")) }
    if let shown = stand.chat.row, !shown.summary.lastMessage.isEmpty {
        parts.append(shown.summary.lastMessage)
    } else {
        parts.append((group.team.members ?? []).map(\.name).formatted(.list(type: .and)))
    }
    return parts.filter { !$0.isEmpty }.joined(separator: ", ")
}
