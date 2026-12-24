import DotEngine
import SwiftUI

// The one live line under the last message while a run works and the steps are hidden (item 1769; the web's "What it
// is doing", workstatus.js): the words the web says, in the same English and Turkish, each from an event.

/// How much of what a call is about the line says, so that it stays one line on a phone (the web's DETAIL_CHARS).
private let detailCharacters: Int = 48

/// The line's words for what the run does now; `nil` while words are being written in sight (the line steps aside).
/// With those words hidden (`wordsInSight` false, item 4117) the line says Writing, so the chat is not left silent.
func workLineWords(_ now: WorkNow, wordsInSight: Bool) -> String? {
    switch now {
    case .queued: String(localized: "Waiting to start", comment: "Work line: a queued run has not started")
    case .typing: String(localized: "Typing", comment: "Work line: the run waits for its model to answer")
    case .thinking: String(localized: "Thinking", comment: "Capsule: the run's model is thinking")
    case .preparing: String(localized: "Preparing the next step", comment: "Work line: the model writes the command, file or search it does next; nothing runs yet (item 4008)")
    case .callWait(let reason): callWaitWords(reason)
    // The compact line leaves raw commands in the detailed steps, as the web's work line does.
    case .tool(let step) where ToolKind.of(step.tool) == .command:
        step.line.isEmpty ? String(localized: "Working", comment: "Status word: a run is at work") : middleCut(step.line, 90)
    case .tool(let step): callPhrase(step)
    case .handoff(let agent):
        agent.isEmpty
            ? String(localized: "Handed to a helper", comment: "Work line: work handed to a helper (plain words: never 'subagent' or 'delegate')")
            : String(localized: "Waiting for \(agent)", comment: "Work line: work handed to an agent; the argument is its name")
    case .told(let words): middleCut(words, 90)
    case .writing:
        wordsInSight ? nil : String(localized: "Writing", comment: "Work line: the run is writing its words, which stay hidden until they are whole")
    case .waitingForYou: String(localized: "Waiting for you", comment: "Work line: an approval or a question waits for the owner")
    case .waitingAway: String(localized: "Waiting for you to step away from the Mac", comment: "Work line: a step needs the Mac's own pointer or keyboard and waits until the owner leaves the Mac")
    case .modelWait(let reason, let retryAt): modelWaitWords(reason, retryAt: retryAt)
    case .compacting: String(localized: "Summarising earlier messages", comment: "Work line: the chat grew long, and its older part is summarised before the next step (item 3762)")
    case .stopping: String(localized: "Stopping", comment: "Work line: Stop was pressed and the run has not ended")
    }
}

/// The line's words for a step whose model call waits (item 3892): for its turn among the provider's calls, or
/// before its next try after a passing fault. Nothing of the fault, the provider or the model is said.
func callWaitWords(_ reason: CallWaitReason) -> String {
    switch reason {
    case .turn: String(localized: "Waiting for a turn", comment: "Work line: the step's model call waits for a free place; other calls go first (item 3892)")
    case .retry: String(localized: "Waiting to try again", comment: "Work line: the step's model call waits before its next try after a passing fault (item 3892)")
    }
}

/// Absolute retry time remains correct when a run is reopened. Offline waits have no timer.
func modelWaitWords(_ reason: ModelWaitReason, retryAt: Double?) -> String {
    let why: String = switch reason {
    case .rateLimit: String(localized: "Rate limit reached", comment: "Model wait: requests are rate limited")
    case .usageWindow: String(localized: "Usage limit reached", comment: "Model wait: the provider usage window is spent")
    case .unavailable: String(localized: "The model has not answered", comment: "Model wait: the model did not return a usable reply")
    case .offline: String(localized: "Waiting for the model to reconnect", comment: "Model wait: retry on connection, not a timer")
    }
    guard let retryAt else { return why }
    let clock = Date(timeIntervalSince1970: retryAt).formatted(.dateTime.hour().minute().second())
    let when = String(localized: "Next attempt: \(clock)", comment: "Model wait: local clock time of the next attempt")
    return why + " · " + when
}

/// A call in the line's words, with what it is about ("Running swift test", "Reading README.md").
func callPhrase(_ step: HelperStep) -> String {
    let tool: String = step.tool
    let about: String = step.target.trimmingCharacters(in: .whitespacesAndNewlines)
    let short: (String) -> String = { middleCut($0, detailCharacters) }
    if tool == "web_search" {
        return about.isEmpty
            ? String(localized: "Searching the web", comment: "Work line: a web search")
            : String(localized: "Searching the web for “\(short(about))”", comment: "Work line: a web search; the argument is what is searched")
    }
    if tool == "web_fetch" || tool == "web_extract" {
        return about.isEmpty
            ? String(localized: "Reading a page", comment: "Work line: a web page read")
            : String(localized: "Reading \(short(URL(string: about)?.host() ?? about))", comment: "Work line: a file or page read; the argument is its name")
    }
    if tool == "delegate" || tool == "team" {
        // The helper's work by its title, in plain words (item 2002): never "delegate", "child" or "subagent".
        return about.isEmpty
            ? String(localized: "Handed to a helper", comment: "Work line: work handed to a helper (plain words: never 'subagent' or 'delegate')")
            : String(localized: "Handed to a helper: \(short(shortTitle(about)))", comment: "Tool row: work handed to a helper, at work; the argument is its title")
    }
    if tool.hasPrefix("browser_") { return String(localized: "Working in the browser", comment: "Work line: a browser step") }
    if tool.hasPrefix("desktop_") { return String(localized: "Working on the Mac", comment: "Work line: a step on the Mac's screen") }
    if tool.hasPrefix("schedule_") { return String(localized: "Setting up a schedule", comment: "Work line: a schedule step") }
    if tool == "memory" || tool.hasPrefix("memory_") || tool == "recall" { return String(localized: "Checking its notes", comment: "Work line: a step on Dot's notes") }
    switch ToolKind.of(tool) {
    case .command:
        let line: String = about.split(whereSeparator: \.isNewline).first.map(String.init) ?? ""
        return line.isEmpty
            ? String(localized: "Running a command", comment: "Work line: a command")
            : String(localized: "Running \(short(line))", comment: "Tool row: a command at work; the argument is the command")
    case .read:
        return about.isEmpty
            ? String(localized: "Reading a file", comment: "Work line: a file read")
            : String(localized: "Reading \(short(lastPart(about)))", comment: "Work line: a file or page read; the argument is its name")
    case .edit:
        return about.isEmpty
            ? String(localized: "Writing a file", comment: "Work line: a file written")
            : String(localized: "Writing \(short(lastPart(about)))", comment: "Work line: a file written; the argument is its name")
    case .screen: return String(localized: "Working on the Mac", comment: "Work line: a step on the Mac's screen")
    case .web: return String(localized: "Reading a page", comment: "Work line: a web page read")
    case .wait: return String(localized: "Waiting for a condition", comment: "Tool row: a wait_until step at work")
    // A tool with no phrase of its own is "Working": a tool's name is no plain word (owner 2026-11-27).
    default: return String(localized: "Working", comment: "Status word: a run is at work")
    }
}

/// Dot's first words in a chat (a `first_words` event, item 2018): the fast model's line, or the words said at once when it
/// has none.
func firstWordsText(_ text: String) -> String {
    text.isEmpty ? String(localized: "Looking into it…", comment: "Chat message of Dot's, said the moment a task starts, before it has done anything") : text
}

/// How long a run has worked, as the live line says it beside its words ("3 min"): whole minutes only, and
/// nothing in the first minute — the owner does not want the seconds counted while a run is live (item 3629).
/// The finished run's "Worked for …" fold keeps its seconds (`foldWords`).
func workedFor(_ seconds: TimeInterval, locale: Locale = .current) -> String? {
    let whole: Int = max(0, Int(seconds))
    guard whole >= 60 else { return nil }
    return String(
        localized: "\(whole / 60) min", bundle: wordsBundle(locale), locale: locale,
        comment: "Work line: how long the run has worked, in whole minutes")
}

/// Who works: the bot's face in the mark's place, in every mode (item 2472, Grok Bot's line beside its face; the web's
/// line wears the face too, item 843).
struct WorkLineFace: Equatable {
    let id: String
    let look: AgentLook?
}

/// How long the run works beside a line about it ("· 3 min", whole minutes only and nothing in the first, item 3629). The
/// tick stays a second so a chat reopened mid-run shows the right minute at once.
private struct WorkedFor: View {
    let since: Date

    var body: some View {
        TimelineView(.periodic(from: since, by: 1)) { context in
            if let worked: String = workedFor(context.date.timeIntervalSince(since)) {
                Text(verbatim: "· " + worked)
                    .textRole(.footnote).monospacedDigit().foregroundStyle(Tone.tertiary).fixedSize()
            }
        }
        .accessibilityHidden(true)
    }
}

/// The name a path ends with ("README.md" of "~/work/README.md").
private func lastPart(_ path: String) -> String {
    let trimmed: String = path.hasSuffix("/") ? String(path.dropLast()) : path
    return trimmed.split(separator: "/").last.map(String.init) ?? trimmed
}

/// Whether the line shimmers: only while the run works on its own; never while it waits on the owner or for its stop,
/// which may last hours with the chat on screen (item 1932). Pure.
func workLineMoves(_ now: WorkNow) -> Bool {
    switch now {
    case .waitingForYou, .waitingAway, .modelWait, .stopping: false
    default: true
    }
}

/// What actually stands under this run (item 3139). The fold button has the live line's tap target, not its status.
enum ChatWorkLine: Equatable, Sendable {
    case live
    /// Developer mode: the stretch of this block says the call at work, and no line stands under it (item 4096).
    case stretch(String)
    case fold
    case modelWait(words: String)
    case waiting(words: String, canEnd: Bool)
    case none
}

/// An ask or Stop wins over a waiting command. Open steps can say the work themselves (item 2240); queued and typing
/// always need the live line, even with steps visible (item 1919), as a summary under way (item 3762) and a call being
/// written (item 4008) do, which have no row. The answer in sight speaks for itself.
func chatWorkLine(_ now: WorkNow, activity: RunActivity?, linesTheWork: Bool, stepsOpen: Bool, wordsInSight: Bool) -> ChatWorkLine {
    if case .modelWait(let reason, let retryAt) = now { return .modelWait(words: modelWaitWords(reason, retryAt: retryAt)) }
    if now != .stopping, now != .waitingForYou, case .tool(let step)? = activity, let words = waitingWords(step) {
        return .waiting(words: words, canEnd: step.tool == "wait_until")
    }
    if linesTheWork, stepsOpen, streamDrawsTheWork(now) { return .fold }
    if now == .writing { return wordsInSight ? .none : .live }
    if case .callWait = now { return .live }
    return linesTheWork || [.queued, .typing, .preparing, .compacting].contains(now) ? .live : .none
}

/// Developer mode (item 4096): the line under the transcript (`line`, as with the steps hidden) gives way to the stretch
/// that holds the call at work, and to the row of a helper at work. Pure.
func flowWorkLine(_ now: WorkNow, line: ChatWorkLine, blocks: [TranscriptBlock]) -> ChatWorkLine {
    guard line == .live else { return line }
    switch now {
    case .tool, .handoff, .told, .waitingAway: break
    case .queued, .typing, .thinking, .preparing, .callWait, .writing, .waitingForYou, .modelWait, .compacting, .stopping: return line
    }
    for block in blocks.reversed() {
        guard case .steps(let rows) = block else { continue }
        let parts: [FlowPart] = FlowPart.of(rows, live: true)
        if parts.contains(where: \.saysACallAtWork) { return .stretch(block.id) }
        return parts.contains { if case .row(let entry) = $0 { entry.state == .running } else { false } } ? .none : line
    }
    return line
}

/// The live line: the bot's face, the words shimmering with "…", a soft fade when the words change.
/// It is a button: a tap opens the work in the chat, a second folds it back, also with "Show steps" off (item 3999).
struct WorkLineView: View {
    let now: WorkNow
    /// The fast model's few words of what the run is doing (`workSummary`, item 2556), said in place of `now`'s own while
    /// the run is at its own work (`summarySays`).
    let summary: String?
    let stepsShown: Bool
    /// Who works, whose face stands in the mark's place.
    let face: WorkLineFace
    let since: Date
    let toggle: () -> Void
    /// Whether the words being written stand in the chat (item 4117). Hidden, the line says Writing.
    let wordsInSight: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    var body: some View {
        if let words = summary.flatMap({ summarySays(now) ? middleCut($0, 90) : nil }) ?? workLineWords(now, wordsInSight: wordsInSight) {
            Button(action: toggle) {
                HStack(spacing: Space.xs) {
                    // The face, never a tool's mark: the words say what the work is (item 2472).
                    LivingBotFace(id: face.id, look: face.look, size: Metric.iconSlot, alive: workLineMoves(now))
                        .iconSlot()
                    Group {
                        if workLineMoves(now) {
                            // One quiet line: the face and the current activity, with no counted seconds (item 4127).
                            Text(words).textRole(.footnote).lineLimit(1).modifier(Shimmer())
                        } else {
                            // A state that waits on the owner or for a stop is still: no shimmer redrawing it forever
                            // (item 1932: the asks scene held the phone at 100 % CPU on this line).
                            Text(words).textRole(.footnote).lineLimit(1).foregroundStyle(Tone.secondary)
                        }
                    }
                        .id(words)
                        .transition(.opacity)
                    if workLineMoves(now) { WorkedFor(since: since) }
                    // Says that the line opens (item 3999), and that it folds while the steps are open (item 4008).
                    Symbol(name: "chevron.down", context: .status).foregroundStyle(Tone.glyph)
                        .rotationEffect(.degrees(stepsShown ? 180 : 0))
                    Spacer(minLength: 0)
                }
                // A button alone on its line: the 44 pt tap target of the design bar.
                .frame(minHeight: Metric.hit)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .loneStepLine()
            .animation(motionAnimation(.message, reduceMotion: reduceMotion), value: words)
            .haptic(.selection, trigger: stepsShown)
            .accessibilityLabel(words)
            .accessibilityHint(
                stepsShown
                    ? String(localized: "Hides the steps", comment: "VoiceOver hint of an open work-log group")
                    : String(localized: "Shows the steps", comment: "VoiceOver hint of a closed work-log group"))
            .accessibilityIdentifier("work.line")
        }
    }
}

/// Whether the stream itself draws what the run does now (pure, item 2240): with the steps opened from the live line, the
/// model's thinking is its live "Thinking" row, a call its row at work, a handoff its helper's row, what the run said it
/// does next its words, a step that waits for the owner to leave the Mac its row. The line then says none of it again
/// (two "Thinking" rows, one under the other, the owner's shot of 2026-11-30) and is only the fold back. Queued, typing
/// and stopping have no row of their own, and an ask is the dock's: the line keeps saying those.
func streamDrawsTheWork(_ now: WorkNow) -> Bool {
    switch now {
    case .thinking, .tool, .handoff, .told, .waitingAway: true
    case .queued, .typing, .preparing, .callWait, .writing, .waitingForYou, .modelWait, .compacting, .stopping: false
    }
}

/// The live line's place while the steps are open and the stream draws what the run does (item 2240): a still "Hide
/// steps" that folds them back, never the run's work said a second time.
struct HideStepsLine: View {
    let since: Date
    let toggle: () -> Void

    var body: some View {
        Button(action: toggle) {
            HStack(spacing: Space.xs) {
                Symbol(name: "chevron.up", context: .status).foregroundStyle(Tone.tertiary).iconSlot()
                Text(String(localized: "Hide steps", comment: "Work line with the steps open: folds the chat's steps back (item 2240)"))
                    .textRole(.footnote).lineLimit(1).foregroundStyle(Tone.secondary)
                WorkedFor(since: since)
                Spacer(minLength: 0)
            }
            .frame(minHeight: Metric.hit)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .loneStepLine()
        .accessibilityHint(String(localized: "Hides the steps", comment: "VoiceOver hint of an open work-log group"))
        .accessibilityIdentifier("work.line")
    }
}

/// Three dots that rise in turn, the model typing (item 1091); still under Reduce Motion.
struct TypingDots: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @ScaledMetric(relativeTo: .footnote) private var dot: CGFloat = 4

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: reduceMotion)) { timeline in
            let time: Double = timeline.date.timeIntervalSinceReferenceDate
            HStack(spacing: dot * 0.6) {
                ForEach(0..<3, id: \.self) { index in
                    let phase: Double = (time * 1.6 - Double(index) * 0.18).truncatingRemainder(dividingBy: 1)
                    let lift: Double = reduceMotion ? 0 : max(0, sin(phase * .pi * 2)) * Double(dot) * 0.6
                    Circle().fill(Tone.tertiary).frame(width: dot, height: dot).offset(y: -lift)
                }
            }
        }
        .accessibilityHidden(true)
    }
}

/// An actionable wait, even with steps hidden or a draft replacing Stop in the composer.
struct ModelWaitLine: View {
    let words: String
    let stop: () -> Void

    var body: some View {
        HStack(spacing: Space.s) {
            Text(verbatim: words)
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("model.wait")
            Spacer(minLength: 0)
            Button(action: stop) {
                Text(String(localized: "Stop", comment: "Composer and ask dock: stops the run at work"))
            }
            .buttonStyle(ChipButtonStyle())
            .accessibilityIdentifier("model.wait.stop")
        }
    }
}

/// The waiting line's words, "Waiting · <on what>", while the run's step waits on something (a wait or a watch); `nil`
/// for any other step (item 1909, after another coding agent's work log). The step's own line stands when it says what
/// it waits on; a generic line ("Working", "Working…") is no line, so what the wait checks stands for it — the command,
/// address or file — cut to 90 characters (item 3559: "Waiting · Working" named nothing). A wait with neither says
/// "Waiting for a condition". Pure.
func waitingWords(_ step: HelperStep) -> String? {
    guard ToolKind.of(step.tool) == .wait else { return nil }
    let line: String = step.line.trimmingCharacters(in: .whitespacesAndNewlines)
    let working: String = String(localized: "Working", comment: "Status word: a run is at work")
    let generic: Bool = line.isEmpty || line == working || line == working + "…" || line == "Working" || line == "Working…"
    let target: String = step.target.trimmingCharacters(in: .whitespacesAndNewlines)
    if !generic {
        return String(localized: "Waiting · \(middleCut(line, 90))", comment: "Waiting line: the run waits on something; the argument says on what")
    }
    if !target.isEmpty {
        return String(localized: "Waiting · \(middleCut(target, 90))", comment: "Waiting line: the run waits on something; the argument says on what")
    }
    // A wait that names nothing says so once, not "Waiting · Waiting for a condition".
    return callPhrase(step)
}

/// One quiet line under the stream while the run waits on something: the terminal's prompt and "Waiting · Watching pull
/// request #554" as one button, a tap opening what the wait was asked under the line (`detail`, in the output box its
/// row uses), then Details, which opens the run inspector, and the X that ends a `wait_until` at work — all centred on
/// one row (items 1909, 2754 and 3559; the X floated above the line on the text's baseline, 2881). Stop is the
/// composer's: one Stop on the screen (items 1909 and 2105). Opening the box calls `reveal`, so the stream brings it
/// above the floating capsule and the composer (item 3569); `startsOpen` is the debug scene's opened state.
struct WaitingLine: View {
    let words: String
    /// The run whose `wait_until` is at work, which the X ends (item 2754); `nil` for a step that waits on anything else.
    let endsWaitOf: String?
    /// What the wait at work was asked (`waitingDetail`); empty when the phone has nothing to show.
    let detail: String
    let details: () -> Void
    /// Tells the chat screen that the box opened, so it scrolls the stream's end (the box with it) into view (item 3569).
    let reveal: () -> Void
    /// Whether the row starts with its box open (the debug scene, item 3569).
    let startsOpen: Bool
    @AppStorage(PrefKey.terminalFontSize) private var terminalSize: Double = 0
    @State private var open: Bool
    /// The debug scene's opening reveal runs once, not again when the row comes back into view.
    @State private var revealedAtStart: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    init(
        words: String, endsWaitOf: String?, detail: String, details: @escaping () -> Void,
        startsOpen: Bool = false, reveal: @escaping () -> Void = {}
    ) {
        self.words = words
        self.endsWaitOf = endsWaitOf
        self.detail = detail
        self.details = details
        self.startsOpen = startsOpen
        self.reveal = reveal
        _open = State(initialValue: startsOpen)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: Space.xs) {
                Button {
                    guard !detail.isEmpty else { return }
                    open.toggle()
                    if open { reveal() }
                } label: {
                    HStack(spacing: Space.xs) {
                        Symbol(name: "apple.terminal", context: .tool).foregroundStyle(Tone.tertiary).iconSlot()
                        Text(words).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(2)
                            .multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                        if !detail.isEmpty {
                            Symbol(name: "chevron.down", context: .status).foregroundStyle(Tone.glyph)
                                .rotationEffect(.degrees(open ? 180 : 0))
                        }
                    }
                    .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .haptic(.selection, trigger: open)
                .accessibilityLabel(words)
                .accessibilityValue(
                    open
                        ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure")
                        : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
                .accessibilityHint(
                    open
                        ? String(localized: "Hides what it waits for", comment: "VoiceOver hint of the waiting line: a tap folds what the wait was asked back")
                        : String(localized: "Shows what it waits for", comment: "VoiceOver hint of the waiting line: a tap opens what the wait was asked under it"))
                .accessibilityIdentifier("waiting.line")
                Button(String(localized: "Details", comment: "Waiting line: opens the run inspector"), action: details)
                    .buttonStyle(PlainRowButtonStyle())
                    .accessibilityIdentifier("waiting.details")
                if let run = endsWaitOf { EndWaitButton(run: run) }
            }
            .frame(minHeight: Metric.hit)
            if open, !detail.isEmpty {
                // Twice a tool row's cap (item 3569): the wait's short arguments show whole at the largest text sizes.
                OutputBox(
                    text: detail, role: .code, points: terminalSize, ink: Tone.secondary, anchorsAtEnd: false,
                    maxHeight: Metric.toolDetailMax * 2)
                    .iconSlotIndent()
                    .padding(.bottom, Space.xs)
                    .transition(.opacity)
            }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
        .onAppear {
            guard startsOpen, !revealedAtStart else { return }
            revealedAtStart = true
            reveal()
        }
    }
}

/// The X that ends a `wait_until` at work (item 2754), on the waiting line and on the wait's own row: the wait comes back
/// as held and the run goes on, not stopped. A failure stays on the button, its words for VoiceOver; a tap tries again.
struct EndWaitButton: View {
    let run: String
    @Environment(AppModel.self) private var model: AppModel
    @State private var ending: Bool = false
    @State private var failure: String?

    var body: some View {
        Button {
            Task { await end() }
        } label: {
            Symbol(name: failure == nil ? "xmark" : "exclamationmark.triangle", context: .status)
                .foregroundStyle(failure == nil ? Tone.glyph : Tone.failure)
                .frame(width: Metric.hit, height: Metric.hit)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(ending)
        .accessibilityLabel(String(localized: "End the wait and go on", comment: "VoiceOver: the X that ends a wait_until at work; the run goes on"))
        .accessibilityValue(failure ?? "")
        .accessibilityIdentifier("waiting.end")
    }

    private func end() async {
        ending = true
        defer { ending = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.endWait(run: run) }) {
        case .success: failure = nil
        case .failure(let box):
            failure = failureWords(box.failure)
        }
    }
}

/// The line under the owner's message from the moment it is sent until its run's first event (item 1919): the typing
/// dots and "Starting…", shimmering, as the work line draws; it is replaced in place by the run's own line.
struct StartingLine: View {
    var body: some View {
        HStack(spacing: Space.xs) {
            TypingDots().iconSlot()
            Text(ChatStatus.starting.word + "…").textRole(.footnote).lineLimit(1).modifier(Shimmer())
            Spacer(minLength: 0)
        }
        .frame(minHeight: Metric.stepRow)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(ChatStatus.starting.word)
        .accessibilityIdentifier("work.starting")
    }
}
