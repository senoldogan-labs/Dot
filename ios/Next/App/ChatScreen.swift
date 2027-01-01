import DotEngine
import SwiftUI
import UIKit

/// The chat screen's drawings, counted by reference (writing it draws nothing again). Debug builds with
/// `-DotNextRenderMeter 1` show the count to the UI tests, which check that a scene settles (item 1932).
@MainActor
final class RenderMeter {
    private(set) var count: Int = 0

    func counted() -> Int {
        count += 1
        return count
    }

    static var shown: Bool {
        #if DEBUG
            UserDefaults.standard.bool(forKey: "DotNextRenderMeter")
        #else
            false
        #endif
    }
}

extension ScrollGeometry {
    /// How many points of the content are still below what the bars leave in sight, 0 at the end. Read from the rect in
    /// sight: on iOS 27 `containerSize` leaves out what the bars cover, and a chat measured with it never stood at its end
    /// (item 4466).
    var distanceFromEnd: Double { Double(contentSize.height + contentInsets.bottom - visibleRect.maxY) }
}

/// What the transcript's scroll says to the follow (item 2110): whether it is at its end, where it stands, and how wide it is laid
/// out, in whole points.
struct ScrollFacts: Equatable {
    let atEnd: Bool
    let offset: Int
    let width: Int
}

/// The hold on a chat's end while its rows settle late (the owner's report of 2026-12-07, item 2748's second cause): the
/// opening's few scrolls (`showEnd`) end half a second in, and a picture, a card or a work log group that is measured
/// later pushed the end away with nothing to bring it back, so the chat stood in its middle. A move of the content's
/// height that came while the end was in sight arms the hold; while it is armed every move restarts the wait, and once
/// the height has stopped moving one scroll to the end follows, while the chat is pinned and the owner's finger is off
/// it. A move while the end was already away arms nothing: the end left by another way (the composer grew a line, the
/// keyboard came), and the lazy stack's own re-measure of the rows coming into sight that follows it is no late row
/// (ios.yml run 48135454002: each such pass scrolled, and each scroll drew the chat screen again, ten to fourteen times
/// while typing a sentence). A pass is a scroll to an end the lazy stack has only estimated, so it may land short: the
/// rows it brings into sight are measured and move the height with the end still away. Until the end is seen again
/// (`reached`) the hold is `reaching`, and those moves arm it as a late row does. A finger on the transcript while the
/// end is away is the owner's and stops the follow (`followsAfterScroll`), so a wait that ends under it lets the hold
/// go: the owner's own scroll back to the end starts the follow again. The passes are counted, not timed: a lazy stack's
/// rows each change the height once as they are measured, and following every move without end held the phone at
/// 100 % CPU (item 1932), so a chat gets `budget` passes and then the follow of new words (`ChatEnd`) alone. Pure.
struct EndHold: Equatable {
    static let budget: Int = 24
    private(set) var passes: Int = 0
    private(set) var armed: Bool = false
    /// A pass was taken and the end has not been seen since.
    private(set) var reaching: Bool = false

    /// Whether a pass can come: the chat follows, the owner is not scrolling, and the budget is not spent.
    func due(pinned: Bool, ownerScrolls: Bool) -> Bool {
        pinned && !ownerScrolls && passes < Self.budget
    }

    /// The content's height moved; `endWasInSight` is whether the end stood in sight just before. Whether the wait for a
    /// pass starts again.
    mutating func moved(endWasInSight: Bool, pinned: Bool, ownerScrolls: Bool) -> Bool {
        guard due(pinned: pinned, ownerScrolls: ownerScrolls) else { return false }
        if endWasInSight || reaching { armed = true }
        return armed
    }

    /// The end came into sight: the last pass reached it.
    mutating func reached() {
        reaching = false
    }

    /// The end was put back by another scroll (the composer grew, `keepsEndOverGrownInset`): the moves that follow it are
    /// the lazy stack's re-measure of that scroll, no late row, so nothing stays armed or reaching (on the big chat each
    /// line typed took a pass otherwise, and each pass drew the chat screen again).
    mutating func letGo() {
        armed = false
        reaching = false
    }

    /// The height stood still for the wait: takes a pass if the hold is armed, one is due and the end is away; whether it
    /// was taken. The hold is disarmed either way, and it stays `reaching` only after a pass it took.
    mutating func take(pinned: Bool, ownerScrolls: Bool, atEnd: Bool) -> Bool {
        let wasArmed: Bool = armed
        armed = false
        reaching = false
        guard wasArmed, due(pinned: pinned, ownerScrolls: ownerScrolls), !atEnd else { return false }
        passes += 1
        reaching = true
        return true
    }
}

/// The content's height and the bottom inset (the composer and the keyboard over the transcript) in whole points, and
/// whether the end is in sight, as the transcript's scroll says (`EndHold`, `keepsEndOverGrownInset`).
struct HeightFacts: Equatable {
    let height: Int
    let inset: Int
    let atEnd: Bool
}

/// Whether the chat scrolls to its end because what stands over the transcript's bottom grew (the composer took another
/// line, the keyboard came) while the chat follows: the scroll view keeps its offset when its inset grows, so the newest
/// words slid under the composer while the chat still counted as pinned (item 2977; the iPhone 17 Pro simulator, iOS
/// 26.5: four lines typed in `n2-chat` left Dot's last answer 142 pt under the composer's top). It asks whether the chat
/// follows, not whether the end was in sight just before: the tap on the field moves the end a little out of sight
/// before the keyboard comes, with the chat still pinned. The composer's first layout (an inset that grows from 0) is the
/// opening's, whose own scrolls (`showEnd`) put the end in place. One scroll per growth, not a pass of `EndHold`: it does
/// not wait for a still height, and it never moves the inset again, so it cannot loop. Pure.
func keepsEndOverGrownInset(before: HeightFacts, now: HeightFacts, pinned: Bool, ownerScrolls: Bool) -> Bool {
    pinned && !ownerScrolls && before.inset > 0 && now.inset > before.inset
}

/// The row that stays in sight when "Show steps" goes off in This chat while the owner reads a long chat (item 4009):
/// the step rows leave in one frame and the scroll keeps its offset, so without an anchor the reader lands rows later
/// than the ones they were reading. The anchor is the topmost row in sight that the conversation still draws; a screen
/// of steps alone keeps the next such row below them, or the last above them at the chat's end. Where no drawn row
/// goes away there is nothing to keep and the chat does not scroll (item 4023). `visible` is what the scroll last
/// said was in sight, `drawn` the blocks drawn then in their order, `surviving` the blocks the conversation draws.
/// Pure.
func anchorWhenStepsGo(visible: [String], drawn: [String], surviving: Set<String>) -> String? {
    guard drawn.contains(where: { !surviving.contains($0) }) else { return nil }
    let seen: Set<String> = Set(visible)
    if let anchor = drawn.first(where: { seen.contains($0) && surviving.contains($0) }) { return anchor }
    guard let last = drawn.lastIndex(where: { seen.contains($0) }) else { return nil }
    return drawn[last...].first(where: { surviving.contains($0) }) ?? drawn[..<last].last(where: { surviving.contains($0) })
}

/// The row put back in sight when a run's older steps came between its `message` and the newest ones the owner reads (item
/// 4445): the topmost in sight, when it stands below them. The message and what is above it stay where they are, and with
/// no message drawn the steps went before all of `drawn`, the rows drawn now. Pure.
func anchorWhenOlderStepsCome(visible: [String], drawn: [String], message: String) -> String? {
    let seen: Set<String> = Set(visible)
    guard let at = drawn.firstIndex(of: message), let top = drawn.firstIndex(where: seen.contains), top > at else { return nil }
    return drawn[top]
}

/// Where the owner reads while the steps show (item 4009): the chat, the blocks drawn and the ones in sight, kept by
/// reference so that a scroll writing them draws nothing again (item 1932). Only written while the steps show, so the
/// frame that takes the step rows away still reads the place as it was with them.
@MainActor
final class ReadingPlace {
    var thread: String?
    var drawn: [String] = []
    var visible: [String] = []
}

/// What stands at a chat's end: its last row, the newest row of the run at work, which a task's row may stand under (item
/// 4046), and the line that says a run starts or works. The chat follows a change of it, never a change of its height
/// (item 1932).
struct ChatEnd: Equatable {
    let thread: String
    let last: TranscriptItem?
    let working: TranscriptItem?
    let starting: Bool
    let run: String?
}

/// Whether a chat has a stream to open: not while it is a new chat's outbox key the daemon has not named yet (item 2025),
/// which it would answer 404, and the chat would read as deleted. Pure.
func chatHasStream(_ thread: String, starting: [String: String]) -> Bool {
    starting[thread] == nil
}

/// Words and pictures scrolled under Dot's head ran through it and its name (issues #2977 and #3446), and the chat's
/// ground drawn over them read as a bar of its own (issue #3477). Nothing is painted there: what scrolls is faded out
/// itself, under the status bar's clock, under the mascot and under its name and status word, and stays in sight beside
/// them. The mask is always on, so that the head's coming and going never makes the scroll view anew.
private struct EndsUnderHead: ViewModifier {
    /// Where the navigation bar ends, from the top of the screen; 0 where there is no head.
    let barEnds: CGFloat
    /// The size of the capsule with the name and status word, which stands under the mascot.
    let words: CGSize
    let size: MascotSize

    func body(content: Content) -> some View {
        content.mask {
            GeometryReader { ground in
                // In a sheet the ground starts below the top of the screen, which `barEnds` is measured from (item 4042).
                let barBottom: CGFloat = barEnds - ground.frame(in: .global).minY
                ZStack(alignment: .top) {
                    Color.black
                    if barEnds > 0 {
                        HeadShade(barBottom: barBottom, words: words, size: size).blendMode(.destinationOut)
                    }
                }
                .compositingGroup()
            }
            .ignoresSafeArea()
        }
    }
}

/// What `EndsUnderHead` takes away from the transcript: opaque where nothing of it shows, fading out at its edges.
private struct HeadShade: View {
    /// Where the navigation bar ends, from the top of the mask.
    let barBottom: CGFloat
    let words: CGSize
    let size: MascotSize

    var body: some View {
        // The head is centred on the bar and stands `MascotSize.drop` lower (`MascotHead`).
        let top: CGFloat = barBottom - Metric.navigationBar / 2 + size.drop - (size.head + words.height) / 2
        ZStack(alignment: .top) {
            // The clock's strip on a screen, the grabber's in a sheet: whatever is above the bar.
            VStack(spacing: 0) {
                Color.black.frame(height: max(0, barBottom - Metric.navigationBar))
                LinearGradient(colors: [.black, .black.opacity(0)], startPoint: .top, endPoint: .bottom).frame(height: Space.l)
            }
            // Close around the two, so that no more of the chat goes than they need: the character fills the middle of
            // its frame, and its own picture covers what stands right behind it.
            patch(width: size.head, height: size.head).offset(y: top)
            patch(width: words.width + Space.s * 2, height: words.height + Space.xxs * 2)
                .offset(y: top + size.head - Space.xxs)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
    }

    /// A soft oval, whole in its middle and gone at its rim.
    private func patch(width: CGFloat, height: CGFloat) -> some View {
        EllipticalGradient(
            stops: [.init(color: .black, location: 0), .init(color: .black, location: 0.7), .init(color: .black.opacity(0), location: 1)],
            center: .center, startRadiusFraction: 0, endRadiusFraction: 0.5
        )
        .frame(width: width, height: height)
    }
}

/// When a chat looks for something to tell VoiceOver: when what it holds changed, or VoiceOver went on or off.
private struct NewsMoment: Equatable {
    let version: Int
    let voiceOver: Bool
}

/// When a call of this iPhone's own looks at the chat: as it goes live, and at each change (item 3952), also of the words
/// being written, which it reads aloud (item 4345).
private struct CallMoment: Equatable {
    let version: Int
    let phase: TalkSession.Phase
    let written: ChatWritten?
}

/// One chat (wave N2, plan §4.1): the transcript with its work log, the ask dock in the composer's place, the
/// composer with Send / Queue / Stop, the queue with its edit, the header's quick panels and the run inspector.
struct ChatScreen: View {
    let thread: String
    /// A panel open at once (the debug fixtures); `nil` in the app.
    let initialPanel: ChatPanel?
    /// Begins the edit of the first queued message at once (the debug fixtures); `false` in the app.
    let editsFirstQueued: Bool
    /// The composer as an edit left it, words and one file chip (the debug fixtures, item 3535); `false` in the app.
    let showsEditedFile: Bool
    /// Stands the words a recovered rewind gave back in the composer, with its toast (the debug fixtures, item
    /// 3531); `false` in the app, where recovery itself puts them there.
    let showsRecoveredWords: Bool
    /// Stands the chat's last answer as the quote of the next message (the debug fixture `n2-quote`, item 3863); `false`
    /// in the app.
    let showsQuote: Bool
    /// Opens the waiting line's detail at once (the debug fixture `n2-waiting`, item 3569), so the scene shows it whole
    /// at every text size; `false` in the app, where a tap opens it.
    let waitingStartsOpen: Bool
    /// Says at once that Talk was refused (the debug fixture `n2-talk-refused`, item 3809); `false` in the app.
    let talkRefused: Bool
    /// The search's find in this chat: a message opens Find in chat on the search's words, at that message; a file
    /// opens at the message carrying it; both ring it for a moment (item 3577).
    let find: ChatFind?
    /// The task's run a notification or a link asked for (item 4046): once the chat is read, it stands at that task's line,
    /// and the task's sheet opens while it waits for the owner. `nil` for every other way in.
    let arrivesAt: TaskArrival?
    @Environment(AppModel.self) private var model: AppModel
    @AppStorage(PrefKey.toolCallMode) private var toolModeRaw: String?
    @AppStorage(PrefKey.showSteps) private var showStepsEverywhere: Bool = true
    /// Settings › Chat › Show Dot in chats (item 3009): Dot's mascot in the header, on until turned off.
    @AppStorage(PrefKey.showMascot) private var showsMascot: Bool = true
    /// Settings › Chat › Size (item 4064): the head, the empty chat's mascot and the room kept for them.
    @AppStorage(PrefKey.mascotSize) private var mascotSize: MascotSize = .medium
    /// Settings › Chat › Messages (item 3541): the approved-action lines and the Hide all working-time line, off
    /// until turned on, kept on this phone.
    @AppStorage(PrefKey.showAutoLines) private var showAutoLines: Bool = false
    @AppStorage(PrefKey.showWorkTime) private var showWorkTime: Bool = false
    /// Settings › Chat › Messages (item 3575): a finished run's steps start folded, on until turned off, kept on
    /// this phone. The chat's own Show steps still says whether steps show at all.
    @AppStorage(PrefKey.foldSteps) private var foldSteps: Bool = true
    @AppStorage(PrefKey.responseStreaming) private var streaming: Bool = ChatStreaming.shipped
    @AppStorage(PrefKey.readingWidth) private var readingWidthRaw: String = ReadingWidth.standard.rawValue
    /// The Chat text choices (`textArea(.chat)` reads the same keys): the column's cap is measured in them.
    @AppStorage(TextArea.chat.faceKey) private var chatTextFaceRaw: String = TextFace.system.rawValue
    @AppStorage(TextArea.chat.stepsKey) private var chatTextSteps: Int = 0
    @Environment(\.appTextSize) private var appTextSize: DynamicTypeSize?
    /// The composer's words and the queued message being edited (item 2633): read by the composer alone.
    @State private var composer: ComposerDraft = ComposerDraft()
    /// A message the owner quoted by a swipe or the menu (item 1972): its words ride on the next message as a "> quote".
    @State private var loadedDraft: String?
    @State private var quoted: String?
    @State private var attachments: [ComposerAttachment] = []
    @State private var keepingMessage: Bool = false
    /// The chat's run can be watched live, and the owner watches it (item 4039).
    @State private var offersLive: Bool = false
    @State private var watchesLive: Bool = false
    /// The Mac's screen over the chat, where the owner passes a human check Dot left to them (item 4080). One cover
    /// stands over a chat at a time: asked for from the live view's card, it waits until that has closed.
    @State private var watchesMac: Bool = false
    @State private var macAfterLive: Bool = false
    @State private var panel: ChatPanel?
    @State private var galleryFocus: GalleryItem?
    @State private var dockFolded: Bool = false
    @State private var shownAsks: [DockEntry] = []
    @State private var dismissedAsks: Set<String> = []
    /// The cards that stood open before the owner, each once it was the one shown: a typed yes may answer them (item 3620).
    @State private var seenAsks: Set<String> = []
    /// Where the app takes the transcript: to a message that was found, to its end.
    @State private var scroll: TranscriptScroll = TranscriptScroll()
    @State private var rows: TranscriptRows = TranscriptRows()
    /// Where the owner reads while the steps show, for "Show steps" going off under them (item 4009).
    @State private var readingPlace: ReadingPlace = ReadingPlace()
    @State private var place: TranscriptPlace = TranscriptPlace()
    /// The transcript follows new words (the owner is at its end, or went back to it).
    @State private var pinned: Bool = true
    /// What the owner opened to read, which holds the chat still (item 4375).
    @State private var hold: TranscriptHold = TranscriptHold()
    /// Whether a sheet or the call screen stands over the chat.
    private var isCovered: Bool { panel != nil || talk.isOn }
    /// The owner's finger moves the transcript, or it glides on after it.
    @State private var ownerScrolls: Bool = false
    /// Whether the transcript is at its end now, as the scroll last said.
    @State private var atEnd: Bool = true
    /// Reading the page of runs before those the chat holds ("Load earlier activity").
    @State private var earlierLoad: EarlierLoad = .idle
    /// The blocks the transcript draws (item 2633): the newest, until the owner scrolls up past them.
    @State private var window: TranscriptWindow = .newest
    /// The block the rows that are never lazy start at (item 4038, `TranscriptWindow.tailStart`).
    @State private var tailFrom: String?
    /// Where the navigation bar ends, from the top of the screen, and the size of the head's name and status word:
    /// what `EndsUnderHead` fades the transcript under (items 3904 and 4074).
    @State private var barEnds: CGFloat = 0
    @State private var headWords: CGSize = .zero
    /// How many times the screen was drawn, for the debug render meter (item 1932).
    @State private var renders: RenderMeter = RenderMeter()
    @State private var toast: ToastMessage?
    @State private var stopping: Bool = false
    /// The steps shown for this chat from the live line (item 1769), over a tool mode that hides them, and with "Show
    /// steps" off for as long as the run works (item 3999): once it ended no line is left that would fold them back.
    @State private var stepsShown: Bool = false
    /// The task the tasks sheet or a work order's row opened (item 2013).
    @State private var openedTask: String?
    /// The task whose line was tapped: the sheet over this chat shows its own screen (items 4042 and 4046).
    @State private var resultTask: String?
    /// The videos and pictures the answers name (item 4057), asked about before their rows are drawn.
    @State private var mediaNames: [String] = []
    /// The chat stood where `arrivesAt` says, once: it never moves the owner there again.
    @State private var arrivalSettled: Bool = false
    /// What the owner's last message stopped, when it was a stop (item 2013).
    @State private var routeToast: RoutedSend?
    /// The tasks' runs the owner stopped from here (item 4046): Stop is not offered for them a second time.
    @State private var stoppedTasks: Set<String> = []
    /// The helpers' runs the owner stopped from their rows here and in the Helpers sheet: each says so until it ends.
    @State private var stoppedHelpers: Set<String> = []
    /// Bumped each time the waiting line's detail opens (item 3569): `EndHoldFollow` then brings the box's row above
    /// what floats over the composer, once the row has grown.
    @State private var waitingReveal: Int = 0
    /// Which rows have come (item 4127): a later last message rises; opening and Load earlier do not.
    @State private var arrivals: RowArrivals = RowArrivals()
    /// Counts the taps of the way down, whose scroll the follow finishes (item 4038).
    @State private var jumps: Int = 0
    /// The chat whose screen pushed this one: opening it again goes back to it.
    @Environment(\.pushedFrom) private var pushedFrom: String?
    /// The chat under this screen while it is a task's sheet (item 4046), read through `sheetHost`.
    @Environment(\.taskSheet) private var taskSheet: TaskSheetHost?
    @Environment(\.dismiss) private var dismiss: DismissAction
    /// The latest side question (`/btw`) and its answer, which the line over the composer opens again until the next
    /// message or the chat is left (item 4068); and the one whose sheet is open.
    @State private var aside: SideAnswer?
    @State private var openedAside: SideAnswer?
    /// This chat's changed files, for the `#` picker.
    @State private var changedFiles: RunChanges?
    /// "Plan first" for the next message, set in the chat's settings (PLAN §24); spent by that message.
    @State private var planFirst: Bool = false
    /// A choice for the next message alone armed in the chat's settings (`ultrathink`, `ultracode`, item 251), `nil` for none.
    @State private var once: String?
    @Environment(\.horizontalSizeClass) private var sizeClass: UserInterfaceSizeClass?
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.locale) private var locale: Locale
    /// The bot this chat belongs to (PLAN §27): its header and the box's "Message <name>"; `nil` for a plain chat.
    @Environment(\.botChat) private var botChat: BotChat?
    @Environment(\.chatSwitch) private var chatSwitch: ChatSwitch?
    @Environment(\.helperChat) private var helperChat: String?
    /// Find in chat (the bot menu's): the words looked for and which find is shown; `nil` while the bar is closed.
    @State private var finding: String?
    @State private var findIndex: Int = 0
    /// The find of the home search this chat opened at, until its message is scrolled to or said missing.
    @State private var findAt: ChatFind?
    /// The search's find was opened here: the chat coming back from its profile does not open it again (item 4410).
    @State private var findTaken: Bool = false
    /// The block the home search found, ringed for a moment (2.4 s as the web's find ring).
    @State private var findGlow: String?
    /// How far a drag to the left slides the rows to show when each message was written (item 2450).
    @State private var timeReveal: TimeReveal = TimeReveal()
    /// Talk to Dot in this chat (items 2739 and 2744): started from the header's call button or Dot's ⋯ menu, it
    /// shows the call screen over the chat.
    @State private var talk: TalkSession = TalkSession()
    /// The composer's dictation: held here so that its notice stands over the box (item 3809).
    @State private var voice: VoiceInput = VoiceInput()
    /// Dot's mascot session (item 3067): one player, in the header or the empty chat's hero, never both.
    @State private var mascot: MascotSession = MascotSession()
    /// What VoiceOver has been told of this chat (item 3903), by thread so that another chat's is never taken for this
    /// one's; written only when it changes.
    @State private var heard: [String: ChatHeard] = [:]
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    init(
        thread: String, initialPanel: ChatPanel?, editsFirstQueued: Bool, find: ChatFind?,
        arrivesAt: TaskArrival? = nil,
        showsEditedFile: Bool = false, showsRecoveredWords: Bool = false, showsQuote: Bool = false, waitingStartsOpen: Bool = false, talkRefused: Bool = false
    ) {
        self.thread = thread
        self.initialPanel = initialPanel
        self.editsFirstQueued = editsFirstQueued
        self.find = find
        self.arrivesAt = arrivesAt
        self.showsEditedFile = showsEditedFile
        self.showsRecoveredWords = showsRecoveredWords
        self.showsQuote = showsQuote
        self.waitingStartsOpen = waitingStartsOpen
        self.talkRefused = talkRefused
    }

    private var chat: ChatProjection? { model.chat(thread) }
    private var view: ThreadView? { chat?.view }
    /// The chat's own runs (`ownRuns`): a helper's own chat shows the run that is its work.
    private var ownRuns: [RunRecord] { view.map(DotEngine.ownRuns(of:)) ?? [] }
    private var activeRun: RunRecord? { ownRuns.last { $0.isActive } }
    /// The chat under this task's sheet (item 4046): the screen then has no message box, its Stop stops the task alone, and
    /// words meant for a box go to that chat's. `nil` for a chat.
    private var sheetHost: TaskSheetHost? {
        if let view, view.thread.laneOf == nil { return nil }
        return taskSheet
    }
    /// The runs of the chat's tasks at work (item 4046).
    private var tasksAtWork: [String] { chat?.taskRunIdsAtWork ?? [] }
    /// Whether Stop has something to stop: the chat's own run, or a task, which may work while none of the chat's does.
    /// It says nothing of where a message goes (`composerSteers`).
    private var stops: Bool { (activeRun != nil && !stopping) || !stoppedTasks.isSuperset(of: tasksAtWork) }
    private var helpers: [HelperView] { view?.helpers ?? [] }
    /// The tool mode the owner chose (Settings › Appearance); Hide all, the web's "What it is doing", until they choose.
    private var chosenMode: DotEngine.ToolCallMode { .picked(toolModeRaw, developerMode: model.developerMode) }
    /// "Show steps" for this chat: its own where its This chat sheet set it, else the chat that started it (a helper's),
    /// else Settings › Chat's (item 1915).
    private var showsSteps: Bool { model.showsSteps(of: thread, everywhere: showStepsEverywhere) }
    /// Whose face stands on the live line.
    private var workFace: WorkLineFace {
        let bot: String = botChat?.record.id ?? dotAgentId
        return WorkLineFace(id: bot, look: model.look(of: bot))
    }
    /// Whether the steps are hidden, so that the live line says the work (items 1769 and 1915).
    private var linesTheWork: Bool { !showsSteps || chosenMode == .hideAll || chosenMode == .zen }
    private var mode: DotEngine.ToolCallMode { stepsShown && linesTheWork ? .showAll : chosenMode }
    /// Whether the chat draws steps now: its own choice, or the owner opened the work from its live line (item 3999).
    private var drawsSteps: Bool { showsSteps || stepsShown }
    /// Whether the chat is told in developer mode's flow (item 4096). Zen, and Show steps off until the owner opens the
    /// work, are told as without it.
    private var flows: Bool { model.developerMode && drawsSteps && mode != .zen }

    /// What the live line says the run does now. Every mode but Zen draws what the run says on the way to its calls as
    /// its message, right above the line, which then says the call at hand rather than those words again (item 2472);
    /// Zen folds those words away, and the line says them (item 1131).
    private func lineNow(of chat: ChatProjection, run: String) -> WorkNow? {
        drawsSteps && mode == .zen
            ? workNow(of: chat, run: run, stopping: stopping)
            : workNowBesideMessages(of: chat, run: run, stopping: stopping)
    }
    private var phase: ChatPhase { chatPhase(of: view) }

    /// Whether the chat is with Dot itself (item 3009): an agent's, a team's and a helper's chat wear their own faces and
    /// show no mascot.
    private var withDot: Bool {
        botChat?.team == nil && (botChat?.record.id ?? dotAgentId) == dotAgentId
            && ownRuns.last.map { $0.agentId == nil && $0.parentRunId == nil } ?? true
    }

    /// What the live line says the mascot's run does, thinking before it says anything and while the owner's message
    /// is on its way to start a run; `nil` when no run works (item 3009).
    private var mascotWork: WorkNow? {
        guard startingSince == nil, let run = activeRun else { return startingSince == nil ? nil : .typing }
        return chat.flatMap { lineNow(of: $0, run: run.id) } ?? .typing
    }

    /// Whether the empty chat's hero shows the large mascot (items 3067 and 3605): only while the transcript
    /// is truly empty — loaded, no items, no pending message, no run starting (`mascotPlacement`). A chat
    /// still loading has no items only because its history has not arrived, so the hero waits for the load
    /// rather than flashing the large mascot before the history replaces it; the header holds the player
    /// meanwhile. While the hero shows, the header keeps Dot's name and status word alone, so one player
    /// lives at a time; once a message exists the hero goes and the header's mascot is the character, never
    /// no mascot anywhere (the owner's report, issue #2939: the first message's run had not arrived as a run
    /// yet, so the old no-runs test kept the player in a hero the transcript no longer drew).
    private func mascotHero(items: [TranscriptItem], placeholder: Bool) -> Bool {
        mascotPlacement(
            showsMascot: showsMascot, withDot: withDot, loaded: view != nil, hasItems: !items.isEmpty,
            hasPending: !model.pending(in: thread).isEmpty, starting: startingSince != nil,
            hasPlaceholder: placeholder) == .hero
    }

    /// What this chat feeds the mascot (item 3067), from what the screen already holds: the link, Talk's real
    /// microphone, the asks waiting, the live line's work (a routine's run as scheduled work), the answer streaming
    /// now, and the run ends and memory calls reactions are observed from. The owner typing is no signal: idle.
    private var mascotFeed: MascotFeed {
        let routine: Bool = activeRun.map { $0.source == "schedule" || $0.source == "watcher" } ?? false
        let ownIds: Set<String> = Set(ownRuns.map(\.id))
        let latest = ownRuns.last
        let recent = [activeRun, latest?.id == activeRun?.id ? nil : latest].compactMap { $0 }
        return MascotFeed(
            loaded: view != nil,
            connected: model.transport == .up,
            voiceActive: talk.phase == .live && !talk.muted,
            pendingApproval: (view?.asks ?? []).contains { ask(of: $0, chatRuns: ownIds).kind == .approval },
            work: routine ? nil : mascotWork,
            scheduledWork: routine ? mascotWork : nil,
            hasScheduledRun: activeRun?.source == "schedule",
            streamedCharacters: activeRun.flatMap { chat?.writing[$0.id]?.count } ?? 0,
            runEnds: ownRuns.map { MascotFeed.RunEnd(runId: $0.id, status: $0.status, endReason: $0.endReason) },
            memoryCalls: model.shown(thread).memoryCalls(of: chat, runs: recent.map(\.id)).suffix(20).map { $0 })
    }

    /// One snapshot for the header, typing bubble and row, all for the same run (item 3139).
    private struct ActiveWork {
        let run: RunRecord
        let now: WorkNow
        let line: ChatWorkLine
    }

    private func activeWork(blocks: [TranscriptBlock], transcriptShown: Bool) -> ActiveWork? {
        guard let run = activeRun, let chat, let now = lineNow(of: chat, run: run.id) else { return nil }
        guard transcriptShown else { return ActiveWork(run: run, now: now, line: .none) }
        let activity: RunActivity? = activity(of: chat, run: run.id)
        // Developer mode's flow always has one live line, the steps shown or not (item 4096).
        let line: ChatWorkLine =
            flows
            ? flowWorkLine(now, line: chatWorkLine(now, activity: activity, linesTheWork: true, stepsOpen: false, wordsInSight: streaming), blocks: blocks)
            : chatWorkLine(now, activity: activity, linesTheWork: linesTheWork, stepsOpen: stepsShown, wordsInSight: streaming)
        return ActiveWork(run: run, now: now, line: line)
    }

    /// Keep the initial Thinking word before there is a live line, including while the owner's message is on its way.
    private func mascotAtWork(_ work: ActiveWork?) -> MascotAtWork? {
        if workingTaskWaitsForOwner(in: view) {
            return MascotAtWork(.waitingForYou, line: .none)
        }
        if let work {
            return MascotAtWork(work.now, line: work.line)
        }
        guard startingSince != nil || activeRun != nil else { return nil }
        return MascotAtWork(.typing, line: .none)
    }

    /// Whether the header is Dot's own, with the mascot over its name: only that one stands on the chat with no band under
    /// it. Every other header is a pill, whose chat keeps the band (item 3867).
    private var wearsMascotHead: Bool { showsMascot && withDot && botChat != nil }

    /// Dot in the middle of Dot's own header (item 3009) while Settings › Chat › Show Dot in chats is on. A chat opened
    /// from elsewhere (Activity, an agent's page) keeps the plain header, which names the chat itself. While Talk
    /// covers the chat the call screen's mascot is the one player, so the header's stands down.
    private func mascotHead(_ work: ActiveWork?, hero: Bool) -> MascotHead? {
        guard wearsMascotHead, let botChat else { return nil }
        return MascotHead(
            name: botChat.record.name, atWork: mascotAtWork(work), session: mascot, feed: mascotFeed,
            size: mascotSize, showsPlayer: !hero && talk.phase == .idle,
            offersChats: botChat.offersSwitch(botChat.switchRows(in: model)), wordsSized: { headWords = $0 })
    }

    /// How far the header's mascot head stands below the navigation bar (item 3570): the principal item — the
    /// character, the name under it and the status word under the name — is taller than the bar and centred on it,
    /// so its lower half, the status word included, hangs below the bar's bottom. The transcript's top bar reserves
    /// this much clear room under the bar, sized for the head at its tallest (status word shown) so the chip row
    /// under it never moves as work starts and stops, and the hard scroll-edge band covers the whole head instead
    /// of its dividing line running through the status word. The head also stands `MascotSize.drop` lower
    /// (items 3605 and 3629), and the room grows by the drop and by the glass capsule's padding around the
    /// name and status word (item 3629). No room where the head is the name alone (the hero
    /// holds the player) or the pill stands instead: both fit inside the bar.
    private func headerClearance(_ work: ActiveWork?, hero: Bool) -> CGFloat {
        guard mascotHead(work, hero: hero)?.showsPlayer == true else { return 0 }
        let head: CGFloat = mascotSize.head + TypeRole.label.scaled(at: dynamicTypeSize).lineHeight
            + TypeRole.micro.scaled(at: dynamicTypeSize).lineHeight + MascotHead.titleVerticalPadding * 2
        return max(0, (head - Metric.navigationBar) / 2) + mascotSize.drop + Space.xs
    }

    /// The transcript and its blocks, built once per change of what they are made of (item 2633: `ChatShown`); `body`
    /// reads it once and hands it on.
    private var built: ChatDrawn {
        // Before the chat's picture is opened (a new chat the daemon just named, item 1849) its own messages still show.
        model.shown(thread).drawn(
            of: chat ?? ChatProjection(threadId: thread),
            key: shownKey(flows ? .flow(mode) : drawsSteps ? .steps(mode) : .conversation))
    }

    /// Show steps off (items 1915, 1976 and 2128): the chat told as a conversation, with no step of any kind, while a run
    /// works or once it ended, until a tap on the live line opens the work (item 3999).
    private func shownKey(_ telling: Telling) -> ShownKey {
        ShownKey(
            version: model.chatVersion(thread), pending: model.pending(in: thread), telling: telling, streaming: streaming,
            context: TranscriptContext(answeredHere: model.answeredHere),
            lines: lines)
    }

    private var lines: TranscriptLines {
        var lines = TranscriptLines(autoLines: showAutoLines, workTime: showWorkTime, foldSteps: foldSteps)
        lines.unfolded = hold.run
        return lines
    }

    /// Follows the chat's end again, or not, as the scroll says; what was held for the owner's reading is let go with it.
    private func follow(moved: Int) {
        pinned = followsAfterScroll(following: pinned, atEnd: atEnd, ownerScrolls: ownerScrolls, moved: moved, reading: hold.reading)
        if pinned { hold.letGo() }
    }

    private func transcript(in mode: DotEngine.ToolCallMode) -> [TranscriptItem] {
        model.shown(thread).transcript(of: chat ?? ChatProjection(threadId: thread), key: shownKey(.steps(mode)))
    }

    /// The asks waiting, the choice cards among them (item 2457), which the transcript draws where they were asked.
    private var dockWithChoices: [DockEntry] {
        let ownRunIds: Set<String> = Set(ownRuns.map(\.id))
        return dockEntries(
            asks: view?.asks ?? [], chatRuns: ownRunIds, outbox: model.outbox, online: model.online, local: model.askPhases,
            shown: shownAsks, decided: decidedAsks, answeredHere: model.answeredHere
        ).filter { !dismissedAsks.contains($0.id) }
    }

    private var dock: [DockEntry] { dockedEntries(dockWithChoices) }

    /// What the dock's cards do, which the live screen's card (item 2936) does as well.
    private var askActions: AskDockActions {
        AskDockActions(
            decide: { ask, approve, note, remember in model.decide(ask, approve: approve, note: note, remember: remember, thread: thread) },
            answer: { ask, note, files in model.answer(ask, note: note, files: files, thread: thread) },
            allowPayment: { ask in model.approvePayment(ask, allowing: true) },
            openSite: { ask in model.openSite(ask) },
            openCheck: { ask in
                model.decide(ask, approve: true, note: "", remember: false, thread: thread)
                macAfterLive = watchesLive
                watchesMac = !watchesLive
                watchesLive = false
            },
            giveSecret: { ask, value, keep in model.giveSecret(ask, value: value, keep: keep) },
            giveSecrets: { ask, answers, keep in model.giveSecrets(ask, answers: answers, keep: keep) },
            showed: { id in seenAsks.insert(id) },
            dismiss: { id in dismissedAsks.insert(id) },
            stop: activeRun != nil || stops ? { stop() } : nil)
    }

    /// How each ask of the transcript ended, by approval id, read once per picture (`ChatShown`).
    private var decidedAsks: [String: String] { model.shown(thread).decidedAsks(of: chat, version: model.chatVersion(thread)) }

    var body: some View {
        let drawings: Int = renders.counted()
        let _ = RowMeter.drew("screen")
        let drawn: ChatDrawn = built
        let items: [TranscriptItem] = drawn.items
        let placeholder = emptyChat(items)
        let work = activeWork(blocks: drawn.blocks, transcriptShown: placeholder == nil)
        if OpenMeter.shared.measuring { OpenMeter.shared.rendered(rows: (finding == nil ? window : .all).drawn(drawn.blocks).count) }
        // The screen's sheets use its own chat; a transcript block sets its files' origin below.
        return moments(of: face(drawn, placeholder: placeholder, work: work, drawings: drawings), items: items)
            .environment(\.fileThread, thread)
            .environment(\.filesAsOf, ownRuns.last { !$0.isActive }?.id)
    }

    /// How the chat stands on the screen: what it draws, its bar, and what lies over it.
    private func face(_ drawn: ChatDrawn, placeholder: EmptyState?, work: ActiveWork?, drawings: Int) -> some View {
        let hero = mascotHero(items: drawn.items, placeholder: placeholder != nil)
        let placement: ChatPillPlacement = wearsMascotHead || talk.isOn ? .navigation : .ordinary(at: dynamicTypeSize)
        return content(drawn, placeholder: placeholder, work: work)
            .textArea(.chat)
            .background(Tone.chatGround)
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .modifier(HelperChats(thread: thread, helpers: helpers.map(\.threadId)))
            .navigationDestination(item: $openedTask) { taskThread in
                // A destination takes the environment of the stack, not of the view that declares it: the owner's chats
                // go in by hand, so the pushed task keeps its Chats entry (item 3596).
                ChatScreen(thread: taskThread, initialPanel: nil, editsFirstQueued: false, find: nil)
                    .environment(\.pushedFrom, thread)
                    .environment(\.chatSwitch, chatSwitch?.presenting { openedTask = nil })
            }
            .overlay(alignment: .topLeading) {
                if RenderMeter.shown {
                    Text(verbatim: "\(drawings)").font(.system(size: 1)).opacity(0.01).accessibilityIdentifier("debug.renders")
                }
            }
            .toolbar(sizeClass == .regular ? .automatic : .hidden, for: .tabBar)
            .toolbar { chrome(work, hero: hero, placement: placement) }
            // No bar of its own colour over the chat, scrolled or not (items 3273 and 3504): only the header
            // icons sit in their own glass, and the mascot stands on the chat itself. What separates the title
            // from text scrolled under it is the transcript's scroll-edge effect (item 3570), not a bar.
            .toolbarBackground(.hidden, for: .navigationBar)
            // The call screen covers the chat while Talk is on (item 2744); the chat stays open under it, so a task the
            // voice starts streams in as for a typed message and is there when the call ends.
            .overlay {
                if talk.isOn {
                    CallScreen(talk: talk, peer: callPeer)
                        .transition(reduceMotion ? .opacity : .opacity.combined(with: .scale(scale: 0.94, anchor: .topTrailing)))
                }
            }
            .toolbar(talk.isOn ? .hidden : .automatic, for: .navigationBar)
            .animation(reduceMotion ? nil : .spring(duration: 0.42, bounce: 0.12), value: talk.isOn)
            .environment(\.talkSession, talk)
            .liveFollow(
                thread: thread,
                asks: LiveAsks(
                    entries: dockWithChoices, actor: actorName,
                    actions: askActions),
                headRoom: headerClearance(work, hero: mascotHero(items: drawn.items, placeholder: placeholder != nil)),
                offered: $offersLive, fullScreen: $watchesLive,
                closed: {
                    watchesMac = watchesMac || macAfterLive
                    macAfterLive = false
                })
            // Reserve the pill's space outside the live follow, whose mini player overlays its own top edge.
            .modifier(ChatHeaderBar(placement: placement) {
                if let botChat { botHeader(botChat, work: work, hero: hero, placement: placement).pill }
                else { taskHeader(placement).pill }
            })
            .sheet(item: $panel) { panel in sheet(panel) }
            .fullScreenCover(isPresented: $watchesMac) { WatchMacScreen(close: { watchesMac = false }) }
    }

    /// What the chat's own state changes on it: the mascot's feed, the dock, the gallery and what a toast says. Apart from
    /// ``face(_:placeholder:work:drawings:)`` and ``moments(of:items:)``, since one chain of them takes the compiler longer
    /// than it allows itself.
    private func reactions(of face: some View) -> some View {
        face
            // The chat feeds its mascot session itself, not only through whichever player stands (item 3996):
            // while Talk covers the chat both players stand down, and a run ending then was only observed on
            // return, replaying its reaction. Covered, the session observes the end and lets the reaction
            // expire; the player's own feed of the same feed is taken once (the session guards the repeat).
            .onChange(of: mascotFeed, initial: true) { _, feed in
                mascot.apply(feed, now: Date(), covered: talk.isOn || !showsMascot)
            }
            // Talk starting or ending with the microphone muted changes no feed field, so the cover itself
            // is fed too: a reaction waiting when the call starts expires under it, not after it.
            .onChange(of: talk.isOn) { _, on in
                mascot.apply(mascotFeed, now: Date(), covered: on || !showsMascot)
            }
            // Show Dot in chats switched off or on changes no feed field either, so the cover itself is fed
            // too: a reaction playing when it goes off expires under it, not again when it returns.
            .onChange(of: showsMascot) { _, shows in
                mascot.apply(mascotFeed, now: Date(), covered: talk.isOn || !shows)
            }
            // Set before a question comes, since an open dock takes the box and its keyboard away as it appears.
            .onChange(of: composer.isWriting) { _, writing in if dock.isEmpty { dockFolded = writing } }
            .onChange(of: dock.isEmpty) { _, answered in if answered { dockFolded = composer.isWriting } }
            .onChange(of: galleryAsked, initial: true) { _, item in
                guard let item else { return }
                galleryFocus = item
                model.galleryShow = nil
            }
            .task(id: galleryFocus) { if let item = galleryFocus { await focusGallery(item) } }
            // The queue sheet, while it is up, says them itself: this toast would stand under it.
            .onChange(of: model.refusedDoings(in: thread), initial: true) { _, refused in
                offerStopAgain(after: refused)
                if panel != .queue, let said = model.tellRefused(refused) { toast = said }
            }
            .onChange(of: model.keyNotKept) { _, told in if let told { toast = keyNotKeptToast(told.reason) } }
            .modifier(RouteToastHost(thread: thread, routeToast: $routeToast))
            // Pushed inside the Settings root, this chat hides the floating bar while it stands (item 3669);
            // everywhere else nothing is handed down and this says nothing.
            .reportsSettingsChatPush()
    }

    /// What happens to the chat while it stands: it comes and goes, its thread, its files and its runs change.
    private func moments(of face: some View, items: [TranscriptItem]) -> some View {
        reactions(of: face)
            // The chat's stream asks for no more of the words being written than the screen draws (item 4254), or a call of
            // this iPhone's own reads aloud (item 4345).
            .onChange(of: streaming || talk.isPhoneCall, initial: true) { _, draws in Task { await model.engine?.supervisor.drawWords(draws) } }
            .onAppear {
                PhaseMeter.enter("chat")
                ChatWarmUp.chatAppeared(thread)
                #if DEBUG
                    AutoScroller.start()
                    EndProbe.start()
                #endif
                // A chat the daemon has not named yet has no stream (item 2025): its outbox key is not opened, which the
                // daemon would answer 404 and the chat would read as deleted; the named thread opens at the swap below.
                if chatHasStream(thread, starting: model.startingChats) { model.open(thread) }
                sayNews()
                if loadedDraft != thread { recoverDraft(thread) }
                if let initialPanel { panel = initialPanel }
                if editsFirstQueued, let first = view?.queue.messages.first {
                    composer.text = String(localized: "And book the car service too", comment: "Debug fixture: a half-written draft kept while a queued message is edited")
                    beginEdit(first)
                }
                if showsEditedFile {
                    // The composer an edit left (item 3535): the message's words and its file back in the box.
                    composer.text = String(localized: "Book the dentist for Tuesday instead, with the letter attached", comment: "Debug fixture: the words an edit put back in the composer")
                    if let pick: ComposerAttachment = ComposerAttachment.restored(
                        OutgoingAttachment(name: "dentist-letter.txt", mediaType: "text/plain", data: Data("Tuesday suits me.\n".utf8)))
                    {
                        attachments = [pick]
                    }
                }
                #if DEBUG
                    if talkRefused { talk.refuseForFixture() }
                    if let state: String = UserDefaults.standard.string(forKey: "DotNextCall") { talk.standForFixture(state) }
                #endif
                if showsQuote, let answer = built.items.last(where: { if case .answer = $0 { true } else { false } }), case .answer(_, let text, _, _) = answer {
                    quoteMessage(text)
                }
                if showsRecoveredWords {
                    // The owner's own words, as the fixture's messages are: no string of the app's to translate.
                    composer.text = "Book me the dentist for next week, Thursday morning instead, and ask about parking."
                    toast = ToastMessage(
                        id: UUID(),
                        text: String(localized: "Back to before your message.", comment: "Toast after Edit from here or Retry with no file to put back"),
                        systemImage: "arrow.uturn.backward", actionTitle: nil)
                }
            }
            .onChange(of: model.unansweredAsides[thread], initial: true) { _, _ in takeUnanswered() }
            // A notification or a link of a task's run stands the chat at its line, once the Mac's own picture of the chat
            // is here: a kept one may not hold the run yet, and one with nothing in it opens the task's own screen.
            .onChange(of: chat?.freshness == .live, initial: true) { _, read in
                if read { settleArrival(items) }
            }
            .onDisappear {
                PhaseMeter.enter("list")
                model.leftSight(thread)
                model.mediaCards.leave(thread)
                if chatHasStream(thread, starting: model.startingChats) { model.close(thread) }
                talk.stop()
                heard = [:]
            }
            .modifier(MediaCardSheets(thread: thread))
            .onChange(of: items.count, initial: true) { _, _ in mediaNames = namedMedia(items) }
            .modifier(AsksAboutFiles(names: mediaNames))
            .onChange(of: NewsMoment(version: model.chatVersion(thread), voiceOver: voiceOver)) { _, _ in sayNews() }
            .onChange(of: CallMoment(version: model.chatVersion(thread), phase: talk.phase, written: talk.isPhoneCall ? model.written(in: thread) : nil)) { _, call in
                guard talk.isPhoneCall, talk.phase == .live else { return }
                let now: ChatProjection? = call.written.flatMap { chat?.with($0) } ?? chat
                talk.chatChanged(
                    chatPicture(chat: now, rows: built.items, asks: dockWithChoices), working: activeRun != nil || chat?.taskWorks == true)
            }
            .onChange(of: scenePhase) { _, phase in
                if phase == .background { talk.leftTheScreen() }
                if phase == .active {
                    sayNews()
                    Task { await recoverRewinds() }
                }
            }
            .task(id: thread) {
                await recoverRewinds()
                // A note still waiting, or a Mac unreachable at the opening, is settled once the wait is over
                // without the owner leaving and reopening the chat (item 3531).
                try? await Task.sleep(for: .seconds(rewindWaitForAnswer + 5))
                await recoverRewinds()
            }
            // A new chat keeps this screen when the daemon names it (item 2025): the outbox key's opening is closed and the
            // named thread opened, so its stream and its answer reach the screen; the words typed meanwhile go with it.
            .onChange(of: thread) { old, new in
                window = .newest
                if chatHasStream(old, starting: model.startingChats) { model.close(old) }
                model.open(new)
                if model.startedChats[old] == new { model.draftShelf?.move(old, to: new) }
                recoverDraft(new)
                aside = nil
                openedAside = nil
                heard = model.startedChats[old] == new ? [new: .newChat] : [:]
                sayNews()
            }
            .onChange(of: quoted) { _, _ in keepExtras() }
            .onChange(of: attachments) { _, _ in keepExtras() }
            .onChange(of: dock) { _, entries in shownAsks = entries }
            .modifier(StepsFold(
                run: activeRun?.id, showsSteps: showsSteps, stepsShown: $stepsShown, stopping: $stopping,
                stepsTurnedOff: { keepReadingPlace() }))
            .onChange(of: items.count) { _, _ in LatencyProbe.saw(items: items, model: model) }
            .modifier(ComposerLists(thread: thread, lastRun: ownRuns.last?.id, changedFiles: $changedFiles, openedAside: $openedAside))
            .task { await LatencyProbe.run(thread: thread, model: model) }
            .modifier(FrameMeterHook(running: activeRun != nil))
            .onKeyPress(.escape) {
                if panel != nil {
                    panel = nil
                    return .handled
                }
                return .ignored
            }
    }

    /// Stands the chat at the line of the task's run that was asked for, with the task's sheet while a card of it waits
    /// (item 4046).
    private func settleArrival(_ items: [TranscriptItem]) {
        guard let arrivesAt, !arrivalSettled else { return }
        arrivalSettled = true
        let place: ArrivalPlace = arrivalPlace(arrivesAt, in: items, atWork: Set(tasksAtWork))
        if let row = place.row {
            pinned = false
            if !window.drawn(built.blocks).contains(where: { $0.id == row }) { window = .all }
            Task {
                // Once the rows are in the stack, as the home search's find waits.
                do { try await Task.sleep(for: .milliseconds(120)) } catch { return }
                scroll.to(id: row, anchor: .center)
            }
        }
        if place.opensSheet {
            resultTask = arrivesAt.thread
            panel = .taskResult
        }
    }

    // MARK: The transcript

    /// A cached run can be active without any rows. If a notice replaces the transcript, there is no live line
    /// to take the place of the header's status.
    private func emptyChat(_ items: [TranscriptItem]) -> EmptyState? {
        guard items.isEmpty else { return nil }
        if chat?.freshness == .deleted {
            return EmptyState(
                title: String(localized: "This chat was deleted on another device.", comment: "Empty state of a chat deleted on a different device"), systemImage: "trash",
                detail: nil, actionTitle: nil, action: {})
        } else if model.transport == .notYourDot {
            return EmptyState(
                title: String(localized: "This address did not prove this phone's key", comment: "The saved address did not prove it holds this phone's key, so the key was not sent: moved, or this phone was removed on the Mac"),
                systemImage: "wifi.slash",
                detail: String(localized: "This address did not prove it holds this phone's key. Pair again if this phone was removed.", comment: "The saved address did not prove it holds this phone's key: it moved, or the Mac removed this phone"),
                actionTitle: String(localized: "Pair again", comment: "Settings: forgets the refused key and opens pairing"), action: { model.pairAgain() })
        } else if model.transport == .offline || model.transport == .keyRefused {
            return EmptyState(
                title: model.transport == .keyRefused
                    ? String(localized: "This phone's key was refused", comment: "Chat subtitle: the Mac no longer takes this phone's key")
                    : String(localized: "Can't reach your Mac", comment: "Empty chat when offline with nothing saved"),
                systemImage: "wifi.slash",
                detail: model.transport == .keyRefused
                    ? String(localized: "Pair this phone again in Settings › Devices.", comment: "Empty chat when the key was refused")
                    : String(localized: "No saved copy. This chat will load when your Mac reconnects.", comment: "Empty chat when offline with nothing saved"),
                actionTitle: nil, action: {})
        }
        return nil
    }

    @ViewBuilder private func content(_ drawn: ChatDrawn, placeholder: EmptyState?, work: ActiveWork?) -> some View {
        if let placeholder { placeholder } else { transcriptView(drawn, work: work) }
    }

    private func transcriptView(_ drawn: ChatDrawn, work: ActiveWork?) -> some View {
        let items: [TranscriptItem] = drawn.items
        // The transcript is drawn only when no placeholder stands in for it, so `placeholder` is false here.
        let clearance: CGFloat = headerClearance(work, hero: mascotHero(items: items, placeholder: false))
        // The place as it stands with the steps shown (item 4009); the conversation's own drawing leaves it alone, so
        // `keepReadingPlace` reads the blocks as they were when the switch went off.
        if showsSteps {
            readingPlace.thread = thread
            readingPlace.drawn = (finding == nil ? window : .all).drawn(drawn.blocks).map(\.id)
        }
        // A long chat draws its newest blocks (item 2633); Find in chat looks through every one.
        let windowed: ArraySlice<TranscriptBlock> = (finding == nil ? window : .all).drawn(drawn.blocks)
        let hidden: Bool = windowed.count < drawn.blocks.count
        let comes: Bool = chat?.runOpenedAtItsEnd != nil
        // A helper at work is drawn once, as its row under the chat (item 4407): a block of its call alone gives way.
        let atWork: HelpersAtWork = helpersAtWork(helpers, stopsAsked: stoppedHelpers)
        let underChat: Set<String> = Set(atWork.rows.map(\.runId))
        // What the chat waits on (item 4413): the wait of the run at work, and the commands left in the background.
        let check: WaitItem? = work.flatMap { work in
            guard case .waiting(let step, let canEnd) = work.line, let chat else { return nil }
            return waitCheck(step, run: work.run.id, canEnd: canEnd, asked: waitAsked(of: chat, run: work.run.id))
        }
        let waits: [WaitItem] = waitItems(check: check, background: view?.background ?? [])
        let blocks: [TranscriptBlock] = windowed.filter { !$0.standsUnderChat(underChat) }
        let ids: [String] = blocks.map(\.id)
        // The follow's part of the rule is `TailHold`'s: read here, every change of `pinned` would draw the screen again.
        let split: Int = TranscriptWindow.tailStart(ids, held: tailFrom, following: false)
        return ScrollView {
            // Two stacks, the lazy one above (item 4038): the last rows are laid out whatever height the lazy stack
            // estimates, so a scroll to the chat's end never lands where no row is drawn.
            VStack(alignment: .leading, spacing: 0) {
                LazyVStack(alignment: .leading, spacing: Space.m) {
                    if chat?.freshness == .deleted {
                        Notice(tone: .info, message: String(localized: "This chat was deleted", comment: "Chat subtitle: the chat was deleted"), dismiss: nil)
                    }
                    if let unreadable = chat?.unreadable, unreadable > 0 {
                        Notice(tone: .info, message: String(localized: "\(unreadable) steps could not be shown", comment: "Notice in a chat: frames the app could not read; the argument is how many"), dismiss: nil)
                    }
                    if hidden || comes || chat?.hasEarlier == true, !blocks.isEmpty {
                        // A long chat opens with its newest blocks and its newest page of runs; the pill draws the blocks
                        // before, then reads the page before, on a tap or as the owner's own scroll reaches it, and the row
                        // that was first stays where it stood.
                        // While the Mac still sends older steps (item 4445) a tap shows the blocks held, and a scroll waits.
                        LoadEarlierPill(state: hidden ? .idle : comes ? .loading : earlierLoad) { showEarlier() }
                            .onAppear { if ownerScrolls, !comes, hidden || earlierLoad == .idle { showEarlier() } }
                    }
                    // The face of whom the chat is with, centred, its name under it (item 2997): at the very top, once the earliest
                    // block is the first one drawn; a group chat's faces stand beside its messages.
                    if !hidden, chat?.hasEarlier != true, sheetHost == nil, botChat?.team == nil,
                        !(showsMascot && withDot) || mascotHero(items: items, placeholder: false)
                    {
                        ChatHero(
                            id: botChat?.record.id ?? dotAgentId, look: model.look(of: botChat?.record.id ?? dotAgentId),
                            name: botChat?.record.name ?? String(localized: "Dot", comment: "The assistant's name in a chat's subtitle"),
                            // While Talk covers the chat the call screen's mascot is the one player.
                            mascot: mascotHero(items: items, placeholder: false) && !talk.isOn
                                ? (session: mascot, feed: mascotFeed, size: mascotSize.hero) : nil)
                    }
                    // A chat started from an answer says where from, at its very top (item 2864).
                    if !hidden, chat?.hasEarlier != true, let origin = view?.branchedFrom {
                        BranchOriginLink(origin: origin) { openChat($0.threadId, elsewhere: nil) }
                    }
                    ForEach(blocks[..<split]) { block in blockRow(block, in: drawn, first: ids.first, line: work?.line) }
                    // Under the last lazy row this keeps the gap to the rows below; alone it takes no room.
                    Color.clear.frame(height: 0)
                }
                // The blocks are the scroll's targets, so which of them are in sight can be read (item 4009).
                .scrollTargetLayout()
                VStack(alignment: .leading, spacing: Space.m) {
                    ForEach(blocks[split...]) { block in blockRow(block, in: drawn, first: ids.first, line: work?.line) }
                    if startingSince != nil {
                        // The message went out and no run has started yet: motion at once, replaced in place by the run's
                        // own line (item 1919). Nothing more is claimed than that it starts.
                        StartingLine()
                    }
                    if let work, let chat {
                        let run = work.run
                        if withDot, !flows, typingShown(work.now, showsMascot: showsMascot, line: work.line) {
                            TypingBubble()
                        }
                        switch work.line {
                        case .none, .stretch, .waiting: EmptyView()
                        case .modelWait(let words):
                            ModelWaitLine(words: words) {
                                guard activeRun?.id == run.id, !stopping else { return }
                                stopping = true
                                model.perform(.stop(run: run.id, thread: thread))
                            }
                        case .fold:
                            HideStepsLine(face: workFace) { stepsShown = false }
                        case .live where flows:
                            FlowLiveLine(
                                now: work.now, thread: thread, run: run.id, showsThought: streaming,
                                toggle: linesTheWork ? { stepsShown.toggle() } : nil, stepsShown: stepsShown)
                        case .live:
                            WorkLineView(
                                now: work.now, summary: workSummary(of: chat, run: run.id), stepsShown: stepsShown,
                                face: workFace, toggle: { stepsShown.toggle() }, wordsInSight: streaming)
                        }
                    }
                    if !waits.isEmpty {
                        WaitingLine(
                            items: waits, thread: thread, startsOpen: waitingStartsOpen,
                            reveal: {
                                pinned = true
                                hold.letGo()
                                waitingReveal += 1
                            })
                    }
                    if !atWork.rows.isEmpty {
                        ChatHelpers(
                            atWork: atWork, agents: model.agents, stopsAsked: stoppedHelpers, open: { openTask($0.threadId) },
                            stop: { helper in
                                stoppedHelpers.insert(helper.runId)
                                model.perform(.stopHelper(path: helper.stop, run: helper.runId, thread: thread))
                            }, openAll: { panel = .agents })
                    }
                    ChatDrafts(thread: thread)
                }
                .scrollTargetLayout()
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxWidth: proseWidth)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.m)
            .modifier(TimeShift(reveal: timeReveal))
            // The real end of the transcript, shared by opening, following and composer growth (`EndHoldFollow`).
            .background(alignment: .bottom) { Color.clear.frame(height: 1).id(EndHoldFollow.endID) }
            // What is read stays in its place as rows above it are measured, change or join (item 4469).
            .background { HoldsTranscriptPlace(place: place, endIsHeld: { pinned && !ownerScrolls }, seek: { scroll.to(id: $0, anchor: .top) }) }
            .coordinateSpace(.named(TranscriptPlace.space))
            .onChange(of: ids.first) { before, _ in place.first(was: before, of: ids) }
        }
        // The window's first block stays where it is once the chat's view is in (item 2633): a block that streams in at the
        // end adds to the window and never pushes one out of its top, which would move the rows under the owner's eyes.
        .onChange(of: chat?.view != nil && !items.isEmpty, initial: true) { _, ready in
            guard ready, window == .newest, let opening = TranscriptWindow.opening(built.blocks, run: chat?.runOpenedAtItsEnd) else { return }
            window = opening
        }
        .onChange(of: chat?.runOpenedAtItsEnd) { run, now in if let run, now == nil { keepPlaceBelow(run) } }
        // The scroll view is made again when the chat's first rows arrive (item 2618), so that the opening at the end
        // below is that of a scroll view with rows. The opening anchor applies once, to the first layout: a chat whose
        // rows came after it (a chat not yet on the phone, a slow phone, the fixtures every time) opened at its top, and
        // the follow's passes then scrolled to an end the lazy stack had only estimated, past every row at large text:
        // an empty screen until the owner scrolled (ios.yml run 47338524782). Made with its rows, it opens at the end it
        // measured.
        .id(items.isEmpty)
        .modifier(TailHold(ids: ids, held: $tailFrom, pinned: $pinned))
        // The transcript by its own name: it is not the only scroll view of the screen, and which one comes first is iOS's choice.
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chat.transcript")
        // The hard scroll-edge effect at the top (item 3570), as the system bars draw it: text scrolled under
        // the header stops at a clear band instead of mixing with the title and the header glass, in light and
        // dark alike. The bar itself still draws no background of its own colour (items 3273 and 3504). In
        // Dot's own chat the band itself is the background the owner asked away (item 3605, issue #2939): no
        // lighter bar and no hairline over the chat, in light and dark alike; the mascot stands on the chat
        // and the transcript's own top room (`headerClearance`) keeps the words clear of the head. Other
        // chats keep the band 3570 gave them.
        .scrollEdgeEffectStyle(.hard, for: .top)
        .scrollEdgeEffectHidden(wearsMascotHead, for: .top)
        .overlay {
            // "Syncing…" only while the chat has not loaded (item 3645): a loaded, truly empty chat
            // shows its hero and the composer, with no spinner over them.
            if chatShowsSyncing(loaded: view != nil, hasItems: !items.isEmpty, deleted: chat?.freshness == .deleted) {
                LoadingState(message: String(localized: "Syncing…", comment: "Chat subtitle: the chat is being brought up to date"))
            }
        }
        // A short chat stands at the top under the header; a long one opens at its end, its first frame drawn there (item
        // 2132), whatever message it was left on (the owner's report of 2026-12-07, item 2748: item 2577's kept place
        // opened a chat in its middle, and its unseen first frames, held until the place was applied, were the black
        // transcript a switch to another chat showed until a scroll).
        .defaultScrollAnchor(.top, for: .alignment)
        .defaultScrollAnchor(.bottom, for: .initialOffset)
        .modifier(ScrollsAsTold(scroll: scroll))
        // Which blocks are in sight, for "Show steps" going off under the reader (item 4009): written to the place by
        // reference, never to state, so a scroll draws the screen no more than it did (item 1932). A sliver counts:
        // the topmost row in sight is often cut by the header.
        .onScrollTargetVisibilityChange(idType: String.self, threshold: 0.01) { ids in
            if showsSteps { readingPlace.visible = ids }
        }
        // A row opened or closed by the owner stays where it is: the follow stops (see `transcriptPinned`).
        .environment(\.transcriptPinned, $pinned)
        .modifier(TellsRows(hold: hold, working: activeRun?.id, helpersUnderChat: underChat))
        .scrollDismissesKeyboard(.interactively)
        .onScrollPhaseChange { _, now, context in
            if FrameMeter.measuresScrolls { FrameMeter.scrolls.scrollPhase(now) }
            // A finger that touches the transcript is the owner's before it moves it (`tracking`, item 2110): a follow pass
            // then would pull the page from under it.
            ownerScrolls = now == .tracking || now == .interacting || now == .decelerating
            // Whether the end is away is read from the geometry as the scroll begins (item 1991): the value kept from the
            // last change may be older than the chat, and a stale "at the end" would make the owner's first scroll start the
            // follow.
            let geometry: ScrollGeometry = context.geometry
            atEnd = isAtEnd(distanceFromEnd: geometry.distanceFromEnd)
            follow(moved: 0)
        }
        // Follow new words only while the owner is at the end (plan §13 S5, item 1848): their own move up stops it at once,
        // their scroll back to the end starts it again; words that grow the transcript never stop it (item 2110). The
        // offset is read in whole points, so words that only grow the content call nothing here.
        .onScrollGeometryChange(for: ScrollFacts.self) { geometry in
            ScrollFacts(
                atEnd: isAtEnd(distanceFromEnd: geometry.distanceFromEnd),
                offset: Int(geometry.contentOffset.y.rounded()), width: Int(geometry.contentSize.width.rounded()))
        } action: { before, now in
            atEnd = now.atEnd
            let moved: Int = now.offset - before.offset - place.takeMoved()
            // As the phone is turned the rows get shorter and bring the end up to what is read: no return to it (item 4476).
            if before.width > 0, now.width != before.width { place.turnBegins() }
            if ownerScrolls || !place.isTurned { follow(moved: moved) }
        }
        .modifier(EndHoldFollow(
            end: ChatEnd(
                thread: thread, last: lastBesideOrders(items), working: newestAtWork(items), starting: startingSince != nil, run: activeRun?.id),
            reveal: waitingReveal, jumps: jumps, pinned: $pinned, ownerScrolls: $ownerScrolls, atEnd: $atEnd))
        // A row far below what the owner reads is not made until they come back, so the wait ends as they leave, and a
        // message sent from up there has none (item 3890).
        .modifier(EndInSight(
            pinned: $pinned, isCovered: isCovered, left: { model.leftSight(thread) }, cameBack: { model.cameInSight(thread) }))
        // Before the bars, so that the fade reaches the transcript alone.
        .modifier(EndsUnderHead(barEnds: clearance > 0 ? barEnds : 0, words: headWords, size: mascotSize))
        // Inside the inset of the composer, so that a toast stands over it and never on the words being written (item 3967).
        // The debug scene of a recovery keeps its toast standing: a slow run's first look at it comes more than 4 s after
        // the launch (item 3893).
        .toastHost($toast, seconds: showsRecoveredWords ? 60 : 4) { _ in }
        .safeAreaInset(edge: .bottom) { bottom(items) }
        // A bar, not an inset (item 3570): the scroll-edge effect extends under a `safeAreaBar`, so the hard
        // edge's band covers the header's mascot head where it hangs below the navigation bar (`headerClearance`)
        // and its dividing line sits under it. As an inset the band ended at the bar's bottom and its line ran
        // through the head's status word.
        .safeAreaBar(edge: .top) {
            VStack(spacing: 0) {
                if clearance > 0 {
                    Color.clear.frame(height: clearance).accessibilityHidden(true)
                        .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minY } action: { barEnds = $0 }
                }
                if let finding {
                    let found: [String] = findMatches(items, words: finding)
                    FindBar(
                        words: Binding(
                            get: { self.finding ?? "" },
                            set: { words in
                                // A closed bar's field can still write an empty text before it goes: that is no opening (item 4473).
                                guard self.finding != nil else { return }
                                self.finding = words
                                findIndex = 0
                            }), index: findIndex, count: found.count,
                        step: { delta in
                            guard !found.isEmpty else { return }
                            findIndex = (findIndex + delta + found.count) % found.count
                            pinned = false
                            scroll.to(id: found[findIndex], anchor: .center)
                        },
                        close: { self.finding = nil },
                        // A home search find opens the bar without the keyboard, which would cover its message.
                        focusesWords: findAt == nil
                    )
                    // `initial`: a chat the search opened may hold its finds already when the bar appears.
                    .onChange(of: found.first, initial: true) { _, first in
                        guard let first, findAt == nil else { return }
                        pinned = false
                        scroll.to(id: first, anchor: .center)
                    }
                }
            }
        }
        .task(id: thread) {
            // Opened from a find of the search: Find in chat on a message's words, or at a file's message.
            guard let find, !findTaken else { return }
            do { try await Task.sleep(for: .milliseconds(120)) } catch { return }
            findTaken = true
            findIndex = 0
            if find.file != nil {
                pinned = false
                window = .all
            } else {
                finding = find.query.isEmpty ? find.word : find.query
            }
            findAt = find
        }
        // Places the home search's find once its chat's blocks and the find are both there; a later load retries it.
        .onChange(of: findAt) { _, _ in placeFind(items, drawn.blocks) }
        .onChange(of: items.count, initial: true) { _, _ in placeFind(items, drawn.blocks) }
        .onChange(of: drawn.blocks.map(\.id), initial: true) { _, ids in
            arrivals.open(with: ids)
            if !ids.isEmpty { model.perf.drawsRows(of: .chat(thread)) }
        }
        .onChange(of: items.compactMap(waitingWords), initial: true) { _, words in arrivals.wait(for: words) }
    }

    /// The newest row of the run at work (item 4046): the last that is neither a task's, whose rows may stand under the
    /// run, nor a message of the owner's still waiting, which is drawn after everything. `nil` while no run works.
    private func newestAtWork(_ items: [TranscriptItem]) -> TranscriptItem? {
        guard activeRun != nil, let chat else { return nil }
        return items.last { !$0.id.hasPrefix("p:") && !isTaskRow($0.id, in: chat) }
    }

    /// One block of the transcript, in either of its stacks; `first` is the first block drawn, `line` the run's work line.
    @ViewBuilder private func blockRow(_ block: TranscriptBlock, in drawn: ChatDrawn, first: String?, line: ChatWorkLine?) -> some View {
        // The open check counts the row views the transcript makes (debug builds, item 2633).
        let _ = OpenMeter.shared.rowMade()
        let shows: RowShows = shows(of: block, in: drawn, line: line)
        let run: String? = shows.source?.run
        rows.row(shows, content: drawnRow)
            // A find of the home search rings its message for a moment (item 3577), as the web's `.find-hit`.
            .overlay {
                if findGlow == block.id {
                    rounded(Radius.inner)
                        .strokeBorder(Tone.action, lineWidth: 2)
                        .padding(-Space.xxs)
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
            }
            // A drag of the chat to the left shows when each message was written (item 2450).
            .modifier(TimeColumn(id: block.id, thread: thread, reveal: timeReveal))
            // The bubbles of one side's run stand close together.
            .padding(.top, block.id != first && drawn.places[block.id]?.joined == true ? Space.xxs - Space.m : 0)
            .messageEntrance(play: arrivals.rises(block, run: run, last: drawn.blocks.last?.id))
            // A geometry observer on each row also keeps the lazy stack from making every drawn block again on each drawing of
            // the screen (item 2748): without one the big chat's later opens made 240 to 540 row views, with it 204 and 193.
            .stands(in: place, as: block.id)
            .id(block.id)
            // A message's answer is timed by its first row drawn in front of the owner (item 3890).
            .onAppear {
                arrivals.appeared(block, run: run)
                guard case .item(let item) = block else { return }
                if pinned && !ownerScrolls && !isCovered { model.drew(item, in: thread) } else { model.missed(item, in: thread) }
            }
    }

    /// All that the row of `block` shows, read here so that the row itself reads the chat nowhere (`TranscriptRow`).
    private func shows(of block: TranscriptBlock, in drawn: ChatDrawn, line: ChatWorkLine?) -> RowShows {
        let (firstRow, facts, stamp): (String?, RowFacts, MessageStamp?) =
            switch block {
            case .item(let item):
                (item.id, self.facts(of: item),
                 messageStamp(of: item, in: chat ?? ChatProjection(threadId: thread), pending: model.pending(in: thread), readsOut: voiceOver))
            case .steps(let rows): (rows.first?.id, RowFacts(), nil)
            }
        let source: TranscriptFileSource? = firstRow.flatMap { drawn.fileSources[$0] }
        return RowShows(
            block: block, thread: thread, source: source, filesAsOf: drawn.filesAsOf[source?.thread ?? thread],
            // The owner's message wears its ticks inside its bubble, and the last of a side's run its tail (item 3801).
            stamp: stamp, tail: drawn.places[block.id]?.tail ?? true, quoteAuthor: drawn.quotes[block.id].map(quoteAuthor),
            flows: flows, saysWork: line == .stretch(block.id), facts: facts)
    }

    /// The row that shows `shows`.
    private func drawnRow(_ shows: RowShows) -> some View {
        WrittenOn(block: shows.block, thread: thread) { block in
            switch block {
            case .item(let item): row(item, shows.facts)
            case .steps(let rows):
                if shows.flows { FlowStepRun(rows: rows, live: shows.saysWork) } else { StepRun(rows: rows) }
            }
        }
        // A row of no run (waiting words, a work order) belongs to the open chat.
        .environment(\.fileThread, shows.source?.thread ?? thread)
        .environment(\.filesAsOf, shows.filesAsOf)
        .environment(\.galleryBubbleSave, shows.source.map { GalleryBubbleSave(model: model, origin: $0, toast: $toast) })
        .environment(\.messageStamp, shows.stamp)
        .environment(\.bubbleTail, shows.tail)
        .environment(\.quoteAuthor, shows.quoteAuthor)
    }

    /// A row inside a fold the owner opened, drawn for what it shows alone as the rows of the stream are.
    private func foldedRow(_ item: TranscriptItem) -> AnyView {
        AnyView(rows.row(RowShows(block: .item(item), thread: thread, facts: facts(of: item)), content: foldedContent))
    }

    @ViewBuilder private func foldedContent(_ shows: RowShows) -> some View {
        if case .item(let item) = shows.block { row(item, shows.facts) }
    }

    /// What the row of `item` shows of the chat beside the item.
    private func facts(of item: TranscriptItem) -> RowFacts {
        var facts: RowFacts = RowFacts()
        switch item {
        case .answer(let id, let text, let writing, let endedAt):
            facts.ofTask = chat.map { isTaskRow(id, in: $0) } ?? false
            // The reactions that stand on the final answer, once the run ended (plan §24, item 2571).
            if endedAt != nil, !facts.ofTask, let target = target(of: id) { facts.reactions = reactionsOn(target) }
            if !writing, mayNameMedia(text) { facts.pictures = madePictures(under: id) }
        case .helperReport(_, let report) where report.isMemberMessage && mayNameMedia(report.report):
            facts.pictures = madePicturePaths(chat?.runs.values.flatMap(\.events) ?? [])
        case .task(_, let line):
            facts.taskWorks = line.phase == .working && tasksAtWork.contains(line.run)
            facts.taskStops = stoppedTasks.contains(line.run)
        case .decision(let anchor) where !anchor.choices.isEmpty:
            facts.choice = choiceEntries(dockWithChoices)[anchor.approvalId]
        case .runLine:
            facts.stepsShown = stepsShown
            facts.linesTheWork = linesTheWork
        default: break
        }
        return facts
    }

    /// Places the home search's find in `all`, the chat's drawn blocks: scrolls to its message and rings it for a
    /// moment, or says calmly that the message is no longer in the chat (item 3577).
    private func placeFind(_ items: [TranscriptItem], _ all: [TranscriptBlock]) {
        guard let find = findAt, !items.isEmpty else { return }
        let ids: Set<String> = Set(all.map(\.id))
        let anchor: String?
        if let file = find.file {
            anchor = fileFindAnchors(runId: file.runId, attachmentId: file.attachmentId, items: items).first { ids.contains($0) }
        } else {
            anchor = findBlock(items, word: find.word, snippet: find.snippet).flatMap { ids.contains($0) ? $0 : nil }
        }
        guard let anchor else {
            findAt = nil
            finding = nil
            toast = ToastMessage(
                id: UUID(),
                text: String(localized: "That message is no longer in this chat.", comment: "Home search: the message of a result is not loaded in its chat"),
                systemImage: "info.circle", actionTitle: nil)
            return
        }
        findAt = nil
        if find.file == nil {
            let words: String = find.query.isEmpty ? find.word : find.query
            findIndex = findMatches(items, words: words).firstIndex(of: anchor) ?? 0
        }
        pinned = false
        scroll.to(id: anchor, anchor: .center)
        glowFind(anchor)
    }

    /// Rings the block a find placed for a moment (2.4 s, as the web's `.find-hit`), then fades it (item 3577).
    private func glowFind(_ id: String) {
        findGlow = id
        Task {
            do { try await Task.sleep(for: .milliseconds(2400)) } catch { return }
            guard findGlow == id else { return }
            withAnimation(motionAnimation(.exit, reduceMotion: reduceMotion)) { findGlow = nil }
        }
    }

    /// "Show steps" went off in This chat (item 4009): the conversation's blocks stand where the steps' did, and the
    /// scroll kept its offset over content that shrank above the reader, so the row they were reading is put back at
    /// the top of the transcript (`anchorWhenStepsGo`). A chat following its end is left to the follow, which keeps
    /// the end; a find in progress keeps its own place. The window follows too: its first block may be a stretch of
    /// steps the conversation does not draw, and a window from a block no longer drawn falls back to the newest blocks
    /// (`TranscriptWindow.drawn`), away from the reader altogether, so it starts again at the first block drawn before
    /// that the conversation keeps.
    private func keepReadingPlace() {
        guard !pinned, finding == nil, readingPlace.thread == thread else { return }
        let blocks: [TranscriptBlock] = built.blocks
        let surviving: Set<String> = Set(blocks.map(\.id))
        guard let anchor = anchorWhenStepsGo(visible: readingPlace.visible, drawn: readingPlace.drawn, surviving: surviving) else { return }
        if case .from(let start) = window, !surviving.contains(start) {
            window = .from(readingPlace.drawn.first(where: { surviving.contains($0) }) ?? anchor)
        } else if !window.drawn(blocks).contains(where: { $0.id == anchor }) {
            window = .from(anchor)
        }
        Task {
            // Once the conversation's rows are in the stack.
            try? await Task.sleep(for: .milliseconds(16))
            scroll.to(id: anchor, anchor: .top)
        }
    }

    /// The older steps of `run` came (item 4445). They go before the window, unless the owner had its message shown above
    /// the newest steps: they stand between the two then, and a step the owner reads below them is put back at the top.
    private func keepPlaceBelow(_ run: String) {
        guard !pinned, readingPlace.thread == thread,
            let anchor = anchorWhenOlderStepsCome(
                visible: readingPlace.visible, drawn: window.drawn(built.blocks).map(\.id), message: "u:\(run)")
        else { return }
        Task {
            try? await Task.sleep(for: .milliseconds(16))
            scroll.to(id: anchor, anchor: .top)
        }
    }

    /// Draws the blocks before the window, or once every block the phone holds is drawn reads the page of runs before
    /// them. What is read stays where it stood (`TranscriptPlace`), and a glide goes on.
    private func showEarlier() {
        let blocks: [TranscriptBlock] = built.blocks
        guard window.drawn(blocks).count < blocks.count else { return loadEarlier() }
        window = window.earlier(blocks)
        pinned = false
    }

    /// Reads the page of runs before those held; a failure stays on the pill, whose tap tries again. Every block is drawn from
    /// then on: the owner went back past the newest ones.
    private func loadEarlier() {
        guard earlierLoad != .loading else { return }
        earlierLoad = .loading
        Task {
            let loaded: Bool = await model.loadEarlier(thread)
            earlierLoad = loaded ? .idle : .failed
            guard loaded else { return }
            window = .all
            pinned = false
        }
    }

    /// The gallery item the bot's profile asked this chat to show (item 3781), once the chat has blocks to find it in.
    private var galleryAsked: GalleryItem? {
        guard let ask = model.galleryShow, ask.thread == thread, !built.blocks.isEmpty else { return nil }
        return ask.item
    }

    /// Bring the originating turn into the transcript, reading older pages through the existing history path.
    private func focusGallery(_ item: GalleryItem) async {
        defer { if galleryFocus == item { galleryFocus = nil } }
        // Find in chat closes: its bar takes the keyboard as the chat comes back, which covers the message (item 4410).
        finding = nil
        if let engine = model.engine {
            while !Task.isCancelled, let held = await engine.store.chat(thread), held.hasEarlier,
                !held.heldRuns.contains(where: { $0.id == item.runId })
            {
                guard await model.loadEarlier(thread), (await engine.store.chat(thread))?.oldestHeldRun?.id != held.oldestHeldRun?.id else { break }
            }
        }
        guard !Task.isCancelled else { return }
        pinned = false
        window = .all
        // Give the transcript its older blocks before asking the scroll view for a row in them.
        do { try await Task.sleep(for: .milliseconds(32)) } catch { return }
        let ids = Set(built.blocks.map(\.id))
        if let anchor = item.transcriptAnchors.first(where: { ids.contains($0) }) {
            scroll.to(id: anchor, anchor: .center)
        } else {
            let unread: Bool = messageUnread(run: item.runId, in: await model.engine?.store.chat(thread))
            toast = ToastMessage(
                id: UUID(), text: showInChatMissWords(unread: unread), systemImage: "exclamationmark.triangle", actionTitle: nil)
        }
    }

    /// The view of `item`. What it shows of the chat is in `facts`; what it does with the chat it reads as it is tapped.
    @ViewBuilder private func row(_ item: TranscriptItem, _ facts: RowFacts) -> some View {
        switch item {
        case .owner(let id, let text, let delivery, let files):
            VStack(alignment: .trailing, spacing: Space.xxs) {
                if !files.isEmpty {
                    OwnerFilesView(files: files)
                } else if id.hasPrefix("p:"), let sent = model.sentFiles[String(id.dropFirst(2))] {
                    // This phone's own message, before the Mac has its files: their previews at once (item 2109).
                    let key: String = String(id.dropFirst(2))
                    SentFilesView(files: sent.files, shares: uploadShares(of: model.outbox.first { $0.id == key }, count: sent.files.count, online: model.online))
                }
                // The files of an answer stand without words: the question's line has them (item 4423).
                if !text.isEmpty { OwnerMessage(text: text).modifier(OwnerMessageActions(item: id, text: text, thread: thread, toComposer: toComposer, quote: { quoteMessage(ownWords($0)) }, tell: { toast = $0 })) }
                // The ticks in the bubble say how far it came (item 3801); a line says what they cannot: why it waits, or
                // why it was refused, with what the owner can do.
                if let delivery, saysMore(delivery) || uploads(id) { deliveryLine(id: id, delivery: delivery) }
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
            .swipeToQuote(ownWords(text), quote: quoteMessage)
        case .note(_, let text):
            DotNoteRow(text: text)
        case .helperReport(_, let report):
            // A member's reply in a group chat is the member's own message (item 2912); a helper's report a folded line.
            if report.isMemberMessage {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    MemberMessageRow(report: report, look: report.agentId.flatMap { lookOf($0, in: model.agents) })
                    AnswerMediaCards(markdown: report.report, shown: facts.pictures)
                }
            } else {
                HelperReportRow(report: report, look: report.agentId.flatMap { lookOf($0, in: model.agents) })
            }
        case .peerNote(_, let note):
            PeerNoteRow(note: note)
        case .workOrders(_, let card):
            WorkOrdersCard(card: card, open: { openTask($0) })
        case .workReport(_, let report):
            WorkReportRow(report: report, look: report.agentId.flatMap { lookOf($0, in: model.agents) })
        case .taskResult(_, let title, let task):
            TaskHistoryRow(text: String(localized: "Task finished: \(title)", comment: "Chat: a task handled beside this chat ended and its result reached it; the argument is the task's title; a tap opens the task's chat")) {
                resultTask = task
                panel = .taskResult
            }
            .accessibilityIdentifier("taskResult.head")
        case .startedBeside(_, let child):
            TaskHistoryRow(text: String(localized: "Started in a chat of its own", comment: "Chat: opens the separate chat that started beside this task")) {
                openTask(child)
            }
            .accessibilityIdentifier("taskHistory.beside")
        case .taskHold(_, let held):
            TaskHistoryRow(
                text: held ? String(localized: "You held this task", comment: "Chat: the owner paused this task with a reaction")
                    : String(localized: "The task goes on", comment: "Chat: a message or taking back the hold let this task continue"),
                open: nil)
        case .task(_, let line):
            let details: () -> Void = {
                resultTask = line.thread
                panel = .taskResult
            }
            if facts.taskWorks {
                WorkingTaskRow(
                    line: line, stopping: facts.taskStops,
                    stop: {
                        guard tasksAtWork.contains(line.run), stoppedTasks.insert(line.run).inserted else { return }
                        model.perform(.stop(run: line.run, thread: line.thread))
                    }, details: details)
                    .id(line.run)
            } else {
                TaskLineRow(line: line, open: details)
            }
        case .modelSwitched(_, let from, let to, let reason):
            ChatEvent(text: modelSwitchWords(from: from, to: to, reason: reason, label: model.modelLabel))
        case .condensed(_, let flaw):
            ChatEvent(text: summaryFlawWords(flaw))
        case .agentEnded(_, let name, let status):
            ChatEvent(text: agentEndedWords(name: name, status: status))
        case .automation(_, let title, let prompt):
            RoutineRow(title: title, prompt: prompt)
        case .answer(let id, let text, let writing, let endedAt):
            // A task's answer in its chat takes no reaction: that is its own screen's (item 4046). Nor does an answer that is
            // still checked (item 4300): the Mac takes one once the run has ended.
            let checked: Bool = endedAt == nil && runOfFinalAnswer(id) != nil
            VStack(alignment: .leading, spacing: Space.xxs) {
                DotBubble(blank: text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) {
                    AnswerBody(markdown: text, writing: writing)
                }
                .modifier(AnswerMessageActions(item: id, text: text, thread: thread, reactions: { writing || facts.ofTask || checked ? nil : focusReactions(of: id) }, quote: quoteMessage, tell: { toast = $0 }, openChat: { openChat($0, elsewhere: String(localized: "New chat made. It is among the bot's chats.", comment: "Toast after New chat from here where the new chat cannot be opened in place")) }))
                // The answer's copy, its reactions and its time are a long press and a drag away, not a row under it.
                if !facts.reactions.isEmpty {
                    StandingReactions(on: facts.reactions, toggle: { reaction in if let target = target(of: id) { react(reaction, target: target) } })
                }
                if !writing { AnswerMediaCards(markdown: text, shown: facts.pictures) }
            }
            .swipeToQuote(text, quote: quoteMessage)
        case .page(_, let page):
            ShownPageCard(page: page, answer: { _ = wordsToComposer($0) })
        case .chart(_, let chart):
            ShownChartCard(chart: chart)
        case .scopeAdded(_, let scope):
            ScopeAddedRow(scope: scope)
        case .images(_, let names):
            MadeImagesStrip(names: names)
        case .products(_, let products):
            VStack(alignment: .leading, spacing: Space.xs) {
                ExperimentalBadge()
                ShownProductsCard(products: products, ask: { text in
                    await model.send(text, thread: thread, steerInto: nil, files: [], picks: .none) != nil
                })
            }
        case .action(_, let action):
            ShownActionCard(action: action)
        case .posts(_, let posts):
            ShownPostsCard(
                posts: posts, use: { _ = wordsToComposer($0) },
                copied: {
                    toast = ToastMessage(id: UUID(), text: String(localized: "Copied", comment: "Code block header after a copy"), systemImage: "checkmark", actionTitle: nil)
                })
        case .seen(_, let names):
            PictureStrip(names: names)
        case .thought(_, let text, let live):
            ThoughtRow(text: text, live: live)
        case .tool(let entry):
            WorkToolRow(entry: entry)
        case .firstWords(_, let text):
            // Dot's first words as the run begins (item 2018), drawn as its short messages are.
            DotBubble(blank: firstWordsText(text).isEmpty) {
                AnswerBody(markdown: firstWordsText(text), writing: false)
            }
        case .plan:
            // The plan is a line of the ⋯ menu (item 3999), never a card in the stream.
            EmptyView()
        case .decision(let anchor):
            if anchor.choices.isEmpty {
                AskAnchorRow(anchor: anchor)
            } else {
                // A question asked while the run works (item 2457): its choice card, answered where it was asked.
                ChoiceCard(anchor: anchor, entry: facts.choice, reply: model.choiceReply(anchor.approvalId), waiting: pendingChoice(anchor.approvalId, in: model.outbox)) { ask, approve, note in
                    model.decide(ask, approve: approve, note: note, remember: false, thread: thread)
                }
            }
        case .work(let fold):
            WorkFoldView(fold: fold, row: foldedRow)
        case .runLine(let line):
            RunLineView(
                line: line, stepsShown: facts.stepsShown, toggle: facts.linesTheWork ? { stepsShown.toggle() } : nil, row: foldedRow)
        case .compacted(_, let before, let after):
            CompactionLine(before: before, after: after)
        case .ended(let id, let status, let detail):
            RunEndCard(item: id, ending: .ended(status: status, detail: detail), thread: thread, toComposer: toComposer, tell: { toast = $0 })
        case .stopped(let id, let detail):
            RunEndCard(item: id, ending: .stopped(detail: detail), thread: thread, toComposer: toComposer, tell: { toast = $0 })
        case .limit(let id, let resetsAt):
            RunEndCard(item: id, ending: .limit(resetsAt: resetsAt), thread: thread, toComposer: toComposer, tell: { toast = $0 })
        }
    }

    /// The pictures the run of the answer `id` made, which the strip under it shows.
    private func madePictures(under id: String) -> [String] {
        guard let chat, let run: String = reactionTarget(of: id, in: chat)?.run else { return [] }
        let runs: [String] = [run] + delegatedRuns(of: run, helpers: chat.view?.helpers ?? [])
        return madePicturePaths(runs.flatMap { chat.runs[$0]?.events ?? [] })
    }

    /// Whether the message's files are still going to the Mac.
    private func uploads(_ id: String) -> Bool {
        id.hasPrefix("p:") && model.outbox.first { $0.id == String(id.dropFirst(2)) }?.attachmentUpload != nil
    }

    @ViewBuilder private func deliveryLine(id: String, delivery: Delivery) -> some View {
        if uploads(id) {
            AttachmentTransferLine(key: String(id.dropFirst(2)))
        } else {
            deliveryStatus(key: String(id.dropFirst(2)), delivery: delivery)
        }
    }

    private func deliveryStatus(key: String, delivery: Delivery) -> some View {
        HStack(spacing: Space.xs) {
            Text(deliveryWords(delivery)).textRole(.label).foregroundStyle(isRejected(delivery) ? Tone.text : Tone.tertiary)
                .accessibilityIdentifier("owner.delivery")
                .modifier(OpensQueue(waits: waitsInQueue(delivery)) { panel = .queue })
            if case .rejected(let failure) = delivery {
                if case .runEnded = failure {
                    WordTarget(title: String(localized: "Send as a new message", comment: "Under a steer refused because its run ended")) { words in
                        Button { model.sendAsMessage(key) } label: { words }
                    }
                } else {
                    WordTarget(title: String(localized: "Edit", comment: "Under a refused message: puts its words back in the composer")) { words in
                        Button {
                            // The newer draft is kept: the refused words go after it, never over it (plan §13 B3).
                            // The message leaves the outbox only once the composer holds its words and files, and a message
                            // that cannot be brought back whole stays whole in the outbox, with nothing of it in the composer:
                            // half in each would be sent twice (item 3075).
                            Task {
                                switch await model.takeBack(key, into: restoreToComposer) {
                                case .nothing, .restored:
                                    break
                                case .unreadable:
                                    toast = ToastMessage(id: UUID(), text: String(localized: "Edit could not read or copy every attachment. The message is still under Not sent.", comment: "Under a refused message: Edit could not put all its files in the composer, so the message stays whole where it is"), systemImage: "exclamationmark.triangle", actionTitle: nil)
                                case .tooManyFiles:
                                    toast = ToastMessage(id: UUID(), text: ComposerMediaError.tooMany.localizedDescription, systemImage: "exclamationmark.triangle", actionTitle: nil)
                                case .notKept:
                                    toast = ToastMessage(id: UUID(), text: messageStorageFailure(), systemImage: "exclamationmark.triangle", actionTitle: nil)
                                }
                            }
                        } label: { words }
                        .accessibilityIdentifier("owner.takeBack")
                    }
                    // "Edit" is narrower than the 44 pt it answers to: the room beside it keeps a tap on its edge from
                    // sending the message again (item 3919).
                    WordTarget(title: String(localized: "Try again", comment: "Under a refused message: sends it again")) { words in
                        Button { model.retry(key) } label: { words }
                    }
                    .padding(.leading, Space.xs)
                }
            }
        }
        // Under a refused message the words that act answer 44 pt around them: the line takes that room itself, or its top
        // would lie over the message's own bubble (item 3911).
        .frame(minHeight: isRejected(delivery) ? Metric.hit : nil)
    }

    // MARK: The bottom: dock or composer

    @ViewBuilder private func bottom(_ items: [TranscriptItem]) -> some View {
        let entries: [DockEntry] = dock
        VStack(alignment: .leading, spacing: Space.xs) {
            ComposerNotices(voice: voice, talk: talk)
            if let aside { SideAnswerLine(side: aside) { openedAside = aside } }
            ScrollJumpFollow(pinned: $pinned, atEnd: $atEnd) { showsJump in
                FloatingWorkingControl(
                    link: model.visibleLink, showsScrollToBottom: showsJump, openStatus: { panel = .inspector },
                    scrollToBottom: {
                        pinned = true
                        hold.letGo()
                        withAnimation { scroll.toEnd() }
                        jumps += 1
                    }
                )
                .frame(maxWidth: .infinity, alignment: .center)
            }
            if !entries.isEmpty {
                AskDock(
                    entries: entries,
                    actor: actorName,
                    actions: askActions,
                    unfoldsForNew: !composer.isWriting,
                    folded: $dockFolded, placement: .floating)
            }
            if sheetHost != nil {
                // A task's sheet has no message box (item 4046): answers go into the chat. Its Stop stands where the box would.
                if stops, entries.isEmpty || dockFolded { TaskStopButton { stop() } }
            } else if entries.isEmpty || dockFolded {
                ChatComposerBar(
                    thread: thread, composer: composer, voice: voice, attachments: $attachments, quote: $quoted,
                    quoteAuthor: quoted.flatMap { quoteSide(of: $0, in: items[...]) }.map(quoteAuthor),
                    placeholder: model.startingChats[thread] != nil
                        ? String(localized: "Starting the chat…", comment: "Placeholder of the composer while a new chat waits for the Mac to name it")
                        // A run at work keeps the box's own words (item 2946): a message to it steers it.
                        : botChat.map { chat in
                            chat.team == nil
                                ? messagePlaceholder(chat.record.name, locale: locale)
                                : String(localized: "Message the team", comment: "Group chat: the placeholder of the new chat's box")
                        } ?? String(localized: "Message Dot", comment: "Placeholder of the composer"),
                    // A chat the daemon has not named yet takes no message (item 2025): the words wait in the field for
                    // the second or two it takes, then go.
                    named: model.startingChats[thread] == nil, stops: stops,
                    perform: perform, choice: currentModel, openSettings: { panel = .model },
                    suggestions: ComposerSuggestions(sections: { trigger in
                        pickerSections(trigger, commands: composerCommands(), catalog: catalog, limit: 8)
                    }),
                    cancelEdit: cancelEdit, disabled: chat?.freshness == .deleted || keepingMessage)
            }
        }
        .frame(maxWidth: proseWidth)
        .frame(maxWidth: .infinity)
        .padding(.horizontal, Space.s)
        .padding(.bottom, Space.xs)
    }

    private var drawsNoTaskCount: Bool { chat?.drawsTasks == true || sheetHost != nil }

    /// When the owner's newest message went out, while it has not started a run yet (item 1919): the stream and the pill
    /// move at once instead of waiting 10-15 s for the run's first event. `nil` once a run works, while the message only
    /// waits for the link or behind a held queue, and when it was refused (its bubble says why).
    private var startingSince: Date? {
        guard activeRun == nil, let newest = model.pending(in: thread).last else { return nil }
        switch newest.delivery {
        case .sending, .delivered, .queued: return Date(timeIntervalSince1970: newest.at)
        default: return nil
        }
    }

    /// Whether the chat works or is about to: the face in its header lives then.
    private var atWork: Bool {
        if startingSince != nil { return true }
        if stopping, activeRun != nil { return false }
        switch phase {
        case .working, .starting: return true
        default: return false
        }
    }

    // MARK: Doings

    /// Tells VoiceOver of an answer that finished or a card that waits (item 3903). While VoiceOver is off nothing is
    /// read: the words of a streamed answer come many times a second.
    private func sayNews() {
        guard voiceOver else {
            if !heard.isEmpty { heard = [:] }
            return
        }
        let ear: ChatEar = scenePhase != .active ? .away : talk.isOn ? .talking : .here
        let before: ChatHeard = heard[thread] ?? .opening
        let (next, news) = chatNews(before, picture: chatPicture(chat: chat, rows: built.items, asks: dockWithChoices), ear: ear)
        if next != before { heard[thread] = next }
        guard !news.isEmpty else { return }
        let actor: String = actorName
        AccessibilityNotification.Announcement(news.map { spokenWords($0, actor: actor) }.joined(separator: "\n")).post()
    }

    private func recoverDraft(_ key: String) {
        let (draft, files) = model.draftShelf?.recover(key) ?? (PhoneDraft(), [])
        loadedDraft = key
        composer.text = draft.words.isEmpty ? (model.fixtureDrafts[key] ?? "") : draft.words
        quoted = draft.quote
        attachments = files
    }

    /// An edit or retry cut off before its answer (item 3531): settle its note now the chat is open, and put the
    /// recovered words and files in the box (item 3539), as a restore does (item 3535). A queue edit in progress
    /// keeps the note for the next opening, so its own words cannot overwrite the recovered ones. The note ends
    /// only once the words and files are kept for good; otherwise it stays for the next recovery.
    private func recoverRewinds() async {
        // A task's sheet has no box to recover into (item 4046): the note waits.
        guard sheetHost == nil, composer.edit == nil else { return }
        if loadedDraft != thread { recoverDraft(thread) }
        let recovered = await model.recoverRewinds(thread: thread)
        // A queue edit that started while the notes were settled keeps them for the next opening, as one already
        // standing does: its words are in the box, and the recovered ones must not overwrite them.
        guard let first = recovered.first, composer.edit == nil, loadedDraft == thread else {
            for item in recovered { model.releaseRewind(run: item.run) }
            return
        }
        var leftOut: [String] = []
        for item in recovered {
            let (kept, left) = await recoveredToComposer(item.cut)
            leftOut += left
            if kept { model.endRewind(run: item.run) } else { model.releaseRewind(run: item.run) }
        }
        guard composer.edit == nil else { return }
        toast = ToastMessage(
            id: UUID(), text: rewoundWords(first.cut) + leftOutWords(leftOut), systemImage: "arrow.uturn.backward", actionTitle: nil)
    }

    /// The side questions of this chat that got no answer stand in its box again, or in what an open edit of a queued
    /// message puts back, are kept with its draft and are said (item 4176). A task's sheet has no box: they wait.
    private func takeUnanswered() {
        guard sheetHost == nil, model.unansweredAsides[thread] != nil else { return }
        // The kept draft first: loaded after, it would be written over the question.
        if loadedDraft != thread { recoverDraft(thread) }
        let unanswered: [UnansweredAside] = model.takeUnansweredAsides(of: thread)
        guard let newest = unanswered.last else { return }
        let words: ComposerWords = composerTaking(unanswered, box: composer.text, edit: composer.edit)
        composer.text = words.box
        composer.edit = words.edit
        model.keep(draft: words.draft, of: thread)
        toast = ToastMessage(
            id: UUID(), text: String(localized: "The side question could not be asked: \(newest.why)", comment: "Composer: /btw failed; the argument is why"),
            systemImage: "exclamationmark.triangle", actionTitle: nil)
    }

    private func keepExtras() {
        guard loadedDraft == thread else { return }
        if !model.keepExtras(quote: quoted, files: attachments, of: thread) {
            toast = ToastMessage(id: UUID(), text: messageStorageFailure(), systemImage: "exclamationmark.triangle", actionTitle: nil)
        }
    }

    /// Puts a message's words in the composer as the quote of the next message. One with no words of its own (a quote
    /// sent alone) leaves the quote that waits there.
    private func quoteMessage(_ words: String) {
        if let sheetHost {
            sheetHost.quote(words)
            return
        }
        guard let quote: String = quoteOf(words) else { return }
        quoted = quote
    }

    /// The name and the colour a quote of `side` wears in this chat.
    private func quoteAuthor(_ side: QuoteSide) -> QuoteAuthor {
        switch side {
        case .owner:
            return QuoteAuthor(name: String(localized: "You", comment: "Chat: over a quoted message the owner wrote"), colour: nil)
        case .dot:
            let bot: AgentRecord? = botChat?.record
            let id: String = bot?.id ?? dotAgentId
            return QuoteAuthor(
                name: bot?.name ?? String(localized: "Dot", comment: "The assistant's name in a chat's subtitle"),
                colour: botLook(id: id, look: lookOf(id, in: model.agents) ?? bot?.look).1)
        }
    }

    private func perform(_ action: ComposerAction) {
        switch action {
        case .stop:
            stop()
        case .confirmEdit:
            confirmEdit()
        case .send, .queue, .steer:
            let typed: String = composer.text.trimmingCharacters(in: .whitespacesAndNewlines)
            let files: [OutgoingAttachment] = attachments.compactMap(\.outgoing)
            guard !keepingMessage, files.count == attachments.count, !typed.isEmpty || !files.isEmpty else { return }
            if files.isEmpty, quoted == nil, let ask = approvedByWords(typed, entries: dockWithChoices, seen: seenAsks) {
                composer.text = ""
                askActions.decide(ask, true, "", false)
                return
            }
            // A command the composer does itself (PLAN §22) leaves the draft only once it is done or understood.
            switch composerCommand(typed) {
            case .stop:
                composer.text = ""
                stop()
                return
            case .model:
                composer.text = ""
                panel = .model
                return
            case .loopHow:
                toast = ToastMessage(id: UUID(), text: String(localized: "Ask again every so often: /loop 30m <message>", comment: "Composer command: what /loop does"), systemImage: "info.circle", actionTitle: nil)
                return
            case .aside(let question):
                guard let run = ownRuns.last else { break }
                composer.text = ""
                Task {
                    // A question with no answer waits in the model for the screen that shows this chat (`takeUnanswered`).
                    guard let answer = await model.aside(run: run.id, question: question, typed: typed, of: thread) else { return }
                    let answered: SideAnswer = SideAnswer(question: question, answer: answer)
                    aside = answered
                    openedAside = answered
                }
                return
            case .loop(let every, let text):
                guard let run = ownRuns.last else { break }
                // The draft and its files stay in the composer until the first send is kept (item 3075): a loop that is
                // not made, or a first send the outbox could not keep, leaves them where they are, whatever came in
                // meanwhile. A loop that was made is remembered by the model, which outlives this screen, so that the retry
                // sends and does not make a second one; it is forgotten once the composer no longer holds the command.
                let made: AppModel.MadeLoop = AppModel.MadeLoop(run: run.id, typed: typed)
                let sentFiles: [ComposerAttachment] = attachments
                let sentWords = composer.text
                keepingMessage = true
                Task {
                    defer { keepingMessage = false }
                    if model.madeLoop(in: thread) != made {
                        if let problem = await model.loop(run: run.id, every: every, text: text) {
                            toast = ToastMessage(id: UUID(), text: String(localized: "The loop was not made: \(problem)", comment: "Composer: /loop failed; the argument is why"), systemImage: "exclamationmark.triangle", actionTitle: nil)
                            return
                        }
                        // Only remember the loop if the composer still holds this command.
                        if composer.text.trimmingCharacters(in: .whitespacesAndNewlines) == typed { model.rememberLoop(made, in: thread) }
                    }
                    guard let key = await model.send(text, thread: thread, steerInto: nil, files: files, picks: .none) else {
                        toast = ToastMessage(id: UUID(), text: messageStorageFailure(), systemImage: "exclamationmark.triangle", actionTitle: nil)
                        return
                    }
                    aside = nil
                    model.forgetLoop(in: thread)
                    model.keepSentFiles(key, sentFiles)
                    // Only what was sent goes: words typed since, and files attached since, are the owner's still.
                    model.sentDraft(sentWords, quote: nil, files: sentFiles, in: thread)
                    guard loadedDraft == thread else { return }
                    if composer.text == sentWords { composer.text = "" }
                    let gone: Set<UUID> = Set(sentFiles.map(\.id))
                    attachments.removeAll { gone.contains($0.id) }
                }
                return
            case .message:
                break
            }
            let (words, typedPicks): (String, MessagePicks) = messagePicks(typed, catalog: catalog)
            let choices: ChatChoices = chatChoices
            // A chat writes no plan (the web hides plan first for it); the choice for one message is the armed one, else a
            // word of the message's (item 259), when the model offers it.
            let picks: MessagePicks = MessagePicks(
                skills: typedPicks.skills, accounts: typedPicks.accounts, planFirst: choices.mode != "chat" && (typedPicks.planFirst || planFirst),
                once: messageOnce(armed: once, typed: words, efforts: chosenEfforts(choices)))
            // The Send steers the run at work (item 2946), as the web's does; with none at work it is a message of its own.
            let run: String? = composerSteers(action, runActive: activeRun != nil && !stopping) ? activeRun?.id : nil
            let sentQuote = quoted
            let sentFiles = attachments
            let sentWords = composer.text
            keepingMessage = true
            Task {
                defer { keepingMessage = false }
                let text: String = quotedWords(words.isEmpty && !files.isEmpty ? attachmentMessage() : words, quote: sentQuote)
                guard let key = await model.send(text, thread: thread, steerInto: run, files: files, picks: picks) else {
                    toast = ToastMessage(id: UUID(), text: messageStorageFailure(), systemImage: "exclamationmark.triangle", actionTitle: nil)
                    return
                }
                aside = nil
                model.keepSentFiles(key, sentFiles)
                // A steer carries no picks, so plan first and the choice for one message wait for a subsequent message.
                if run == nil {
                    planFirst = false
                    once = nil
                }
                model.sentDraft(sentWords, quote: sentQuote, files: sentFiles, in: thread)
                guard loadedDraft == thread else { return }
                if composer.text == sentWords { composer.text = "" }
                if quoted == sentQuote { quoted = nil }
                let ids = Set(sentFiles.map(\.id))
                attachments.removeAll { ids.contains($0.id) }
                UIImpactFeedbackGenerator(style: .light).impactOccurred()
            }
        }
    }

    /// What the pickers offer (PLAN §22): the daemon's skills, agents, teams and accounts, every other chat by its title
    /// with whose it is (item 2755), this chat's changed files.
    private var catalog: ComposerCatalog {
        ComposerCatalog(
            skills: skillItems(model.palette?.skills ?? []),
            prompts: mcpStarterItems(model.palette?.prompts ?? []),
            agents: botPickerItems(model.agents),
            teams: groupPickerItems(model.teams),
            chats: chatPickerItems(
                model.mentionChats, bots: Dictionary(model.agents.map { ($0.record.id, $0.record.name) }, uniquingKeysWith: { first, _ in first }),
                groups: Dictionary(model.teams.map { ($0.record.id, $0.record.name) }, uniquingKeysWith: { first, _ in first }), current: thread,
                when: { rowTime($0, now: .now) }),
            accounts: accountItems(model.palette?.accounts ?? []),
            files: (changedFiles?.files ?? []).map { PickerItem(kind: .file, token: "#" + $0.path, name: $0.path, detail: "+\($0.added) −\($0.removed)") })
    }

    /// Stops the run at work; while the chat has tasks, every task of it (the owner's decision, item 2013), though none of
    /// the chat's own runs works. In a task's sheet, that task alone (item 4046).
    private func stop() {
        if sheetHost == nil, let tasks = view?.tasks, hasTasks(tasks) {
            stopping = activeRun != nil
            stoppedTasks = Set(tasksAtWork)
            model.perform(.stopChat(thread: tasks.chatId))
            return
        }
        guard let run = activeRun else { return }
        stopping = true
        model.perform(.stop(run: run.id, thread: thread))
    }

    /// Offers Stop again for what the Mac definitely did not stop (item 4199).
    private func offerStopAgain(after refused: [RefusedDoing]) {
        let run: String? = activeRun?.id
        let back: Set<String> = stopsRefused(of: stoppedTasks.union(stopping ? [run].compactMap { $0 } : []), by: refused)
        if let run, back.contains(run) { stopping = false }
        stoppedTasks.subtract(back)
        stoppedHelpers.subtract(stopsRefused(of: stoppedHelpers, by: refused))
    }

    /// Opens the thread of a task, or of a helper from its row: nothing for this screen's own, back for the chat that
    /// pushed it, else pushed.
    private func openTask(_ task: String) {
        panel = nil
        if task == thread { return }
        if task == pushedFrom {
            dismiss()
            return
        }
        openedTask = task
    }

    /// The reactions a held answer offers (item 2449): those on it and a press's, where the daemon takes one on it.
    private func focusReactions(of answer: String) -> FocusReactions? {
        guard let target = target(of: answer) else { return nil }
        return FocusReactions(
            on: reactionsOn(target),
            toggle: { reaction in react(reaction, target: target) })
    }

    /// Opens a sibling chat of this one in place (the chat New chat from here made, or the one this chat was started from,
    /// item 2864), as a chat of the bot's is chosen from its Chats: on the owner's screen in place, from a pushed
    /// task or a helper's sheet back to that screen first (item 3596); where this chat has no such switch it says
    /// `elsewhere`, when there is a line to say.
    private func openChat(_ other: String, elsewhere: String?) {
        if let chatSwitch, chatsPlace != .elsewhere {
            chatSwitch.move(.choose(other))
        } else if let elsewhere {
            toast = ToastMessage(id: UUID(), text: elsewhere, systemImage: "checkmark", actionTitle: nil)
        }
    }

    private func target(of answer: String) -> (run: String, message: String)? { chat.flatMap { reactionTarget(of: answer, in: $0) } }

    private func reactionsOn(_ target: (run: String, message: String)) -> Set<String> {
        DotEngine.reactionsOn(view?.reactions ?? [], run: target.run, message: target.message, outbox: model.outbox)
    }

    private func react(_ reaction: ReactionKind, target: (run: String, message: String)) {
        let on: Bool = !reactionsOn(target).contains(reaction.rawValue)
        model.perform(.react(run: target.run, thread: thread, message: target.message, reaction: reaction.rawValue, on: on))
        if on {
            toast = ToastMessage(id: UUID(), text: reaction.meaning, systemImage: "checkmark", actionTitle: nil)
        }
    }

    /// Words a message action hands back (a shown post's draft, a rewind): after the newer draft,
    /// never over it (plan §13 B3). Whether the words were kept in the chat's draft for good: while a queue edit
    /// stands in the composer's place they are only in the hidden text, which the edit's end overwrites, so a
    /// rewind's note must stay (item 3531).
    @discardableResult
    private func wordsToComposer(_ words: String) -> Bool {
        if let sheetHost {
            sheetHost.say(words)
            return false
        }
        composer.text = composer.text.isEmpty ? words : composer.text + "\n" + words
        // Kept at once also while an ask stands in the composer's place, where the composer that keeps its words is not drawn.
        guard composer.edit == nil else { return false }
        return model.keep(draft: composer.text, of: thread)
    }

    /// A recovered rewind's words in the composer (items 3531, 3539): ahead of what the box already holds and not
    /// twice when it already holds them, so a recovery that runs again after the words were put back but before
    /// the note was let go changes nothing. Whether they were kept in the chat's draft for good.
    private func recoveredWordsToComposer(_ words: String) -> Bool {
        composer.text = joinedRewindWords(held: composer.text, cut: words)
        guard composer.edit == nil else { return false }
        return model.keep(draft: composer.text, of: thread)
    }

    /// A rewound message back in the composer (Edit from here, a Retry that could not send, item 3535; a recovery
    /// when the chat opens, item 3539): its words at once, its files fetched from the Mac and joining when they
    /// arrive, kept with the draft as any pick is. `kept` is whether the words and files are in for good: only
    /// then may the caller end the rewind's note (item 3531), and otherwise it releases the note for recovery —
    /// while a queue edit stands in the composer's place the files still join and are kept, and recovery brings
    /// the words once the edit ends. A recovery fetches only the files not already in the box, so one that runs
    /// again does not put a file back twice. `leftOut` names the files that could not come back, for the toast.
    /// Returns only once every file is in or left out.
    private func toComposer(_ cut: RewindView) async -> (kept: Bool, leftOut: [String]) {
        await filesToComposer(cut.files, wordsKept: wordsToComposer(cut.text))
    }

    /// A recovered rewind back in the composer when the chat opens (item 3539): as ``toComposer(_:)``, with its words
    /// joined ahead of the box's (``recoveredWordsToComposer(_:)``) and only the files not already in the box.
    private func recoveredToComposer(_ cut: RewindView) async -> (kept: Bool, leftOut: [String]) {
        let wordsKept: Bool = recoveredWordsToComposer(cut.text)
        return await filesToComposer(rewindFilesNotInBox(cut.files, box: attachments), wordsKept: wordsKept)
    }

    /// A rewound message's `files` fetched from the Mac into the composer, kept with the draft as any pick is.
    /// `wordsKept` is whether its words are already kept for good; `kept` is whether words and files both are.
    private func filesToComposer(_ files: [AttachedFile], wordsKept: Bool) async -> (kept: Bool, leftOut: [String]) {
        let room: Int = OutgoingAttachment.maximumCount - attachments.count
        let (picks, left) = await model.rewoundPicks(files, room: room)
        var filesKept: Bool = true
        // The owner may have attached a file while the fetches ran: what no longer fits is left out and named too.
        let fits: Int = max(0, OutgoingAttachment.maximumCount - attachments.count)
        let kept: [ComposerAttachment] = Array(picks.prefix(fits))
        let overflow: [String] = picks.dropFirst(fits).map(\.name)
        if !kept.isEmpty {
            attachments += kept
            // Kept now, not only when the change is drawn: `kept` must already mean the files are in for good.
            filesKept = model.keepExtras(quote: quoted, files: attachments, of: thread)
        }
        // The fetch took time: a chat deleted meanwhile kept nothing for good, whatever was kept before it.
        let inForGood: Bool = wordsKept && filesKept && model.list.deleted[thread] == nil
        return (kept: inForGood, leftOut: left.map(\.name) + overflow)
    }

    /// Change the visible composer only after the destination has kept the entire refused message.
    private func restoreToComposer(words: String, files: [ComposerAttachment]) -> DraftKeep {
        if let sheetHost { return sheetHost.takeBack(words, files) }
        guard loadedDraft == thread else { return .notKept }
        let next = composerTaking(refused: words, box: composer.text, edit: composer.edit)
        let allFiles = attachments + files
        let kept: DraftKeep = model.keepTakenBack(words: next.draft, quote: quoted, files: allFiles, of: thread)
        guard kept == .kept else { return kept }
        composer.text = next.box
        composer.edit = next.edit
        attachments = allFiles
        return .kept
    }

    // MARK: The queue's edit (§20)

    func beginEdit(_ message: QueuedMessageView) {
        composer.edit = ComposerWords(box: composer.text, edit: composer.edit).beginningEdit(of: message)
        panel = nil
    }

    private func cancelEdit() {
        guard let edit = composer.edit else { return }
        composer.text = edit.liveDraft
        composer.edit = nil
        Task { await recoverRewinds() }
    }

    private func confirmEdit() {
        guard let edit = composer.edit, let view else { return }
        switch confirm(edit, queue: view.queue) {
        case .save(let message, let text):
            model.perform(.editQueued(thread: thread, message: message, text: text, attachments: nil))
            composer.text = edit.liveDraft
        case .unchanged, .empty:
            composer.text = edit.liveDraft
        case .gone(let text):
            composer.text = text
            toast = ToastMessage(
                id: UUID(), text: String(localized: "That message already started; your words stay here", comment: "Toast: a queued message being edited left the queue"),
                systemImage: "info.circle", actionTitle: nil)
        }
        composer.edit = nil
        Task { await recoverRewinds() }
    }

    // MARK: The model chip

    /// What the chip shows: the chat's choices as the sheet reads them (a model left out is the daemon's main, a level
    /// left out is the model's default), so the chip and the sheet never differ.
    private var currentModel: ModelChoice? {
        let choices: ChatChoices = chatChoices
        guard let ref = effectiveModel(choices, defaultRef: model.chatDefaults?.model) else { return nil }
        return ModelChoice(
            ref: ref, label: model.modelLabel(ref), mode: ChatModeChoice.of(choices), effort: choices.effort, once: once, fast: choices.speed == "fast")
    }

    /// The reasoning levels of the model the next follow-up runs on (`[]` until the models are read).
    private func chosenEfforts(_ choices: ChatChoices) -> [String] {
        let ref: String? = effectiveModel(choices, defaultRef: model.chatDefaults?.model)
        return model.models.flatMap(\.models).first { $0.ref == ref }?.efforts ?? []
    }

    /// The chat's choices as its next follow-up starts with them (`followUpChoices`).
    private var chatChoices: ChatChoices {
        followUpChoices(kept: view?.newest?.choices, runs: view?.runs ?? [], helperRunIds: view?.helpers.map(\.runId) ?? [])
    }

    private func keep(_ settings: ChatSettingsDraft) {
        if settings.choices != chatChoices { model.perform(.choices(thread: thread, choices: settings.choices)) }
        planFirst = settings.planFirst
        once = settings.once
        panel = nil
    }

    // MARK: Header

    /// A bot's header in a bot's chat, the plain chat's otherwise.
    @ToolbarContentBuilder private func chrome(
        _ work: ActiveWork?, hero: Bool, placement: ChatPillPlacement
    ) -> some ToolbarContent {
        if let botChat { botHeader(botChat, work: work, hero: hero, placement: placement) }
        else { taskHeader(placement) }
    }

    private func botHeader(
        _ chat: BotChat, work: ActiveWork?, hero: Bool, placement: ChatPillPlacement
    ) -> BotHeader {
        BotHeader(
            chat: chat.with(openChats: { panel = .chats }), alive: atWork, find: { startFinding() }, panels: headerPanels, call: call,
            sendResult: sendResult, mascot: mascotHead(work, hero: hero), atWork: mascotAtWork(work),
            stopTask: stops ? { stop() } : nil, pillPlacement: placement)
    }

    private func taskHeader(_ placement: ChatPillPlacement) -> TaskHeader {
        let who: String = view?.thread.agentId ?? dotAgentId
        return TaskHeader(
            title: title, line: subtitle, faceId: who, look: model.look(of: who), alive: atWork,
            find: { startFinding() }, panels: headerPanels, call: call, sendResult: sendResult,
            stopTask: stops ? { stop() } : nil, pillPlacement: placement)
    }

    /// The sheets the ⋯ menu opens, the same in every kind of chat (item 3909).
    private var headerPanels: HeaderPanels {
        HeaderPanels(
            plan: newestPlan.map { PlanProgress(steps: $0.steps, runState: $0.state) },
            helpersAtWork: helpersAtWork(helpers, stopsAsked: stoppedHelpers).count,
            openPlan: { panel = .plan }, openHelpers: { panel = .agents }, openGallery: { panel = .gallery }, openFiles: { panel = .inspector },
            around: AroundChat(
                chats: chatsAttention, wearsDot: chatsMarked || (!drawsNoTaskCount && tasksMarkMenu(view?.tasks, open: thread)),
                queued: shownQueue(in: view, leaving: [], outbox: model.outbox).count,
                // A chat that draws its tasks, and a task's own sheet, list no tasks: there is nothing to go to.
                tasks: drawsNoTaskCount ? 0 : capsuleTaskCount(view?.tasks),
                openChats: { panel = .chats }, openQueue: { panel = .queue }, openTasks: { panel = .tasks },
                watchLive: offersLive ? { watchesLive = true } : nil))
    }

    private func startFinding() {
        findIndex = 0
        finding = ""
    }

    /// The chat's title, from its own picture, else from the list, else from its first words.
    private var title: String {
        view?.thread.title ?? model.list.rows.first { $0.summary.id == thread }?.summary.title ?? model.firstWords(of: thread) ?? model.startingChats[thread] ?? ""
    }

    /// Call <name> beside the ⋯ menu (items 2744 and 3802): Talk in this chat, once the Mac has named it (a new chat has
    /// no ticket). Not in a task's sheet, where nothing is said to the task (item 4046).
    private var call: (() -> Void)? {
        guard model.startingChats[thread] == nil, sheetHost == nil else { return nil }
        let thread: String = thread
        return {
            talk.call(thread: thread, api: model.engine?.api) { words, files in
                await model.say(words, thread: thread, steerInto: activeRun?.id, files: files) != nil
            }
        }
    }

    /// **Send to the chat** in the ⋯ menu of a task (a lane, item 2759): its newest result goes to the chat it is a task
    /// of, once; the toast says where it went, or that it had gone before.
    private var sendResult: (() -> Void)? {
        guard view?.thread.laneOf != nil else { return nil }
        let thread: String = thread
        return {
            Task { toast = await model.sendTaskResult(of: thread) }
        }
    }

    /// Who the call screen shows: the chat's bot, a group chat's team, Dot in a plain chat.
    private var callPeer: CallPeer {
        if let botChat {
            if let team = botChat.team {
                return CallPeer(name: team.record.name, botId: botChat.record.id, look: botChat.record.look, team: team.members ?? [])
            }
            return CallPeer(name: botChat.record.name, botId: botChat.record.id, look: botChat.record.look, team: [])
        }
        return CallPeer(name: String(localized: "Dot", comment: "The assistant's name in a chat's subtitle"), botId: dotAgentId, look: nil, team: [])
    }

    /// Whether the subtitle says the link: only a refused key or an old Dot, which no wait mends. Offline and an
    /// unreachable Mac are told over the composer once they last; syncing and reconnecting show nowhere (the owner's report of
    /// 2026-11-27).
    private var subtitleSaysTheLink: Bool {
        switch model.transport {
        case .keyRefused, .daemonTooOld, .notYourDot: true
        case .offline, .reconnecting, .connecting, .up: false
        }
    }

    /// Who works in this chat: its bot, or Dot.
    private var workerName: String {
        let bot: String? = view?.thread.agentId.flatMap { id in model.agents.first { $0.record.id == id }?.record.name }
        return bot ?? String(localized: "Dot", comment: "The assistant's name in a chat's subtitle")
    }

    /// Who the chat's cards and VoiceOver say answers or asks.
    private var actorName: String { botChat?.record.name ?? workerName }

    private var subtitle: String {
        if subtitleSaysTheLink, let chat, let line = freshnessLine(
            freshness: chat.freshness, transport: model.transport, savedAt: model.savedAt[thread], workingAt: model.workingAt[thread], now: .now)
        {
            return line
        }
        if stopping, activeRun != nil { return String(localized: "Stopping…", comment: "Helper state: the owner pressed Stop and it has not ended yet") }
        switch phase {
        // That the chat waits on the owner stands in it, on the ask itself (items 3586 and 4236): the title keeps the bot and
        // the Mac.
        case .working: return ChatStatus.working.word
        case .starting: return ChatStatus.starting.word
        case .failed: return ChatStatus.failed.word
        default:
            return [workerName, model.macName].compactMap { $0 }.joined(separator: " · ")
        }
    }

    /// The plan of the chat's newest run. Zen hides plan rows in the transcript, not the existing ⋯ disclosure.
    /// No plan means no count or stage; what was last known to be working need not still be at work.
    private var newestPlan: (steps: [PlanStep], state: PlanRunState)? {
        guard let run = ownRuns.last,
              let steps = plan(of: run.id, in: mode == .zen ? transcript(in: .showAll) : built.items),
              !steps.isEmpty else { return nil }
        return (steps, PlanRunState(status: run.status, reason: run.endReason, live: chat?.isWhole == true,
                                    finished: chat?.runs[run.id]?.finishedEvent, parentRunId: run.parentRunId))
    }

    /// What Chats counts (items 2722 and 3596): how many of the owner's other chats work, wait on the owner
    /// or are unread, by the one rule (`chatsEntryCount`) from the owner, a bot or a group; `nil` away from the owner's
    /// screen and its pushed task and helper chats, or while the owner has no other chat to go to.
    private var chatsAttention: Int? {
        guard let chatSwitch, let owner = chatSwitch.owner(in: model) else { return nil }
        return chatsEntryCount(
            place: chatsPlace, ownerChats: owner.chats, open: chatSwitch.open, group: owner.group, muted: owner.muted)
    }

    /// Whether another of the owner's chats waits on them or ended unseen: the ⋯ that leads there wears a dot. One that
    /// only works does not: most of the day one does.
    private var chatsMarked: Bool {
        guard let chatSwitch, let owner = chatSwitch.owner(in: model) else { return false }
        return chatsEntryMarked(
            place: chatsPlace, ownerChats: owner.chats, open: chatSwitch.open, group: owner.group, muted: owner.muted)
    }

    /// Where this chat stands to the owner's screen its `chatSwitch` names (item 3596): only there, on a task pushed
    /// over it and in a helper's sheet over it does the switch choose a chat; any other chat that inherits it leaves it be.
    private var chatsPlace: ChatsEntryPlace {
        chatsEntryPlace(open: chatSwitch?.open, thread: thread, pushedFrom: pushedFrom, helperCurrent: helperChat)
    }

    @ViewBuilder private func sheet(_ panel: ChatPanel) -> some View {
        switch panel {
        case .gallery:
            ChatGallery(thread: thread, close: { self.panel = nil }, show: { item in
                self.panel = nil
                galleryFocus = item
            })
        case .plan:
            // The plan as its run left it: a step in progress when the run failed or was stopped says so.
            let seen = newestPlan
            PlanSheet(steps: seen?.steps ?? [], runState: seen?.state ?? .unknown)
                .fittedInspectorSheet(title: String(localized: "Plan", comment: "Inspector section: the run's plan"), close: { self.panel = nil })
        case .agents:
            LiveAgentsSheet(thread: thread, stopping: $stoppedHelpers, close: { self.panel = nil })
        case .tasks:
            TasksSheet(thread: thread, open: { openTask($0) }, close: { self.panel = nil })
        case .taskResult:
            if let resultTask {
                TaskChatSheet(thread: resultTask, host: taskSheetHost, close: { self.panel = nil })
            }
        case .chats:
            if let chatSwitch, chatsPlace != .elsewhere {
                BotChatsSheet(chatSwitch: chatSwitch, close: { self.panel = nil })
            }
        case .queue:
            QueueSheet(thread: thread, edit: sheetHost == nil ? { beginEdit($0) } : nil, close: { self.panel = nil })
        case .inspector, .files, .screen:
            RunInspector(thread: thread, close: { self.panel = nil })
        case .model:
            ChatSettingsSheet(
                initial: ChatSettingsDraft(choices: chatChoices, planFirst: planFirst, once: once), providers: model.models, defaults: model.chatDefaults,
                standing: nil, problem: model.modelsProblem, retry: { Task { await model.loadModels() } },
                confirm: { keep($0) }, cancel: { self.panel = nil })
                .task { await model.refreshModels() }
        }
    }

    /// What a task's sheet over this chat hands it (item 4046): words for a box close the sheet and stand in this chat's.
    private var taskSheetHost: TaskSheetHost {
        TaskSheetHost(
            chat: thread,
            say: { words in
                panel = nil
                wordsToComposer(words)
            },
            takeBack: { words, files in
                let kept: DraftKeep = restoreToComposer(words: words, files: files)
                if kept == .kept { panel = nil }
                return kept
            },
            quote: { words in
                panel = nil
                quoteMessage(words)
            })
    }

    private func isRejected(_ delivery: Delivery) -> Bool {
        if case .rejected = delivery { return true }
        return false
    }

    private var proseWidth: CGFloat? {
        guard sizeClass == .regular else { return nil }
        // The column is as wide as the cap's characters in the font the chat is drawn in (item 2838): the Chat text face and
        // size, counted from the app's text size as `textArea(.chat)` counts them, not the outer size in the system face.
        return ProseColumn.chatWidth(
            charactersPerLine: ReadingWidth.current(readingWidthRaw).charactersPerLine, base: appTextSize ?? dynamicTypeSize,
            steps: chatTextSteps, face: TextFace(rawValue: chatTextFaceRaw) ?? .system)
    }
}

/// A secret card's value that was to be kept and was not (item 4079), and the Mac's word for why.
struct KeyNotKept: Equatable {
    let id: UUID
    let reason: String
}

/// The chat's line for a secret card whose value was to be kept and was not (item 4079).
func keyNotKeptToast(_ reason: String) -> ToastMessage {
    let words: String = switch reason {
    case "too_short":
        String(localized: "Too short to keep safely. Dot has it for this chat for 24 hours.", comment: "Toast: a secret card's value was to be kept for later and is short enough to be guessed")
    case "taken":
        String(localized: "A key with this name is saved already, and stays. Dot has the new one for this chat for 24 hours.", comment: "Toast: a secret card's value was to be kept, but a key of its name was saved meanwhile")
    case "vault":
        String(localized: "Your saved logins for this site were left as they are. Dot has the new one for this chat for 24 hours.", comment: "Toast: a website's login typed on a card was to be kept, but saved logins of the site stood in its way")
    default:
        String(localized: "Could not keep it. Dot has it for this chat for 24 hours.", comment: "Toast: a secret card's value was to be kept for later and was not")
    }
    return ToastMessage(id: UUID(), text: words, systemImage: "exclamationmark.triangle", actionTitle: nil)
}

/// A transcript as the stream draws it, at its top and inside each folded run: no plan (a line of the ⋯ menu,
/// item 3999), and nothing that an ask says itself (item 4269, the owner's report): the line of an ask that still waits,
/// which the box over the composer holds, and the end of a run that waits on the owner and names no need; nor the line
/// of a step the owner allowed (item 4370), which their tap has told them: a refusal and an answer keep theirs. A question
/// of one answer asked while the run works has its card in the stream. The helpers are rows of the stream again (item 1909). Pure.
func streamItems(_ items: [TranscriptItem]) -> [TranscriptItem] {
    items.compactMap { item in
        switch item {
        case .plan: return nil
        case .decision(let anchor) where anchor.choices.isEmpty && anchor.cardState == .open: return nil
        case .decision(let anchor) where ownerAllowedStep(anchor): return nil
        case .ended(_, waitingEnd, let needs) where needs.isEmpty: return nil
        case .work(let fold):
            return .work(WorkFold(id: fold.id, seconds: fold.seconds, tally: fold.tally, items: streamItems(fold.items), startsOpen: fold.startsOpen, versions: fold.versions))
        default: return item
        }
    }
}

/// Whether `anchor` is a step the owner allowed on its card, on this phone or elsewhere (item 4370). A question, a
/// hand-off, a human check and a secret say something else when they end, and what the reviewer approved has its own
/// switch (item 3541). Pure.
func ownerAllowedStep(_ anchor: AskAnchor) -> Bool {
    guard anchor.status == "approved", !["question", "handoff", "secret", humanCheckSeverity].contains(anchor.severity) else { return false }
    return anchor.decider == .thisPhone || anchor.decider == .elsewhere
}

/// The plan a run keeps, from the transcript, a folded run's included; `nil` when it keeps none. Pure.
func plan(of run: String, in items: [TranscriptItem]) -> [PlanStep]? {
    for item in items.reversed() {
        switch item {
        case .plan(let id, let steps) where id == "plan:\(run)": return steps
        case .work(let fold):
            if let steps = plan(of: run, in: fold.items) { return steps }
        default: continue
        }
    }
    return nil
}

/// The jump button's debounce follows the transcript without redrawing the chat. The scroll may leave its end,
/// wait long enough to show the button, then return to the end; only the floating control needs these changes.
private struct ScrollJumpFollow<Content: View>: View {
    @Binding var pinned: Bool
    /// Held still at its end (item 4375), the chat has nowhere to jump to.
    @Binding var atEnd: Bool
    @ViewBuilder let content: (Bool) -> Content
    @State private var showsJump: Bool = false

    var body: some View {
        content(showsJump)
            .task(id: pinned || atEnd) {
                if pinned || atEnd {
                    showsJump = false
                    return
                }
                do { try await Task.sleep(for: .milliseconds(350)) } catch { return }
                showsJump = !pinned && !atEnd
            }
    }
}

/// Hands the rows what they read of the chat: its hold (item 4375), which knows the run at work, that run, and the
/// helpers that stand under the chat (item 4407).
private struct TellsRows: ViewModifier {
    let hold: TranscriptHold
    let working: String?
    let helpersUnderChat: Set<String>

    func body(content: Content) -> some View {
        content.environment(\.transcriptHold, hold)
            .environment(\.waitingRun, working)
            .environment(\.helpersUnderChat, helpersUnderChat)
            .onChange(of: working, initial: true) { _, run in hold.working = run }
    }
}

/// Says when the end of an open chat goes out of the owner's sight (scrolled up, or under a sheet or the call screen) and
/// when it is there, as the chat opens too and as a screen pushed over it goes. That the chat left the screen its own
/// `onDisappear` says. It reads `pinned` itself, so that a change of it does not draw the chat again.
struct EndInSight: ViewModifier {
    @Binding var pinned: Bool
    let isCovered: Bool
    let left: () -> Void
    let cameBack: () -> Void
    @State private var isOnScreen: Bool = false

    func body(content: Content) -> some View {
        content
            .onAppear {
                isOnScreen = true
                tell(pinned && !isCovered)
            }
            .onDisappear { isOnScreen = false }
            .onChange(of: pinned && !isCovered) { _, inSight in
                if isOnScreen { tell(inSight) }
            }
    }

    private func tell(_ inSight: Bool) {
        if inSight { cameBack() } else { left() }
    }
}

/// The follow of `EndHold`: a move of the transcript's height the hold is armed for restarts a short wait, and once the
/// height stood still for it, one pass scrolls to the end if the end is away. A bottom inset that grew while the chat
/// follows scrolls to the end at once (`keepsEndOverGrownInset`). Its state is its own (ios.yml run 48135454002): kept in the
/// chat screen, each move of the height changed the screen's state and drew the whole screen again, whose rows were
/// measured again, which moved the height again; on iOS 26 the big chat's first open drew the screen 119 to 134 times
/// in one hold of the main thread of 3.7 to 12.6 s and made 914 to 1013 row views, against 90 to 106 for the next opens.
/// Here a move draws this modifier alone, never the rows. The follow's facts are the screen's, read when a move or a pass
/// comes (a binding read there is the value now, and draws nothing when it changes). A new chat starts with a new hold.
private struct EndHoldFollow: ViewModifier {
    let end: ChatEnd
    /// Counts the waiting line's detail openings (item 3569): each one scrolls the grown row into view.
    let reveal: Int
    /// Counts the taps of the way down (item 4038): from far up its scroll can end short of the end.
    let jumps: Int
    @Binding var pinned: Bool
    @Binding var ownerScrolls: Bool
    @Binding var atEnd: Bool
    @State private var hold: EndHold = EndHold()
    @State private var settleTick: Int = 0
    /// Counts the times the keyboard went.
    @State private var keyboardTick: Int = 0

    static let endID: String = "chat.transcript.end"

    func body(content: Content) -> some View {
        // Target the end mark, the last layout point of both stacks. The rows just above it are never lazy (item 4038),
        // so they are drawn there even while the lazy stack's height is an estimate. Use the reader, which has no state
        // to write: the follow's scroll draws neither the rows nor the screen.
        ScrollViewReader { reader in
            follow(content, reader: reader)
        }
    }

    private func showEnd(_ reader: ScrollViewProxy) async {
        // One cancellable sequence for an open or a new end. Late rows get a few passes to measure; touching the
        // transcript stops them, and a new end cancels the old sequence (item 1932).
        for pause in [0, 60, 150, 300] {
            do { try await Task.sleep(for: .milliseconds(pause)) } catch { return }
            guard !Task.isCancelled, pinned, !ownerScrolls else { return }
            reader.scrollTo(Self.endID, anchor: .bottom)
        }
    }

    /// The way down was tapped (item 4038). Its animated scroll aims at an end the lazy rows above only estimated, and
    /// from far up it stopped in the middle of the chat with the button gone. Once it had its time, a pass goes the rest
    /// of the way if the end is still away.
    private func finishJump(_ reader: ScrollViewProxy) async {
        for pause in [500, 200, 300] {
            do { try await Task.sleep(for: .milliseconds(pause)) } catch { return }
            guard pinned, !ownerScrolls else { return }
            if !atEnd { reader.scrollTo(Self.endID, anchor: .bottom) }
        }
    }

    /// The waiting line's detail opened (item 3569): its row grows under the stream's end, over the 380 ms disclosure,
    /// so the end is aligned again as it grows. It scrolls to the same 1 pt end mark the follow uses, with the
    /// stream's own bottom inset, so the opened box ends above what floats over the composer. It does not
    /// require the follow to have been pinned before the tap: the chat screen pins it as the box opens. A finger on
    /// the transcript skips a pass, as the follow waits for it, and a reader who scrolled away since ends the passes
    /// (item 4147).
    private func showDetailEnd(_ reader: ScrollViewProxy) async {
        for pause in [0, 80, 200, 380, 520] {
            do { try await Task.sleep(for: .milliseconds(pause)) } catch { return }
            guard !Task.isCancelled else { return }
            // A pass with a finger on the transcript is skipped, not the whole reveal: the tap's own touch can still be
            // ending its scroll phase when the first pass comes.
            if ownerScrolls { continue }
            // Their move away unpinned the follow (`followsAfterScroll`): they stay where they read.
            guard pinned else { return }
            reader.scrollTo(Self.endID, anchor: .bottom)
        }
    }

    private func follow(_ content: Content, reader: ScrollViewProxy) -> some View {
        content
            // While the chat follows, its end stays put as the content's height changes (item 4129). The height of the
            // lazy rows above is an estimate that moved from 14,317 to 35,028 pt seconds after a long chat opened, and the
            // offset stayed, so the chat stood 20,000 pt short of its end. Not under the owner's finger, nor while they read
            // higher up. The leading edge, as a scroll view inside a row takes the anchor too.
            .defaultScrollAnchor(pinned && !ownerScrolls ? .bottomLeading : nil, for: .sizeChanges)
            .onScrollGeometryChange(for: HeightFacts.self) { geometry in
                HeightFacts(
                    height: Int(geometry.contentSize.height.rounded()), inset: Int(geometry.contentInsets.bottom.rounded()),
                    atEnd: isAtEnd(distanceFromEnd: geometry.distanceFromEnd))
            } action: { before, now in
                if now.atEnd, hold.reaching { hold.reached() }
                if keepsEndOverGrownInset(before: before, now: now, pinned: pinned, ownerScrolls: ownerScrolls) {
                    if hold.armed || hold.reaching { hold.letGo() }
                    reader.scrollTo(Self.endID, anchor: .bottom)
                    return
                }
                guard now.height != before.height else { return }
                if hold.moved(endWasInSight: before.atEnd, pinned: pinned, ownerScrolls: ownerScrolls) { settleTick += 1 }
            }
            .task(id: settleTick) {
                guard settleTick > 0 else { return }
                do { try await Task.sleep(for: .milliseconds(120)) } catch { return }
                if hold.take(pinned: pinned, ownerScrolls: ownerScrolls, atEnd: atEnd) {
                    reader.scrollTo(Self.endID, anchor: .bottom)
                }
            }
            // The keyboard over a tall ask leaves the transcript no height, and once it goes a chat that follows its end
            // stood a screen above it (item 3938). Its scroll tells of no smaller inset then, so the keyboard says it.
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardDidHideNotification)) { _ in keyboardTick += 1 }
            .task(id: keyboardTick) {
                if keyboardTick > 0 { await showEnd(reader) }
            }
            .task(id: end) { await showEnd(reader) }
            .task(id: reveal) {
                guard reveal > 0 else { return }
                await showDetailEnd(reader)
            }
            .task(id: jumps) {
                if jumps > 0 { await finishJump(reader) }
            }
            .onChange(of: end.thread) { _, _ in hold = EndHold() }
    }
}

/// Where the app takes the transcript, by reference: `ScrollsAsTold` holds the position itself.
@MainActor
final class TranscriptScroll {
    fileprivate var position: Binding<ScrollPosition>?

    func to(id: String, anchor: UnitPoint) { position?.wrappedValue.scrollTo(id: id, anchor: anchor) }

    func toEnd() { position?.wrappedValue.scrollTo(edge: .bottom) }
}

/// Holds where the transcript is scrolled to. A modifier of its own (item 4470): SwiftUI writes the position twice as a finger
/// takes the page, and in the chat screen's state each time drew the whole screen, just as the scroll began.
private struct ScrollsAsTold: ViewModifier {
    let scroll: TranscriptScroll
    @State private var position: ScrollPosition = ScrollPosition()

    func body(content: Content) -> some View {
        let _ = scroll.position = $position
        content.scrollPosition($position)
    }
}

/// Holds the block the transcript's rows that are never lazy start at (item 4038, `TranscriptWindow.tailStart`), looked
/// at as a block comes at the end. A modifier of its own: it reads `pinned` as that happens, so that a change of the
/// follow alone does not draw the chat again.
private struct TailHold: ViewModifier {
    let ids: [String]
    @Binding var held: String?
    @Binding var pinned: Bool

    func body(content: Content) -> some View {
        content.onChange(of: ids.last, initial: true) { _, _ in
            guard !ids.isEmpty else { return }
            let next: String = ids[TranscriptWindow.tailStart(ids, held: held, following: pinned)]
            if next != held { held = next }
        }
    }
}

/// When the steps opened from the live line fold back by themselves (item 3999): as another run begins or none works, and
/// as "Show steps" is switched off in This chat, which says it at once over a tap on the line made before, and keeps the
/// reader's row in sight as the step rows go (item 4009, `keepReadingPlace`). A modifier of its own, since one more step
/// in the chat's chain takes the compiler longer than it allows itself.
private struct StepsFold: ViewModifier {
    let run: String?
    let showsSteps: Bool
    @Binding var stepsShown: Bool
    @Binding var stopping: Bool
    let stepsTurnedOff: () -> Void

    func body(content: Content) -> some View {
        content
            .onChange(of: run) { _, _ in
                stopping = false
                stepsShown = false
            }
            .onChange(of: showsSteps) { _, shows in
                if !shows {
                    stepsShown = false
                    stepsTurnedOff()
                }
            }
    }
}

/// The lists the composer's pickers read (the daemon's palette, this chat's changed files) and the side answer's sheet.
private struct ComposerLists: ViewModifier {
    let thread: String
    let lastRun: String?
    @Binding var changedFiles: RunChanges?
    @Binding var openedAside: SideAnswer?
    @Environment(AppModel.self) private var model: AppModel

    func body(content: Content) -> some View {
        content
            .task { await model.loadModels() }
            .task { OutputBox.warmUp() }
            .task { await model.loadPalette() }
            .task(id: lastRun) {
                if let lastRun { changedFiles = await model.changes(of: lastRun) }
            }
            .sheet(item: $openedAside) { side in SideAnswerSheet(side: side, close: { openedAside = nil }) }
    }
}

/// A task's own screen in a sheet over its chat (items 4042 and 4046): what it did and what it asks, with its Stop. It is
/// no second chat: no message box, no bot's menu and no other chats, which are the chat's.
private struct TaskChatSheet: View {
    let thread: String
    let host: TaskSheetHost
    let close: @MainActor @Sendable () -> Void

    var body: some View {
        NavigationStack {
            ChatScreen(thread: thread, initialPanel: nil, editsFirstQueued: false, find: nil)
                .environment(\.taskSheet, host)
                .environment(\.pushedFrom, host.chat)
                .environment(\.botChat, nil)
                .environment(\.chatSwitch, nil)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(role: .close, action: close) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                    }
                }
        }
        .environment(\.clearNestedPushes, false)
        .presentationDragIndicator(.visible)
    }
}

/// Whether the message waits in a queue, whose sheet its note then opens. Pure.
func waitsInQueue(_ delivery: Delivery) -> Bool {
    switch delivery {
    case .queued, .held: true
    default: false
    }
}

/// The note under a queued message opens the queue (item 4163), which also stands in the ⋯ menu.
private struct OpensQueue: ViewModifier {
    let waits: Bool
    let open: () -> Void

    func body(content: Content) -> some View {
        if waits {
            Button(action: open) { content.frame(minHeight: Metric.hit, alignment: .top).contentShape(Rectangle()) }
                .buttonStyle(.plain)
                .padding(.bottom, -Space.l)
                .accessibilityHint(String(localized: "Opens the queue", comment: "VoiceOver hint of the note under a queued message"))
        } else {
            content
        }
    }
}

/// Notes each of a chat's helpers as this chat's, so that its chat shows its steps as this one does. A modifier of its
/// own: the screen's chain of modifiers is at the edge of what the compiler checks in time.
private struct HelperChats: ViewModifier {
    let thread: String
    let helpers: [String]
    @Environment(AppModel.self) private var model: AppModel

    func body(content: Content) -> some View {
        content.onChange(of: helpers, initial: true) { _, threads in model.noteHelpers(threads, of: thread) }
    }
}

/// A chat's composer with its words (item 2633): a view of its own that alone reads the words, so that a key the owner
/// types draws the composer and not the chat screen with its transcript (the Engineering team's chat built its 20 runs
/// again on every key). The words go to the chat's kept draft as they change; a queued message being edited takes them
/// while it is.
private struct ChatComposerBar: View {
    let thread: String
    let composer: ComposerDraft
    let voice: VoiceInput
    @Binding var attachments: [ComposerAttachment]
    @Binding var quote: String?
    let quoteAuthor: QuoteAuthor?
    let placeholder: String
    /// Whether the Mac has named the chat (a new chat takes no message until it has, item 2025).
    let named: Bool
    /// Whether something works that has not been stopped, a task's run too: the button over an empty box is its Stop
    /// (items 2982 and 4046).
    let stops: Bool
    let perform: (ComposerAction) -> Void
    let choice: ModelChoice?
    let openSettings: () -> Void
    let suggestions: ComposerSuggestions
    let cancelEdit: () -> Void
    let disabled: Bool
    @Environment(AppModel.self) private var model: AppModel
    @State private var focused: Bool = false

    private var hasContent: Bool {
        let words: String = composer.edit?.text ?? composer.text
        return !words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty || quote != nil
    }

    private var writing: Bool {
        stillWriting(before: composer.isWriting, focused: focused, dictating: voice.phase.isActive, hasContent: hasContent)
    }

    var body: some View {
        let words: String = composer.edit?.text ?? composer.text
        if composer.edit != nil { EditingQueuedBar(cancel: cancelEdit) }
        ComposerView(
            text: TypeMeter.metered(
                Binding(
                    get: { composer.edit?.text ?? composer.text },
                    set: { typed in
                        if composer.edit != nil {
                            composer.edit?.text = typed
                        } else {
                            composer.text = typed
                            // A dictation that ends as the chat goes hands its words once this view keeps no draft.
                            if voice.phase.isActive { model.keep(draft: typed, of: thread) }
                        }
                    })),
            attachments: $attachments,
            quote: $quote, quoteAuthor: quoteAuthor,
            placeholder: placeholder,
            buttons: composerButtons(
                hasContent: named && (!words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty),
                runActive: stops, editing: composer.edit != nil),
            perform: perform,
            model: choice, openSettings: openSettings,
            suggestions: suggestions, focusChanged: { focused = $0 }, voice: voice
        )
        .disabled(disabled)
        .onChange(of: writing, initial: true) { _, now in composer.isWriting = now }
        .onChange(of: composer.text) { _, typed in
            if composer.edit == nil { model.keep(draft: typed, of: thread) }
            // A loop made for a command the composer no longer holds is not the next identical command's (item 3075).
            model.forgetLoop(in: thread, unlessComposerHolds: typed.trimmingCharacters(in: .whitespacesAndNewlines))
        }
    }
}
