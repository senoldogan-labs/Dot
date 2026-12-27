import Foundation

// Where a run opens (item 2845, issue 1958: "Chats, Tasks and Unread are too mixed; we keep jumping between them"). A
// notification, a link and a row of Activity each worked out the chat of a run on their own: the push and the link read
// the run's own thread, so a helper's run opened the helper's thread, and Activity used the chat at the top of the run's
// delegations only when its row named it. One resolver now (`AppModel.resolveRun`), and this is its pure part.

/// The chat a run opens, and the bot whose chat it is when the run says it.
public struct RunTarget: Sendable, Hashable {
    /// The chat to open: the root thread, the chat at the top of the run's delegations.
    public let thread: String
    /// The bot of the run at the top, `nil` for Dot's and when it is not known (a root thread named with no run read):
    /// the screen finds the bot, or the team, by the chat.
    public let agent: String?
    /// The task whose line the chat opens at, when the run was one of its tasks' (item 4046).
    public private(set) var task: TaskArrival? = nil

    public init(thread: String, agent: String?) {
        self.thread = thread
        self.agent = agent
    }

    /// This target, `tasks` read for its thread: a task's thread opens the chat it is a task of, at that task's line for
    /// `run`; a chat stays as it is. The daemon's run does not say it is a task's, its thread's tasks name the chat. Pure.
    public func inItsChat(_ tasks: TasksView, run: String) -> RunTarget {
        guard tasks.chatId != thread else { return self }
        var target: RunTarget = RunTarget(thread: tasks.chatId, agent: nil)
        target.task = TaskArrival(thread: thread, run: run)
        return target
    }
}

/// A task's run a notification or a link asked for: the task's thread and the run.
public struct TaskArrival: Sendable, Hashable {
    public let thread: String
    public let run: String

    public init(thread: String, run: String) {
        self.thread = thread
        self.run = run
    }
}

/// How many runs up a run's delegations are followed at most: a chain that long is a loop the daemon never wrote.
public let runChainLimit: Int = 8

/// The run a row opens: its own, or the one its `#/runs/<id>` link names; `nil` for a row that opens no chat (a
/// schedule due, or `#/runs` with no id).
public func runOpened(by row: ActivityRow) -> String? {
    if let run = row.runId, !run.isEmpty { return run }
    return PhoneRunLink.run(inRoute: row.href)
}

/// The chat a run opens (pure). A root thread a row, a push or a link names is the chat: nothing is read. Otherwise
/// `chain` is the run and the runs that delegated it, one above the other (the run first, the one no run started last):
/// the chat is the last one's thread, so a helper's run opens the chat that started it and not its own thread. Where the
/// chain stops short (a run above it that cannot be read), the chat is the last run read's. `nil` for no run at all.
public func runTarget(rootThread: String?, chain: [RunRecord]) -> RunTarget? {
    if let rootThread { return RunTarget(thread: rootThread, agent: nil) }
    guard let top: RunRecord = chain.last else { return nil }
    return RunTarget(thread: top.threadId, agent: top.agentId)
}

/// The chat of the list whose latest run `run` is, which names a run's chat with no read of the Mac (item 4334): a row's
/// latest run is the chat's own, one no run delegated. `nil` for any other run. Pure.
public func listedChat(of run: String, in rows: [ThreadRow]) -> String? {
    rows.first { $0.summary.latestRunId == run }?.summary.id
}
