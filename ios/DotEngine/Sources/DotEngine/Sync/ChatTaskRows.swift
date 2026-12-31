import Foundation

// A chat's tasks as rows of the chat they were asked in (item 4045): the owner's message with its files, one line that
// says how the task stands, the words the owner sent on to it, and its answer at the time it came. Pure.

/// The line under the message that a task works on: a tap opens the task's own screen.
public struct ChatTaskLine: Sendable, Equatable {
    /// The run whose work the line tells, and its task.
    public let run: String
    public let thread: String
    /// The task's title; `nil` when the message above it says the same.
    public let title: String?
    public let phase: TaskPhase

    public init(run: String, thread: String, title: String?, phase: TaskPhase) {
        self.run = run
        self.thread = thread
        self.title = title
        self.phase = phase
    }
}

/// Where a chat opened for a task's run stands (item 4046): the task's line, and whether its sheet opens with it.
public struct ArrivalPlace: Sendable, Equatable {
    public let row: String?
    public let opensSheet: Bool

    public init(row: String?, opensSheet: Bool) {
        self.row = row
        self.opensSheet = opensSheet
    }
}

/// The place of `arrival` among the chat's rows: the line that tells its run, or the message it began; `atWork` are the
/// tasks' runs at work. The sheet stands open while a run at work waits for the owner, whose card stands in the task's
/// own screen alone (one that ended with a question asks in the chat, and is answered there), and when no line held is
/// of that run (an older Mac, a run before the page held): the task's screen tells it then, over the task's newest line.
public func arrivalPlace(_ arrival: TaskArrival, in items: [TranscriptItem], atWork: Set<String>) -> ArrivalPlace {
    let lines: [(id: String, line: ChatTaskLine)] = items.compactMap { item in
        guard case .task(let id, let line) = item, line.thread == arrival.thread else { return nil }
        return (id: id, line: line)
    }
    guard let found = lines.last(where: { $0.line.run == arrival.run || $0.id == "task:\(arrival.run)" }) else {
        return ArrivalPlace(row: lines.last?.id, opensSheet: true)
    }
    return ArrivalPlace(row: found.id, opensSheet: found.line.phase == .waits && atWork.contains(found.line.run))
}

/// A row of a task, and when it came.
struct TaskRow: Equatable {
    let at: Double
    let item: TranscriptItem
}

/// How the task's run `run` stands for the owner: a run at work waits when the task says so (a card of it is open), and
/// one that ended with a question to the owner waits too.
func taskPhase(of run: RunRecord, in tasks: TasksView?) -> TaskPhase {
    // Only the matching snapshot can say this run has a card or ended with a question in its answer.
    if run.isActive || run.status == "done",
       let task = tasks?.tasks.first(where: { $0.runId == run.id && $0.status == run.status }),
       taskWaitsForOwner(task) { return .waits }
    if run.isActive { return .working }
    if endedWaitingOnOwner(status: run.status, endReason: run.endReason, parentRunId: run.parentRunId, finished: nil) { return .waits }
    switch run.status {
    case "cancelled": return .stopped
    case "failed": return .failed
    default: return .done
    }
}

/// The line of each message that a task works on, by the id of the run the message began. A run that goes on with an
/// earlier one's goal (a resumed one) has no message of its own: the line of that earlier run tells how it stands.
func taskLines(_ runs: [RunRecord], tasks: TasksView?) -> [String: ChatTaskLine] {
    var lines: [String: ChatTaskLine] = [:]
    var opener: [String: RunRecord] = [:]
    for run in runs {
        let began: RunRecord = run.carriesEarlierGoal ? opener[run.threadId] ?? run : run
        opener[run.threadId] = began
        let title: String = tasks?.tasks.first { $0.threadId == run.threadId }?.title ?? ""
        lines[began.id] = ChatTaskLine(
            run: run.id, thread: run.threadId, title: title.isEmpty || saysTheSame(title, began.goal) ? nil : title,
            phase: taskPhase(of: run, in: tasks))
    }
    return lines
}

/// Whether the task's `title` only repeats the owner's `message`: its words, or its beginning.
private func saysTheSame(_ title: String, _ message: String) -> Bool {
    let words: String = messageWords(message)
    return sameWords(title, words) || sameWords(title, shortTitle(words)) || sameWords(title, firstLine(words))
}

/// The rows of the chat's tasks, oldest first. A row from before the oldest run held waits for the page before it, where
/// the same run is told again.
func taskRows(of chat: ChatProjection, context: TranscriptContext, memo: TranscriptMemo) -> [TaskRow] {
    let runs: [RunRecord] = chat.taskRuns
    let held: Set<String> = Set(runs.map(\.id))
    memo.tasks = memo.tasks.filter { held.contains($0.key) }
    guard !runs.isEmpty else { return [] }
    let shown: [String: [EventRecord]] = Dictionary(grouping: chat.shownEvents.filter { held.contains($0.runId) }, by: \.runId)
    let lines: [String: ChatTaskLine] = taskLines(runs, tasks: chat.view?.tasks)
    let from: Double = chat.hasEarlier ? chat.oldestHeld ?? -.infinity : -.infinity
    let rows: [TaskRow] = runs.flatMap { run in
        let rows = taskRows(of: run, line: lines[run.id], built: builtTask(run, events: shown[run.id] ?? [], schedules: chat.view?.schedules ?? [], context: context, memo: memo))
        memo.recordFileSource(of: run, rows: rows.map(\.item))
        return rows
    }
    // Rows of the same instant keep the order they were made in: the message, its line.
    return rows.enumerated().filter { $1.at >= from }.sorted { ($0.element.at, $0.offset) < ($1.element.at, $1.offset) }.map(\.element)
}

/// The rows of a task's run as the chat's own runs build theirs, from the events the view tells of it.
private func builtTask(_ run: RunRecord, events: [EventRecord], schedules: [ChatSchedule], context: TranscriptContext, memo: TranscriptMemo) -> [Built] {
    let timeline: RunTimeline = events.reduce(RunTimeline()) { held, event in held.adding(event) ?? held }
    let inputs: RunInputs = RunInputs(
        stored: StoredInputs(
            run: run, timeline: TimelineMark(timeline), heard: nil, helpers: [], schedules: schedules, shown: [], context: context,
            autoLines: false, delegated: [], reported: []),
        writing: nil, thinking: nil, printing: [:])
    if let kept: MemoRun = memo.tasks[run.id], kept.inputs == inputs { return kept.built.rows }
    let made: MemoRun = MemoRun(
        inputs: inputs, stored: storedRows(inputs.stored, timeline: timeline, from: nil, ended: [], images: madeImages(of: run.id, events: timeline.events)))
    memo.tasks[run.id] = made
    return made.built.rows
}

/// The rows of one run of a task in the chat: its message with the task's `line` under it, then each row at its time. How
/// the run ended is the line's to say; what it needs from the owner is part of what it said.
private func taskRows(of run: RunRecord, line: ChatTaskLine?, built: [Built]) -> [TaskRow] {
    var rows: [TaskRow] = []
    var needs: String = ""
    for row in built {
        switch row.item {
        case .ended(_, waitingEnd, let words): needs = words
        case .ended, .limit: continue
        case .owner, .automation, .helperReport:
            rows.append(TaskRow(at: row.start, item: row.item))
        case .answer, .images:
            rows.append(TaskRow(at: run.finishedAt ?? row.start, item: row.item))
        default:
            rows.append(TaskRow(at: row.start, item: row.item))
        }
    }
    if !needs.isEmpty { rows = asking(rows, run: run, needs: needs) }
    if let line {
        let opened: Int = rows.first?.item.id == "u:\(run.id)" ? 1 : 0
        rows.insert(TaskRow(at: run.createdAt, item: .task(id: "task:\(run.id)", line: line)), at: opened)
    }
    return rows
}

/// `rows` with what the run needs from the owner at the end of its answer, or as its answer when it said nothing else.
private func asking(_ rows: [TaskRow], run: RunRecord, needs: String) -> [TaskRow] {
    let ended: Double = run.finishedAt ?? run.createdAt
    guard let at: Int = rows.lastIndex(where: { $0.item.id == "r:\(run.id)" }), case .answer(let id, let text, _, let endedAt) = rows[at].item else {
        return rows + [TaskRow(at: ended, item: .answer(id: "r:\(run.id)", text: needs, writing: false, endedAt: run.finishedAt))]
    }
    guard !text.contains(needs) else { return rows }
    var next: [TaskRow] = rows
    next[at] = TaskRow(at: rows[at].at, item: .answer(id: id, text: "\(text)\n\n\(needs)", writing: false, endedAt: endedAt))
    return next
}

/// The chat's runs, each a block of rows that stays whole under the time it began, with the tasks' `rows` between them: a
/// row stands after every run of the chat that began before it came.
func placing(_ rows: [TaskRow], among blocks: [(run: RunRecord, items: [TranscriptItem])]) -> [TranscriptItem] {
    guard !rows.isEmpty else { return blocks.flatMap(\.items) }
    var out: [TranscriptItem] = []
    var next: Int = 0
    for block in blocks {
        while next < rows.count, rows[next].at < block.run.createdAt {
            out.append(rows[next].item)
            next += 1
        }
        out += block.items
    }
    return out + rows[next...].map(\.item)
}

/// Hide a result notice for this chat's tasks, and a start link only when its destination already has an inline task line.
func withoutOwnTaskNotes(_ items: [TranscriptItem], in chat: ChatProjection) -> [TranscriptItem] {
    guard chat.drawsTasks else { return items }
    let lanes: Set<String> = Set((chat.view?.tasks?.tasks ?? []).filter { !$0.own }.map(\.threadId)).union(chat.taskRuns.map(\.threadId))
    let drawn: Set<String> = Set(items.compactMap { item in
        guard case .task(_, let line) = item else { return nil }
        return line.thread
    })
    return items.filter { item in
        switch item {
        case .taskResult(_, _, let thread): !lanes.contains(thread)
        case .startedBeside(_, let thread): !drawn.contains(thread)
        default: true
        }
    }
}

/// Whether the row `itemId` is of a task of the chat: its reactions, edits and reports are the task's own screen's.
public func isTaskRow(_ itemId: String, in chat: ChatProjection) -> Bool {
    guard chat.drawsTasks, let colon: String.Index = itemId.firstIndex(of: ":") else { return false }
    let rest: Substring = itemId[itemId.index(after: colon)...]
    if itemId.hasPrefix("task:") { return true }
    let runs: [RunRecord] = chat.taskRuns
    if runs.contains(where: { $0.id == rest }) { return true }
    guard let event: Int = Int(rest.prefix { $0 != ":" }) else { return false }
    return chat.shownEvents.contains { shown in shown.id == event && runs.contains { $0.id == shown.runId } }
}
