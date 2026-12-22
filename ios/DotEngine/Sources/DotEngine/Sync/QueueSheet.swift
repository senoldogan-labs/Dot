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
