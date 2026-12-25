import Foundation

/// The queued messages the queue sheet shows (item 2134): those the Mac lists, but one this phone took out (`leaving`)
/// while the Mac still lists it, and one whose removal is on its way. A removal the Mac refused is in neither: the sheet
/// takes it out of `leaving` (item 3639), and the message shows again. Pure.
public func shownQueue(_ messages: [QueuedMessageView], leaving: Set<String>, outbox: [OutboxItem]) -> [QueuedMessageView] {
    var hidden: Set<String> = leaving
    for item in outbox {
        if case .removeQueued(_, let id) = item.action { hidden.insert(id) }
    }
    return messages.filter { !hidden.contains($0.id) }
}

/// The messages waiting in the chat: those of its own queue, then those of its tasks' (item 4045). Pure.
public func chatQueue(_ view: ThreadView?) -> [QueuedMessageView] {
    (view?.queue.messages ?? []) + (view?.laneQueue ?? [])
}

/// The rows of the chat's queue sheet, also counted by the menu before the sheet opens.
public func shownQueue(in view: ThreadView?, leaving: Set<String>, outbox: [OutboxItem]) -> [QueuedMessageView] {
    shownQueue(chatQueue(view), leaving: leaving, outbox: outbox)
}

/// The threads whose waiting messages start only once the owner resumes their queue: the chat's own, and its tasks'. Pure.
public func heldQueues(_ view: ThreadView?) -> [String] {
    guard let view else { return [] }
    let own: [String] = view.queue.held && !view.queue.messages.isEmpty ? [view.thread.id] : []
    return own + (view.laneQueueHeld ?? [])
}

/// The threads whose refused changes the chat `thread` tells: its own and its tasks', whose waiting messages its queue
/// sheet holds. A task's own screen tells its own alone. Pure.
public func toldOf(_ thread: String, _ view: ThreadView?) -> Set<String> {
    guard let tasks: TasksView = view?.tasks, tasks.chatId == thread else { return [thread] }
    return Set(tasks.tasks.map(\.threadId)).union([thread])
}
