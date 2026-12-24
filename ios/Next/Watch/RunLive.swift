import DotEngine
import SwiftUI
import UIKit

// Following a run live inside its chat (items 1839-1840): while the chat's run drives its browser or the Mac's desktop,
// a mini player floats at the top of the chat with the picture and what the run does now; a tap opens it full screen,
// where the owner can take the browser over ("Take over": the page on the screen used by hand, as the Mac's is) and hand
// it back.

/// The live picture of one run: the browser's cast or the Mac's screen, and the owner's hold of its page.
@MainActor
@Observable
final class LiveFollow {
    let run: String
    let surface: RunSurface
    let cast: CastFeed?
    let screen: ScreenFeed?
    let control: RunControl

    init(run: String, surface: RunSurface) {
        self.run = run
        self.surface = surface
        cast = surface == .browser ? CastFeed(run: run) : nil
        screen = surface == .desktop ? ScreenFeed() : nil
        control = RunControl(run: run)
    }

    var state: FeedState { cast?.state ?? screen?.state ?? .idle }
    var freshFrame: Bool { cast?.freshness.isFresh ?? screen?.freshness.isFresh ?? false }
    var picture: UIView { cast?.picture ?? screen?.picture ?? UIView() }
    var pictureSize: CGSize { cast?.pictureSize ?? screen?.pictureSize ?? CGSize(width: 16, height: 10) }
    var fps: Double { cast?.fps ?? screen?.fps ?? 0 }
    var blackReason: BlackReason? { screen?.blackReason }
    var running: Bool { cast?.running ?? screen?.running ?? false }

    func start(api: DaemonAPI) {
        control.use(api: api)
        guard !running else { return }
        if let cast { cast.start(api: api) }
        if let screen { screen.start(api: api) }
    }

    func stop() {
        cast?.stop()
        screen?.stop()
    }
}

/// What a chat needs of its run to follow it live.
struct LiveRunFacts: Equatable {
    let run: String
    let surface: RunSurface
    let active: Bool
    let hold: RunHold
    let action: LiveAction?
    /// The call at work that is not the page's (a command, a file), as the chat's work log names it (item 1996).
    let workCall: HelperStep?
    /// The words between calls: thinking, writing.
    let workWords: String?
    /// The helper's title when the run followed is a helper's (item 2288), `nil` for the chat's own run.
    let helper: String?
    /// Every run of the chat that can be followed now, the chat's own first: the full screen switches between them.
    let choices: [LiveCandidate]
}

/// The facts of the run of the chat to follow live while it works and uses a browser or the desktop (item 2288): the
/// one `chosen`, else the chat's own run, else its newest helper at work (a sub-agent, a team's bot).
@MainActor
func liveRunFacts(_ chat: ChatProjection?, chosen: String?) -> LiveRunFacts? {
    guard let chat, let view = chat.view else { return nil }
    let own: RunRecord? = view.runs.last(where: { $0.parentRunId == nil && $0.isActive })
    let found: [LiveCandidate] = liveCandidates(
        own: own, ownEvents: own.flatMap { chat.runs[$0.id]?.events } ?? [], helpers: view.helpers,
        events: { chat.runs[$0]?.events ?? [] })
    guard let pick: LiveCandidate = found.first(where: { $0.run == chosen }) ?? found.first else { return nil }
    let events: [EventRecord] = chat.runs[pick.run]?.events ?? []
    var words: String?
    var call: HelperStep?
    if pick.helper == nil {
        switch activity(of: chat, run: pick.run) {
        case .thinking: words = String(localized: "Thinking", comment: "Capsule: the run's model is thinking")
        case .writing: words = String(localized: "Writing", comment: "Capsule: the run's model is writing its words")
        case .tool(let step): call = step
        case nil: words = nil
        }
    } else {
        call = view.helpers.first(where: { $0.runId == pick.run })?.step
    }
    let work: WorkNow? = pick.surface == .desktop ? workNow(of: chat, run: pick.run, stopping: false) : nil
    let action: LiveAction? = if work == .waitingAway || work == .waitingForYou || work == .queued {
        nil
    } else {
        liveAction(events) ?? (pick.helper != nil && events.isEmpty ? call : nil).flatMap { step in
            step.tool.hasPrefix("browser_") || step.tool.hasPrefix("desktop_") ? LiveAction(call: step) : nil
        }
    }
    return LiveRunFacts(
        run: pick.run, surface: pick.surface, active: true, hold: runHold(events), action: action, workCall: call, workWords: words,
        helper: pick.helper, choices: found)
}

/// The asks of the chat the full screen watches for (item 2936): while it is open, one that waits on the owner shows a
/// banner over the picture, which opens its card without closing the picture.
struct LiveAsks {
    let entries: [DockEntry]
    let actor: String
    let actions: AskDockActions
}

/// Adds the live follow to a chat: the floating mini player and the full screen, which the capsule over the composer opens
/// too (item 4039). A third button in the header pushed Dot out of its middle.
struct LiveFollowModifier: ViewModifier {
    let thread: String
    let asks: LiveAsks?
    /// How far the header hangs below the bar: the mini player starts under it.
    let headRoom: CGFloat
    /// Whether the chat has a run to watch now, told to the capsule.
    @Binding var offered: Bool
    @Binding var fullScreen: Bool
    /// The full screen has left the chat: another cover can come over it now.
    let closed: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @State private var follow: LiveFollow?
    @State private var facts: LiveRunFacts?
    /// The run the owner picked in the full screen's menu, while it can still be followed (item 2288).
    @State private var chosen: String?
    @AppStorage("liveMiniCollapsed") private var collapsed: Bool = false
    @AppStorage("liveMiniLeading") private var leading: Bool = false
    @State private var drag: CGSize = .zero

    func body(content: Content) -> some View {
        // Only with a daemon to read the picture from: a chat drawn from a fixture (no daemon) shows no player that would
        // wait forever.
        let current: LiveRunFacts? = model.settingsAPI == nil ? nil : liveRunFacts(model.chat(thread), chosen: chosen)
        let visible: Bool = if let follow, let current, follow.run == current.run, follow.surface == current.surface {
            showsLiveMiniPlayer(surface: current.surface, active: current.active, freshFrame: follow.freshFrame, action: current.action)
        } else {
            false
        }
        return content
            .overlay(alignment: leading ? .topLeading : .topTrailing) {
                if let follow, visible, !fullScreen {
                    mini(follow, facts: current)
                        .padding(.horizontal, Space.s)
                        .padding(.top, Space.xs + headRoom)
                        .offset(drag)
                        .gesture(dragToSide)
                        .transition(.scale(scale: 0.85, anchor: leading ? .topLeading : .topTrailing).combined(with: .opacity))
                }
            }
            .animation(motionAnimation(.enter, reduceMotion: reduceMotion), value: current?.run)
            .fullScreenCover(isPresented: $fullScreen, onDismiss: closed) {
                if let follow {
                    RunLiveScreen(
                        follow: follow, facts: facts, menu: switchMenu(current, following: follow.run), asks: asks, close: { fullScreen = false })
                }
            }
            .onChange(of: current, initial: true) { _, now in
                adopt(now)
                offered = now != nil
            }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active { updateFeed() } else { follow?.stop() }
            }
            .onChange(of: fullScreen) { _, _ in updateFeed() }
            .onAppear { updateFeed() }
            .onDisappear {
                if !fullScreen { follow?.stop() }
            }
    }

    private func adopt(_ now: LiveRunFacts?) {
        let previous: LiveRunFacts? = facts
        if let now {
            facts = now
        } else if let last = facts, last.active {
            // Ended: the full screen, if open, keeps its last frame and offers nothing to take over.
            facts = LiveRunFacts(
                run: last.run, surface: last.surface, active: false, hold: .free, action: nil, workCall: nil, workWords: nil,
                helper: last.helper, choices: [])
        }
        if let now, follow?.run != now.run || follow?.surface != now.surface {
            follow?.stop()
            follow = LiveFollow(run: now.run, surface: now.surface)
        }
        if now?.run != previous?.run || now?.surface != previous?.surface || now?.action != previous?.action {
            updateFeed()
        }
        // After the follow is made: a run held already (the web's Use it here, this phone before it was reopened) shows
        // Hand back and takes the owner's touches at once.
        follow?.control.follow(now?.hold ?? .free, active: now != nil)
        if now == nil, !fullScreen {
            // The run ended: the picture goes with it (the full screen keeps its last frame and says so).
            follow?.stop()
            follow = nil
        }
    }

    /// The full screen's menu (item 2288): each run of the chat that can be followed now, the one followed checked; none
    /// while there is only one.
    private func switchMenu(_ current: LiveRunFacts?, following: String) -> [LiveMenuItem] {
        guard let choices = current?.choices, choices.count > 1 else { return [] }
        return choices.map { choice in
            LiveMenuItem(
                id: choice.run, title: choice.helper ?? String(localized: "Dot", comment: "The assistant's name in a chat's subtitle"),
                chosen: choice.run == following, action: { chosen = choice.run })
        }
    }

    /// Keep a browser subscription ready for new frames, even while the preview is hidden or folded.
    private func updateFeed() {
        guard let follow, let api = model.settingsAPI else { return }
        let preview: Bool = facts?.active == true
            && (follow.surface == .browser || facts?.action?.call.tool.hasPrefix("desktop_") == true)
        if scenePhase == .active && (preview || (fullScreen && facts?.active == true)) {
            follow.start(api: api)
        } else {
            follow.stop()
        }
    }

    @ViewBuilder private func mini(_ follow: LiveFollow, facts: LiveRunFacts?) -> some View {
        if collapsed {
            LiveMiniPill(surface: follow.surface, live: follow.state == .live) { collapsed = false }
        } else {
            LiveMiniPlayer(follow: follow, facts: facts, open: { fullScreen = true }, collapse: { collapsed = true })
        }
    }

    private var dragToSide: some Gesture {
        DragGesture(minimumDistance: 8)
            .onChanged { value in drag = value.translation }
            .onEnded { value in
                let across: Bool = leading ? value.predictedEndTranslation.width > 80 : value.predictedEndTranslation.width < -80
                withAnimation(reduceMotion ? nil : .spring(response: 0.35, dampingFraction: 0.82)) {
                    if across { leading.toggle() }
                    drag = .zero
                }
            }
    }
}

extension View {
    /// The live follow of the chat `thread` (items 1839-1840).
    /// `asks` are the chat's, for the banner over the full screen (item 2936).
    func liveFollow(
        thread: String, asks: LiveAsks?, headRoom: CGFloat, offered: Binding<Bool>, fullScreen: Binding<Bool>, closed: @escaping () -> Void
    ) -> some View {
        modifier(
            LiveFollowModifier(thread: thread, asks: asks, headRoom: headRoom, offered: offered, fullScreen: fullScreen, closed: closed))
    }
}

// MARK: The mini player

/// Hosts a picture view as it is (no zoom), filling its frame with the picture's aspect.
struct PictureHost: UIViewRepresentable {
    let picture: UIView

    func makeUIView(context: Context) -> UIView {
        let host: UIView = UIView()
        host.backgroundColor = .black
        host.clipsToBounds = true
        host.isUserInteractionEnabled = false
        // The picture changes with every frame: kept out of the accessibility tree, which the player's own label names.
        host.accessibilityElementsHidden = true
        return host
    }

    func updateUIView(_ host: UIView, context: Context) {
        if picture.superview !== host {
            picture.removeFromSuperview()
            // The full screen's zoom stays behind: here the picture is shown whole.
            picture.transform = .identity
            picture.frame = host.bounds
            picture.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            host.addSubview(picture)
        }
    }
}

/// The floating picture over the chat: the run's page or the Mac's screen, a live dot, and what the run does now.
struct LiveMiniPlayer: View {
    let follow: LiveFollow
    let facts: LiveRunFacts?
    let open: () -> Void
    let collapse: () -> Void
    @Environment(\.horizontalSizeClass) private var sizeClass: UserInterfaceSizeClass?

    private var width: CGFloat { sizeClass == .regular ? 260 : 176 }

    var body: some View {
        let size: CGSize = follow.pictureSize
        let height: CGFloat = (width * size.height / max(size.width, 1)).rounded()
        ZStack(alignment: .bottom) {
            PictureHost(picture: follow.picture)
            // A shade under the caption only, so the page keeps its own colours.
            LinearGradient(colors: [.clear, .black.opacity(0.5)], startPoint: UnitPoint(x: 0.5, y: 0.62), endPoint: .bottom)
                .allowsHitTesting(false)
            ActionCaption(call: facts?.action?.call ?? facts?.workCall, fallback: facts?.workWords, compact: true)
                .padding(6)
        }
        .frame(width: width, height: min(max(height, 80), width * 1.4))
        .overlay(alignment: .topLeading) {
            HStack(spacing: 4) {
                LiveDot(live: follow.state == .live)
                Text(follow.control.controlling
                    ? String(localized: "You", comment: "Mini player: the owner holds the run's page")
                    : String(localized: "Live", comment: "Live picture status: frames are coming"))
                    .textRole(.micro).fontWeight(.semibold).foregroundStyle(.white)
            }
            .padding(.horizontal, 6).padding(.vertical, 3)
            .background(.black.opacity(0.45), in: Capsule())
            .padding(6)
        }
        .overlay(alignment: .topTrailing) {
            Button(action: collapse) {
                Image(systemName: "chevron.up")
                    .font(.system(.caption2, weight: .bold))
                    .foregroundStyle(.white)
                    .frame(width: 22, height: 22)
                    .background(.black.opacity(0.45), in: Circle())
                    .frame(width: Metric.hit, height: Metric.hit, alignment: .topTrailing)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(4)
            .accessibilityLabel(String(localized: "Hide the live picture", comment: "Mini player: folds it into a small Live pill"))
        }
        .clipShape(rounded(Radius.inner))
        .shadow(color: .black.opacity(0.28), radius: 14, y: 6)
        .contentShape(rounded(Radius.inner))
        .onTapGesture(perform: open)
        .environment(\.colorScheme, .dark)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(
            follow.surface == .browser
                ? String(localized: "Dot's browser, live", comment: "VoiceOver: the mini player of the run's browser")
                : String(localized: "Your Mac's screen, live", comment: "VoiceOver: the mini player of the Mac's screen"))
        .accessibilityAction(named: String(localized: "Open full screen", comment: "VoiceOver action: opens the live picture full screen"), open)
        .accessibilityIdentifier("live.mini")
    }
}

/// The mini player folded: a small glass pill that opens it again.
struct LiveMiniPill: View {
    let surface: RunSurface
    let live: Bool
    let expand: () -> Void

    var body: some View {
        Button(action: expand) {
            HStack(spacing: Space.xs) {
                Image(systemName: surface == .browser ? "globe" : "desktopcomputer").font(.system(.footnote, weight: .medium))
                Text(String(localized: "Live", comment: "Live picture status: frames are coming")).textRole(.label).fontWeight(.semibold)
                Image(systemName: "chevron.down").font(.system(.caption2, weight: .bold))
            }
            .foregroundStyle(Tone.text)
            .padding(.horizontal, Space.m)
            .frame(minHeight: 34)
            // The glass is the label's, inside the target: put on the button, it keeps the touch to its 34 pt (item 3895).
            .interactiveGlass(in: Capsule())
            .frame(minHeight: Metric.hit)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(String(localized: "Show the live picture", comment: "Mini pill: opens the folded mini player"))
        .accessibilityIdentifier("live.pill")
    }
}

// MARK: Full screen

/// The banner over the live picture while an ask waits on the owner (item 2936): its one line, how many more wait, a tap
/// opens the card.
private struct LiveAskBanner: View {
    let banner: LiveBanner
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(spacing: Space.s) {
                Image(systemName: "hand.raised.fill").imageScale(.medium)
                VStack(alignment: .leading, spacing: 1) {
                    Text(String(localized: "Dot needs you", comment: "Live viewer: banner over the picture while Dot waits on the owner's answer (web watch.dotNeedsYou)"))
                        .textRole(.caption).fontWeight(.semibold)
                    Text(verbatim: banner.line).textRole(.caption).lineLimit(2).multilineTextAlignment(.leading)
                }
                Spacer(minLength: 0)
                if banner.more > 0 {
                    Text(String(localized: "+\(banner.more) more", comment: "Live viewer banner: how many more asks wait behind the one shown (web watch.askMore)"))
                        .textRole(.caption).fontWeight(.medium)
                }
                Image(systemName: "chevron.up").imageScale(.small)
            }
            .foregroundStyle(Tone.text)
            .padding(.horizontal, Space.m).padding(.vertical, Space.xs)
            .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
            .interactiveGlass(in: RoundedRectangle(cornerRadius: Radius.bubble))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint(String(localized: "Opens the question over the live picture.", comment: "VoiceOver hint of the live viewer's ask banner"))
        .accessibilityAddTraits(.updatesFrequently)
        .accessibilityIdentifier("live.ask")
    }
}

/// A run's live picture over the whole screen, with what it does; once its browser is taken over, the screen used by
/// hand (`HandScreen`).
struct RunLiveScreen: View {
    let follow: LiveFollow
    let facts: LiveRunFacts?
    /// The runs of the chat to switch to (item 2288), empty when there is one.
    let menu: [LiveMenuItem]
    /// The chat's asks, for the banner over the picture (item 2936); `nil` where the chat's dock is not at hand.
    var asks: LiveAsks?
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.verticalSizeClass) private var verticalSizeClass: UserInterfaceSizeClass?
    @State private var fitToken: Int = 0
    @State private var openedAsk: Bool = false
    @State private var askFolded: Bool = false
    /// Counts the asks that came while the full screen was open, which the phone feels.
    @State private var askBuzz: Int = 0

    private var banner: LiveBanner? { asks.flatMap { liveBanner(entries: $0.entries) } }

    private var connecting: String {
        follow.surface == .browser
            ? String(localized: "Waiting for the page", comment: "Live picture: the first frame of the run's browser has not come (web computer.js)")
            : String(localized: "Connecting to the Mac's screen…", comment: "Watch: the live screen is being opened (web watch.connecting)")
    }

    private var title: String {
        if let helper = facts?.helper { return helper }
        return follow.surface == .browser
            ? String(localized: "Dot's browser", comment: "Live viewer title: the run's browser")
            : model.macName ?? String(localized: "Your Mac", comment: "Watch: title when the Mac's name is not known")
    }

    private var state: FeedState { facts?.active == false ? .ended : follow.state }

    private var status: String {
        if let reason = follow.blackReason { return blackWords(reason) }
        let line: String = feedLine(state, connecting: connecting, fps: follow.fps, quality: follow.screen?.quality)
        guard state == .live, let host = follow.cast.flatMap({ URL(string: $0.address)?.host() }) else { return line }
        return "\(line) · \(host)"
    }

    /// Whether the page is this phone's and there is one to use.
    private var handed: Bool { follow.surface == .browser && follow.control.holding && state != .ended }

    var body: some View {
        Group {
            if handed { held } else { watched }
        }
        .onChange(of: follow.control.controlling) { _, controlling in
            if !controlling { fitToken += 1 }
        }
        // The screen rotated to look at the page is upright again once it closes, held or not.
        .onDisappear { if verticalSizeClass == .compact { rotateWindow(to: false) } }
        .haptic(.success, trigger: follow.control.feel)
        .haptic(.medium, trigger: askBuzz)
        // An ask that comes while the picture is open is felt once; one already there when it opened is not.
        .onChange(of: banner?.id) { _, now in
            if now != nil { askBuzz += 1 } else { openedAsk = false }
        }
        // The picture stays open behind the card (item 2936): the sheet is the chat's own ask card.
        .sheet(isPresented: $openedAsk) {
            if let asks {
                AskDock(entries: asks.entries, actor: asks.actor, actions: asks.actions, unfoldsForNew: true, folded: $askFolded, placement: .sheet)
                    .padding(Space.s)
                    .presentationDetents([.medium, .large])
            }
        }
    }

    private var watched: some View {
        LiveViewer(
            title: title, state: state, status: status, connecting: connecting, retry: retry, picture: follow.picture,
            pictureSize: follow.pictureSize, control: follow.control.controlling ? follow.control : nil, fitToken: fitToken, menu: menu,
            menuLabel: runsLabel, notice: follow.blackReason.map(blackWords), close: close
        ) {
            foot
        }
    }

    private var runsLabel: String { String(localized: "Choose run", comment: "Live viewer: the menu of the runs of the chat to follow") }

    /// The site the owner is typing into; a page with none (a blank one) says that they use it. A long site loses its
    /// start, not its end, which is what names it.
    private var heldStatus: String {
        guard state == .live else { return feedLine(state, connecting: connecting, fps: 0, quality: nil) }
        guard let host: String = follow.cast.flatMap({ URL(string: $0.address)?.host() }) else { return usingItWords }
        return host
    }

    private var chrome: HandChrome {
        let handBack: String = String(localized: "Hand back", comment: "Live viewer: let the run go on with its page (web computer.js Return control)")
        return HandChrome(
            title: title, status: heldStatus, statusCut: .head,
            typeLabel: String(localized: "Type on the page", comment: "Live viewer: shows the keyboard that types on the page"),
            keyboardID: "live.keyboard",
            menuLabel: String(localized: "More", comment: "VoiceOver: the ⋯ menu of a bot's chat"), menuID: "live.menu",
            giveBack: handBack, giveBackLabel: handBack, giveBackID: "live.handBack", givingBack: follow.control.phase == .givingBack)
    }

    private var held: some View {
        let reconnecting: Bool = if case .reconnecting = state { true } else { false }
        return HandScreen(
            control: follow.control, chrome: chrome, live: state == .live, reconnecting: reconnecting, pictureSize: follow.pictureSize,
            close: close, giveBack: handBack,
            picture: {
                ZStack {
                    LiveCanvasView(
                        picture: follow.picture, pictureSize: follow.pictureSize, control: follow.control,
                        spokenValue: "\(title), \(heldStatus)", onWatchTap: {}, fitToken: fitToken)
                        .opacity(state == .live || state == .idle ? 1 : 0.35)
                    FeedPlaceholder(state: state, connecting: connecting, retry: retry)
                }
            },
            notices: {
                VStack(spacing: Space.xs) {
                    if let banner {
                        LiveAskBanner(banner: banner) { openedAsk = true }
                    }
                    if let words = follow.control.notice {
                        Notice(tone: .warn, message: words, dismiss: { follow.control.clearNotice() })
                            .accessibilityIdentifier("live.notice")
                    }
                }
                .frame(maxWidth: 480)
            },
            actions: {
                Button(String(localized: "Back", comment: "Sign-in: the page before")) { follow.control.go(.back) }
                Button(String(localized: "Forward", comment: "Menu while the phone uses a run's page: the page after")) { follow.control.go(.forward) }
                Button(String(localized: "Reload", comment: "Sign-in: load the page again")) { follow.control.go(.reload) }
            },
            choices: {
                if !menu.isEmpty {
                    Section(runsLabel) {
                        ForEach(menu) { item in
                            Button {
                                item.action()
                            } label: {
                                if item.chosen { AppMenuLabel(item.title, systemImage: "checkmark") } else { Text(item.title) }
                            }
                        }
                    }
                }
            },
            take: { EmptyView() }, foot: { EmptyView() })
    }

    @ViewBuilder private var foot: some View {
        VStack(spacing: Space.s) {
            if let banner {
                LiveAskBanner(banner: banner) { openedAsk = true }
            }
            if let refusal = follow.control.refusal {
                Notice(tone: .warn, message: refusal, dismiss: { follow.control.clearNotice() })
            }
            if !follow.control.controlling, facts?.active ?? false {
                ActionCaption(call: facts?.action?.call ?? facts?.workCall, fallback: facts?.workWords, compact: false)
            }
            if follow.surface == .browser, facts?.active ?? false, follow.state != .ended {
                takeOverButton
            }
        }
    }

    private var takeOverButton: some View {
        Button {
            guard let api = model.settingsAPI else { return }
            Task { await follow.control.takeOver(api: api) }
        } label: {
            AppLabel(String(localized: "Take over", comment: "Live viewer: hold the run and use its page from the phone (web computer.js)"), systemImage: "hand.raised", textStyle: .body)
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(PrimaryButtonStyle())
        .disabled(follow.control.phase == .taking)
        .accessibilityHint(
            String(localized: "Dot waits at its next step while you tap and type on the page.", comment: "VoiceOver hint of Take over"))
        .accessibilityIdentifier("live.takeOver")
    }

    private func handBack() {
        guard let api = model.settingsAPI else { return }
        Task { await follow.control.handBack(api: api) }
    }

    private func retry() {
        guard let api = model.settingsAPI, state != .ended else { return }
        follow.start(api: api)
    }
}

#if DEBUG
    /// A run's live picture with no daemon behind it (`-DotNextScene run-live`, `run-control`, `run-control-ask`): a
    /// drawn page, watched or held; the last with a question waiting and a step of the run still ending.
    enum RunSample: String, CaseIterable {
        case watched = "run-live"
        case held = "run-control"
        case waiting = "run-control-ask"
    }

    struct RunSampleScreen: View {
        let sample: RunSample
        @State private var follow: LiveFollow = LiveFollow(run: "run_sample", surface: .browser)

        var body: some View {
            RunLiveScreen(follow: follow, facts: facts, menu: [], asks: sample == .waiting ? asks : nil, close: {})
                .onAppear {
                    follow.cast?.showSample(Self.page, address: "https://shop.example.com/checkout")
                    if sample != .watched { follow.control.holdSample() }
                    if sample == .waiting { follow.control.busySample() }
                }
        }

        private var facts: LiveRunFacts {
            LiveRunFacts(
                run: "run_sample", surface: .browser, active: true, hold: .free, action: nil, workCall: nil,
                workWords: String(localized: "Thinking", comment: "Capsule: the run's model is thinking"), helper: nil, choices: [])
        }

        private var asks: LiveAsks {
            let record: ApprovalRecord = ApprovalRecord(
                id: "apr_sample", runId: "run_sample", createdAt: 0, status: "pending", tool: "ask_user",
                summary: "Which card should pay?", severity: "question", args: ["question": .string("Which card should pay?")],
                note: nil, keptUntil: nil, decidedBy: nil)
            return LiveAsks(
                entries: dockEntries(
                    asks: [record], chatRuns: ["run_sample"], outbox: [], online: true, local: [:], shown: [], decided: [:], answeredHere: []),
                actor: "Dot",
                actions: AskDockActions(
                    decide: { _, _, _, _ in }, allowPayment: { _ in }, openCheck: { _ in }, giveSecret: { _, _ in }, giveSecrets: { _, _ in },
                    showed: { _ in }, dismiss: { _ in }, stop: nil))
        }

        private static var page: UIImage {
            let size: CGSize = CGSize(width: 1280, height: 800)
            return UIGraphicsImageRenderer(size: size).image { context in
                UIColor.white.setFill()
                context.fill(CGRect(origin: .zero, size: size))
                UIColor(red: 0.12, green: 0.24, blue: 0.2, alpha: 1).setFill()
                context.fill(CGRect(x: 0, y: 0, width: size.width, height: 90))
                let title: [NSAttributedString.Key: Any] = [.font: UIFont.systemFont(ofSize: 34, weight: .semibold), .foregroundColor: UIColor.white]
                ("Harbour Shop" as NSString).draw(at: CGPoint(x: 60, y: 24), withAttributes: title)
                let text: [NSAttributedString.Key: Any] = [.font: UIFont.systemFont(ofSize: 28), .foregroundColor: UIColor.darkText]
                ("Checkout\n\nName\nDelivery address\nCard number" as NSString).draw(in: CGRect(x: 60, y: 130, width: 520, height: 500), withAttributes: text)
                UIColor(white: 0.94, alpha: 1).setFill()
                for row in 0..<3 {
                    UIBezierPath(roundedRect: CGRect(x: 380, y: 196 + row * 68, width: 560, height: 52), cornerRadius: 10).fill()
                }
                UIColor(red: 0.12, green: 0.24, blue: 0.2, alpha: 1).setFill()
                UIBezierPath(roundedRect: CGRect(x: 540, y: 470, width: 240, height: 72), cornerRadius: 14).fill()
                ("Pay 24 €" as NSString).draw(at: CGPoint(x: 603, y: 487), withAttributes: title)
            }
        }
    }
#endif

// MARK: The keyboard

/// What is typed on the phone's keyboard while a page or the Mac is held.
@MainActor
protocol KeyTaker: AnyObject {
    func type(_ text: String)
    func enter()
    func backspace()
}

/// An invisible view that takes the phone's keyboard while `active`, and hands what is typed to `taker`.
struct KeyCatcher: UIViewRepresentable {
    let active: Bool
    let taker: any KeyTaker

    func makeUIView(context: Context) -> KeyCatcherView {
        let view: KeyCatcherView = KeyCatcherView()
        view.taker = taker
        return view
    }

    func updateUIView(_ view: KeyCatcherView, context: Context) {
        view.taker = taker
        if active, !view.isFirstResponder {
            view.becomeFirstResponder()
        } else if !active, view.isFirstResponder {
            view.resignFirstResponder()
        }
    }
}

final class KeyCatcherView: UIView, UIKeyInput {
    weak var taker: (any KeyTaker)?
    var autocorrectionType: UITextAutocorrectionType = .no
    var autocapitalizationType: UITextAutocapitalizationType = .none
    var spellCheckingType: UITextSpellCheckingType = .no
    var smartQuotesType: UITextSmartQuotesType = .no
    var smartDashesType: UITextSmartDashesType = .no
    var smartInsertDeleteType: UITextSmartInsertDeleteType = .no
    var keyboardType: UIKeyboardType = .default
    var returnKeyType: UIReturnKeyType = .default

    override var canBecomeFirstResponder: Bool { true }
    /// No undo, copy or paste of the phone's on three fingers: they are on the picture of another computer.
    override var editingInteractionConfiguration: UIEditingInteractionConfiguration { .none }
    var hasText: Bool { true }

    func insertText(_ text: String) {
        MainActor.assumeIsolated {
            if text == "\n" {
                taker?.enter()
            } else {
                taker?.type(text)
            }
        }
    }

    func deleteBackward() {
        MainActor.assumeIsolated { taker?.backspace() }
    }
}
