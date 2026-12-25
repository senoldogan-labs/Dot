import Foundation

// The chats of a bot or a group as the sheet behind Chats in a chat's ⋯ menu lists and counts them (items 2722 and 4163).

/// How a chat of a bot stands in the bot's chats sheet (item 2722).
public enum ChatStand: Sendable, Hashable {
    /// Its run ended asking the owner something, or waits on an approval.
    case needsYou
    /// Its run works, or waits on its helpers.
    case working
    /// Nothing runs, and it holds words the owner has not read.
    case unread
    case rest
}

/// One row of the bot's chats sheet: a chat of the bot, its title, how it stands and whether it is the chat on screen.
public struct BotChatRow: Sendable, Hashable, Identifiable {
    public let id: String
    public let title: String
    public let stand: ChatStand
    public let current: Bool

    public init(id: String, title: String, stand: ChatStand, current: Bool) {
        self.id = id
        self.title = title
        self.stand = stand
        self.current = current
    }
}

/// How a chat's row stands in the chats sheet (pure): what waits on the owner, what works, else whether it is unread.
/// Unread is the one rule of item 2843 (`ordinaryUnread`), as the web's sheet has it (items 3084 and 3125): a muted
/// bot's or group's unread does not count, an ask always does, and a group's chats all count where a bot's own work
/// does not. `group` says the chats are a team's; `muted` is that bot's or group's.
public func chatStand(_ row: ThreadRow, group: Bool, muted: Bool) -> ChatStand {
    switch rowState(row) {
    case .needsYou: .needsYou
    case .working, .waitingOnHelpers: .working
    // A task's unread is its chat's (item 2756): no list holds a lane.
    case .waiting, .rest: !muted && ordinaryUnread(row, group: group) ? .unread : .rest
    }
}

/// The chats the bot's chats sheet lists while its screen shows `open` (pure): every conversation the owner holds with
/// the bot that is not hidden (a group's chats all count, a work source's among them), a chat that needs the owner
/// whatever it is (item 2756: a schedule's question lit Dot's mark, and no chat in the sheet said why; a blocked run
/// waits too, items 3084 and 3125), and the open one whatever it is; those that wait on the owner or work first, then
/// those unread, then the rest, each part by the latest move first. The web's sheet (`botchatwords.js`) lists the
/// same; `tests/fixtures/bot_chat_rows.json` holds the cases both are read against.
public func botChatRows(_ rows: [ThreadRow], open: String, group: Bool, muted: Bool) -> [BotChatRow] {
    func rank(_ stand: ChatStand) -> Int {
        switch stand {
        case .needsYou: 0
        case .working: 1
        case .unread: 2
        case .rest: 3
        }
    }
    return rows
        .filter { $0.summary.id == open || needsOwner($0) || ((group || isConversation($0.summary)) && $0.summary.hiddenAt == nil) }
        .map { (row: $0, stand: chatStand($0, group: group, muted: muted)) }
        .sorted { one, other in
            if rank(one.stand) != rank(other.stand) { return rank(one.stand) < rank(other.stand) }
            return (one.row.summary.updatedAt, one.row.summary.id) > (other.row.summary.updatedAt, other.row.summary.id)
        }
        .map { BotChatRow(id: $0.row.summary.id, title: $0.row.summary.title, stand: $0.stand, current: $0.row.summary.id == open) }
}

/// How many of the bot's other chats work, wait on the owner or are unread (pure): what Chats in the chat's ⋯
/// menu counts.
public func otherChatsAttention(_ chats: [BotChatRow]) -> Int {
    chats.filter { !$0.current && $0.stand != .rest }.count
}

/// Whether one of those other chats waits on the owner or ended unseen (pure, item 4163), as far as the entry stands at
/// `place` at all (`chatsEntryCount`): what the ⋯ menu that holds the entry wears a dot for.
public func chatsEntryMarked(place: ChatsEntryPlace, ownerChats: [ThreadRow], open: String, group: Bool, muted: Bool) -> Bool {
    guard chatsEntryCount(place: place, ownerChats: ownerChats, open: open, group: group, muted: muted) != nil else { return false }
    return botChatRows(ownerChats, open: open, group: group, muted: muted).contains { !$0.current && ($0.stand == .needsYou || $0.stand == .unread) }
}

/// Where a chat stands to the screen of its owner, the bot or the group whose chats the Chats entry lists (item 3596,
/// findings 7 and 13 of the phone-navigation audit): on that screen itself, a task of its chat pushed over it, a
/// helper's chat in its sheet over it, or anywhere else, where no entry stands.
public enum ChatsEntryPlace: Sendable, Hashable {
    case ownerScreen
    case pushedTask
    case helperSheet
    case elsewhere
}

/// Where `thread` stands to its owner's screen, whose open chat is `open` (`nil`: the chat has no such owner on
/// screen), pushed from `pushedFrom` or shown in a helper's sheet as `helperCurrent` (pure). A helper's sheet over a
/// pushed task is the sheet, not the task.
public func chatsEntryPlace(open: String?, thread: String, pushedFrom: String?, helperCurrent: String?) -> ChatsEntryPlace {
    guard open != nil else { return .elsewhere }
    if thread == open { return .ownerScreen }
    if helperCurrent == thread { return .helperSheet }
    if pushedFrom != nil { return .pushedTask }
    return .elsewhere
}

/// Back closes only the current presentation; choosing a chat is a return to the owner's screen (item 4089).
public enum OwnerChatMove: Sendable {
    case back
    case choose(String)
}

/// Given the presentations above the owner, outermost first, which to close and which chat to show in place.
/// On an explicit choice clear the inner bindings before their presenters go away. Choosing the already open
/// chat leaves its screen, including its draft and reading place, intact.
public func ownerChatTransition<Overlay>(open: String, overlays: [Overlay], move: OwnerChatMove) -> (close: [Overlay], select: String?) {
    switch move {
    case .back: (Array(overlays.suffix(1)), nil)
    case .choose(let thread): (Array(overlays.reversed()), thread == open ? nil : thread)
    }
}

/// What the Chats entry counts on a chat at `place` (pure): `nil`, no entry, away from the owner's screen and its
/// pushed task and helper chats, and while the owner, a bot or a group (`group`), has no other chat to go to. The
/// count is the owner's screen's own, `otherChatsAttention` of the chats its sheet lists while `open` shows there,
/// counted the same from a pushed task or a helper's chat, so the numbers never disagree; `muted` is the owner's.
public func chatsEntryCount(place: ChatsEntryPlace, ownerChats: [ThreadRow], open: String, group: Bool, muted: Bool) -> Int? {
    guard place != .elsewhere else { return nil }
    let chats: [BotChatRow] = botChatRows(ownerChats, open: open, group: group, muted: muted)
    guard chats.count >= 2 else { return nil }
    return otherChatsAttention(chats)
}
