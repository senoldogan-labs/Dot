import DotEngine
import SwiftUI

// Dot's mascot (item 3009, the owner's asks of 2026-12-08 and 2026-12-09): the plush character the owner chose, in the
// middle of a chat's header, as a messaging app's contact: a round avatar, Dot's name under it, and under the name a
// small status word with its emoji ("🔎 Searching", "🎨 Drawing"; none while Dot rests), as the web's `mascot.js`. The
// avatar is one of six pictures of the owner's (`Mascot-<state>` in the asset catalogue): idle, thinking, working,
// listening (the owner writes to it), waiting for the owner, and done. The live line takes the place of the typing bubble
// and the visual Thinking caption when it says the work (item 3139).

/// The mascot's states, each one picture of the owner's.
enum MascotState: String, CaseIterable, Sendable {
    case idle
    case thinking
    case working
    case listening
    case waiting
    case done

    var imageName: String { "Mascot-\(rawValue)" }
}

/// What the mascot shows while a run works (pure), from what the live line says it does (the web's `mascotState`): its
/// model's turn is thinking, a wait on the owner waiting, a Stop that has not landed idle, and the rest working.
func mascotState(working now: WorkNow) -> MascotState {
    switch now {
    case .queued, .typing, .thinking: .thinking
    case .tool, .handoff, .told, .writing: .working
    case .waitingForYou, .waitingAway: .waiting
    case .stopping: .idle
    }
}

/// What the mascot shows once no run works (pure): the owner writing is listening; else a run that ended `done` is done,
/// one that ended waiting on the owner's answer waiting, and the rest (failed, cancelled, no run yet) idle.
func mascotState(endedAs status: String?, composing: Bool) -> MascotState {
    if composing { return .listening }
    switch status {
    case "done": return .done
    case "waiting": return .waiting
    default: return .idle
    }
}

/// Whether the mascot breathes in `state` (pure): only while Dot is busy. A state that may last hours with the chat on
/// screen (idle, waiting, done) is still after one small move, as the live line is (item 1932: a line that moved forever
/// held the phone at 100 % CPU).
func mascotBreathes(_ state: MascotState) -> Bool {
    switch state {
    case .thinking, .working, .listening: true
    case .idle, .waiting, .done: false
    }
}

/// The status word under Dot's name while a run works (pure), its emoji first, as the web's `mascotStatusKey` says it
/// from the same tools: its model's turn is thinking, a call is said by what it does ("🔎 Searching", "🎨 Drawing"), a
/// wait on the owner is "🙋 Waiting for you", and a call with no word of its own is "⚙️ Working".
func mascotStatusWords(_ now: WorkNow) -> String {
    switch now {
    case .queued, .typing, .thinking: String(localized: "💭 Thinking", comment: "Chat header under Dot's name: its model is thinking (item 3009)")
    case .tool(let step): mascotToolWords(step.tool)
    case .handoff: String(localized: "🤝 With a helper", comment: "Chat header under Dot's name: work handed to a helper (item 3009)")
    case .told: String(localized: "⚙️ Working", comment: "Chat header under Dot's name: Dot is at work (item 3009)")
    case .writing: String(localized: "✍️ Writing", comment: "Chat header under Dot's name: Dot writes a message or a file (item 3009)")
    case .waitingForYou, .waitingAway: String(localized: "🙋 Waiting for you", comment: "Chat header under Dot's name: Dot waits on the owner (item 3009)")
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
    if tool.hasPrefix("browser_") { return String(localized: "🌐 Browsing", comment: "Chat header under Dot's name: Dot works in the browser (item 3009)") }
    if tool.hasPrefix("desktop_") { return String(localized: "🖥️ Using the Mac", comment: "Chat header under Dot's name: Dot works on the Mac's screen (item 3009)") }
    if tool.hasPrefix("schedule_") { return String(localized: "📅 Planning", comment: "Chat header under Dot's name: Dot sets up a schedule (item 3009)") }
    return String(localized: "⚙️ Working", comment: "Chat header under Dot's name: Dot is at work (item 3009)")
}

/// The mascot's dots never repeat a live status line for the same run (item 3139).
func typingShown(_ now: WorkNow, showsMascot: Bool, line: ChatWorkLine) -> Bool {
    guard showsMascot, line != .live else { return false }
    return switch now {
    case .writing, .waitingForYou, .waitingAway, .stopping: false
    case .queued, .typing, .thinking, .tool, .handoff, .told: true
    }
}

/// What the header says of Dot while a run works: the mascot's state and its status word; `nil` when no run works.
struct MascotAtWork: Equatable, Sendable {
    let state: MascotState
    let words: String
    let showsWords: Bool

    init(_ now: WorkNow, line: ChatWorkLine) {
        state = mascotState(working: now)
        words = mascotStatusWords(now)
        // The live line is more precise than Thinking. Keep the animated state and the header's VoiceOver value.
        showsWords = state != .thinking || line != .live
    }
}

/// Dot in the middle of a chat's header (item 3009): the mascot alone in a round glass circle, the name under it and the status
/// word under the name. `atWork` is what Dot does while a run works (`nil` when none does), `ended` the status of the
/// chat's newest run, and `composing` says whether the owner's words wait in the composer: it is read in this view's body
/// alone, so that a key the owner types draws the header and never the chat screen (item 2633), and only while no run
/// works. VoiceOver reads it as one element: the name, its value the word.
struct MascotHead: View {
    let name: String
    let atWork: MascotAtWork?
    let ended: String?
    let composing: @MainActor () -> Bool

    static let side: CGFloat = Metric.headerMascot

    var body: some View {
        VStack(spacing: 0) {
            MascotView(
                state: atWork?.state ?? mascotState(endedAs: ended, composing: composing()),
                side: Self.side
            )
            .padding(Space.xs)
            .interactiveGlass(in: Circle())
            Text(name).textRole(.label).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(1)
            if let atWork, atWork.showsWords {
                Text(atWork.words).textRole(.micro).foregroundStyle(Tone.secondary).lineLimit(1)
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.25), value: atWork)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(name)
        .accessibilityValue(atWork?.words ?? "")
    }
}

/// Three dots in Dot's bubble under the conversation while Dot is at its own work (item 3009): the typing dots (still
/// under Reduce Motion) on the card fill, in the bubble's radius, whatever the style of Dot's messages, as a bubble is
/// what says someone types.
struct TypingBubble: View {
    var body: some View {
        TypingDots()
            .padding(.horizontal, Space.m - 1.75)
            .padding(.vertical, Space.s + 2)
            .background(Tone.card, in: RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous))
            .frame(maxWidth: .infinity, alignment: .leading)
            // The dots themselves are decorative. Only a debug fixture exposes their container to the UI test.
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(mascotStatusWords(.typing))
            .accessibilityIdentifier("chat.typing")
            .accessibilityHidden(!LaunchOptions.read(.standard).drawsFixture)
    }
}

/// The mascot, `side` points square: the state's picture cross-fades in over 0.36 s; while Dot is busy it breathes (a slow scale from
/// its foot, a lift of a point or two), done hops once and waiting nudges once, each then at rest. Transforms alone,
/// with no timer of its own: SwiftUI's animation runs while the row is on screen, and a lazy stack drops the row off it.
/// With Reduce Motion the picture changes at once and never moves.
struct MascotView: View {
    let state: MascotState
    let side: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    var body: some View {
        ZStack {
            Image(state.imageName)
                .resizable()
                .interpolation(.high)
                .id(state)
                .transition(.opacity)
        }
        .frame(width: side, height: side)
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.36), value: state)
        .keyframeAnimator(initialValue: MascotPose.rest, repeating: !reduceMotion && mascotBreathes(state)) { content, pose in
            content.modifier(MascotPoseEffect(pose: pose))
        } keyframes: { _ in
            // The loop while Dot is busy: a bob while it works, a slow breath while it thinks or listens.
            KeyframeTrack(\.lift) {
                CubicKeyframe(breath.lift, duration: breath.period / 2)
                CubicKeyframe(0, duration: breath.period / 2)
            }
            KeyframeTrack(\.stretch) {
                CubicKeyframe(breath.stretch, duration: breath.period / 2)
                CubicKeyframe(0, duration: breath.period / 2)
            }
        }
        .keyframeAnimator(initialValue: MascotPose.rest, trigger: state) { content, pose in
            content.modifier(MascotPoseEffect(pose: pose))
        } keyframes: { _ in
            // The one move a still state makes as it comes: done hops, waiting nudges; the others none.
            KeyframeTrack(\.lift) {
                CubicKeyframe(arrival.hop, duration: 0.21)
                CubicKeyframe(0, duration: 0.49)
            }
            KeyframeTrack(\.stretch) {
                CubicKeyframe(arrival.hop == 0 ? 0 : 0.03, duration: 0.21)
                CubicKeyframe(arrival.hop == 0 ? 0 : -0.03, duration: 0.21)
                CubicKeyframe(0, duration: 0.28)
            }
            KeyframeTrack(\.tilt) {
                CubicKeyframe(-arrival.nudge, duration: 0.22)
                CubicKeyframe(arrival.nudge * 0.75, duration: 0.32)
                CubicKeyframe(0, duration: 0.36)
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }

    /// The loop of a busy state: how high it lifts (points), how much taller it stretches, and how long one breath is.
    private var breath: (lift: Double, stretch: Double, period: Double) {
        switch state {
        case .working: (-3, 0, 1.6)
        case .thinking: (-1, 0.03, 3.2)
        default: (-1, 0.03, 2.4)
        }
    }

    /// The move a state makes as it comes: done's hop (points up) and waiting's nudge (degrees), none with Reduce Motion.
    private var arrival: (hop: Double, nudge: Double) {
        if reduceMotion { return (0, 0) }
        switch state {
        case .done: return (-6, 0)
        case .waiting: return (0, 4)
        default: return (0, 0)
        }
    }
}

/// Where the mascot stands in a frame of its move: lifted (points, up is negative), stretched tall (a fraction: 0.03
/// is 3 % taller and 1 % narrower), and tilted (degrees).
struct MascotPose: Sendable {
    var lift: Double
    var stretch: Double
    var tilt: Double

    static let rest: MascotPose = MascotPose(lift: 0, stretch: 0, tilt: 0)
}

/// A pose drawn with transforms alone, from the mascot's foot.
private struct MascotPoseEffect: ViewModifier {
    let pose: MascotPose

    func body(content: Content) -> some View {
        content
            .scaleEffect(x: 1 - pose.stretch / 3, y: 1 + pose.stretch, anchor: .bottom)
            .rotationEffect(.degrees(pose.tilt), anchor: .bottom)
            .offset(y: pose.lift)
    }
}
