import Foundation

/// How much of the work log a chat shows (D9, §20): a pure view filter, default Hide all (item 1769, the web's
/// "What it is doing"). The table below is the
/// contract (PLAN.md §13 S6); `shows(_:mode:)` is it in code and `WorkLogTests` checks every cell.
///
/// | What                                   | Show all | Hide successful | Hide all | Zen    |
/// |----------------------------------------|----------|-----------------|----------|--------|
/// | command, read/edit, wait, search, web, screen step (succeeded) | row | hidden | hidden | hidden |
/// | the same, still running                | row      | row             | hidden   | hidden |
/// | a failed tool                          | row      | row             | hidden   | hidden |
/// | thinking (live as written, then the step's stored thinking) | row | row       | hidden   | hidden |
/// | plan                                   | card     | card            | card     | hidden |
/// | interim prose (not the run's last answer) | shown | shown           | shown    | hidden |
/// | the run's answer                       | shown    | shown           | shown    | shown  |
/// | run error, usage limit                 | shown    | shown           | shown    | shown  |
/// | asks and their decisions               | shown    | shown           | shown    | shown  |
/// | an ask nobody had to answer (`approval_auto` the policy allowed) | drawn only with `TranscriptLines.autoLines` on (item 3541), in every mode and the conversation; a refusal always, a yolo step never ||||
/// | the owner's words, Dot's notes         | shown    | shown           | shown    | shown  |
///
/// The plan is a card of the transcript this engine builds; the app's stream does not draw it (item 1880: the chat's ⋯
/// menu keeps it), and reads a Zen run's plan from every row. The helpers are no rows of the transcript (item 2677):
/// those at work stand under it while they work (`helpersAtWork`, item 4407), and the Helpers sheet lists them all; all
/// it says of a bot's run is the line of one that failed or was stopped (item 2719), a note shown in every mode.
///
/// The app draws two or more consecutive commands that ended well as one "Ran N commands" line that opens to them (item
/// 1769); a command at work or one that failed stands alone. This filter keeps each of them a row.
/// "Response streaming" off: the words and the thinking being written are not drawn; an answer appears once it is whole.
/// Hide all and Zen draw one live line under the last message instead of the steps (`workNow`, item 1769): what the run
/// does now ("Thinking", "Running swift test"); a tap on it shows the steps of the chat. Once a run ended, neither Hide
/// all nor Zen shows its steps, nor a "Worked for" line (item 2572); Show all and Hide successful fold them under it,
/// whatever `TranscriptLines.workTime` says (item 3541: the fold's header reads how long the work took, item 1904, and a
/// switch that starts off must not take it away). That switch only adds the line, as a fold of the hidden steps, to a
/// finished run in Hide all; Zen and the conversation never draw it. Fold steps (item 3575, on until turned off, as on
/// the web) says whether that fold starts closed; off, it starts open, and a stretch with a failed step starts open
/// either way in Show all and Hide successful.
/// The reactions that stand on the run's final answer show under it once the run ended (`endedAt`, item 2571).
public enum ToolCallMode: String, CaseIterable, Codable, Sendable {
    case showAll
    case hideSuccessful
    case hideAll
    case zen
}

/// How a tool call stands. `steered` is a call Dot's own rule turned another way (a `tool_result` with `steered`, item
/// 1722: a `delegate` sent to the team's agents instead): it did not run, and it did not fail.
public enum ToolState: Sendable, Equatable {
    case running
    case done
    case failed
    case steered
}

/// What kind of step a tool call is, for the fold's tally and the filter (read from the tool's name: Dot's own tools
/// and the Claude plan's).
public enum ToolKind: String, Sendable, Equatable, CaseIterable {
    case command
    case read
    case edit
    case search
    case wait
    case web
    case screen
    case helper
    case other

    public static func of(_ tool: String) -> ToolKind {
        let name: String = tool.lowercased()
        if helperWaitTools.contains(name) { return .helper }
        if name.hasPrefix("browser") || name.hasPrefix("safari") || holds(name, "fetch") || name.hasPrefix("web")
            || holds(name, "url")
        {
            return .web
        }
        if name.hasPrefix("screen") || name.hasPrefix("computer") || holds(name, "mouse") || holds(name, "keyboard")
            || name.hasPrefix("desktop")
        {
            return .screen
        }
        if holds(name, "wait") || name == "sleep" { return .wait }
        if holds(name, "search") || holds(name, "grep") || holds(name, "glob") || name.hasPrefix("find") { return .search }
        if holds(name, "write") || holds(name, "edit") || holds(name, "patch") || holds(name, "replace") { return .edit }
        if holds(name, "read") || name == "cat" || name.hasPrefix("list_") || name == "ls" || name == "view" { return .read }
        if holds(name, "shell") || holds(name, "bash") || holds(name, "terminal") || holds(name, "command") || name == "run" {
            return .command
        }
        return .other
    }

    /// `name.contains(part)`, asked of the bytes first: every tool call asks up to 17 parts of its name, three times,
    /// nearly all of them absent, and Foundation takes about ten times as long to say so. A yes is confirmed: a
    /// combining mark after the part makes it another letter to Foundation.
    private static func holds(_ name: String, _ part: String) -> Bool {
        // In the strings' own bytes: handing a short `String` to C as it is copies it, at five times the cost.
        var name: String = name
        var part: String = part
        let inBytes: Bool = name.withUTF8 { whole in
            part.withUTF8 { sought in memmem(whole.baseAddress, whole.count, sought.baseAddress, sought.count) != nil }
        }
        return inBytes && name.contains(part)
    }
}

/// One tool call of the work log: what it was asked (its arguments as lines), what it said back, how it stands, the
/// screenshots it returned (names under `/api/images/`). `waitsAwayUpTo` is set while a desktop batch waits for the
/// owner to step away from the Mac (`desktop_waiting_away` with no `desktop_away` after it, item 1890): the most seconds
/// it waits, which its row says instead of a bare spinner (item 2659); `nil` otherwise.
public struct ToolEntry: Sendable, Equatable, Hashable {
    public let id: String
    public let tool: String
    public let kind: ToolKind
    public let target: String
    public let args: String
    public let output: String
    public let state: ToolState
    public let images: [String]
    public let startedAt: Double
    public let endedAt: Double?
    public let waitsAwayUpTo: Double?
    /// The command line of a command's call, whole; empty for any other call (item 3999).
    public private(set) var command: String = ""
    /// What the call does in the few words its model gave it ("Run the policy tests"); empty when it gave none.
    public private(set) var title: String = ""
    /// The end of what a command at work printed so far (item 4021); empty once it ended, when `output` has it all.
    public private(set) var printed: String = ""
    /// How the work this call handed over stands (item 4407); `nil` for a call that handed none.
    public private(set) var handOver: HandOver?

    public init(
        id: String, tool: String, kind: ToolKind, target: String, args: String, output: String, state: ToolState, images: [String],
        startedAt: Double, endedAt: Double?, waitsAwayUpTo: Double?
    ) {
        self.id = id
        self.tool = tool
        self.kind = kind
        self.target = target
        self.args = args
        self.output = output
        self.state = state
        self.images = images
        self.startedAt = startedAt
        self.endedAt = endedAt
        self.waitsAwayUpTo = waitsAwayUpTo
    }

    /// The same call, waiting for the owner to step away for at most `seconds`, or no longer waiting (`nil`).
    public func waitingAway(_ seconds: Double?) -> ToolEntry {
        ToolEntry(
            id: id, tool: tool, kind: kind, target: target, args: args, output: output, state: state, images: images, startedAt: startedAt,
            endedAt: endedAt, waitsAwayUpTo: seconds
        ).saying(command: command, title: title).printing(printed)
    }

    /// The same call with the command it runs and the words its model gave it.
    public func saying(command: String, title: String) -> ToolEntry {
        var said: ToolEntry = self
        said.command = command
        said.title = title
        return said
    }

    /// The same call, whose work stands as `hand` says.
    public func handing(_ hand: HandOver?) -> ToolEntry {
        var asked: ToolEntry = self
        asked.handOver = hand
        return asked
    }

    /// The same call, at work, having printed `text` so far.
    public func printing(_ text: String) -> ToolEntry {
        var told: ToolEntry = self
        told.printed = text
        return told
    }
}

/// The desktop batch, whose step may wait for the owner to step away from the Mac (item 1890).
let desktopActTool: String = "desktop_act"

/// How many steps of each kind a fold holds: the words "read 3 files, ran 2 commands" are the app's.
public struct WorkTally: Sendable, Equatable, Hashable {
    public let counts: [ToolKind: Int]
    public let failed: Int

    public init(counts: [ToolKind: Int], failed: Int) {
        self.counts = counts
        self.failed = failed
    }

    /// The kinds with a count, in a fixed order (commands, reads, edits, searches, web, screen, waits, helpers, other).
    public var ordered: [(ToolKind, Int)] {
        let order: [ToolKind] = [.read, .command, .edit, .search, .web, .screen, .wait, .helper, .other]
        return order.compactMap { kind in counts[kind].flatMap { $0 > 0 ? (kind, $0) : nil } }
    }

    public static func of(_ tools: [ToolEntry]) -> WorkTally {
        var counts: [ToolKind: Int] = [:]
        for tool in tools { counts[tool.kind, default: 0] += 1 }
        return WorkTally(counts: counts, failed: tools.filter { $0.state == .failed }.count)
    }
}

/// A finished stretch of work folded to one line (plan §4.1): "Worked for 2m 14s · read 3 files, ran 2 commands".
/// `startsOpen`: whether it is drawn open — with Fold steps off (item 3575), or as one with a failed step is in Show
/// all and Hide successful; Hide all draws one only with the working-time switch on (items 2572 and 3541), Zen and
/// "Show steps" off draw none (item 2128). One of `versions` holds no work: the answers the run wrote before its last
/// (`withEarlierVersions`), in every way of showing the steps but Zen.
public struct WorkFold: Sendable, Equatable {
    public let id: String
    public let seconds: Int
    public let tally: WorkTally
    public let items: [TranscriptItem]
    public let startsOpen: Bool
    /// How many earlier answers it holds; 0 for a stretch of work.
    public let versions: Int

    public init(id: String, seconds: Int, tally: WorkTally, items: [TranscriptItem], startsOpen: Bool, versions: Int = 0) {
        self.id = id
        self.seconds = seconds
        self.tally = tally
        self.items = items
        self.startsOpen = startsOpen
        self.versions = versions
    }

    public var hasFailure: Bool { tally.failed > 0 }
}

/// A step of a run's plan.
public struct PlanStep: Sendable, Equatable, Hashable {
    public let text: String
    /// `pending`, `in_progress`, `done`, `failed`, `skipped`.
    public let status: String

    public init(text: String, status: String) {
        self.text = text
        self.status = status
    }
}

/// Who settled an ask, as far as the phone can tell: this phone, another screen, an automatic decider or nobody. It is
/// not how a question card ended: that is `QuestionCardState`, from the record's status and `decided_by` (item 2689).
public enum AskDecider: Sendable, Equatable, Hashable {
    /// The owner on this phone.
    case thisPhone
    /// The owner on the Mac, the web or another device.
    case elsewhere
    /// Answered without a person: the review model or a rule (`approval_auto`), by its name.
    case automatic(String)
    /// Nobody in time.
    case nobody
}

/// An ask left in the transcript where it was asked (plan §13 B1): pending while the dock holds it, then what was decided
/// and by whom.
/// The severity an anchor of a human check left to the owner has (item 4080), whose record is a hand-off's.
public let humanCheckSeverity: String = "human_check"

public struct AskAnchor: Sendable, Equatable, Hashable {
    public let id: String
    public let approvalId: String
    public let severity: String
    public let summary: String
    /// `pending`, `approved`, `denied`, `expired`, `left`.
    public let status: String
    public let decider: AskDecider?
    public let note: String
    /// The options of a question ask_user put while its run worked (item 2457), which the conversation draws as its
    /// choice card where it was asked; empty for any other ask, which keeps its one line.
    public var choices: [AskOption] = []
    /// Who decided it (`decided_by`, item 2689): `chat`, `replaced` and `agent` are the ends of a question card; `nil`
    /// while it waits, and from a daemon before the field.
    public var decidedBy: String?

    public init(
        id: String, approvalId: String, severity: String, summary: String, status: String, decider: AskDecider?, note: String,
        choices: [AskOption], decidedBy: String?
    ) {
        self.id = id
        self.approvalId = approvalId
        self.severity = severity
        self.summary = summary
        self.status = status
        self.decider = decider
        self.note = note
        self.choices = choices
        self.decidedBy = decidedBy
    }

    /// How the card ended, or that it still waits (item 2689): the one pure read the choice card folds with, as the web's
    /// `cardState` reads it. `nil` for a status this phone does not know.
    public var cardState: QuestionCardState? { questionCardState(status: status, decidedBy: decidedBy) }
}

/// Hosts a run's `scope_add` added to a bug bounty program's scope (a `scope_added` event, item 2215).
public struct AddedScope: Sendable, Equatable {
    public let program: String
    public let hosts: [String]

    public init(program: String, hosts: [String]) {
        self.program = program
        self.hosts = hosts
    }
}

/// One row of a chat's transcript, built from its projection (plan §4.1).
public indirect enum TranscriptItem: Sendable, Equatable, Identifiable {
    /// The owner's words: a run's goal or a message sent into a run. `delivery` is set while it is not yet plain;
    /// `files` are what came with them (item 1992: the photos, videos and files the message carried).
    case owner(id: String, text: String, delivery: Delivery?, files: [AttachedFile])
    /// A note of Dot's from another run, drawn as Dot's row.
    case note(id: String, text: String)
    /// A helper that worked in the background came back (item 2329): its report, folded to one line until opened. The
    /// report is what the helper wrote and who wrote it (item 2899), never the note's words to the model around it.
    case helperReport(id: String, report: HelperReport)
    /// What another agent of a group chat told the run while it worked (item 4342): who and what on one folded line, the
    /// agent's own words once opened; never the note's words to the model.
    case peerNote(id: String, note: PeerNote)
    /// A work order came back to the run that gave it (item 2451): who worked on it, its title and how it ended on one
    /// folded line, the agent's own words once opened; never the note's words to the model.
    case workReport(id: String, report: WorkReport)
    /// The result of a task the owner handled beside this chat's run, handed to it (item 2759): one line with the task's
    /// `title` alone, a tap opens its chat `thread` (item 4042); never the result nor the note's words to the model.
    case taskResult(id: String, title: String, thread: String)
    /// The chat started beside this run: the target is its thread, not its run or the run that emitted the event.
    case startedBeside(id: String, thread: String)
    /// The owner's hold on this run, or its release by a message or by taking the reaction back.
    case taskHold(id: String, held: Bool)
    /// The run's model could not answer and Dot went on with another (a `model_switched` event, item 2317): the model
    /// chosen, the one that answers now and why, as the daemon says it ("quota exhausted"). The web says it in the
    /// steps; without it the chat named the model chosen while another did the work.
    case modelSwitched(id: String, from: String, to: String, reason: String)
    /// The older part of the chat was summarised and not cleanly (a `compacted` event, item 3762): Dot may have lost some
    /// of it. A clean summary says nothing.
    case condensed(id: String, flaw: SummaryFlaw)
    /// The older part of the chat was summarised cleanly, with the prompt's estimated size before and after. Only
    /// developer mode's telling draws it (`flow`, item 4096).
    case compacted(id: String, before: Int?, after: Int?)
    /// The line of a run's work in developer mode's telling (item 4096).
    case runLine(RunLine)
    /// The end of a run the owner stopped, under a run's line that says the stop already (item 4096): what the stop left
    /// to say and the ways to go on.
    case stopped(id: String, detail: String)
    /// One of the owner's bots, run on a part this chat handed it, ended other than done (item 2719, the web's "<bot>
    /// failed" and "<bot> was stopped"): `status` is `failed` or `cancelled`. The helper's row is no line of the chat,
    /// and such a run has no answer of its own to show.
    case agentEnded(id: String, agentName: String, status: String)
    /// Dot's words; `writing` while they are still being written (the stream's live words). `endedAt` (epoch seconds)
    /// only on the run's final answer once the run ended: the row then has its footer (copy, reaction, the time).
    case answer(id: String, text: String, writing: Bool, endedAt: Double?)
    /// The model's thinking of a step: `live` while it is being written.
    case thought(id: String, text: String, live: Bool)
    case tool(ToolEntry)
    /// A page the run showed, kept at its event rather than folded into the steps.
    case page(id: String, page: ShownPage)
    /// A chart card the run showed (`show_cards`), kept at its event as a page is.
    case chart(id: String, chart: ShownChart)
    /// A products card the run showed (`show_cards`, item 2123), kept at its event as a chart is.
    case products(id: String, products: ShownProducts)
    /// A row of social posts the run showed (`show_cards`, kind `post`, item 2188): the posts next to each other in one
    /// call, kept at its event as a chart is.
    case posts(id: String, posts: ShownPosts)
    /// An action card the run showed (`show_cards`, kind `action`, item 2942): one button for a step only the owner can take,
    /// kept at its event as a chart is.
    case action(id: String, action: ShownAction)
    /// Hosts the run added to a program's scope (item 2215), kept at its event: one line with Remove.
    case scopeAdded(id: String, scope: AddedScope)
    /// The pictures a run made (`madeImages`, item 2432): one strip of them under its final answer once it ended, so
    /// that they are found without opening its steps. Names under `/api/images/`.
    case images(id: String, names: [String])
    /// The pictures of steps that are not drawn (item 3999): a screenshot, a picture the run looked at or one it is still
    /// making, where the step stood, so that hidden steps never hide a picture. Names under `/api/images/`.
    case seen(id: String, names: [String])
    /// The message a routine sent into the chat (a schedule's, a watcher's or a hook's run, owner 2026-11-27): one compact
    /// row, "Routine · <its title>", whose chevron shows the whole `prompt`; never an owner's bubble.
    case automation(id: String, title: String, prompt: String)
    /// Dot's first words as a run the owner started begins (a `first_words` event, item 2018): the fast model's line of what
    /// it looks at first, or empty for the words said at once ("Looking into it…"), which the app says in its language.
    /// Drawn in every way of showing the work and in the conversation: they are Dot's words, not a step; the run's own
    /// words take their place once it says them (`speakingOnce`, item 2573).
    case firstWords(id: String, text: String)
    /// The run's plan as a checklist, as it stands now.
    case plan(id: String, steps: [PlanStep])
    case decision(AskAnchor)
    case work(WorkFold)
    /// A run that ended other than done (`failed`, `cancelled`): the cause in one line; or one that waits on the owner
    /// (`waitingEnd`, item 2070): what it needs from them, every line of it (item 2835).
    case ended(id: String, status: String, detail: String)
    /// A run the Claude plan's usage limit stopped; `resetsAt` when the plan said (epoch seconds).
    case limit(id: String, resetsAt: Double?)
    /// The work orders a batch of the chat's runs handed out, as one card (item 4095, `placingOrders`).
    case workOrders(id: String, card: OrderCard)
    /// A task of the chat under the message it works on (item 4045, `taskRows`): how it stands, and a tap opens it.
    case task(id: String, line: ChatTaskLine)

    public var id: String {
        switch self {
        case .owner(let id, _, _, _), .note(let id, _), .helperReport(let id, _), .peerNote(let id, _), .workReport(let id, _), .taskResult(let id, _, _), .answer(let id, _, _, _), .thought(let id, _, _), .plan(let id, _), .ended(let id, _, _),
            .startedBeside(let id, _), .taskHold(let id, _), .limit(let id, _), .modelSwitched(let id, _, _, _), .condensed(let id, _), .compacted(let id, _, _), .stopped(let id, _), .agentEnded(let id, _, _), .automation(let id, _, _), .page(let id, _), .chart(let id, _), .products(let id, _), .posts(let id, _), .action(let id, _), .firstWords(let id, _), .scopeAdded(let id, _),
            .images(let id, _), .seen(let id, _), .workOrders(let id, _), .task(let id, _):
            id
        case .tool(let entry): entry.id
        case .decision(let anchor): anchor.id
        case .work(let fold): fold.id
        case .runLine(let line): line.id
        }
    }
}

/// What the transcript knows beside the chat's picture: the asks this phone answered (for "who answered").
public struct TranscriptContext: Sendable, Equatable {
    public let answeredHere: Set<String>

    public init(answeredHere: Set<String>) { self.answeredHere = answeredHere }
    public static let none: TranscriptContext = TranscriptContext(answeredHere: [])
}

/// The lines a chat may add and how a finished run's steps start, each its own switch on this phone (Settings ›
/// Chat › Messages, items 3541 and 3575; the web's `dot.autoLines`, `dot.workTime` and `dot.foldSteps`, kept in the
/// browser there). Kept in `UserDefaults` on the phone and never sent to the Mac.
public struct TranscriptLines: Sendable, Equatable {
    /// A line for each action the reviewer approved (`approval_auto` approved, not yolo), as a refusal already shows.
    public let autoLines: Bool
    /// The "Worked for …" line of a finished run in Hide all; the fold's header in Show all and Hide successful keeps
    /// it either way, and Zen and the conversation never draw it.
    public let workTime: Bool
    /// Whether a finished run's steps start folded under their "Worked for …" line (item 3575, on until turned off,
    /// as on the web); off, the fold starts open. A stretch with a failed step starts open either way in Show all and
    /// Hide successful, as it did before the switch. Zen and the conversation draw no fold for it to open.
    public let foldSteps: Bool
    /// The run whose steps stay as they stood while it worked though it ended, as the owner reads one of them (item 4375).
    public var unfolded: String? = nil

    public init(autoLines: Bool, workTime: Bool, foldSteps: Bool) {
        self.autoLines = autoLines
        self.workTime = workTime
        self.foldSteps = foldSteps
    }

    /// As the switches start: the two lines off, the steps folded.
    public static let asShipped: TranscriptLines = TranscriptLines(autoLines: false, workTime: false, foldSteps: true)
}

/// The transcript of a chat: its runs oldest first, each its goal, its steps as the stream told them (or, for an older
/// run the window holds without events, its goal and result), then the owner's messages not yet shown in their place.
/// A finished run's steps fold (`WorkFold`). Pure: `mode` and `streaming` (§20) only filter.
public func transcript(
    of chat: ChatProjection, pending: [PendingMessage], mode: ToolCallMode, streaming: Bool, context: TranscriptContext,
    lines: TranscriptLines = .asShipped
) -> [TranscriptItem] {
    transcript(of: chat, pending: pending, mode: mode, streaming: streaming, context: context, lines: lines, memo: TranscriptMemo())
}

/// `transcript(of:pending:mode:streaming:context:)` built with `memo`, the rows of each run kept from an earlier build
/// while what they are made of has not changed (item 2633): a chat streaming in its newest run builds that run alone,
/// not every run it holds. The same rows as without it.
public func transcript(
    of chat: ChatProjection, pending: [PendingMessage], mode: ToolCallMode, streaming: Bool, context: TranscriptContext,
    lines: TranscriptLines = .asShipped, memo: TranscriptMemo
) -> [TranscriptItem] {
    withTasks(
        of: chat, context: context, memo: memo,
        builtRuns(of: chat, streaming: streaming, context: context, autoLines: lines.autoLines, memo: memo)
            .map { ($0.run, $0.shaped(mode, workTime: lines.workTime, foldSteps: lines.foldSteps, folds: $0.run.id != lines.unfolded)) })
        + pending.map { .owner(id: "p:\($0.key)", text: $0.text, delivery: $0.delivery, files: []) }
}

/// `transcript(...memo:)` as developer mode tells it (item 4096): each run's work under one line (`flowed`), its steps
/// never folded into "Worked for" stretches.
public func flow(
    of chat: ChatProjection, pending: [PendingMessage], mode: ToolCallMode, streaming: Bool, context: TranscriptContext,
    lines: TranscriptLines, memo: TranscriptMemo
) -> [TranscriptItem] {
    let built: [MemoRun] = builtRuns(of: chat, streaming: streaming, context: context, autoLines: lines.autoLines, memo: memo)
    return withTasks(
        of: chat, context: context, memo: memo,
        built.enumerated().map {
            ($1.run, $1.flowed(mode, foldSteps: lines.foldSteps, newest: $0 == built.count - 1, folds: $1.run.id != lines.unfolded))
        })
        + pending.map { .owner(id: "p:\($0.key)", text: $0.text, delivery: $0.delivery, files: []) }
}

/// The rows of the chat's runs, `blocks` by when each began, with those of its tasks between them (item 4045).
private func withTasks(
    of chat: ChatProjection, context: TranscriptContext, memo: TranscriptMemo, _ blocks: [(run: RunRecord, items: [TranscriptItem])]
) -> [TranscriptItem] {
    memo.fileSources = [:]
    for block in blocks { memo.recordFileSource(of: block.run, rows: block.items) }
    return withoutOwnTaskNotes(placing(taskRows(of: chat, context: context, memo: memo), among: blocks), in: chat)
}

/// A run's rows and whether it is over, for the transcript's filter and fold.
struct BuiltRun {
    let rows: [Built]
    let finished: Bool
    let times: RunTimes
}

/// Which events a run's timeline holds, in three numbers: a timeline only grows (`RunTimeline.adding`), so another
/// event, an early one too, changes its count.
struct TimelineMark: Equatable {
    let count: Int
    let first: Int
    let last: Int

    init(_ timeline: RunTimeline?) {
        count = timeline?.events.count ?? 0
        first = timeline?.events.first?.id ?? 0
        last = timeline?.events.last?.id ?? 0
    }
}

/// Everything one run's rows are built from (`builtRuns`): while it is the same, its rows are.
struct RunInputs: Equatable {
    let stored: StoredInputs
    let writing: String?
    let thinking: LiveThought?
    /// What its commands at work printed so far, by call.
    let printing: [String: String]
}

/// What a run's rows are built from but for what comes live: the words and the thinking being written, which only add
/// rows at the end (`liveRows`), and what a command prints, which its own row takes (`printed`). While it is the same,
/// `StoredRows` are, so a streamed word reads none of the run's events (item 3644).
struct StoredInputs: Equatable {
    let run: RunRecord
    let timeline: TimelineMark
    /// The owner's spoken line of a Talk call while the run is open (item 2886), in place of its goal.
    let heard: HeardLine?
    let helpers: [HelperView]
    let schedules: [ChatSchedule]
    let shown: [EventRecord]
    let context: TranscriptContext
    /// Whether approved automatic decisions are rows (item 3541); the working-time line is shaping alone.
    let autoLines: Bool
    /// The timelines of the runs it delegated to: their pictures and the ends of their bots are among its rows.
    let delegated: [TimelineMark]
    /// Its helpers whose end a work order's report tells.
    let reported: [String]
}

/// What `storedRows` holds after the last event of a run at work, so that an event stored at the run's end is read alone
/// and not after all that came before it (item 4438). The rows are as the events gave them, before the settling at the
/// end of `storedRows`, which reads them all each time.
struct RowWalk {
    let inputs: StoredInputs
    /// The events read, in order.
    let events: [EventRecord]
    let items: [Built]
    let calls: [String: Int]
    let handed: [String: HandOverAsk]
    let asks: [String: Int]
    let planAt: Int?
    let stepOf: [String: Int]
    let finishing: [String: String]
    let answersAt: [Int]

    /// The kinds that change rows made before them: a run's end, a hold beside its note, and what tells that a message
    /// was read.
    private static let lookBack: Set<String> = ["run_finished", "reaction_hold", "reaction_hold_ended", "steer", "steer_seen"]

    /// Whether the rows of `next` are these with the events after them read: nothing else the rows are made of changed,
    /// the events only grew at their end (a late one stands between them, a rewind takes some away), and none of the new
    /// ones changes an earlier row.
    func leads(to next: [EventRecord], of now: StoredInputs) -> Bool {
        guard inputs.run == now.run, inputs.heard == now.heard, inputs.schedules == now.schedules, inputs.context == now.context,
            inputs.autoLines == now.autoLines, next.starts(with: events),
            !next[events.count...].contains(where: { Self.lookBack.contains($0.kind) })
        else { return false }
        // A message that waits for a step's end is read with the next result or reply.
        return !items.contains { if case .owner(_, _, .readsAfterStep, _) = $0.item { true } else { false } }
    }
}

/// One run's rows from what is stored of it, before its live words, its bots' ends and its pictures take their places.
final class StoredRows {
    let rows: [Built]
    /// When its newest event came: the live rows stand there.
    let newest: Double
    let ended: [Built]
    let images: [String]
    let finished: Bool
    let times: RunTimes
    /// Where the walk of the run's events stood, for the next one to go on from; `nil` once the run ended.
    let walk: RowWalk?
    /// How many events were read into rows for it, for the tests that hold the cost.
    let eventsRead: Int

    init(
        rows: [Built], newest: Double, ended: [Built], images: [String], finished: Bool, times: RunTimes, walk: RowWalk?, eventsRead: Int
    ) {
        self.rows = rows
        self.newest = newest
        self.ended = ended
        self.images = images
        self.finished = finished
        self.times = times
        self.walk = walk
        self.eventsRead = eventsRead
    }

    /// The run's rows with what comes live of it. Pure.
    func with(_ inputs: RunInputs) -> BuiltRun {
        let run: RunRecord = inputs.stored.run
        let live: [Built] = liveRows(of: run, at: newest, ended: finished, thinking: inputs.thinking, writing: inputs.writing)
        let all: [Built] = withAgentsEnded(printed(rows, inputs.printing) + live, ended: ended)
        return BuiltRun(rows: withMadeImages(all, run: run.id, names: images), finished: finished, times: times)
    }
}

/// One run's rows as last built, with what they were built from and the shapes asked of them.
final class MemoRun {
    let inputs: RunInputs
    let stored: StoredRows
    let built: BuiltRun
    private var byMode: [String: [TranscriptItem]] = [:]
    private var talked: [TranscriptItem]?

    init(inputs: RunInputs, stored: StoredRows) {
        self.inputs = inputs
        self.stored = stored
        built = stored.with(inputs)
    }

    var run: RunRecord { inputs.stored.run }

    /// The run's rows filtered by `mode` and folded (`shaped`), each mode and switch once.
    func shaped(_ mode: ToolCallMode, workTime: Bool, foldSteps: Bool, folds: Bool) -> [TranscriptItem] {
        let key: String = "\(mode.rawValue)|\(workTime)|\(foldSteps)|\(folds)"
        if let kept = byMode[key] { return kept }
        let made: [TranscriptItem] = DotEngine.shaped(
            built.rows, finished: built.finished && folds, mode: mode, workTime: workTime, foldSteps: foldSteps)
        byMode[key] = made
        return made
    }

    /// The run's rows as developer mode tells them (`flowed`), each mode and switch once.
    func flowed(_ mode: ToolCallMode, foldSteps: Bool, newest: Bool, folds: Bool) -> [TranscriptItem] {
        let key: String = "flow|\(mode.rawValue)|\(foldSteps)|\(newest)|\(folds)"
        if let kept = byMode[key] { return kept }
        let made: [TranscriptItem] = DotEngine.flowed(
            built.rows, run: inputs.stored.run.id, times: built.times, mode: mode, foldSteps: foldSteps, newest: newest, folds: folds)
        byMode[key] = made
        return made
    }

    /// The run's rows as the conversation tells them (`conversed`), once.
    func conversed() -> [TranscriptItem] {
        if let talked { return talked }
        let made: [TranscriptItem] = DotEngine.conversed(built.rows)
        talked = made
        return made
    }
}

/// The chat and visible run a row's files belong to, before the chat and its tasks are interleaved.
public struct TranscriptFileSource: Equatable, Sendable {
    public let thread: String
    public let run: String
}

/// The rows of a chat's runs from its last build (item 2633), for `transcript(...memo:)` and `conversation(...memo:)`:
/// one per chat screen, used on one actor. A run whose inputs changed is built again; a run no longer held is let go.
public final class TranscriptMemo {
    public internal(set) var fileSources: [String: TranscriptFileSource] = [:]

    func recordFileSource(of run: RunRecord, rows: [TranscriptItem]) {
        let source = TranscriptFileSource(thread: run.threadId, run: run.id)
        for row in rows { fileSources[row.id] = source }
    }

    var runs: [String: MemoRun] = [:]
    /// The same of the chat's tasks' runs (item 4045).
    var tasks: [String: MemoRun] = [:]
    var reported: (marks: [String: TimelineMark], ids: Set<String>)?

    public init() {}

    /// The attempts a report tells (`reportedAttempts`), read again only once a timeline of the chat changed.
    func reportedAttempts(in timelines: [String: RunTimeline]) -> Set<String> {
        let marks: [String: TimelineMark] = timelines.mapValues(TimelineMark.init)
        if let reported, reported.marks == marks { return reported.ids }
        let ids: Set<String> = timelines.values.reduce(into: Set<String>()) { found, timeline in found.formUnion(DotEngine.reportedAttempts(timeline.events)) }
        reported = (marks, ids)
        return ids
    }
}

/// The chat's runs, oldest first, each as its rows (`runItems`), kept in `memo` and taken from it while their inputs
/// are the same. Pure but for the memo.
private func builtRuns(
    of chat: ChatProjection, streaming: Bool, context: TranscriptContext, autoLines: Bool, memo: TranscriptMemo
) -> [MemoRun] {
    // The pages read with "Load earlier activity" go before the view's window: the chat's own runs of them, as the web
    // takes them; a helper's run there belongs to a run of the chat (its parent may sit on the page not read yet).
    let listed: [RunRecord] =
        chat.view.map { ownRuns(in: chat.earlier.filter { $0.parentRunId == nil } + $0.runs, helperRunIds: $0.helpers.map(\.runId)) } ?? []
    // A run the stream told of (its `run_queued`) before the view was read again shows at once (the send's first event).
    let known: Set<String> = Set(listed.map(\.id)).union((chat.view?.helpers ?? []).map(\.runId))
    let told: [RunRecord] = chat.runs.compactMap { id, timeline in
        guard !known.contains(id), let first: EventRecord = timeline.events.first, first.kind == "run_queued",
            first.data["parent_run_id"] == nil || first.data["parent_run_id"] == .null
        else { return nil }
        var run: RunRecord = RunRecord(
            id: id, threadId: chat.threadId, goal: first.data["goal"]?.string ?? "", mode: "", model: "", status: "running",
            createdAt: first.ts, finishedAt: nil, result: "", parentRunId: nil, source: "", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        run.goesOn = first.data["goes_on"]?.bool
        return run
    }
    let runs: [RunRecord] = (listed + told).sorted { $0.createdAt < $1.createdAt }
    let helpers: [HelperView] = chat.view?.helpers ?? []
    let shown: [String: [EventRecord]] = Dictionary(grouping: chat.shownEvents, by: \.runId)
    // A work order's attempt whose report the chat holds is told by that report alone (item 2588): the report may be in
    // another run of the chat than the attempt's lead, when the lead had ended and a newer run read the note.
    let reported: Set<String> = memo.reportedAttempts(in: chat.runs)
    let schedules: [ChatSchedule] = chat.view?.schedules ?? []
    let built: [MemoRun] = runs.map { run in
        let own: [HelperView] = helpers.filter { $0.parentRunId == run.id }
        let delegated: [String] = delegatedRuns(of: run.id, helpers: helpers)
        let stored: StoredInputs = StoredInputs(
            run: run, timeline: TimelineMark(chat.runs[run.id]), heard: chat.heard[run.id], helpers: own, schedules: schedules,
            shown: shown[run.id] ?? [], context: context, autoLines: autoLines, delegated: delegated.map { TimelineMark(chat.runs[$0]) },
            reported: own.map(\.runId).filter(reported.contains))
        let inputs: RunInputs = RunInputs(
            stored: stored, writing: streaming ? chat.writing[run.id] : nil, thinking: streaming ? chat.thinking[run.id] : nil,
            printing: chat.printing[run.id] ?? [:])
        let kept: MemoRun? = memo.runs[run.id]
        if let kept, kept.inputs == inputs { return kept }
        if let kept, kept.inputs.stored == stored {
            let made: MemoRun = MemoRun(inputs: inputs, stored: kept.stored)
            memo.runs[run.id] = made
            return made
        }
        // The pictures of the run and of the runs it delegated to, as far as the chat holds their events.
        let events: [EventRecord] = ([run.id] + delegated).flatMap { chat.runs[$0]?.events ?? [] }
        let made: MemoRun = MemoRun(
            inputs: inputs,
            stored: storedRows(
                stored, timeline: chat.runs[run.id], from: kept?.stored.walk, ended: agentEndedRows(own.filter { !reported.contains($0.runId) }),
                images: madeImages(of: run.id, events: events)))
        memo.runs[run.id] = made
        return made
    }
    let held: Set<String> = Set(runs.map(\.id))
    memo.runs = memo.runs.filter { held.contains($0.key) }
    return built
}

/// The tool whose pictures a run made (item 1969): the strip under the answer holds what it gave back.
public let generatedPictureTool: String = "generate_image"

/// The pictures run `run` made, for the strip under its answer (item 2432): the names `generate_image` gave back in its
/// results that succeeded, among `events` (the run's own and those of the runs it delegated to), in the order they were
/// made, each once; none until the run ended (its own `run_finished` is among them). A picture the run only read
/// (`read_file` of a PNG) or a screenshot is no picture it made. Pure.
public func madeImages(of run: String, events: [EventRecord]) -> [String] {
    guard events.contains(where: { $0.runId == run && $0.kind == "run_finished" }) else { return [] }
    let made: [EventRecord] = events.filter { event in
        event.kind == "tool_result" && event.data["tool"]?.string == generatedPictureTool && event.data["ok"]?.bool == true
    }
    var seen: Set<String> = []
    return made.sorted { ($0.ts, $0.id) < ($1.ts, $1.id) }.flatMap { ($0.data["images"]?.array ?? []).compactMap(\.string) }.filter {
        seen.insert($0).inserted
    }
}

/// The runs `run` delegated to, theirs too, among `helpers`. Pure.
public func delegatedRuns(of run: String, helpers: [HelperView]) -> [String] {
    var found: [String] = []
    var parents: Set<String> = [run]
    while true {
        let next: [String] = helpers.filter { $0.parentRunId.map(parents.contains) ?? false }.map(\.runId).filter { !found.contains($0) && $0 != run }
        guard !next.isEmpty else { return found }
        found += next
        parents = Set(next)
    }
}

/// `rows` with the strip of `names` right under the run's final answer, or after its last row when it has none; `rows`
/// as they are when it made no picture. Pure.
func withMadeImages(_ rows: [Built], run: String, names: [String]) -> [Built] {
    guard !names.isEmpty else { return rows }
    let at: Int = rows.lastIndex { $0.category == .answer(final: true) }.map { $0 + 1 } ?? rows.count
    let time: Double = at > 0 ? rows[at - 1].end : 0
    var placed: [Built] = rows
    placed.insert(Built(item: .images(id: "img:\(run)", names: names), category: .images, start: time, end: time), at: at)
    return placed
}

/// The ends of the owner's bots among `helpers`, from the view each carries and at the time each ended (items 2719 and
/// 2738): a bot's run that ended `failed` or `cancelled` has no answer of its own, and the helper's row is no line of the
/// chat, so this line is all the chat says of it. A run is a bot's when the view names the bot (`agentName`, its
/// `run_queued`'s `agent_name`): a helper a bot's own run delegated to carries the bot's id too (item 553) and names none.
/// Read from the view rather than from the run's events, so a chat opened again says it as the stream did. Pure.
func agentEndedRows(_ helpers: [HelperView]) -> [Built] {
    helpers.compactMap { helper in
        guard let name: String = helper.agentName, !name.isEmpty, helper.status == "failed" || helper.status == "cancelled"
        else { return nil }
        let at: Double = helper.finishedAt ?? helper.startedAt
        return Built(item: .agentEnded(id: "ae:\(helper.runId)", agentName: name, status: helper.status), category: .note, start: at, end: at)
    }
}

/// The runs of the work orders' attempts whose end a report among `events` (the chat's) tells (item 2588): the report
/// says who did which order and how it ended, so the line of such a run's end is not drawn beside it, one end drawn
/// twice (the owner's shot of 2026-12-04). A report written before it named its run, or a stuck order's, names none: the
/// line stays. Pure.
func reportedAttempts(_ events: [EventRecord]) -> Set<String> {
    Set(events.filter { $0.kind == "steer" }.compactMap { WorkReport(steer: $0.data)?.attemptRunId })
}

/// `rows` with each of `ended` put at its time: after every row that began before it, so a bot's end stands where it
/// came, before the lead's words on it. Pure.
func withAgentsEnded(_ rows: [Built], ended: [Built]) -> [Built] {
    var merged: [Built] = rows
    for row in ended.sorted(by: { $0.start < $1.start }) {
        let at: Int = merged.firstIndex { $0.start > row.start } ?? merged.count
        merged.insert(row, at: at)
    }
    return merged
}

/// The transcript of "Show steps" off (items 1915, 1976 and 2128): the chat told as a conversation, as Grok Bot tells
/// its work. The owner's words, Dot's words (those on the way to its calls too, which stay where they were said), the
/// asks, Dot's notes and how runs ended; no step of any kind, while the run works or once it ended: no call (a failed
/// one neither), no thought and no "Worked for" fold (the owner's test of 2026-11-28: with Show steps off, tool calls
/// still showed, behind the fold and in the helpers' row, which no way of showing the work draws since item 2677). A
/// picture a step gave back stays in sight without its step (item 3999). The
/// one live line says what the run does; the steps are a switch away, the chat's own Show steps in its This chat sheet. The plan stays as its one
/// row, which the stream never draws: the chat's ⋯ menu reads it. Pure.
public func conversation(
    of chat: ChatProjection, pending: [PendingMessage], streaming: Bool, context: TranscriptContext, lines: TranscriptLines = .asShipped
) -> [TranscriptItem] {
    conversation(of: chat, pending: pending, streaming: streaming, context: context, lines: lines, memo: TranscriptMemo())
}

/// `conversation(of:pending:streaming:context:)` built with `memo` (`transcript(...memo:)`).
public func conversation(
    of chat: ChatProjection, pending: [PendingMessage], streaming: Bool, context: TranscriptContext, lines: TranscriptLines = .asShipped,
    memo: TranscriptMemo
) -> [TranscriptItem] {
    // Approved lines follow their switch here too; the working-time line never stands in the conversation (item 3541).
    withTasks(
        of: chat, context: context, memo: memo,
        builtRuns(of: chat, streaming: streaming, context: context, autoLines: lines.autoLines, memo: memo).map { ($0.run, $0.conversed()) })
        + pending.map { .owner(id: "p:\($0.key)", text: $0.text, delivery: $0.delivery, files: []) }
}

/// The rows of one run in the conversation (`conversation`): every row but its steps. Pure.
func conversed(_ built: [Built]) -> [TranscriptItem] {
    speakingOnce(
        keepingPictures(built) { row in
            switch row.category {
            case .tool, .thought, .compaction: false
            default: true
            }
        }
    ).map(\.item)
}

/// The rows of `built` that `shows` keeps, with the pictures of the steps it hides where those steps stood (item 3999):
/// one strip for hidden steps with no row between them. A picture the strip under the answer holds is not shown twice.
/// Pure.
func keepingPictures(_ built: [Built], shows: (Built) -> Bool) -> [Built] {
    var placed: Set<String> = Set(built.flatMap { if case .images(_, let names) = $0.item { names } else { [String]() } })
    var out: [Built] = []
    for row in built {
        if shows(row) {
            out.append(row)
            continue
        }
        guard case .tool(let entry) = row.item else { continue }
        let names: [String] = entry.images.filter { placed.insert($0).inserted }
        guard !names.isEmpty else { continue }
        if let last: Built = out.last, case .seen(let id, let before) = last.item {
            out[out.count - 1] = Built(item: .seen(id: id, names: before + names), category: .images, start: last.start, end: row.end)
        } else {
            out.append(Built(item: .seen(id: "seen:\(entry.id)", names: names), category: .images, start: row.start, end: row.end))
        }
    }
    return out
}

/// `rows` (one run's, as drawn) without Dot's first words once the run's own words are among them (item 2573): the
/// line said at once ("Looking into it…") holds the place of Dot's reply, and the reply, streamed or stored, takes it,
/// so the owner reads one message of Dot's for their one message, never the line and then the answer. A run that says
/// nothing of its own (stopped or failed before it spoke) keeps them. Pure.
func speakingOnce(_ rows: [Built]) -> [Built] {
    let speaks: Bool = rows.contains { row in
        switch row.category {
        case .answer, .writing: true
        default: false
        }
    }
    return speaks ? rows.filter { $0.category != .firstWords } : rows
}

/// The reaction target of an answer: its run and the message key the daemon names it by (`answer`, `step-N`).
public func reactionTarget(of answerId: String, in chat: ChatProjection) -> (run: String, message: String)? {
    if answerId.hasPrefix("r:") { return (String(answerId.dropFirst(2)), "answer") }
    guard answerId.hasPrefix("a:"), let eventId: Int = Int(answerId.dropFirst(2)) else { return nil }
    for (run, timeline) in chat.runs {
        if let event: EventRecord = timeline.event(id: eventId), let step: Int = event.data["step"]?.int, step > 0 {
            return (run, "step-\(step)")
        }
    }
    return nil
}

/// The reactions a message shows on: those the Mac holds, with the ones this phone put on or took off that are still on
/// their way (item 3639: a second tap with no link takes the reaction off again). Pure.
public func reactionsOn(_ held: [ReactionRecord], run: String, message: String, outbox: [OutboxItem]) -> Set<String> {
    var on: Set<String> = Set(held.filter { $0.runId == run && $0.message == message }.map(\.reaction))
    for item in outbox {
        guard case .react(run, _, message, let reaction, let puts) = item.action else { continue }
        if puts { on.insert(reaction) } else { on.remove(reaction) }
    }
    return on
}

// MARK: Building one run

/// What a row is, for the filter (the table above).
/// What is wrong with a summary of the older part of a chat (item 3762).
public enum SummaryFlaw: Sendable, Equatable {
    /// No model wrote one: only the newest part of those messages was kept, as it was.
    case unwritten
    /// The check of the summary found a part missing, or a name the chat never had.
    case unsure

    /// The flaw a `compacted` event tells of; `nil` for a clean summary.
    init?(_ event: EventRecord) {
        if event.data["method"]?.string == "mechanical" {
            self = .unwritten
        } else if event.data["check"]?["ok"]?.bool == false {
            self = .unsure
        } else {
            return nil
        }
    }
}

enum Category: Equatable {
    case owner
    case note
    case tool(ToolState)
    case plan
    case answer(final: Bool)
    case writing
    case thought
    case decision
    case runEnd
    case page
    case firstWords
    case images
    case compaction
    /// An answer the run wrote before its last, or the line of several: in the chat in every mode but Zen (item 4416).
    case version
}

/// A row with what the filter and the fold need: its category and when it began and ended.
struct Built: Equatable {
    var item: TranscriptItem
    var category: Category
    var start: Double
    var end: Double
}

/// The files a message carried, as the daemon's `attachments` and `steer` events tell them (`agent.attachments.attachment_summary`);
/// one that cannot be read is left out.
func attachedFiles(_ value: JSONValue?) -> [AttachedFile] {
    (value?.array ?? []).compactMap { file in
        guard let id: String = file["id"]?.string, let name: String = file["name"]?.string else { return nil }
        return AttachedFile(id: id, name: name, kind: file["kind"]?.string ?? "", size: file["size"]?.int ?? 0)
    }
}

private func hasEnded(_ timeline: RunTimeline?) -> Bool {
    timeline?.events.contains { $0.kind == "run_finished" } ?? false
}

/// The sources of the runs a routine started, not the owner: a schedule's firing (a hook's too) and a watcher's.
let routineSources: Set<String> = ["schedule", "watcher"]

/// The kinds the chat's view sends of runs whose events the phone has not read (`shown_events`): pages, cards and the owner's task history.
let shownKinds: Set<String> = ["page_shown", "cards_shown", "started_beside", "reaction_hold", "reaction_hold_ended"]

/// The title of a routine's message: the name of the chat's schedule that sends these words, else of its one schedule,
/// else the words' first sentence (`shortTitle`). Pure.
func routineTitle(goal: String, schedules: [ChatSchedule]) -> String {
    if let named = schedules.first(where: { $0.goal == goal }) ?? (schedules.count == 1 ? schedules.first : nil), !named.name.isEmpty {
        return named.name
    }
    return shortTitle(goal)
}

/// The opening row of `run`: a helper report's note (item 1351), a routine's compact row, or the owner's goal (or
/// live spoken line); empty when `run` follows a reaction (item 844), welcomes a new agent (items 993 and 1881) or goes
/// on from an earlier run with its goal (item 4044). Pure.
private func openingItems(of run: RunRecord, heard: HeardLine?, schedules: [ChatSchedule]) -> [Built] {
    // A run a helper's report started (item 1351) begins with Dot's note, not the owner's words; one a routine started
    // with the routine's row.
    let opening: TranscriptItem =
        run.source == "helper_report"
        ? .helperReport(id: "u:\(run.id)", report: HelperReport(note: run.goal))
        : routineSources.contains(run.source)
            ? .automation(id: "u:\(run.id)", title: routineTitle(goal: run.goal, schedules: schedules), prompt: run.goal)
            : .owner(id: "u:\(run.id)", text: heard?.text ?? messageWords(run.goal), delivery: nil, files: [])
    // A run that follows the owner's reaction (item 844) draws no message of the owner's: the reaction stands on its message.
    // Nor does an agent's first meeting (item 993, source `welcome`): its goal is Dot's words to the agent, and the agent
    // speaks first (item 1881). A run that goes on from an earlier one with its goal (item 4044) would draw the message
    // that already stands before it a second time.
    return run.followsReaction != nil || run.source == "welcome" || run.carriesEarlierGoal
        ? [] : [
            Built(
                item: opening, category: run.source == "helper_report" ? .note : .owner, start: run.createdAt,
                end: run.createdAt)
        ]
}

/// The events `runItems` walks: the timeline's own events, plus any sparse `shown_events`
/// not already in `timeline`, sorted by event id without treating their sparse ids as the run's cursor. Pure.
private func runEvents(timeline: RunTimeline?, shownEvents: [EventRecord]) -> [EventRecord] {
    let held: [EventRecord] = timeline?.events ?? []
    // A defective frame can mark an id as read without holding its record. The sparse view may recover it.
    var added: Set<Int> = []
    let extra: [EventRecord] = shownEvents.filter {
        $0.id > 0 && shownKinds.contains($0.kind) && timeline?.event(id: $0.id) == nil && added.insert($0.id).inserted
    }
    return extra.isEmpty ? held : (held + extra).sorted { $0.id < $1.id }
}

/// Only transitions of this run that the conversation can tell. A lapse closes the hold but does not resume the work.
private func holdTransitions(_ events: [EventRecord]) -> [Int: Bool] {
    var held: Bool = false
    var rows: [Int: Bool] = [:]
    for event in events {
        if event.kind == "reaction_hold", !held {
            held = true
            rows[event.id] = true
        } else if event.kind == "reaction_hold_ended", held {
            held = false
            if let reason = event.data["reason"]?.string, reason == "message" || reason == "released" {
                rows[event.id] = false
            }
        }
    }
    return rows
}

/// A standalone reaction note as `steer_event` and `reaction_words.steer_note` write it (or the queue's RELEASE_NOTE).
/// A burst may carry other reactions despite its hold/release act: retain its whole note, as well as an owner's words
/// or any unrecognised format, instead of guessing at the parts of its text.
private func holdReactionNote(_ event: EventRecord) -> String? {
    guard event.kind == "steer", event.data["vouches"]?.bool == false,
        event.data["owner_text"]?.string == nil, event.data["source"]?.string == nil,
        event.data["of_dot"]?.bool != true, event.data["of_peer"]?.bool != true,
        event.data["files"]?.array?.isEmpty == true, let text = event.data["text"]?.string
    else { return nil }
    switch event.data["reaction"]?.string {
    case "hold" where text.hasPrefix("[system note] The owner reacted ✋ to your message «"): return "hold"
    case "release" where text.hasPrefix("[system note] The owner took back their ✋ on your message «"): return "release"
    case "release" where text == "[system note] The owner wrote in this chat; their message waits in its queue for after this run. Go on with what you were doing.": return "release"
    default: return nil
    }
}

/// Suppress a standalone note only beside the actual row that replaces it. The loop emits steer then hold; the
/// Claude harness emits hold then steer. Reaction notifications and private loop snapshots may be between them;
/// another message/step breaks the pair. Without a hold row (as on OpenCode) the note stays as it was.
private func holdCompanionIDs(_ events: [EventRecord], transitions: [Int: Bool]) -> Set<Int> {
    guard !transitions.isEmpty else { return [] }
    let relevant = events.filter { !["reaction_added", "reaction_removed", "loop_state"].contains($0.kind) }
    func matches(_ note: EventRecord, _ transition: EventRecord) -> Bool {
        guard note.runId == transition.runId, let held = transitions[transition.id] else { return false }
        let act = holdReactionNote(note)
        return held ? act == "hold" : act == "release" && transition.data["reason"]?.string == "released"
    }
    var companions: Set<Int> = []
    for (first, second) in zip(relevant, relevant.dropFirst()) {
        if matches(first, second) { companions.insert(first.id) }
        if matches(second, first) { companions.insert(second.id) }
    }
    return companions
}

/// The rows of one run before mode filtering and folding, built from its record and its stored events: those after
/// `earlier` alone when it leads to them, all of them otherwise, to the same rows. Pure.
func storedRows(_ inputs: StoredInputs, timeline: RunTimeline?, from earlier: RowWalk?, ended: [Built], images: [String]) -> StoredRows {
    let run: RunRecord = inputs.run
    let context: TranscriptContext = inputs.context
    let events: [EventRecord] = runEvents(timeline: timeline, shownEvents: inputs.shown)
    let kept: RowWalk? = earlier.flatMap { $0.leads(to: events, of: inputs) ? $0 : nil }
    var items: [Built] = kept?.items ?? openingItems(of: run, heard: inputs.heard, schedules: inputs.schedules)
    var calls: [String: Int] = kept?.calls ?? [:]
    // Whom each call that handed work over asked, by its row's id.
    var handed: [String: HandOverAsk] = kept?.handed ?? [:]
    var asks: [String: Int] = kept?.asks ?? [:]
    var planAt: Int? = kept?.planAt
    // The step each of Dot's words came from, by its row's id: the run's end names the steps its answer restates.
    var stepOf: [String: Int] = kept?.stepOf ?? [:]
    // The answers of the finish calls, by call, until the run's end brings the answer itself (item 4300).
    var finishing: [String: String] = kept?.finishing ?? [:]
    let answerID: String = "r:\(run.id)"
    // Where the finished answers stand: looking for them among the rows with each call and reply was most of a long build.
    var answersAt: [Int] = kept?.answersAt ?? []
    let over: Bool = events.contains { $0.kind == "run_finished" }
    let holds = holdTransitions(events)
    let holdCompanions = holdCompanionIDs(events, transitions: holds)
    let unread: ArraySlice<EventRecord> = events[(kept?.events.count ?? 0)...]
    for event in unread {
        switch event.kind {
        case "first_words":
            // The fast model's line takes the place of the words said at once: one row a run.
            let text: String = event.data["text"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            let row: Built = Built(item: .firstWords(id: "fw:\(run.id)", text: text), category: .firstWords, start: event.ts, end: event.ts)
            if let at: Int = items.firstIndex(where: { $0.category == .firstWords }) {
                items[at] = Built(item: row.item, category: .firstWords, start: items[at].start, end: items[at].end)
            } else {
                items.append(row)
            }
        case "assistant":
            let thought: String = event.data["thinking"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if !thought.isEmpty {
                let step: Int = event.data["step"]?.int ?? event.id
                items.append(Built(item: .thought(id: "th:\(run.id):\(step)", text: thought, live: false), category: .thought, start: event.ts, end: event.ts))
            }
            // Without a call's markup, as the answer is (item 4042): the end drops words that say the answer again.
            let text: String = withoutCallMarkup(event.data["text"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "")
            // Words said behind a finished answer close the turn; the run's end tells whether they stay.
            guard !text.isEmpty, over || answersAt.isEmpty else { continue }
            if let step: Int = event.data["step"]?.int { stepOf["a:\(event.id)"] = step }
            items.append(Built(item: .answer(id: "a:\(event.id)", text: text, writing: false, endedAt: nil), category: .answer(final: false), start: event.ts, end: event.ts))
        case "tool_call":
            guard let step: HelperStep = helperStep(of: event) else { continue }
            // A call after a finished answer: the check sent the run back to its work, and that answer is not its last.
            if let at: Int = answersAt.popLast() { items[at] = passedOver(items[at], at: event.id) }
            // An ask and a plan stand as their own rows (the anchor, the checklist): their tool calls are not drawn twice.
            if silentTools.contains(step.tool) { continue }
            let call: String = event.data["call_id"]?.string ?? String(event.id)
            if step.tool == finishTool, !over, !endsWithWords(items) { finishing[call] = finishedAnswer(event.data["args"]) }
            calls[call] = items.count
            let entry: ToolEntry = ToolEntry(
                id: "t:\(call)", tool: step.tool, kind: ToolKind.of(step.tool), target: step.target, args: argumentLines(event.data["args"]),
                output: "", state: .running, images: [], startedAt: event.ts, endedAt: nil, waitsAwayUpTo: nil
            ).saying(command: commandLine(step.tool, event.data["args"]), title: callTitle(event.data["args"]))
            if entry.kind == .helper { handed[entry.id] = HandOverAsk(args: event.data["args"], target: step.target) }
            items.append(Built(item: .tool(entry), category: .tool(.running), start: event.ts, end: event.ts))
        case "tool_result":
            guard let call: String = event.data["call_id"]?.string, let at: Int = calls[call], case .tool(let entry) = items[at].item else { continue }
            let state: ToolState =
                event.data["ok"]?.bool != false ? .done : event.data["steered"]?.bool == true ? .steered : .failed
            let output: String = event.data["text"]?.string ?? event.data["error"]?.string ?? ""
            let images: [String] = (event.data["images"]?.array ?? []).compactMap(\.string)
            let done: ToolEntry = ToolEntry(
                id: entry.id, tool: entry.tool, kind: entry.kind, target: entry.target.isEmpty ? (event.data["target"]?.string ?? "") : entry.target,
                args: entry.args, output: output, state: state, images: images, startedAt: entry.startedAt, endedAt: event.ts, waitsAwayUpTo: nil
            ).saying(command: entry.command, title: entry.title)
            items[at] = Built(item: .tool(done), category: .tool(state), start: entry.startedAt, end: event.ts)
            // Read at once, while the answer is still checked against the goal: it stood ready 6 s at the median, 10 s
            // at p90, and was the answer shown in the end 86 times of 100 (item 4300).
            if state == .done, let text: String = finishing[call], !items.contains(where: { says(text, $0) }) {
                let answer: TranscriptItem = .answer(id: answerID, text: text, writing: false, endedAt: nil)
                answersAt.append(items.count)
                items.append(Built(item: answer, category: .answer(final: false), start: event.ts, end: event.ts))
            }
        case "desktop_waiting_away", "desktop_away":
            // The desktop batch at work says on its row that it waits for the owner to step away (item 2659), until
            // `desktop_away`; a run has one at a time (desktop_act runs alone), the newest call with no result.
            let at: Int? = items.lastIndex { built in
                guard case .tool(let entry) = built.item else { return false }
                return entry.tool == desktopActTool && entry.state == .running
            }
            guard let at, case .tool(let entry) = items[at].item else { continue }
            if event.kind == "desktop_away" {
                items[at].item = .tool(entry.waitingAway(nil))
            } else if let until: Double = event.data["until"]?.double {
                items[at].item = .tool(entry.waitingAway(max(0, until - event.ts)))
            }
        case "page_shown":
            guard let page: ShownPage = ShownPage(event: event) else { continue }
            items.append(Built(item: .page(id: "page:\(event.id)", page: page), category: .page, start: event.ts, end: event.ts))
        case "cards_shown":
            items.append(contentsOf: shownCardRows(event))
        case "model_switched":
            guard let from: String = event.data["from"]?.string, let to: String = event.data["to"]?.string else { continue }
            items.append(
                Built(
                    item: .modelSwitched(id: "ms:\(event.id)", from: from, to: to, reason: event.data["reason"]?.string ?? ""), category: .note,
                    start: event.ts, end: event.ts))
        case "compacted":
            if let flaw: SummaryFlaw = SummaryFlaw(event) {
                items.append(Built(item: .condensed(id: "cp:\(event.id)", flaw: flaw), category: .note, start: event.ts, end: event.ts))
            } else {
                let clean: TranscriptItem = .compacted(
                    id: "cp:\(event.id)", before: event.data["tokens_before"]?.int, after: event.data["tokens_after"]?.int)
                items.append(Built(item: clean, category: .compaction, start: event.ts, end: event.ts))
            }
        case "scope_added":
            let hosts: [String] = (event.data["hosts"]?.array ?? []).compactMap(\.string)
            guard let program: String = event.data["program"]?.string, !hosts.isEmpty else { continue }
            items.append(
                Built(
                    item: .scopeAdded(id: "scope:\(event.id)", scope: AddedScope(program: program, hosts: hosts)), category: .page, start: event.ts,
                    end: event.ts))
        case "plan":
            let steps: [PlanStep] = (event.data["steps"]?.array ?? []).compactMap { step in
                guard let text: String = step["text"]?.string, !text.isEmpty else { return nil }
                return PlanStep(text: text, status: step["status"]?.string ?? "pending")
            }
            guard !steps.isEmpty else { continue }
            if let at: Int = planAt {
                items[at] = Built(item: .plan(id: "plan:\(run.id)", steps: steps), category: .plan, start: items[at].start, end: event.ts)
            } else {
                planAt = items.count
                items.append(Built(item: .plan(id: "plan:\(run.id)", steps: steps), category: .plan, start: event.ts, end: event.ts))
            }
        case "approval_requested", "question_left", "approval_auto":
            guard let anchor: AskAnchor = askedAnchor(event, autoLines: inputs.autoLines) else { continue }
            if let at: Int = asks[anchor.approvalId] {
                items[at].item = .decision(anchor)
            } else {
                asks[anchor.approvalId] = items.count
                items.append(Built(item: .decision(anchor), category: .decision, start: event.ts, end: event.ts))
            }
        case "approval_decided":
            guard let approval: String = event.data["approval_id"]?.string, let at: Int = asks[approval],
                case .decision(let anchor) = items[at].item
            else { continue }
            items[at].item = .decision(decidedAnchor(event, anchor: anchor, context: context))
        case "attachments":
            // What the run's first message carried (item 1992): the owner's row shows it above the words.
            if let first: Int = items.firstIndex(where: { $0.category == .owner }), case .owner(let id, let text, let delivery, _) = items[first].item, id.hasPrefix("u:") {
                items[first].item = .owner(id: id, text: text, delivery: delivery, files: attachedFiles(event.data["files"]))
            }
        case "started_beside":
            guard let thread = event.data["thread_id"]?.string, !thread.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                thread != run.threadId else { continue }
            items.append(Built(item: .startedBeside(id: "beside:\(event.id)", thread: thread), category: .note, start: event.ts, end: event.ts))
        case "reaction_hold", "reaction_hold_ended":
            guard let held = holds[event.id] else { continue }
            items.append(Built(item: .taskHold(id: "hold:\(event.id)", held: held), category: .note, start: event.ts, end: event.ts))
        case "steer":
            guard !holdCompanions.contains(event.id) else { continue }
            if let row: Built = steerRow(event, timeline: timeline) { items.append(row) }
        case "run_finished":
            let before: [Built] = items
            items = finishedRunItems(items, event: event, run: run, stepOf: stepOf)
            // The end takes rows away, and more can come after it, as the owner's answer to a question the run left: it
            // finds its row where that stands now (item 4444).
            let places: [String: Int] = Dictionary(items.enumerated().map { ($1.item.id, $0) }, uniquingKeysWith: { $1 })
            func moved(_ at: Int) -> Int? { places[before[at].item.id] }
            calls = calls.compactMapValues(moved)
            asks = asks.compactMapValues(moved)
            planAt = planAt.flatMap(moved)
            answersAt = items.indices.filter { items[$0].item.id == answerID }
        default:
            continue
        }
    }
    if (timeline?.events ?? []).isEmpty, !run.isActive {
        items.append(contentsOf: storedEndRows(of: run))
    }
    let finished: Bool = !run.isActive || hasEnded(timeline)
    let walk: RowWalk? =
        finished
        ? nil
        : RowWalk(
            inputs: inputs, events: events, items: items, calls: calls, handed: handed, asks: asks, planAt: planAt, stepOf: stepOf,
            finishing: finishing, answersAt: answersAt)
    items = withHandOvers(items, asks: handed, helpers: inputs.helpers, runOver: finished)
    let times: RunTimes = RunTimes(
        start: run.createdAt, end: finished ? endedTime(of: run, events: events) : nil, stopped: ownerStopped(run, events: events))
    return StoredRows(
        rows: settledRunItems(items, run: run, timeline: timeline, events: events), newest: events.last?.ts ?? run.createdAt, ended: ended,
        images: images, finished: finished, times: times, walk: walk, eventsRead: unread.count)
}

private func endedTime(of run: RunRecord, events: [EventRecord]) -> Double {
    events.last(where: { $0.kind == "run_finished" })?.ts ?? run.finishedAt ?? run.createdAt
}

/// Whether the owner stopped `run`: one that ended with Dot's shutdown or with its Terminal command is cancelled too.
private func ownerStopped(_ run: RunRecord, events: [EventRecord]) -> Bool {
    let reason: String? = endReason(of: run, events: events)
    return wasStopped(run, events: events) && reason != "daemon_shutdown" && reason != "process_ended"
}

private func endReason(of run: RunRecord, events: [EventRecord]) -> String? {
    events.last(where: { $0.kind == "run_finished" })?.data["end_reason"]?.string ?? run.endReason
}

private func wasStopped(_ run: RunRecord, events: [EventRecord]) -> Bool {
    run.status == "cancelled" || events.contains { $0.kind == "run_finished" && $0.data["status"]?.string == "cancelled" }
}

/// The card rows a `cards_shown` event builds, in the event's order: consecutive valid posts grouped into one row, and
/// each chart, products row or action card numbered among the cards of its kind (other card kinds are the web's). Pure.
private func shownCardRows(_ event: EventRecord) -> [Built] {
    var built: [Built] = []
    var charts: Int = 0, actions: Int = 0, rows: Int = 0, postRows: Int = 0
    var row: [ShownPosts.Post] = []
    func page(_ item: TranscriptItem) -> Built { Built(item: item, category: .page, start: event.ts, end: event.ts) }
    func endRow() {
        guard !row.isEmpty else { return }
        built.append(page(.posts(id: "posts:\(event.id):\(postRows)", posts: ShownPosts(posts: row))))
        postRows += 1
        row = []
    }
    for (index, card) in (event.data["cards"]?.array ?? []).enumerated() {
        if ShownPosts.isPost(card) {
            if let post: ShownPosts.Post = ShownPosts.post(card, at: index) { row.append(post) }
            continue
        }
        endRow()
        if let chart: ShownChart = ShownChart(card: card) {
            built.append(page(.chart(id: "chart:\(event.id):\(charts)", chart: chart)))
            charts += 1
        } else if let products: ShownProducts = ShownProducts(card: card) {
            built.append(page(.products(id: "products:\(event.id):\(rows)", products: products)))
            rows += 1
        } else if let action: ShownAction = ShownAction(card: card) {
            built.append(page(.action(id: "action:\(event.id):\(actions)", action: action)))
            actions += 1
        }
    }
    endRow()
    return built
}

/// The ask anchor an `approval_requested`, `question_left` or `approval_auto` event places in the transcript; `nil`
/// when the event names no approval, a yolo step let it through (never drawn, item 500), or the policy approved it with
/// nobody asked and the approved-lines switch is off (item 3541; the run's inspector keeps it either way). A refusal
/// always stands, as what it held back did not happen. Pure.
private func askedAnchor(_ event: EventRecord, autoLines: Bool) -> AskAnchor? {
    guard let approval: String = event.data["approval_id"]?.string else { return nil }
    let auto: Bool = event.kind == "approval_auto"
    if auto, event.data["decided_by"]?.string == "yolo" { return nil }
    if auto, !autoLines, (event.data["status"]?.string ?? "approved") == "approved" { return nil }
    let status: String =
        auto ? (event.data["status"]?.string ?? "approved") : (event.kind == "question_left" ? "left" : "pending")
    let decider: AskDecider? = auto ? .automatic(event.data["decided_by"]?.string ?? "") : nil
    let args: [String: JSONValue] = event.data["args"]?.object ?? [:]
    let severity: String = humanCheckHost(args) == nil ? event.data["severity"]?.string ?? "" : humanCheckSeverity
    let choices: [AskOption] = choiceOptions(severity: severity, args: args, kept: event.data["kept_until"]?.double != nil)
    return AskAnchor(
        id: "ask:\(approval)", approvalId: approval, severity: severity, summary: askLine(event.data), status: status,
        decider: decider, note: event.data["note"]?.string ?? "", choices: choices,
        decidedBy: event.data["decided_by"]?.string)
}

/// `anchor` as a question a stopped run no longer waits for (item 3580): expired, with nobody answering it. Pure.
private func stoppedAnchor(_ anchor: AskAnchor) -> AskAnchor {
    AskAnchor(
        id: anchor.id, approvalId: anchor.approvalId, severity: anchor.severity, summary: anchor.summary,
        status: "expired", decider: .nobody, note: "", choices: anchor.choices, decidedBy: nil)
}

/// `anchor` settled by an `approval_decided` event, naming whether this phone, another screen or nobody answered. Pure.
private func decidedAnchor(_ event: EventRecord, anchor: AskAnchor, context: TranscriptContext) -> AskAnchor {
    let status: String = event.data["status"]?.string ?? "approved"
    let decider: AskDecider =
        status == "expired" ? .nobody : context.answeredHere.contains(anchor.approvalId) ? .thisPhone : .elsewhere
    return AskAnchor(
        id: anchor.id, approvalId: anchor.approvalId, severity: anchor.severity, summary: anchor.summary,
        status: status, decider: decider, note: event.data["note"]?.string ?? "", choices: anchor.choices,
        decidedBy: event.data["decided_by"]?.string)
}

/// The transcript row a `steer` event builds: a helper's report (items 2329 and 2899), a task's result (item 2759), a
/// work order's report (item 2451), Dot's note or the owner's steered message; `nil` for an empty steer, an answer to
/// a question without files (item 2332) or an owner steer with no timeline. Pure.
private func steerRow(_ event: EventRecord, timeline: RunTimeline?) -> Built? {
    if event.data["question_id"]?.string != nil {
        // The question's own line has the answer's words; the files that came with it stand as the owner's (item 4423).
        let files: [AttachedFile] = attachedFiles(event.data["files"])
        guard !files.isEmpty else { return nil }
        return Built(item: .owner(id: "s:\(event.id)", text: "", delivery: nil, files: files), category: .owner, start: event.ts, end: event.ts)
    }
    guard let text: String = event.data["text"]?.string, !text.isEmpty else { return nil }
    func note(_ item: TranscriptItem) -> Built { Built(item: item, category: .note, start: event.ts, end: event.ts) }
    if event.data["source"]?.string == "helper_report" {
        let report: HelperReport = HelperReport(steer: event.data) ?? HelperReport(note: text)
        return note(.helperReport(id: "n:\(event.id)", report: report))
    }
    if event.data["source"]?.string == taskResultSource {
        // The daemon writes both on every such note; without them there is no task to name or open.
        guard let shown: String = event.data["shown"]?.string, let thread: String = event.data["task_thread_id"]?.string else {
            return nil
        }
        return note(.taskResult(id: "n:\(event.id)", title: taskResultTitle(shown), thread: thread))
    }
    if let report: WorkReport = WorkReport(steer: event.data) {
        return note(.workReport(id: "n:\(event.id)", report: report))
    }
    if event.data["of_peer"]?.bool == true, let said: PeerNote = PeerNote(note: text) {
        return note(.peerNote(id: "n:\(event.id)", note: said))
    }
    if event.data["of_dot"]?.bool == true || event.data["vouches"]?.bool == false {
        return note(.note(id: "n:\(event.id)", text: text))
    }
    guard let timeline else { return nil }
    let seen: Double? = seenAt(steer: event, in: timeline)
    let delivery: Delivery? = seen != nil ? .seen : readsAfterStep(steer: event, in: timeline) ? .readsAfterStep : nil
    let owner: TranscriptItem = .owner(
        id: "s:\(event.id)", text: text, delivery: delivery, files: attachedFiles(event.data["files"]))
    return Built(item: owner, category: .owner, start: event.ts, end: seen ?? event.ts)
}

/// What the daemon puts in the middle of a text it cut as it stored a call (`truncate_middle`, its `core/text.py`).
private let cutMark: String = #"\n\.\.\.\[\d+ chars omitted\]\.\.\.\n"#

/// The answer a finish call brings, as the owner reads it (item 4300); `nil` for none and for one that was cut as it was
/// stored, which waits for the run's end. Pure.
private func finishedAnswer(_ args: JSONValue?) -> String? {
    guard let text: String = args?.object?["answer"]?.string, text.range(of: cutMark, options: .regularExpression) == nil else { return nil }
    let words: String = answerWords(text.trimmingCharacters(in: .whitespacesAndNewlines))
    return words.isEmpty ? nil : words
}

/// The answer of a run still being checked against its goal, from its `events`: the words of a finish the Mac took, or of a
/// reply after which the model did nothing more. `nil` while the run works, and once it went on after them. Pure.
public func readyAnswer(_ events: [EventRecord]) -> String? {
    guard let at: Int = events.lastIndex(where: { ["assistant", "tool_call", "tool_result", "steer"].contains($0.kind) }) else { return nil }
    let last: EventRecord = events[at]
    switch last.kind {
    case "assistant" where last.data["finish"]?.string == "stop":
        // The model's turn after a finish adds nothing: the finish holds the answer, or, stored cut, leaves it to the end.
        if let finish: EventRecord = finishTaken(events[..<at]) { return finishedAnswer(finish.data["args"]) }
        let words: String = withoutCallMarkup(last.data["text"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "")
        return words.isEmpty ? nil : words
    case "tool_result": return finishedAnswer(finishTaken(events[...at])?.data["args"])
    default: return nil
    }
}

/// One reply of a run at work, as far as it is written (item 4345): `step` is its place among the run's replies.
public struct SpokenReply: Sendable, Equatable {
    public let step: Int
    public let markdown: String

    public init(step: Int, markdown: String) {
        self.step = step
        self.markdown = markdown
    }
}

/// What a run has said in words up to now, from its `events` and the words being `written` by the model: each reply that
/// holds words, the last one to the end of its last whole sentence. What the model writes after a finish the Mac took is
/// no reply: the finish holds the answer. Pure.
public func spokenReplies(_ events: [EventRecord], written: String?) -> [SpokenReply] {
    let shown: [EventRecord] = events.filter { ["assistant", "tool_call", "tool_result", "steer"].contains($0.kind) }
    let finish: Int? = shown.indices.first { finishTaken(shown[...$0]) != nil }
    let replies: [EventRecord] = shown[..<(finish ?? shown.endIndex)].filter { $0.kind == "assistant" }
    var said: [SpokenReply] = replies.enumerated().compactMap { step, event in
        let words: String = withoutCallMarkup(event.data["text"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? "")
        return words.isEmpty ? nil : SpokenReply(step: step, markdown: words)
    }
    if finish == nil, let written {
        let whole: String = wholeSentences(written)
        if !whole.isEmpty { said.append(SpokenReply(step: replies.count, markdown: whole)) }
    }
    return said
}

/// The start of `text`, markdown still being written, that will not change its meaning any more: up to the end of its last
/// whole sentence or line, without a table or a code block that is still open. A full stop after a digit ends no sentence
/// ("3. gün"), nor one with no space after it yet ("13.22"). Pure.
func wholeSentences(_ text: String) -> String {
    var end: String.Index = text.startIndex
    var last: Character?
    var closes: Bool = false
    for index in text.indices {
        let character: Character = text[index]
        if character.isNewline || (closes && character.isWhitespace) { end = index }
        if ".!?…".contains(character) {
            closes = character != "." || last?.isNumber != true
        } else if !"\"'”’)*_".contains(character) {
            closes = false
        }
        last = character
    }
    var kept: [Substring] = []
    var fenced: Int?
    for line in text[..<end].split(separator: "\n", omittingEmptySubsequences: false) {
        let bare: Substring = line.drop { $0 == " " }
        if bare.hasPrefix("|"), fenced == nil { break }
        if bare.hasPrefix("```") { fenced = fenced == nil ? kept.count : nil }
        kept.append(line)
    }
    if let fenced { kept.removeSubrange(fenced...) }
    return kept.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
}

/// The call of the finish that `events` end with, when the Mac took it.
private func finishTaken(_ events: ArraySlice<EventRecord>) -> EventRecord? {
    guard let result: EventRecord = events.last(where: { ["assistant", "tool_call", "tool_result", "steer"].contains($0.kind) }),
        result.kind == "tool_result", result.data["ok"]?.bool != false, let call: String = result.data["call_id"]?.string,
        let asked: EventRecord = events.last(where: { $0.kind == "tool_call" && $0.data["call_id"]?.string == call }),
        asked.data["tool"]?.string == finishTool
    else { return nil }
    return asked
}

/// Whether `built` is Dot's own row with the words of `text`: the step before the finish often said them already.
private func says(_ text: String, _ built: Built) -> Bool {
    guard case .answer(_, let said, _, _) = built.item else { return false }
    return sameWords(said, text)
}

/// Whether Dot's own words are the last of `items`, with nothing done after them. A finish often says such words again,
/// shorter or in another language, and only the run's end tells whether it did: the answer waits for it then, so that it
/// never stands twice (item 4312). A thought, a finish that was refused and a notice of Dot's own do nothing in between.
/// Pure.
private func endsWithWords(_ items: [Built]) -> Bool {
    let last: Built? = items.last { built in
        switch built.item {
        case .thought, .modelSwitched, .compacted, .condensed: false
        case .tool(let entry): entry.tool != finishTool
        default: true
        }
    }
    return last?.category == .answer(final: false)
}

/// `row`, a finished answer the run went on from at `event`, as passing words, until the run's end takes them away. Pure.
private func passedOver(_ row: Built, at event: Int) -> Built {
    guard case .answer(_, let text, _, _) = row.item else { return row }
    var passed: Built = row
    passed.item = .answer(id: "\(passedAnswer)\(event)", text: text, writing: false, endedAt: nil)
    return passed
}

private let passedAnswer: String = "f:"

/// `items` updated for a `run_finished` event: interim answers that restate the final answer are removed (items 620
/// and 1996), and the run's usage limit card or final answer and waiting/error end row are appended (items 1061, 2070,
/// 2130 and 2981). Pure.
private func finishedRunItems(
    _ items: [Built], event: EventRecord, run: RunRecord, stepOf: [String: Int]
) -> [Built] {
    let raw: String = (event.data["result"]?.string ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let result: String = answerWords(raw)
    let ending: String = event.data["end_reason"]?.string ?? ""
    let stored: String = event.data["status"]?.string ?? "done"
    let status: String = shownStatus(stored, endReason: ending)
    let restated: Set<Int> = Set((event.data["restated"]?.array ?? []).compactMap(\.int))
    var kept: [Built] = items.filter { built in
        guard case .answer(let id, let text, _, _) = built.item else { return true }
        if id == "r:\(run.id)" || id.hasPrefix(passedAnswer) { return false }
        return !sameWords(text, result) && !(stepOf[id].map(restated.contains) ?? false)
    }
    func end(_ item: TranscriptItem) -> Built { Built(item: item, category: .runEnd, start: event.ts, end: event.ts) }
    let error: [String: JSONValue]? = event.data["error"]?.object
    if status != "done", error?["kind"]?.string == "plan_limit" {
        let resets: Double? = error?["context"]?["resets_at"]?.double ?? error?["resets_at"]?.double
        return kept + [end(.limit(id: "e:\(run.id)", resetsAt: resets))]
    }
    let message: String = error?["message"]?.string ?? ""
    let needs: String = (event.data["needs"]?.string ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let waits: Bool = endedWaitingOnOwner(
        status: run.status, endReason: run.endReason, parentRunId: run.parentRunId, finished: event)
    let resultIsTheError: Bool = !waits && status != "done" && (!message.isEmpty || harnessWords(result))
    let said: String = saidByRun(run, result: result, done: status == "done")
    if !said.isEmpty, !resultIsTheError {
        let answer: TranscriptItem = .answer(id: "r:\(run.id)", text: said, writing: false, endedAt: nil)
        kept.append(Built(item: answer, category: .answer(final: true), start: event.ts, end: event.ts))
    }
    if waits {
        kept.append(end(.ended(id: "e:\(run.id)", status: waitingEnd, detail: askWords(needs))))
    } else if status != "done" || endedSilently(run, result: result) {
        let cause: String = endCause(status: status, ending: ending, error: message, result: raw)
        kept.append(end(.ended(id: "e:\(run.id)", status: status, detail: cause)))
    }
    return kept
}

/// The answer and end rows of an inactive `run` whose events the phone has not read (`timeline` holds none), built
/// from the stored `RunRecord` alone, leaving harness error words to the end row. Pure.
private func storedEndRows(of run: RunRecord) -> [Built] {
    var items: [Built] = []
    let result: String = answerWords(run.result.trimmingCharacters(in: .whitespacesAndNewlines))
    let shown: String = shownStatus(run.status, endReason: run.endReason)
    let said: String = saidByRun(run, result: result, done: shown == "done")
    if !said.isEmpty, shown == "done" || !harnessWords(result) {
        let answer: TranscriptItem = .answer(id: "r:\(run.id)", text: said, writing: false, endedAt: nil)
        items.append(Built(item: answer, category: .answer(final: true), start: run.createdAt, end: run.createdAt))
    }
    if endedWaitingOnOwner(status: run.status, endReason: run.endReason, parentRunId: run.parentRunId, finished: nil) {
        let waiting: TranscriptItem = .ended(id: "e:\(run.id)", status: waitingEnd, detail: "")
        items.append(Built(item: waiting, category: .runEnd, start: run.createdAt, end: run.createdAt))
    } else if shown != "done" || endedSilently(run, result: result) {
        let cause: String = endCause(status: shown, ending: run.endReason ?? "", error: "", result: run.result)
        let failed: TranscriptItem = .ended(id: "e:\(run.id)", status: shown, detail: cause)
        items.append(Built(item: failed, category: .runEnd, start: run.createdAt, end: run.createdAt))
    }
    return items
}

/// `rows` with what each call at work printed so far, by call. Pure.
private func printed(_ rows: [Built], _ printing: [String: String]) -> [Built] {
    guard !printing.isEmpty else { return rows }
    return rows.map { row in
        guard case .tool(let entry) = row.item, entry.state == .running, let text: String = printing[String(entry.id.dropFirst(2))] else { return row }
        var told: Built = row
        told.item = .tool(entry.printing(text))
        return told
    }
}

/// The rows of the thinking and the words `run` writes now, at `at`: none once it is over, but for words of a run whose
/// record still says it works. Pure.
private func liveRows(of run: RunRecord, at: Double, ended: Bool, thinking: LiveThought?, writing: String?) -> [Built] {
    var items: [Built] = []
    if let thinking, !thinking.text.isEmpty, !ended {
        let thought: TranscriptItem = .thought(id: liveThoughtId(run: run.id, step: thinking.step), text: thinking.text, live: true)
        items.append(Built(item: thought, category: .thought, start: at, end: at))
    }
    if let writing, !writing.isEmpty, run.isActive {
        let live: TranscriptItem = .answer(id: "w:\(run.id)", text: writing, writing: true, endedAt: nil)
        items.append(Built(item: live, category: .writing, start: at, end: at))
    }
    return items
}

/// `given` without accepted `finish` calls (item 1996), and with the final answer marked and `endedAt` stamped once `run` ended. Pure.
private func settledRunItems(
    _ given: [Built], run: RunRecord, timeline: RunTimeline?, events: [EventRecord]
) -> [Built] {
    // The finish is the answer, which stands on its own: its row shows only when it was refused, as on the web (item
    // 1996: "Finish" stood between the step's words and the answer).
    var items: [Built] = given.filter { built in
        guard case .tool(let entry) = built.item, entry.tool == finishTool else { return true }
        return entry.state == .failed
    }
    // A stopped run waits for nobody (item 3580): an open question card of its folds to No longer open, also when an
    // older daemon sent no approval_decided for it. A run that ended done waiting on the owner keeps its cards open, and so
    // does one that ended with Dot itself (item 4382).
    if wasStopped(run, events: events), endReason(of: run, events: events) != "daemon_shutdown" {
        for at in items.indices {
            if case .decision(let anchor) = items[at].item, anchor.severity == "question", anchor.cardState == .open {
                items[at].item = .decision(stoppedAnchor(anchor))
            }
        }
    }
    // While the run works, its newest reply is not yet known to be its last; once it ended, the last reply is the answer.
    if hasEnded(timeline) || !run.isActive, !items.contains(where: { $0.category == .answer(final: true) }),
        let last: Int = items.lastIndex(where: { $0.category == .answer(final: false) })
    {
        items[last].category = .answer(final: true)
    }
    // The final answer's footer comes once the run ended, with the time it ended.
    if hasEnded(timeline) || !run.isActive {
        let ended: Double = endedTime(of: run, events: events)
        for at in items.indices where items[at].category == .answer(final: true) {
            if case .answer(let id, let text, _, _) = items[at].item {
                items[at].item = .answer(id: id, text: text, writing: false, endedAt: ended)
            }
        }
        return withEarlierVersions(items)
    }
    return items
}

/// From how many characters words said right before the answer are an answer of their own, not a word on the way.
private let versionChars: Int = 200

/// How many times as long as the answer words may be and still be a version of it.
private let versionRatio: Int = 3

/// `rows` of an ended run with the answers it wrote before its last as one line over it (item 4416). A model can answer,
/// be told to finish, and answer again: Hide all showed every one of them under the other, and Show all hid all but the
/// last among the steps, so that one chat read as two on two devices. An answer the last one is short beside, a letter
/// under "it is written, shall I send it?", is no version of it: it stands as Dot's message. Only what the run said
/// after its last step is read so. Pure.
func withEarlierVersions(_ rows: [Built]) -> [Built] {
    guard let last: Int = rows.lastIndex(where: { $0.category == .answer(final: true) }), case .answer(_, let answer, _, _) = rows[last].item
    else { return rows }
    var from: Int = last
    while from > 0, rows[from - 1].category == .thought || rows[from - 1].category == .answer(final: false) { from -= 1 }
    var out: [Built] = Array(rows[..<from])
    var earlier: [Built] = []
    for row in rows[from..<last] {
        guard case .answer(_, let text, _, _) = row.item, text.count >= versionChars else {
            out.append(row)
            continue
        }
        if answer.count * versionRatio >= text.count {
            earlier.append(row)
        } else {
            out.append(Built(item: row.item, category: .version, start: row.start, end: row.end))
        }
    }
    if let first: Built = earlier.first {
        let fold: WorkFold = WorkFold(
            id: "v:\(first.item.id)", seconds: 0, tally: .of([]), items: earlier.map(\.item), startsOpen: false, versions: earlier.count)
        out.append(Built(item: .work(fold), category: .version, start: first.start, end: first.end))
    }
    return out + rows[last...]
}

/// An ask's line: a question's own words, the site of a human check, else its summary.
private func askLine(_ data: [String: JSONValue]) -> String {
    if let host: String = humanCheckHost(data["args"]?.object ?? [:]) { return host }
    if data["severity"]?.string == "question", let question: String = data["args"]?["question"]?.string, !question.isEmpty { return question }
    if data["severity"]?.string == "secret", let label: String = data["args"]?["label"]?.string, !label.isEmpty { return label }
    return data["summary"]?.string ?? ""
}

/// The command line a command's call runs; empty for any other tool. Pure.
func commandLine(_ tool: String, _ args: JSONValue?) -> String {
    guard ToolKind.of(tool) == .command else { return "" }
    return (args?["command"]?.string ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
}

/// The words a call's model gave it for the owner: Dot's `title`, a coding agent's `description`. Only a command has
/// them; its first line. Pure.
func callTitle(_ args: JSONValue?) -> String {
    guard args?["command"]?.string != nil else { return "" }
    return firstLine(args?["title"]?.string ?? args?["description"]?.string ?? "")
}

/// A tool's arguments as `key: value` lines, the long values kept whole (the detail scrolls).
func argumentLines(_ args: JSONValue?) -> String {
    guard let fields: [String: JSONValue] = args?.object else { return "" }
    return fields.keys.sorted().map { key in "\(key): \(plainValue(fields[key] ?? .null))" }.joined(separator: "\n")
}

private func plainValue(_ value: JSONValue) -> String {
    switch value {
    case .null: "null"
    case .bool(let flag): flag ? "true" : "false"
    case .int(let number): String(number)
    case .double(let number): String(number)
    case .string(let text): text
    case .array(let values): "[" + values.map(plainValue).joined(separator: ", ") + "]"
    case .object(let fields): "{" + fields.keys.sorted().map { "\($0): \(plainValue(fields[$0] ?? .null))" }.joined(separator: ", ") + "}"
    }
}

/// What a run needs from the owner, whole (item 2835): every non-empty line of the ask, each as plain words (the markdown
/// a model writes taken off), the lines kept apart, as the web passes the full request to its attention block
/// (`timeline.js`). `firstLine` took only the first, so a second instruction ("Press Submit in the four tabs. / Answer
/// the Tampere question.") never reached the phone. Pure.
func askWords(_ needs: String) -> String {
    needs.split(whereSeparator: \.isNewline).map { plainWords(String($0)) }.filter { !$0.isEmpty }.joined(separator: "\n")
}

func firstLine(_ text: String) -> String {
    text.split(whereSeparator: \.isNewline).first.map { String($0).trimmingCharacters(in: .whitespaces) } ?? ""
}

// MARK: The filter and the fold

/// Whether a row of `category` shows in `mode` (the table on `ToolCallMode`).
func shows(_ category: Category, mode: ToolCallMode) -> Bool {
    switch (mode, category) {
    // Developer mode's alone (`flowed`).
    case (_, .compaction): false
    // Dot's first words are its words, in every mode.
    case (_, .firstWords): true
    case (.showAll, _): true
    case (_, .owner), (_, .note), (_, .answer(final: true)), (_, .writing), (_, .decision), (_, .runEnd), (_, .page), (_, .images): true
    case (.zen, .thought), (.hideAll, .thought): false
    case (_, .thought): true
    case (.hideSuccessful, .tool(let state)): state != .done
    case (.hideAll, .tool): false
    case (.zen, _): false
    case (.hideSuccessful, _), (.hideAll, _): true
    }
}

/// Whether a row goes into the fold of a finished run: its steps, its plan and its passing words; never the owner's
/// words, Dot's notes, the asks or how it ended.
private func foldable(_ category: Category) -> Bool {
    switch category {
    case .tool, .plan, .answer(final: false), .thought: true
    default: false
    }
}

/// The tool that ends a run with its answer.
let finishTool: String = "finish"

/// Whether two texts say the same words, as the web compares a reply with the answer (`repeatsAnswer`, dom.js): the
/// marks of markdown and the spacing do not count, nor the case. The goal check's note is not in the answer it is
/// given (`answerWords`). Read a word at a time, up to the first that differs: a run's every interim answer is compared
/// with its result, and splitting both texts whole each time was most of a chat's first open. Pure.
public func sameWords(_ one: String, _ other: String) -> Bool {
    // A run's last words are most often its result, byte for byte. Not `==`: it also equates texts that are only
    // canonically alike, and those can differ in their marks (`>` with U+0338 is `≯`).
    if one.utf8.elementsEqual(other.utf8) { return true }
    var left: Substring = one[...]
    var right: Substring = other[...]
    while true {
        let word: String? = nextWord(&left)
        guard word == nextWord(&right) else { return false }
        if word == nil { return true }
    }
}

private func isMarkdownMark(_ scalar: Unicode.Scalar) -> Bool {
    switch scalar {
    case "*", "_", "`", "#", ">", "[", "]", "(", ")", "|": true
    default: false
    }
}

/// Takes the next word off `rest` and gives it in lower case; `nil` when `rest` holds no more. A mark or a space, with
/// whatever combines with it, stands between words. Pure but for `rest`.
private func nextWord(_ rest: inout Substring) -> String? {
    func between(_ character: Character) -> Bool {
        character.unicodeScalars.first.map { isMarkdownMark($0) || $0.properties.isWhitespace } ?? false
    }
    rest = rest.drop(while: between)
    guard !rest.isEmpty else { return nil }
    let taken: Substring = rest.prefix { !between($0) }
    rest = rest[taken.endIndex...]
    let word: String = taken.lowercased()
    // A mark can be held inside a word (after U+0600 and its like, which join what follows): a space there too.
    guard word.unicodeScalars.contains(where: isMarkdownMark) else { return word }
    return String(String.UnicodeScalarView(word.unicodeScalars.map { isMarkdownMark($0) ? " " : $0 }))
}

/// The tools whose calls the transcript shows as their own rows instead (an ask's anchor, the plan's card).
let silentTools: Set<String> = ["ask_user", "ask_secret", "update_plan", "mark_plan_step"]

/// The rows of one run, filtered by `mode`, and folded when the run has ended. Hide all draws no fold (item 2572:
/// the owner who hides the steps reads no "Worked for" line either): an ended run keeps the rows it showed while it
/// worked; its steps are a tap on the live line away while it works, and in Show all or Hide successful after. With
/// the working-time switch on, a finished run in Hide all keeps the line as a fold of the steps it hid, and every row
/// it showed stands as it did (item 3541); Zen never draws it. The pictures of a hidden step stand under the fold they
/// came in and never cut it in two (item 3999). Fold steps (item 3575) says whether a fold starts
/// closed or open.
func shaped(_ built: [Built], finished: Bool, mode: ToolCallMode, workTime: Bool, foldSteps: Bool) -> [TranscriptItem] {
    if finished, mode == .hideAll, workTime { return hideAllWithWorkTime(built, foldSteps: foldSteps) }
    let kept: [Built] = speakingOnce(keepingPictures(built) { shows($0.category, mode: mode) })
    guard finished, mode != .hideAll else { return kept.map(\.item) }
    var out: [TranscriptItem] = []
    var stretch: [Built] = []
    var pictures: [String] = []
    func flush() {
        guard !stretch.isEmpty else { return }
        let tools: [ToolEntry] = stretch.compactMap { if case .tool(let entry) = $0.item { entry } else { nil } }
        let start: Double = stretch.map(\.start).min() ?? 0
        let end: Double = stretch.map(\.end).max() ?? start
        let tally: WorkTally = .of(tools)
        out.append(
            .work(
                WorkFold(
                    id: "f:\(stretch[0].item.id)", seconds: max(0, Int((end - start).rounded())), tally: tally, items: stretch.map(\.item),
                    startsOpen: !foldSteps || tally.failed > 0)))
        if !pictures.isEmpty { out.append(.seen(id: "seen:\(stretch[0].item.id)", names: pictures)) }
        stretch = []
        pictures = []
    }
    for row in kept {
        if foldable(row.category) {
            stretch.append(row)
        } else if !stretch.isEmpty, case .seen(_, let names) = row.item {
            pictures += names
        } else {
            flush()
            out.append(row.item)
        }
    }
    flush()
    return out
}

/// A finished run in Hide all with the working-time switch on (item 3541): the rows Hide all shows, with each stretch
/// of steps it hid folded under its "Worked for …" line where the steps stood, closed while Fold steps is on and open
/// once it is off (item 3575). The words on the way stay messages, as they stood while the run worked; the plan stays
/// its own row. Pure.
private func hideAllWithWorkTime(_ built: [Built], foldSteps: Bool) -> [TranscriptItem] {
    var out: [TranscriptItem] = []
    var stretch: [Built] = []
    func flush() {
        guard !stretch.isEmpty else { return }
        let tools: [ToolEntry] = stretch.compactMap { if case .tool(let entry) = $0.item { entry } else { nil } }
        let start: Double = stretch.map(\.start).min() ?? 0
        let end: Double = stretch.map(\.end).max() ?? start
        out.append(
            .work(
                WorkFold(
                    id: "f:\(stretch[0].item.id)", seconds: max(0, Int((end - start).rounded())), tally: .of(tools),
                    items: stretch.map(\.item), startsOpen: !foldSteps)))
        stretch = []
    }
    for row in speakingOnce(built) {
        switch row.category {
        case .tool, .thought: stretch.append(row)
        // Only developer mode's flow draws a clean summary (item 4096), and it ends no stretch here.
        case .compaction: continue
        default:
            flush()
            if shows(row.category, mode: .hideAll) { out.append(row.item) }
        }
    }
    flush()
    return out
}

// MARK: What a run is doing now

/// What a run at work is doing this moment, for the capsule's word (a sign of life in every tool mode, Zen too): writing
/// its words, thinking, or running a tool; `nil` between steps (the model is being asked).
public enum RunActivity: Sendable, Equatable {
    case writing
    case thinking
    case tool(HelperStep)
}

/// What `run` of `chat` is doing now, from its live words and thinking and its stored events. Pure.
public func activity(of chat: ChatProjection, run: String) -> RunActivity? {
    if let words: String = chat.writing[run], !words.isEmpty { return .writing }
    if let thought: LiveThought = chat.thinking[run], !thought.text.isEmpty { return .thinking }
    guard let event: EventRecord = openCall(of: chat, run: run, where: { !silentTools.contains($0) }),
          let step: HelperStep = helperStep(of: event) else { return nil }
    return .tool(step)
}

/// What the wait at work of a run was asked (items 3559 and 4413): its call, the command it checks (empty for a wait on
/// anything else) and its other arguments, one per line.
public struct WaitAsked: Sendable, Equatable {
    public let call: String
    public let command: String
    public let rest: String
}

/// The first open call of a wait tool of `run` in `chat`; `nil` while the run waits on no call or on no wait tool. A wait
/// that is at work has no result yet, so it has no output to show. Pure.
public func waitAsked(of chat: ChatProjection, run: String) -> WaitAsked? {
    guard let event: EventRecord = openCall(of: chat, run: run, where: { ToolKind.of($0) == .wait }) else { return nil }
    let args: [String: JSONValue] = event.data["args"]?.object ?? [:]
    return WaitAsked(
        call: event.data["call_id"]?.string ?? "\(event.id)", command: args["command"]?.string ?? "",
        rest: argumentLines(.object(args["command"]?.string == nil ? args : args.filter { $0.key != "command" })))
}

/// The open call of `run` in `chat` whose tool `match` takes: the first `tool_call` of the newest step (the events after
/// its last `assistant` event) that has no `tool_result` yet; `nil` once the run ended or with no such call. Pure.
private func openCall(of chat: ChatProjection, run: String, where match: (String) -> Bool) -> EventRecord? {
    let events: [EventRecord] = chat.runs[run]?.events ?? []
    guard !events.contains(where: { $0.kind == "run_finished" }) else { return nil }
    let since: ArraySlice<EventRecord> = events[((events.lastIndex { $0.kind == "assistant" }) ?? -1) + 1..<events.count]
    let done: Set<String> = Set(since.filter { $0.kind == "tool_result" }.compactMap { $0.data["call_id"]?.string })
    for event in since where event.kind == "tool_call" {
        guard let tool: String = event.data["tool"]?.string, match(tool) else { continue }
        if let call: String = event.data["call_id"]?.string, done.contains(call) { continue }
        return event
    }
    return nil
}

/// The tools whose call hands work to a helper: Dot's `delegate` and `message_agent`, and the agent tools of the coding
/// CLIs.
public let helperWaitTools: Set<String> = ["delegate", "message_agent", "task", "agent"]

/// What a work order's note to its lead carries for the pages (item 2451, the daemon's `agent/work_report.py`): the
/// order's title, the agent that worked on it, how its attempt ended (`done`, `failed`, `cancelled`, `handed_back`, or
/// `stuck` when the follow-up sent it to review) and the agent's own words, or why it waits when stuck. `tainted` when
/// third parties could author them (the row draws them with the chat's Markdown all the same, item 2760). `attemptRunId`, the attempt's
/// run whose end it tells (item 2588), `nil` for a stuck order's and for a report written before the field.
public struct WorkReport: Sendable, Equatable, Hashable {
    public let orderId: String
    public let orderTitle: String
    public let agent: String
    /// The bot's id, whose face the row wears (item 2760); `nil` for a report written before the field.
    public let agentId: String?
    public let endedAs: String
    public let report: String
    public let tainted: Bool
    public let attemptRunId: String?

    public init(
        orderId: String, orderTitle: String, agent: String, agentId: String?, endedAs: String, report: String, tainted: Bool,
        attemptRunId: String?
    ) {
        self.orderId = orderId
        self.orderTitle = orderTitle
        self.agent = agent
        self.agentId = agentId
        self.endedAs = endedAs
        self.report = report
        self.tainted = tainted
        self.attemptRunId = attemptRunId
    }

    /// The report a `steer` event's data carries (`source` `work_report`); `nil` for any other steer, and for an older
    /// work order's note, which has no fields.
    public init?(steer data: [String: JSONValue]) {
        guard data["source"]?.string == "work_report", let orderId = data["order_id"]?.string, let orderTitle = data["order_title"]?.string,
            let agent = data["agent"]?.string, let endedAs = data["ended_as"]?.string, let report = data["report"]?.string,
            let tainted = data["tainted"]?.bool
        else { return nil }
        self.init(
            orderId: orderId, orderTitle: orderTitle, agent: agent, agentId: data["agent_id"]?.string, endedAs: endedAs, report: report,
            tainted: tainted, attemptRunId: data["attempt_run_id"]?.string)
    }
}

/// The `source` of the `steer` event of a task's result handed to its chat (item 2759, `task_results.py`).
public let taskResultSource: String = "task_result"

/// The task's title out of the daemon's line for a task's result (`task_result_shown`): `“<title>” with <who>`, which a
/// line stored before item 4042 follows with `: <the result's start>`, cut with `...[N more chars]`. The title alone, as
/// plain words; a line cut inside the title loses the cut's mark. Pure.
public func taskResultTitle(_ shown: String) -> String {
    var title: Substring = Substring(shown)
    if title.hasPrefix("“") { title = title.dropFirst() }
    if let end: Range<Substring.Index> = title.range(of: "” with ") {
        title = title[..<end.lowerBound]
    } else if let cut: Range<Substring.Index> = title.range(of: "\n...[") {
        title = title[..<cut.lowerBound]
    }
    return plainWords(String(title))
}

/// A helper's report that came back after the run that started it went on without it (item 2899, the daemon's
/// `agent/reported_back.py`): the helper's own words, never fenced, and, when it is a bot's reply to a message
/// (`message_agent`), the bot that wrote them: its id, whose face a row wears, and its name. A helper that is no bot's
/// names none.
public struct HelperReport: Sendable, Equatable, Hashable {
    public let report: String
    public let agentId: String?
    public let agentName: String?
    /// Whether it is a member's reply in a group chat (item 2912): the chat draws it as that member's own message, a
    /// folded line anywhere else. `false` for a report written before the field.
    public let group: Bool

    public init(report: String, agentId: String?, agentName: String?, group: Bool = false) {
        self.report = report
        self.agentId = agentId
        self.agentName = agentName
        self.group = group
    }

    /// Whether the chat draws the report as the member's own message: a group chat's reply, by a bot with a name and an
    /// id for its face.
    public var isMemberMessage: Bool { group && agentId != nil && agentName != nil }

    /// The report a `steer` event's data carries (`source` `helper_report`); `nil` for any other steer, and for a report
    /// written before the fields, which `init(note:)` reads from the note.
    public init?(steer data: [String: JSONValue]) {
        guard data["source"]?.string == "helper_report", let report = data["report"]?.string else { return nil }
        let name: String? = data["agent_name"]?.string
        self.init(
            report: report, agentId: data["agent_id"]?.string, agentName: name?.isEmpty == false ? name : nil,
            group: data["group"]?.bool == true)
    }

    /// The report of a note written before the fields, or of the goal of a run a report started: its words with the
    /// note's words to the model taken out (`helperReportWords`), and no author.
    public init(note: String) {
        self.init(report: helperReportWords(note), agentId: nil, agentName: nil)
    }
}

/// What an agent of a group chat told another one at work, as the daemon's `agent/group_talk.py` writes it: a head for the
/// model, the agent's words in a `peer_message` fence that names it, and a line of what to do with them.
public struct PeerNote: Sendable, Equatable, Hashable {
    public let sender: String
    public let words: String
    /// Whether the agent ended its part with these words; else it wrote while both worked.
    public let finished: Bool

    public init(sender: String, words: String, finished: Bool) {
        self.sender = sender
        self.words = words
        self.finished = finished
    }

    /// `nil` for a text that is no such note. A note stored cut may have lost the fence's end: its words go to the text's.
    public init?(note: String) {
        guard note.hasPrefix("[group chat] "), let opened = note.range(of: "<peer_message "),
            let named = note[opened.upperBound...].range(of: "from=\""), let end = note[named.upperBound...].range(of: "\">\n")
        else { return nil }
        let close: String.Index = note.range(of: "\n</peer_message ", options: .backwards)?.lowerBound ?? note.endIndex
        guard end.upperBound <= close else { return nil }
        let sender: String = String(note[named.upperBound..<end.lowerBound])
        self.init(
            sender: sender, words: String(note[end.upperBound..<close]).trimmingCharacters(in: .whitespacesAndNewlines),
            finished: note.hasPrefix("[group chat] \(sender) finished its part"))
    }
}

/// What stands between the marks of the first fence the note opens (`<tag …>` … `</tag …>`, `agent_reply` or
/// `delegate_content`), trimmed; `nil` when it has none.
private func fencedReport(in note: String) -> String? {
    var first: (tag: String, at: Range<String.Index>)?
    for tag in ["agent_reply", "delegate_content"] {
        guard let at: Range<String.Index> = note.range(of: "<\(tag)") else { continue }
        if let current = first, current.at.lowerBound <= at.lowerBound { continue }
        first = (tag, at)
    }
    guard let opened = first, let openEnd = note[opened.at.upperBound...].range(of: ">"),
        let close = note[openEnd.upperBound...].range(of: "</\(opened.tag)")
    else { return nil }
    return String(note[openEnd.upperBound..<close.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
}

/// The report a helper's note carries, for a note written before the report was a field (item 2329, then item 2899, as
/// the web's `reportWords`): what stands between the fence's marks; else what follows the head of the helper's end,
/// without what the note adds after the report; else the note without its leading "[system note]" line. Nothing of the
/// note's words to the model is left: no "[system note]", no run id, no fence. A text with none of these marks is
/// returned whole. Pure.
public func helperReportWords(_ note: String) -> String {
    if let inside: String = fencedReport(in: note) { return inside }
    // The head of a helper's end as a note gives it: a bot's reply ("Scout (run run_1) ended as done after 3 steps.") or a
    // helper's ("Delegated run run_1 on model ended as done after 3 steps."). Made here, not kept in a global: a regular
    // expression is not `Sendable` in every SDK, and this runs only for a note written before the fields.
    let head: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"^(?:Delegated run \S+ on \S+|.+? \(run \S+\)) ended as .+? after \d+ steps\.\n"#, options: [.anchorsMatchLines])
    var words: String = note
    if let match: NSTextCheckingResult = head?.firstMatch(in: note, range: NSRange(note.startIndex..., in: note)),
        let found: Range<String.Index> = Range(match.range, in: note)
    {
        words = String(note[found.upperBound...])
    } else if note.trimmingCharacters(in: .whitespacesAndNewlines).hasPrefix("[system note]") {
        words = note.firstIndex(of: "\n").map { String(note[note.index(after: $0)...]) } ?? ""
    }
    words = words.trimmingCharacters(in: .whitespacesAndNewlines)
    // What a note adds after the report: the plan step it leaves open, what the lead is told of the other agents, the
    // missing Verification section. They come in any order: peeled from the end until none is left.
    let trailers: [NSRegularExpression] = [
        #"\nIt was started for plan step \d+, which stays as it is:[^\n]*$"#,
        #"\n(?:Still working in this chat:|No other agent works in this chat now:)[^\n]*$"#,
        #"\nNo Verification section was reported;[^\n]*$"#,
        #"\nIt could not ask the user for what it needs from them,[^\n]*$"#,
        #"\nPlan step \d+: proposed status is [^\n]*$"#,
    ].compactMap { try? NSRegularExpression(pattern: $0) }
    var before: String = ""
    while before != words {
        before = words
        for trailer in trailers {
            let range: NSRange = NSRange(words.startIndex..., in: words)
            words = trailer.stringByReplacingMatches(in: words, range: range, withTemplate: "")
                .trimmingCharacters(in: .whitespacesAndNewlines)
        }
    }
    return words
}
