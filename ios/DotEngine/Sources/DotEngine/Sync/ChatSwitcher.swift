import Foundation

// The chat switcher (item 2241): a strip under a chat's header with the chats of a run's helpers (a team's bots) that
// work side by side, gone through with one tap each. A bot's own chats are the Chats button's sheet on the composer
// (item 2722), which lists them all.

/// How a chat of the switcher stands, as its chip marks it.
public enum SwitchMark: Sendable, Hashable {
    case needsYou
    case working
    case failed
    case done
}

/// One chip of the switcher: a helper's chat to go to, its title, the bot whose face it shows (`nil`: the mark alone) and
/// how it stands.
public struct SwitchChat: Sendable, Hashable, Identifiable {
    public let id: String
    public let title: String
    public let agentId: String?
    public let mark: SwitchMark

    public init(id: String, title: String, agentId: String?, mark: SwitchMark) {
        self.id = id
        self.title = title
        self.agentId = agentId
        self.mark = mark
    }
}

/// How a chat's row stands as a chip marks it (pure): what waits on the owner, what works, else how its newest run ended.
public func switchMark(_ row: ThreadRow) -> SwitchMark {
    switch rowState(row) {
    case .needsYou: .needsYou
    case .working, .waitingOnHelpers: .working
    // A run that ended partly done (item 2581), or only for the goal check's own trouble (item 2981), delivered its
    // answer, so it is no failure here.
    case .waiting, .rest:
        row.summary.latestStatus == "failed" && !endedPartial(status: "failed", endReason: row.summary.latestEndReason)
            && !endedCheckTrouble(status: "failed", endReason: row.summary.latestEndReason) ? .failed : .done
    }
}

/// How a helper stands as a chip marks it (pure).
public func switchMark(_ helper: HelperView) -> SwitchMark {
    switch helperPhase(helper.status) {
    case .working, .stopping: .working
    case .waitingOnYou: .needsYou
    case .failed: .failed
    case .stopped, .done: .done
    }
}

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

/// How many of the bot's other chats work, wait on the owner or are unread (pure): what the Chats button on the
/// composer counts.
public func otherChatsAttention(_ chats: [BotChatRow]) -> Int {
    chats.filter { !$0.current && $0.stand != .rest }.count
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

/// The helpers' chats of a chat's newest run (`run`) its switcher offers (pure): each helper's chat once, those that
/// ended too (their results are read there), in the order the helpers started, by who works there (item 2760: the bot's
/// name, a plain helper's short title, never "Work order"), marked as its newest helper there stands; none when there are fewer than two (one helper is its row of the stream).
public func helperSwitchChats(_ helpers: [HelperView], run: String?) -> [SwitchChat] {
    guard let run else { return [] }
    var order: [String] = []
    var newest: [String: HelperView] = [:]
    for helper in helpers.filter({ $0.parentRunId == run }).sorted(by: { ($0.startedAt, $0.runId) < ($1.startedAt, $1.runId) }) {
        if newest[helper.threadId] == nil { order.append(helper.threadId) }
        newest[helper.threadId] = helper
    }
    guard order.count >= 2 else { return [] }
    return order.compactMap { thread in
        newest[thread].map { SwitchChat(id: thread, title: helperWorkerName($0) ?? $0.shortTitle, agentId: $0.agentId, mark: switchMark($0)) }
    }
}
