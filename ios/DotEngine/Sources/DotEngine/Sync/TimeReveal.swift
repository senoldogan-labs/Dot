import Foundation

// How a drag of the chat to the left reads, how far it slides the rows to show when each message was written, and that
// time (item 2450), as the web's `revealrules.js`. Pure.

/// How wide the column of times is that a drag to the left opens at the right of the messages, in points.
public let timeColumnWidth: Double = 64

/// How far a finger moves before its drag is read as across or down, in points.
public let dragSlop: Double = 10

/// What a finger is doing that moved `dx` across and `dy` down.
public enum DragIntent: Equatable, Sendable {
    /// A drag to the left, more across than down (half again as much): it shows the times.
    case reveal
    /// A scroll, or a drag to the right (a quote, the way back): not the reveal's.
    case other
    /// Not past the slop yet.
    case undecided
}

/// What a finger that moved `dx` across and `dy` down from where it touched is doing.
public func dragIntent(dx: Double, dy: Double) -> DragIntent {
    if (dx * dx + dy * dy).squareRoot() < dragSlop { return .undecided }
    return dx < 0 && abs(dx) > abs(dy) * 1.5 ? .reveal : .other
}

/// How far the rows slide left for a drag of `dx` (negative to the left): the finger's own way up to the column's width,
/// then a fifth of the rest, a rubber band; nothing for a drag to the right.
public func revealOffset(dx: Double) -> Double {
    let pulled: Double = max(0, -dx)
    return pulled <= timeColumnWidth ? pulled : timeColumnWidth + (pulled - timeColumnWidth) / 5
}

/// The time a drag shows beside `epoch` (seconds): hours and minutes on the 24-hour clock in `timeZone` ("18:43"), as
/// the web's column shows it.
public func revealClock(_ epoch: Double, timeZone: TimeZone) -> String {
    var calendar: Calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = timeZone
    let parts: DateComponents = calendar.dateComponents([.hour, .minute], from: Date(timeIntervalSince1970: epoch))
    return String(format: "%02d:%02d", parts.hour ?? 0, parts.minute ?? 0)
}

/// When the message of the transcript row `itemId` was written, from what the chat holds (epoch seconds): the owner's
/// goal when its run began (`u:`), a message or a note at its event (`s:`, `n:`, `a:`), a run's answer as it ended
/// (`r:`), a bot's answer at its run's end (`as:`), Dot's first words at their event (`fw:`). `nil` for a row that is no
/// message (a step, a card) and for the phone's own message not on the Mac yet. Pure.
public func messageTime(of itemId: String, in chat: ChatProjection) -> Double? {
    guard let colon: String.Index = itemId.firstIndex(of: ":") else { return nil }
    let kind: Substring = itemId[..<colon]
    let rest: String = String(itemId[itemId.index(after: colon)...])
    switch kind {
    case "s", "n", "a":
        guard let eventId: Int = Int(rest) else { return nil }
        return eventTime(eventId, in: chat)
    case "u":
        return chat.heldRuns.first { $0.id == rest }?.createdAt ?? chat.runs[rest]?.events.first?.ts
    case "r":
        return chat.heldRuns.first { $0.id == rest }?.finishedAt ?? chat.runs[rest]?.events.last { $0.kind == "run_finished" }?.ts
    case "as":
        return chat.runs[rest]?.events.last { $0.kind == "run_finished" }?.ts
    case "fw":
        return chat.runs[rest]?.events.first { $0.kind == "first_words" }?.ts
    default:
        return nil
    }
}

/// The time of the event `eventId`, from the runs' timelines or the events the view showed.
private func eventTime(_ eventId: Int, in chat: ChatProjection) -> Double? {
    for timeline in chat.runs.values {
        if let event: EventRecord = timeline.event(id: eventId) { return event.ts }
    }
    return chat.view?.shownEvents?.first { $0.id == eventId }?.ts
}
