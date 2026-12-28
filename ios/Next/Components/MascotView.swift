import DotEngine
import DotLook
import Foundation
import SwiftUI

// Dot's mascot on the iPhone (item 3067, on item 3009's placement): DotLook's clip player, driven by the engine's
// mascot state (item 3064). One live player at a time: the chat header's small one, or the large one an empty chat,
// Dot's profile and the call screen show instead, never two. The status word under Dot's name and the typing bubble
// are item 3009's; the live line takes the place of the typing bubble and the visible Thinking word when it says
// the work (item 3139), and the header's player stands on the chat itself, with no glass circle under it
// (item 3504). Reduce Motion and Low Power show DotLook's still, Settings › Chat › Show Dot in chats hides
// the mascot, and Settings › Chat › Moving faces off holds it still (item 3548).

/// What a surface feeds the mascot: everything the engine's signal needs but the reaction, which the session owns,
/// and the run ends and memory calls reactions are observed from, as the chat already holds them (no new stream, no
/// extra reads). A surface with no chat (the profile, the call) feeds only the signal's own fields.
struct MascotFeed: Equatable {
    /// One run's end as the chat holds it: its status and why it ended.
    struct RunEnd: Equatable {
        let runId: String
        let status: String
        let endReason: String?
    }

    /// One memory call as the transcript holds it, by its event's id.
    struct MemoryCall: Equatable {
        let eventId: Int
        let runId: String
        let action: String?
    }

    /// Whether the thread behind the feed has loaded. Until it has, the run ends and memory calls are not history
    /// yet but an empty stand-in for it, so the session must not seed from them (or the history, when it arrives,
    /// would all look new and replay as reactions). A surface with no chat is always loaded.
    var loaded: Bool = true
    var connected: Bool = true
    /// The microphone is really open: Talk is live and not muted. Never true for an owner who only types.
    var voiceActive: Bool = false
    var pendingApproval: Bool = false
    var work: WorkNow?
    var scheduledWork: WorkNow?
    var hasScheduledRun: Bool = false
    /// The length of the answer streaming now, for the engine's writing threshold.
    var streamedCharacters: Int = 0
    var runEnds: [RunEnd] = []
    var memoryCalls: [MemoryCall] = []

    /// The engine's signal for this feed and the session's next reaction.
    func signal(reaction: MascotReaction?) -> MascotSignal {
        MascotSignal(
            isConnected: connected, isVoiceActive: voiceActive, hasPendingApproval: pendingApproval,
            interactiveWork: work, hasScheduledRun: hasScheduledRun, scheduledWork: scheduledWork,
            streamedCharacters: streamedCharacters, reaction: reaction)
    }
}

/// The clip for an engine state, by raw value: the two enums name the same fifteen states (held by
/// `tests/unit/test_mascot_clip_names.py`), so the fallback is only for a state a newer engine adds first.
func mascotClip(for state: DotEngine.MascotState) -> MascotClip {
    MascotClip(rawValue: state.rawValue) ?? .idle
}

/// One mascot session: the reactions it has seen, what it shows now and since when, and the dwell between states.
/// A value the surface owns (`@State`), handed to whichever one player is on screen, so the play keeps its identity
/// as the mascot moves from the empty chat's hero to the header. Old history is seeded on the first loaded feed,
/// never fed as new events: opening a chat whose last run ended done does not replay its reaction, however long
/// the thread takes to load.
@MainActor
@Observable
final class MascotSession {
    private(set) var state: DotEngine.MascotState = .idle
    private(set) var playId: String = DotEngine.MascotState.idle.rawValue
    /// When the dwell lets the target show, while it holds the current play; `nil` when nothing waits.
    private(set) var holdUntil: Date?

    @ObservationIgnored private var reactions: MascotReactions = MascotReactions()
    @ObservationIgnored private var shownSince: Date = .distantPast
    @ObservationIgnored private var feed: MascotFeed = MascotFeed()
    @ObservationIgnored private var seeded: Bool = false
    @ObservationIgnored private var seenEnds: [String: String] = [:]
    @ObservationIgnored private var seenCalls: Set<Int> = []
    /// The last feed taken and whether the player was covered for it, so the surface and the player both
    /// feeding the same feed (the chat feeds its session whether or not its player stands, item 3996) take
    /// it once. A covered-to-shown change of the same feed is not a repeat: it is taken again.
    @ObservationIgnored private var taken: (feed: MascotFeed, covered: Bool)?

    /// Takes a feed: observes its new run ends and memory calls as reactions, then shows what the engine's state
    /// and the dwell say. `now` is the caller's clock, so the tests hold the dwell without waiting. While
    /// `covered` (the call screen over the chat, or the mascot switched off) no player stands to play a
    /// reaction, so the ends are still observed — seen, never queued — and any reaction already waiting
    /// expires instead of replaying when the player returns (item 3996).
    func apply(_ feed: MascotFeed, now: Date, covered: Bool = false) {
        if let taken, taken.feed == feed, taken.covered == covered { return }
        taken = (feed, covered)
        self.feed = feed
        observe(feed)
        if covered {
            while let waiting: MascotReaction = reactions.next { reactions.clipEnded(waiting.id) }
        }
        show(now: now)
    }

    /// The dwell's deadline came: show the target the feed already names.
    func wake(now: Date) {
        show(now: now)
    }

    /// A reaction clip ended (or its still was held): hand the play back to the engine and show what follows.
    func clipEnded(_ endedPlayId: String, now: Date) {
        reactions.clipEnded(endedPlayId)
        show(now: now)
    }

    private func observe(_ feed: MascotFeed) {
        // Not loaded yet: nothing to seed from and nothing new to observe. The first loaded feed seeds.
        guard feed.loaded else { return }
        if !seeded {
            seeded = true
            for end in feed.runEnds { seenEnds[end.runId] = end.status }
            seenCalls = Set(feed.memoryCalls.map(\.eventId))
            return
        }
        // A run the session never saw before the newest one it knows is older history ("Load earlier" put it in
        // front): it is seeded, not replayed. A new run after the newest known one is live.
        let before: [String: String] = seenEnds
        let newestKnown: Int = feed.runEnds.lastIndex { before[$0.runId] != nil } ?? -1
        for (index, end) in feed.runEnds.enumerated() where seenEnds[end.runId] != end.status {
            seenEnds[end.runId] = end.status
            guard before[end.runId] != nil || index > newestKnown else { continue }
            reactions.observeRunEnd(status: end.status, endReason: end.endReason, runID: end.runId)
        }
        // A memory call of a run already over when the session first saw it is history whose events came late.
        for call in feed.memoryCalls where !seenCalls.contains(call.eventId) {
            seenCalls.insert(call.eventId)
            guard !(before[call.runId].map(mascotRunIsOver) ?? false) else { continue }
            reactions.observeToolCall(tool: "memory", action: call.action, runID: call.runId)
        }
    }

    private func show(now: Date) {
        let reaction: MascotReaction? = reactions.next
        let target: DotEngine.MascotState = mascotState(for: feed.signal(reaction: reaction))
        let targetPlayId: String = mascotPlayID(state: target, reaction: reaction)
        switch MascotDwell.next(
            displayedPlayID: playId, shownSince: shownSince, target: target, targetPlayID: targetPlayId, now: now)
        {
        case .show(let shown):
            holdUntil = nil
            guard targetPlayId != playId else { return }
            state = shown
            playId = targetPlayId
            shownSince = now
            reactions.clipShown(targetPlayId)
        case .holdUntil(let deadline):
            holdUntil = deadline
        }
    }
}

/// The mascot itself, `size` points square: DotLook's player for the session's state and play. The clip's frame
/// overhangs the square and is never clipped, so a jump or a sparkle draws past it; the surfaces leave it room.
struct DotMascot: View {
    let session: MascotSession
    let feed: MascotFeed
    let size: CGFloat
    /// The chat header's small mascot rests its idle clip after one round and wakes on the next feed
    /// change (a message, a step, work starting or ending); the large hero, profile and call loop (item 4305).
    var restsWhenIdle: Bool = false
    @State private var wake: Int = 0
    /// Settings › Chat › Moving faces (item 3548): off holds the mascot still, as Reduce Motion does.
    @AppStorage(PrefKey.movingFaces) private var movingFaces: Bool = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    var body: some View {
        DotLook.MascotView(
            state: mascotClip(for: session.state), playID: session.playId, size: size, safeInset: 0,
            restKey: restsWhenIdle ? wake : nil
        ) { ended in
            // The player's end callback carries no isolation; the session is the main actor's.
            Task { @MainActor in session.clipEnded(ended, now: Date()) }
        }
        .environment(\.mascotStill, !facesMove(movingFaces: movingFaces, reduceMotion: reduceMotion))
        .onChange(of: feed, initial: true) { _, next in
            session.apply(next, now: Date())
            if restsWhenIdle { wake += 1 }
        }
        .task(id: session.holdUntil) {
            guard let deadline = session.holdUntil else { return }
            let wait: TimeInterval = deadline.timeIntervalSinceNow
            if wait > 0 { try? await Task.sleep(for: .seconds(wait)) }
            guard !Task.isCancelled else { return }
            session.wake(now: Date())
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}

/// The status word under Dot's name while a run works (pure), its emoji first, as the web's `mascotStatusKey` says it
/// from the same tools: its model's turn is thinking, a call is said by what it does ("🔎 Searching", "🎨 Drawing"), a
/// wait on the owner is "🙋 Waiting for you", and a call with no word of its own is "⚙️ Working".
func mascotStatusWords(_ now: WorkNow) -> String {
    switch now {
    case .queued, .typing, .thinking, .preparing, .compacting: String(localized: "💭 Thinking", comment: "Chat header under Dot's name: its model is thinking (item 3009)")
    case .tool(let step): mascotToolWords(step.tool)
    case .handoff: String(localized: "🤝 With a helper", comment: "Chat header under Dot's name: work handed to a helper (item 3009)")
    case .told: String(localized: "⚙️ Working", comment: "Chat header under Dot's name: Dot is at work (item 3009)")
    case .writing: String(localized: "✍️ Writing", comment: "Chat header under Dot's name: Dot writes a message or a file (item 3009)")
    case .waitingForYou, .waitingAway: String(localized: "🙋 Waiting for you", comment: "Chat header under Dot's name: Dot waits on the owner (item 3009)")
    case .callWait(let reason): callWaitWords(reason)
    case .modelWait(let reason, _): modelWaitWords(reason, retryAt: nil)
    case .stopping: String(localized: "✋ Stopping", comment: "Chat header under Dot's name: Stop was pressed and the task has not ended (item 3009)")
    }
}

/// The status word of a call by its tool (pure), as the web's `callKind` sorts the same tools.
func mascotToolWords(_ tool: String) -> String {
    switch tool {
    case "generate_image": return String(localized: "🎨 Drawing", comment: "Chat header under Dot's name: Dot makes a picture (item 3009)")
    case "web_search": return String(localized: "🔎 Searching", comment: "Chat header under Dot's name: Dot searches the web (item 3009)")
    case "web_fetch", "web_extract", "read_file": return String(localized: "📖 Reading", comment: "Chat header under Dot's name: Dot reads a page or a file (item 3009)")
    case "write_file", "edit_file": return String(localized: "✍️ Writing", comment: "Chat header under Dot's name: Dot writes a message or a file (item 3009)")
    case "delegate", "message_agent": return String(localized: "🤝 With a helper", comment: "Chat header under Dot's name: work handed to a helper (item 3009)")
    case "memory", "memory_save", "memory_update": return String(localized: "🧠 Remembering", comment: "Chat header under Dot's name: Dot works on its notes (item 3009)")
    default: break
    }
    if tool.hasPrefix("browser_") || tool.hasPrefix("safari_") { return String(localized: "🌐 Browsing", comment: "Chat header under Dot's name: Dot works in the browser (item 3009)") }
    if tool.hasPrefix("desktop_") { return String(localized: "🖥️ Using the Mac", comment: "Chat header under Dot's name: Dot works on the Mac's screen (item 3009)") }
    if tool.hasPrefix("schedule_") { return String(localized: "📅 Planning", comment: "Chat header under Dot's name: Dot sets up a schedule (item 3009)") }
    return String(localized: "⚙️ Working", comment: "Chat header under Dot's name: Dot is at work (item 3009)")
}

/// Whether a run's status says it is over (pure), as the engine reads an end: its memory calls are then history. A
/// blocked run waits on the owner and is not over.
func mascotRunIsOver(_ status: String) -> Bool {
    ["done", "failed", "cancelled"].contains(status)
}

/// What VoiceOver hears of the mascot's state (pure): one plain word per engine state, so a hero that shows the
/// clip says what Dot is doing and not only its name. The visible status word above keeps its emoji; these are
/// spoken, so they carry none.
func mascotStateWords(_ state: DotEngine.MascotState) -> String {
    switch state {
    case .idle: String(localized: "Idle", comment: "VoiceOver, the mascot's state: Dot is at rest")
    case .thinking: String(localized: "Thinking", comment: "VoiceOver, the mascot's state: Dot's model is thinking")
    case .searching: String(localized: "Searching", comment: "VoiceOver, the mascot's state: Dot searches or reads")
    case .browserUse: String(localized: "Browsing", comment: "VoiceOver, the mascot's state: Dot works in the browser")
    case .desktopAct: String(localized: "Using the Mac", comment: "VoiceOver, the mascot's state: Dot works on the Mac's screen")
    case .writing: String(localized: "Writing", comment: "VoiceOver, the mascot's state: Dot writes a message or a file")
    case .creating: String(localized: "Creating", comment: "VoiceOver, the mascot's state: Dot makes a picture or a file")
    case .voiceLive: String(localized: "Listening", comment: "VoiceOver, the mascot's state: Talk is live and the microphone is open")
    case .askRisky: String(localized: "Waiting for your approval", comment: "VoiceOver, the mascot's state: an approval ask waits on the owner")
    case .scheduleRun: String(localized: "Running a scheduled task", comment: "VoiceOver, the mascot's state: a scheduled task runs")
    case .sleeping: String(localized: "Asleep", comment: "VoiceOver, the mascot's state: the Mac is not reachable")
    case .memorySaving: String(localized: "Remembering", comment: "VoiceOver, the mascot's state: Dot works on its notes")
    case .completed: String(localized: "Done", comment: "VoiceOver, the mascot's state: a run just finished")
    case .goalAchieved: String(localized: "Goal achieved", comment: "VoiceOver, the mascot's state: a goal was reached")
    case .blocked: String(localized: "Blocked", comment: "VoiceOver, the mascot's state: a run ended blocked")
    }
}

/// The mascot's dots never repeat a live status line for the same run (item 3139), nor the row of a call at work or of a
/// helper, which moves by itself while the steps are open (item 3999).
func typingShown(_ now: WorkNow, showsMascot: Bool, line: ChatWorkLine) -> Bool {
    guard showsMascot, line != .live else { return false }
    return switch now {
    case .writing, .waitingForYou, .waitingAway, .callWait, .modelWait, .stopping: false
    case .tool, .handoff: line != .fold
    case .queued, .typing, .thinking, .preparing, .told, .compacting: true
    }
}

/// Where Dot's one live mascot player stands in Dot's chat (items 3067 and 3605, pure): the transcript's
/// hero only while the chat is truly empty — loaded, with no items, no pending message, no run starting and
/// no placeholder standing in for the transcript — and the header in every other state, so a chat that holds
/// a message (or a notice) never shows no mascot anywhere.
/// `none` where the mascot is off or the chat is not Dot's own; those chats wear their own faces.
enum MascotPlacement: Equatable {
    case hero
    case header
    case none
}

func mascotPlacement(
    showsMascot: Bool, withDot: Bool, loaded: Bool, hasItems: Bool, hasPending: Bool, starting: Bool,
    hasPlaceholder: Bool
) -> MascotPlacement {
    guard showsMascot, withDot else { return .none }
    return loaded && !hasItems && !hasPending && !starting && !hasPlaceholder ? .hero : .header
}

/// What the header says of Dot while a run works: its status word, and whether to show it; `nil` when no run works.
/// The clip itself follows the engine's state (`MascotSession`), not this.
struct MascotAtWork: Equatable, Sendable {
    let words: String
    let showsWords: Bool

    init(_ now: WorkNow, line: ChatWorkLine) {
        words = mascotStatusWords(now)
        // The live line is more precise than Thinking: the word stands down while it shows; VoiceOver keeps the state.
        let thinking: Bool = switch now {
        case .queued, .typing, .thinking, .preparing, .callWait, .compacting: true
        default: false
        }
        // That Dot waits on the owner stands in the chat itself: on the question (item 4236), or on the line or the step
        // that waits for them to leave the Mac (item 4269).
        if now == .waitingForYou || now == .waitingAway { showsWords = false }
        else if case .modelWait = line { showsWords = false }
        else { showsWords = !thinking || line != .live }
    }
}

/// Dot in the middle of a chat's header (item 3009): the mascot alone on a transparent ground, bigger and with no
/// glass circle under it (item 3504), the name
/// under it and the status word under the name while a run works (`atWork`, `nil` when none does), the two on a
/// glass capsule so they read over the transcript scrolling under the header (item 3629). While the empty
/// chat's hero shows the large mascot, the header keeps the name and the word alone (`showsPlayer` false): one live
/// player, and no second character in a pill beside it. VoiceOver reads it as one element: the name, its value the
/// mascot's state.
struct MascotHead: View {
    let name: String
    let atWork: MascotAtWork?
    let session: MascotSession
    let feed: MascotFeed
    /// Settings › Chat › Size (item 4064).
    let size: MascotSize
    var showsPlayer: Bool = true
    /// Whether the name offers other chats (item 4374): a small arrow then stands after it.
    let offersChats: Bool
    /// The size of the capsule with the name and status word, which the chat fades its transcript under (item 4074).
    let wordsSized: (CGSize) -> Void

    /// The glass capsule's room above and below the name and status word (item 3629); the chat's
    /// `headerClearance` counts it in the head's height, so the two cannot drift.
    static let titleVerticalPadding: CGFloat = Space.xxs

    var body: some View {
        VStack(spacing: 0) {
            if showsPlayer {
                // No circle, no material: the character stands on the chat itself (item 3504).
                DotMascot(session: session, feed: feed, size: size.head, restsWhenIdle: true)
            }
            // The name and the status word on a capsule of their own, with the composer's fill in its glass: bare
            // (item 3629), and on clear glass (item 3699), they could not be read over text scrolled under the header.
            VStack(spacing: 0) {
                HStack(spacing: Space.xxs) {
                    Text(name).textRole(.label).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(1)
                    if offersChats { NameChevron() }
                }
                if let atWork, atWork.showsWords {
                    Text(atWork.words).textRole(.micro).foregroundStyle(Tone.secondary).lineLimit(1)
                        .transition(.opacity)
                }
            }
            .padding(.horizontal, Space.m)
            .padding(.vertical, Self.titleVerticalPadding)
            .composerGlass(in: Capsule())
            .onGeometryChange(for: CGSize.self) { $0.size } action: { wordsSized($0) }
            .frame(maxWidth: Metric.headerHeadWidth)
        }
        // The header button around this head keeps its 44 pt target even while the hero holds the player, and
        // the whole head answers the tap, transparent ground and all.
        .frame(minWidth: Metric.hit, minHeight: Metric.hit)
        // The whole head stands a little lower while it holds the player (item 3605); the name alone keeps
        // the bar's centre, the layout and the 44 pt target stay where they were, and the chat reserves the
        // drop under the bar (`headerClearance`).
        .offset(y: showsPlayer ? size.drop : 0)
        .contentShape(Rectangle())
        .animation(.easeInOut(duration: 0.25), value: atWork)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(name)
        .accessibilityValue(mascotStateWords(session.state))
    }
}

/// Three dots in Dot's bubble under the conversation while Dot is at its own work (item 3009): the typing dots (still
/// under Reduce Motion) on the card fill, in the bubble's radius, whatever the style of Dot's messages, as a bubble is
/// what says someone types.
struct TypingBubble: View {
    var body: some View {
        TypingDots()
            .padding(.horizontal, BubblePadding.horizontal)
            .padding(.vertical, Space.s + 2)
            .background(Tone.chatCard, in: BubbleShape(edge: .leading, tail: true))
            .frame(maxWidth: .infinity, alignment: .leading)
            // The dots themselves are decorative. Only a debug fixture exposes their container to the UI test.
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(mascotStatusWords(.typing))
            .accessibilityIdentifier("chat.typing")
            .accessibilityHidden(!LaunchOptions.read(.standard).drawsFixture)
    }
}
