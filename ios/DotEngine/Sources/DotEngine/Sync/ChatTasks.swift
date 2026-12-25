import Foundation

// A chat's tasks as DotNext shows them (item 2013, slice 3 of item 1982): the count in the chat's menu, each task's state
// word, and the toast of a message that stopped tasks. Pure.

/// What a task's row says of it: at work, waiting on the owner, or how its newest run ended.
public enum TaskPhase: String, Sendable, Equatable {
    case working
    case waits
    case done
    case stopped
    case failed
}

/// The phase of a task: its `state`, and for an ended one its run's `status` (`cancelled` is a stop, `failed` a failure,
/// any other end is done).
public func taskPhase(_ task: ChatTaskView) -> TaskPhase {
    if taskWaitsForOwner(task) { return .waits }
    switch task.state {
    case "working": return .working
    default:
        switch task.status {
        case "cancelled": return .stopped
        case "failed": return .failed
        default: return .done
        }
    }
}

/// How many tasks of the chat work or wait on the owner: **This chat's tasks** in the chat's menu; 0 while the chat has no lane.
public func openTaskCount(_ tasks: TasksView?) -> Int {
    (tasks?.tasks ?? []).filter { taskPhase($0) == .working || taskPhase($0) == .waits }.count
}

/// How many tasks of the chat **This chat's tasks** in the chat's menu counts: those that work or wait on the owner, and the others whose
/// end the owner has not seen (item 2756: a task that ended unseen had no way to it); 0 hides the line.
public func capsuleTaskCount(_ tasks: TasksView?) -> Int {
    (tasks?.tasks ?? []).filter { taskPhase($0) == .working || taskPhase($0) == .waits || ($0.unread == true && !$0.own) }.count
}

/// A Mac before item 4213 calls a blocked task "working". Both forms wait for the owner, as can a finished answer.
func taskWaitsForOwner(_ task: ChatTaskView) -> Bool {
    task.waitingForOwner == true || task.state == "waits" || (task.state == "working" && task.status == "blocked")
}

/// The run still occupies its task, irrespective of how its row describes a wait. Send now still stops such a run.
public func taskIsActive(_ task: ChatTaskView) -> Bool {
    task.state == "working" || ["queued", "running", "blocked", "ending"].contains(task.status)
}

/// A chat's occupied sibling has a card in its own sheet. Its line in the chat says the wait; the head shows it in the
/// mascot's face alone, without words and without copying the card (item 4236).
public func workingTaskWaitsForOwner(in view: ThreadView?) -> Bool {
    guard let view, view.thread.laneOf == nil else { return false }
    return (view.tasks?.tasks ?? []).contains { !$0.own && taskIsActive($0) && taskWaitsForOwner($0) }
}

/// A sibling listed in the menu waits for the owner or has an unseen end. Ordinary work alone does not mark the menu.
public func tasksMarkMenu(_ tasks: TasksView?, open: String) -> Bool {
    (tasks?.tasks ?? []).contains { task in
        !task.own && task.threadId != open
            && (task.unread == true || taskWaitsForOwner(task))
    }
}

/// The tasks on screen whose end the owner has not seen (item 2756): the lane whose own screen it is, or every task of a
/// chat that draws them itself (item 4045). Being on screen marks them seen on the Mac, as an open chat's row does
/// (`chatsToMarkSeen`). Pure.
public func lanesToMarkSeen(_ view: ThreadView) -> [String] {
    let unseen: [String] = (view.tasks?.tasks ?? []).filter { !$0.own && $0.unread == true }.map(\.threadId)
    if view.thread.laneOf != nil { return unseen.filter { $0 == view.thread.id } }
    return view.laneRuns == nil ? [] : unseen
}

/// Whether the chat has tasks of its own besides itself (a lane): the composer's Stop then stops every task.
public func hasTasks(_ tasks: TasksView?) -> Bool {
    !(tasks?.tasks ?? []).isEmpty
}

/// What the screen says after a message that was a stop (item 2012's routing). Where any other message went, the chat
/// shows: it stays where it was typed (item 4046).
public enum RouteNotice: Sendable, Equatable {
    /// It stopped every task of the chat.
    case stoppedAll
    /// It stopped one task, `title`.
    case stopped(title: String)
}

/// The notice for `routed`, with the chat's tasks as they stand after it; `nil` when the message was no stop, or the
/// task it stopped is not among `tasks`.
public func routeNotice(_ routed: RoutedMessage, tasks: TasksView) -> RouteNotice? {
    guard routed.kind == "stopped" else { return nil }
    if routed.threadId == tasks.chatId { return .stoppedAll }
    return tasks.tasks.first { $0.threadId == routed.threadId }.map { .stopped(title: $0.title) }
}
