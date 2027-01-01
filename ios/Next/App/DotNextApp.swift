import DotEngine
import SwiftUI
import UIKit

@main
struct DotNextApp: App {
    @UIApplicationDelegateAdaptor(PhonePushDelegate.self) private var delegate: PhonePushDelegate
    private var model: AppModel { delegate.model }
    @Environment(\.scenePhase) private var scenePhase: ScenePhase

    init() {
        #if DEBUG
            SlowPhone.applyWhenAsked(UserDefaults.standard)
        #endif
        let start: Date = Date()
        Task.detached(priority: .utility) { removeFileCopies(madeBefore: start, in: fileCopies) }
    }

    var body: some Scene {
        WindowGroup {
            RootView(launch: LaunchOptions.read(UserDefaults.standard))
                .environment(model)
                #if DEBUG && targetEnvironment(simulator)
                .onReceive(NotificationCenter.default.publisher(for: UIWindow.didBecomeKeyNotification)) { note in
                    guard ProcessInfo.processInfo.arguments.contains("-DotFastUITests"),
                          let window = note.object as? UIWindow else { return }
                    window.layer.speed = 4
                }
                #endif
                .onOpenURL { url in model.open(url: url) }
        }
        .commands { PhoneCommands() }
        .onChange(of: scenePhase) { _, phase in
            model.scene(phase)
            // The icon outlives an update of the app, which is when its notices first learn of it (item 4361).
            if phase == .active { NoticeFace.wear(AppIconChoice.of(alternateName: UIApplication.shared.alternateIconName).rawValue) }
        }
    }
}

#if DEBUG
    /// A slow phone on the simulator (item 2618): `-DotNextSlowSeconds N` puts the app at background priority for its first
    /// N seconds, as `taskpolicy -b` does, so that its layout lags as on a slow iPhone while a chat opens; then it runs at
    /// its own priority again, so that XCUITest's queries are answered (at background priority the runner's simulator
    /// timed out on them, ios.yml run 47373711683). A chat whose first rows came after the first layout opened empty at
    /// large text that way, and stayed so: the UI test that guards it reads the chat after the slow seconds.
    enum SlowPhone {
        static func applyWhenAsked(_ defaults: UserDefaults) {
            let seconds: Int = defaults.integer(forKey: "DotNextSlowSeconds")
            guard seconds > 0 else { return }
            set(PRIO_DARWIN_BG)
            DispatchQueue.global(qos: .userInitiated).asyncAfter(deadline: .now() + .seconds(seconds)) { set(0) }
        }

        private static func set(_ priority: Int32) {
            let failed: Bool = setpriority(PRIO_DARWIN_PROCESS, 0, priority) != 0
            precondition(!failed, "setpriority(\(priority)) failed: errno \(errno)")
        }
    }
#endif

/// Where the app opens (item 3615): one of the two roots under the floating bar. `home` and `chats` are the
/// Chats root's old names, kept for the scripts that still launch them.
enum HomeScene: String, CaseIterable, Hashable, Sendable {
    case home
    case chats
    case settings
    /// Activity standing alone, as Dot's profile opens it (`scripts/e2e_activity.sh`).
    case activity
}

/// A scene the screenshot harness can open at launch with `-DotNextScene <name>` (debug builds only; see
/// `scripts/shots.sh`): a gallery page, a tab, or the sample chat.
enum LaunchScene: Equatable, Sendable {
    #if DEBUG
        case gallery(GalleryPage)
        /// The sample chat of the gallery's fixtures.
        case sampleChat(ChatPanel?)
        /// The real chat screen drawn from a fixture (wave N2).
        case chatFixture(ChatFixture)
        /// Settings on a fixture daemon (wave N3).
        case settingsFixture(SettingsFixture)
        /// The report-sent card on its own (item 3560), for the screenshot harness.
        case reportSent
        /// A bot's profile with its Advanced section (item 3647), on the Settings fixture's daemon, for the harness.
        case botProfile
        case botDeletion
        /// The Library (item 4149), on the Settings fixture's daemon, for the harness.
        case library
        /// The Mac's screen on a drawn desktop (item 4028), watched or held (`MacSample`).
        case macScreen
        /// A run's live picture of a drawn page (item 4090), watched or held (`RunSample`).
        case runScreen(RunSample)
        case watchToolbar
    #endif
    case home(HomeScene)
    /// The live chat list with its first chat open.
    case liveChat

    /// Every scene name the harness knows.
    static var names: [String] {
        #if DEBUG
            GalleryPage.allCases.map(\.rawValue) + HomeScene.allCases.map(\.rawValue) + ["chat", "chat-agents", "live-chat", "report-sent", "bot-profile", "bot-deletion", "library", "mac-screen", "mac-control", "watch-toolbar"]
                + RunSample.allCases.map(\.rawValue)
                + ChatFixture.allCases.map(\.rawValue) + SettingsFixture.allCases.map(\.rawValue)
        #else
            HomeScene.allCases.map(\.rawValue) + ["live-chat"]
        #endif
    }

    /// The scene of a name; an unknown name is no scene (the app opens normally).
    static func named(_ name: String) -> LaunchScene? {
        #if DEBUG
            if let page = GalleryPage(rawValue: name) { return .gallery(page) }
            if let fixture = ChatFixture(rawValue: name) { return .chatFixture(fixture) }
            if let fixture = SettingsFixture(rawValue: name) { return .settingsFixture(fixture) }
            if let sample = RunSample(rawValue: name) { return .runScreen(sample) }
            switch name {
            case "chat": return .sampleChat(nil)
            case "chat-agents": return .sampleChat(.agents)
            case "report-sent": return .reportSent
            case "bot-profile": return .botProfile
            case "bot-deletion": return .botDeletion
            case "library": return .library
            case "mac-screen", "mac-control": return .macScreen
            case "watch-toolbar": return .watchToolbar
            default: break
            }
        #endif
        if let scene = HomeScene(rawValue: name) { return .home(scene) }
        return name == "live-chat" ? .liveChat : nil
    }
}

/// What the launch asks to show. Release builds read no argument.
struct LaunchOptions: Equatable, Sendable {
    let scene: LaunchScene?
    let sceneName: String?

    /// Whether the scene is a chat fixture (wave N2), which draws without a daemon.
    var drawsFixture: Bool {
        #if DEBUG
            if case .chatFixture = scene { return true }
            if case .settingsFixture = scene { return true }
            if case .botProfile = scene { return true }
            if case .botDeletion = scene { return true }
            if case .library = scene { return true }
        #endif
        return false
    }

    static func read(_ defaults: UserDefaults) -> LaunchOptions {
        #if DEBUG
            let name: String? = defaults.string(forKey: "DotNextScene")
            return LaunchOptions(scene: name.flatMap(LaunchScene.named), sceneName: name)
        #else
            return LaunchOptions(scene: nil, sceneName: nil)
        #endif
    }
}

struct RootView: View {
    let launch: LaunchOptions
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        Group {
            switch launch.scene {
            #if DEBUG
                case .gallery(let page): NavigationStack { GalleryPageView(page: page) }
                case .sampleChat(let panel): NavigationStack { SampleChatScreen(chat: Samples.chats[0], initialPanel: panel) }
                case .chatFixture(let fixture):
                    Group {
                        if OpenMeter.rounds > 0 {
                            // `-DotNextOpenMeter N`: the chat pushed and measured N times (the open check).
                            OpenMeterRoot(rounds: OpenMeter.rounds) {
                                ChatScreen(thread: ChatFixture.thread, initialPanel: nil, editsFirstQueued: false, find: nil)
                            }
                        } else if fixture == .homeFilters || fixture == .homeCompact || fixture == .homeFilterEmpty || fixture == .searchFinds
                            || fixture == .homeWrite || fixture == .homeWaiting || fixture == .homeFirstSteps || fixture == .homeOffline || fixture == .homeAtWork
                            || fixture == .homeHidden
                        {
                            // The home itself, unwrapped as every home scene stands, so its filter words and their
                            // counts show as the owner sees them (item 3519); `n2-home-write` is the same home over
                            // three bots with their counts, for the write picker (item 3573). `n2-home-compact` draws the same rows
                            // with the compact row density (item 3554); `n2-home-filters-empty` opens on Working with
                            // no chats, the empty state of item 3562; `n2-search-finds` opens the search on "afternoons"
                            // with one message find and one file find (item 3577); `n2-home-waiting` has two chats waiting on
                            // the owner over the list as waiting rows at the top (items 3590 and 3624); `n2-home-offline`
                            // is the same home with no link, so the quiet line stands over the waiting rows (item 3593); `n2-home-tasks` has a row
                            // with two unseen lanes, whose tap opens the chat with its Tasks sheet (item 3602); `n2-home-at-work` is a home with chats at work under the Working filter, with Stop everything under them (items 3905 and 4131).
                            // `n2-home-hidden` has every bot but Dot hidden, so Hidden stands at the foot of an empty page (item 4166).
                            HomeShell(
                                opensFirstChat: false, restoresLastChat: false, settings: nil,
                                startsSearch: fixture == .searchFinds ? "afternoons" : nil,
                                initialTab: .chats, initialSettings: nil, opensAt: nil)
                                .environment(\.listDensity, fixture == .homeCompact ? .compact : .comfortable)
                        } else {
                            // `-DotNextPushed YES`: the chat is pushed over a root, as in the app, so that going back can be seen.
                            PushedFixtureChat(pushed: UserDefaults.standard.bool(forKey: "DotNextPushed")) {
                                // `n2-chats-fold` is the chats list with eight chats in one section, for the cap's test (item 3572);
                                // `n2-chats-end` is its end over a full window, Hidden and Show more chats (item 3583).
                                if fixture == .offlineList || fixture == .rows || fixture == .chatsFold || fixture == .recoveredAll || fixture == .chatsEnd {
                                    ChatListView(scope: .all, selection: .constant(nil), startsSearch: fixture == .chatsEnd ? "harbour" : "")
                                } else if fixture == .rowsBot {
                                    // A bot's own list of the same rows: no face on any row (item 3519).
                                    ChatListView(scope: .bot(agent: nil), selection: .constant(nil))
                                } else if fixture == .newChatKept {
                                    // A new chat opening on the choices last kept (item 3582), handed to the view.
                                    BotNewChat(botId: dotAgentId, team: nil, opened: { _ in }, keptChoicesSample: ChatFixture.keptChoices)
                                } else if fixture == .homeDay {
                                    // A new chat with Dot showing the day (item 3553), its samples handed to the view;
                                    // `-showHomeDay YES` turns the switch on for the scene.
                                    BotNewChat(
                                        botId: dotAgentId, team: nil, opened: { _ in },
                                        homeDaySample: ChatFixture.homeDaySample(now: Date().timeIntervalSince1970),
                                        homeDayAwaySample: ChatFixture.homeDayAwaySample(now: Date().timeIntervalSince1970))
                                } else {
                                    ChatScreen(
                                        thread: ChatFixture.thread, initialPanel: fixture.panel,
                                        editsFirstQueued: fixture == .editing || fixture == .refusedEdit, find: nil,
                                        // `n2-task-sheet` arrives as the waiting task's notification does (item 4046).
                                        arrivesAt: fixture == .taskSheet || fixture == .taskPendingSheet ? ChatFixture.waitingTask : nil,
                                        showsEditedFile: fixture == .editedFile, showsRecoveredWords: fixture == .recovered,
                                        showsQuote: fixture == .quote,
                                        // `n2-waiting` and `n2-background` show their cards at launch (item 3569); `-DotNextWaitingOpen NO`
                                        // keeps the line folded until a tap, as the UI test's first launch checks.
                                        waitingStartsOpen: (fixture == .waiting || fixture == .background)
                                            && (UserDefaults.standard.object(forKey: "DotNextWaitingOpen") == nil
                                                || UserDefaults.standard.bool(forKey: "DotNextWaitingOpen")),
                                        talkRefused: fixture == .talkRefused)
                                }
                            }
                        }
                    }
                    .onAppear {
                        // The group chat's Chats sheet lists the team's chats from the team the scene carries.
                        // `n2-steps-fold`'s run ends and a second starts in time (item 4019).
                        if fixture == .stepsFold {
                            model.showStepsFoldFixture()
                        } else {
                            model.showFixture(
                                fixture.snapshot(now: Date().timeIntervalSince1970), mac: "MacBook Air",
                                teams: fixture == .group ? [ChatFixture.groupTeam] : nil)
                        }
                        if fixture == .homeOffline { model.loseFixtureMac() }
                        if fixture == .taskFiles { model.holdPictures(ChatFixture.madePhotoPictures) }
                        // A fixture scene opens on its filter, or on every chat (item 3562).
                        model.homeFilter = fixture.homeFilter ?? .all
                        if fixture == .liveWork { model.holdPictures(ChatFixture.liveWorkPictures) }
                        if fixture == .photos {
                            model.holdPictures(ChatFixture.madePhotoPictures)
                            model.holdAttachmentPictures(ChatFixture.attachedPhotoPictures)
                        }
                        if fixture == .refusedEdit { model.refusedFixture = RefusedEditFixture(model.outbox) }
                        if fixture == .recoveredAll { model.fixtureDrafts = ChatFixture.recoveredAllDrafts }
                        if fixture == .homeFirstSteps {
                            model.fixtureFirstSteps = FirstStepsView(fresh: true, steps: [
                                .init(id: "name", done: true), .init(id: "passwords", done: false),
                                .init(id: "imessage", done: false), .init(id: "phone", done: true),
                                .init(id: "apps", done: false), .init(id: "chat", done: false),
                            ])
                        }
                    }
                    .modifier(FixtureFileSheet(shows: fixture == .file))
                    .modifier(FixtureSideAnswer(shows: fixture == .sideAnswer))
                    // Inside the group chat's modifier: that one hands the chat no bot outside its own scene.
                    .modifier(FixtureBotChat(shows: fixture == .botChat))
                    .modifier(FixtureDotChat(shows: fixture != .group && fixture != .botChat && UserDefaults.standard.bool(forKey: "DotNextBotChat")))
                    .modifier(FixtureGroupChat(shows: fixture == .group))
                    .modifier(FixtureTaskChats(shows: fixture == .taskChats))
                case .settingsFixture(let fixture):
                    // The settings root scene stands as the owner sees it, under the floating bar (item 3615), and
                    // the agents scene with it, so a chat pushed from Agents is seen over the bar it hides
                    // (item 3669); a page scene stands alone, as before.
                    if fixture == .activityPartial {
                        paired(ActivityTab()).onAppear { model.showSettingsFixture(fixture) }
                    } else {
                        paired(fixture == .root || fixture == .agents
                            ? HomeShell(opensFirstChat: false, restoresLastChat: false, settings: nil, initialTab: .settings, initialSettings: fixture.start, opensAt: nil)
                            : HomeShell(opensFirstChat: false, restoresLastChat: false, settings: fixture.start, initialTab: .chats, initialSettings: nil, opensAt: nil))
                            .onAppear { model.showSettingsFixture(fixture) }
                            .safeAreaInset(edge: .bottom) {
                                if fixture == .memory && UserDefaults.standard.bool(forKey: "DotNextOwnerLineWriteProbe") {
                                    OwnerLineWriteProbe()
                                }
                            }
                    }
                case .reportSent:
                    // The sent card as the sheet shows it, on the sheet's ground with its gutters (item 3560).
                    ScrollView {
                        ReportSentView(id: "20261220-0600-3560", close: {})
                            .padding(.horizontal, Space.gutter)
                            .padding(.vertical, Space.groupedGutter)
                    }
                    .background(Tone.ground)
                case .macScreen: WatchMacScreen(close: {})
                case .watchToolbar: WatchToolbarSample()
                case .runScreen(let sample): RunSampleScreen(sample: sample)
                case .botDeletion: paired(BotDeletionScene()).onAppear { model.showSettingsFixture(.agents) }
                case .botProfile: paired(BotProfileScene()).onAppear { model.showSettingsFixture(.agents) }
                case .library:
                    paired(LibraryScene()).onAppear {
                        model.showSettingsFixture(.agents)
                        model.holdPictures(LibraryScene.pictures)
                    }
            #endif
            case .home(.activity): paired(ActivityTab())
            case .home(let scene):
                paired(HomeShell(
                    opensFirstChat: false, restoresLastChat: false, settings: nil,
                    initialTab: scene == .settings ? .settings : .chats, initialSettings: nil, opensAt: nil))
            case .liveChat:
                paired(HomeShell(opensFirstChat: true, restoresLastChat: false, settings: nil, initialTab: .chats, initialSettings: nil, opensAt: nil))
            case nil:
                paired(HomeShell(
                    opensFirstChat: false, restoresLastChat: true, settings: nil, initialTab: .chats, initialSettings: nil, opensAt: model.opensAt))
            }
        }
        // The chat screen made once, unseen, after the launch's first frame (item 2637): the first chat opens as fast as the next.
        .background { ChatWarmUp(wanted: ChatWarmUp.wanted(launch, .standard), shellStands: model.phase == .ready) }
        .tint(Tone.text)
        .appearancePreferences()
        .modifier(ShakeToReport())
        .onAppear { model.perf.drawsFrame() }
        .alert(
            String(localized: "Pair this phone with another Mac?", comment: "Alert: a pair link opened while the phone is paired"),
            // The buttons alone settle the link: Cancel drops it, Pair again keeps it for the pairing screen, which then shows
            // the link's Mac and code for one tap (item 2187: a dismissal that cleared it left the screen without them). A
            // refused key asks nothing: `AppModel.open(url:)` opens the pairing screen with the link at once.
            isPresented: Binding(
                get: { model.phase == .ready && !model.forgetting && model.transport != .keyRefused && model.pairingStartWaiting != nil },
                set: { _ in })
        ) {
            Button(String(localized: "Pair again", comment: "Settings: forgets the refused key and opens pairing")) { model.pairAgain() }
            Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), role: .cancel) { model.pairingStartWaiting = nil }
        } message: {
            Text(String(localized: "This iPhone will forget its current Mac key. You'll confirm the new Mac next.", comment: "Alert: what pairing again does"))
        }
        .task {
            #if DEBUG
                if let name = launch.sceneName { await SceneReady.signal(name) }
            #endif
        }
    }
}

#if DEBUG
    /// Reads the synthetic daemon's actual PUT count on demand; no timer or app data is involved.
    private struct OwnerLineWriteProbe: View {
        @State private var writes: Int?

        var body: some View {
            Button { writes = FixtureDaemonProtocol.ownerLines.withLock { $0.writes } } label: {
                Text(verbatim: writes.map { String($0) } ?? "–").frame(minWidth: Metric.hit, minHeight: Metric.hit)
            }
            .accessibilityIdentifier("fixture.ownerLineWrites")
        }
    }

    /// The `n2-side-answer` scene's sheet, open at launch.
    struct FixtureSideAnswer: ViewModifier {
        let shows: Bool
        @State private var side: SideAnswer?

        func body(content: Content) -> some View {
            content
                .sheet(item: $side) { opened in SideAnswerSheet(side: opened, close: { side = nil }) }
                .task {
                    guard shows else { return }
                    side = SideAnswer(
                        question: "Which clinics are open on Saturday?",
                        answer: "Two of them:\n\n- **Kirkkokatu**: 9 to 14, by appointment\n- **Raksila**: 10 to 13, walk-in\n\nThe other three open again on Monday at 8.")
                }
        }
    }

    /// The `n2-file` scene's file preview, open at launch on the file `-DotNextFile` names.
    struct FixtureFileSheet: ViewModifier {
        let shows: Bool
        @State private var file: OpenedFile?

        func body(content: Content) -> some View {
            content
                .sheet(item: $file) { opened in FilePreviewSheet(path: opened.path, close: { file = nil }) }
                .task {
                    guard shows else { return }
                    file = OpenedFile(path: "/Users/owner/Desktop/" + (UserDefaults.standard.string(forKey: "DotNextFile") ?? "C8.out.md"))
                }
        }
    }

    /// The `n2-group` scene: the fixture's chat as a team's group chat, with the header and the chats a `GroupChatScreen`
    /// hands its chat (item 2758).
    struct FixtureGroupChat: ViewModifier {
        let shows: Bool

        func body(content: Content) -> some View {
            // Only its own scene is handed anything: a modifier that set `nil` outside it would override the scene
            // modifiers inside it, whose values stand closer to the chat.
            if shows {
                content
                    .environment(\.botChat, header)
                    .environment(
                        \.chatSwitch,
                        ChatSwitch(
                            open: ChatFixture.thread, scope: .groupChats(team: ChatFixture.groupTeam.record.id), select: { _ in }))
            } else {
                content
            }
        }

        private var header: BotChat {
            BotChat(
                record: AppModel.fallbackDot, team: ChatFixture.groupTeam, back: {}, openProfile: {},
                menu: { _ in }, freshOffer: nil, switching: nil)
        }
    }

    /// The `n2-task-chats` scene: the fixture's chat as Dot's, with the header and the chats a `BotChatScreen` hands
    /// its chat, so a task pushed from its tasks sheet keeps the Chats segment (item 3596). Choosing a chat there
    /// goes back to this chat; the fixture's select has nowhere else to show it.
    struct FixtureTaskChats: ViewModifier {
        let shows: Bool

        func body(content: Content) -> some View {
            if shows {
                content
                    .environment(\.botChat, WarmChat.header)
                    .environment(
                        \.chatSwitch,
                        ChatSwitch(
                            open: ChatFixture.thread, scope: .botChats(bot: dotAgentId, agent: nil), select: { _ in }))
            } else {
                content
            }
        }
    }

    /// The `n2-bot-chat` scene: the fixture's chat as Scout's, a named bot's header pill over the box that names
    /// Scout (item 3620). The profile tap has nowhere to go in a fixture, as in the group scene.
    struct FixtureBotChat: ViewModifier {
        let shows: Bool

        func body(content: Content) -> some View {
            if shows {
                content.environment(
                    \.botChat,
                    BotChat(
                        record: AgentRecord(
                            id: "ag_scout", name: "Scout", role: "Finds leads", instructions: "", effort: nil,
                            approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil, pausedAt: nil,
                            refuses: nil),
                        team: nil, back: {}, openProfile: {}, menu: { _ in }, freshOffer: nil, switching: nil))
            } else {
                content
            }
        }
    }

    /// `-DotNextBotChat YES`: the fixture chat as the app shows a chat with Dot, under Dot's own header (item 3009: the
    /// mascot in its middle), where a scene otherwise draws the plain chat's header.
    struct FixtureDotChat: ViewModifier {
        let shows: Bool

        func body(content: Content) -> some View {
            if shows {
                content.environment(\.botChat, WarmChat.header)
            } else {
                content
            }
        }
    }

    /// The `bot-profile` scene: Scout's profile as a list pushes it (item 3647), from the Settings fixture's daemon.
    struct BotProfileScene: View {
        @Environment(AppModel.self) private var model: AppModel

        var body: some View {
            NavigationStack {
                if model.bots.contains(where: { $0.id == "ag_scout" }) {
                    PushedBotProfile(botId: "ag_scout", clearPushes: true)
                } else {
                    Tone.ground
                }
            }
            .task { await model.loadAgents() }
        }
    }

    /// The `library` scene: the Library as a profile opens it, from the Settings fixture's daemon. The fixture serves
    /// no file, so the photo's thumbnail is drawn here.
    struct LibraryScene: View {
        @Environment(AppModel.self) private var model: AppModel

        static var pictures: [String: UIImage] {
            let side: CGFloat = 132
            let harbour: UIImage = UIGraphicsImageRenderer(size: CGSize(width: side, height: side)).image { context in
                UIColor.systemTeal.setFill()
                context.fill(CGRect(x: 0, y: 0, width: side, height: side))
                UIColor.systemIndigo.setFill()
                context.fill(CGRect(x: 0, y: side * 0.6, width: side, height: side * 0.4))
            }
            return ["gallery:/api/files/thumbnail?item_id=lib_photo": harbour]
        }

        var body: some View {
            if model.settingsAPI != nil {
                LibraryScreen(close: {}, show: { _ in })
            } else {
                Tone.ground
            }
        }
    }

    /// Tells the screenshot harness the scene is drawn: after the first frame and a settle for glass and fonts, the
    /// scene's name is written to `Library/Caches/dotnext-ready.txt` in the app's container, which the script polls.
    enum SceneReady {
        static let settle: Duration = .milliseconds(700)

        static func signal(_ name: String) async {
            do {
                try await Task.sleep(for: settle)
            } catch is CancellationError {
                return
            } catch {
                preconditionFailure("Task.sleep throws only CancellationError: \(error)")
            }
            let caches: URL = URL.cachesDirectory.appendingPathComponent("dotnext-ready.txt")
            do {
                try Data(name.utf8).write(to: caches, options: .atomic)
            } catch {
                preconditionFailure("could not write the ready mark at \(caches.path): \(error)")
            }
        }
    }
#endif

extension RootView {
    /// The shell once a key is held; pairing before; a plain word while the key is read.
    @ViewBuilder func paired<Shell: View>(_ shell: Shell) -> some View {
        switch model.phase {
        case .loading: LoadingState(message: String(localized: "Reaching your Mac…", comment: "Chat list while the first list read is under way")).background(Tone.ground)
        case .unpaired: PairingView()
        case .ready:
            shell.safeAreaInset(edge: .top, spacing: 0) {
                if let notice = model.outboxReadNotice {
                    Notice(
                        tone: .warn,
                        message: String(localized: "This phone could not read your unsent items. You may need to send those messages again.", comment: "Outbox recovery: this phone kept an unreadable queue; dismissal leaves the data in place"),
                        dismiss: { model.dismissOutboxNotice(notice) }
                    )
                    .padding(.horizontal, Space.gutter)
                    .accessibilityIdentifier("outbox.unreadable")
                }
            }
        case .noStorage:
            EmptyState(
                title: String(localized: "This build cannot keep anything", comment: "Shown when the app group of the app is missing"), systemImage: "exclamationmark.triangle",
                detail: String(localized: "It was signed without its app group. Install a build signed for Dot Next.", comment: "Detail when the app group of the app is missing"),
                actionTitle: nil, action: {}
            ).background(Tone.ground)
        }
    }
}

/// A class in the app's bundle, so code (and the tests) can find the bundle's resources.
final class AppBundleAnchor {}

#if DEBUG
    /// A chat fixture in a navigation stack: alone, or, with `pushed`, pushed over a root that says "Fixture home", so that the
    /// edge swipe and the swipe on a message can be told apart by whether the chat is still open (debug builds).
    struct PushedFixtureChat<Content: View>: View {
        let pushed: Bool
        @ViewBuilder let content: () -> Content
        @State private var shown: Bool = true

        var body: some View {
            if pushed {
                NavigationStack {
                    Text(verbatim: "Fixture home").navigationDestination(isPresented: $shown) { content() }
                }
            } else {
                NavigationStack { content() }
            }
        }
    }
#endif
