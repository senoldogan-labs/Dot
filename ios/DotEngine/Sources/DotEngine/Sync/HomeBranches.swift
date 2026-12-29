import Foundation

// A bot has one main chat, and beside it others that wait on the owner, work or just ended (item 4373: going back and
// forth between them was tiring). On the home these stand as branches under the bot's row, each one tap away; in a chat
// the same bot's chats open from its name (item 4374). Both read their order here.

/// How strongly a chat asks to be seen, strongest first; `nil` for one at rest that holds nothing new.
private func liveRank(_ row: ThreadRow, group: Bool, muted: Bool) -> Int? {
    if needsOwner(row) { return 0 }
    guard row.summary.hiddenAt == nil, group || isConversation(row.summary) else { return nil }
    switch rowState(row) {
    case .needsYou: return 0
    case .working, .waitingOnHelpers: return 1
    case .waiting: return 2
    case .rest: return !muted && ordinaryUnread(row, group: group) ? 3 : nil
    }
}

/// The chats of `chats` (the one that moved last first) that wait on the owner, work, or ended unseen, strongest first and
/// the newest first among equals (pure).
public func liveChats(_ chats: [ThreadRow], group: Bool, muted: Bool) -> [ThreadRow] {
    chats.enumerated()
        .compactMap { at, row in liveRank(row, group: group, muted: muted).map { (rank: $0, at: at, row: row) } }
        .sorted { ($0.rank, $0.at) < ($1.rank, $1.at) }
        .map(\.row)
}

/// The branches under a bot's or a group's row on the home.
public struct HomeBranches: Sendable, Hashable {
    /// The live chats drawn, a branch each.
    public let shown: [ThreadRow]
    /// The other visible chats in recency order, excluding the main row.
    public let remaining: [ThreadRow]
    public var more: Int { remaining.count }

    public static let none: HomeBranches = HomeBranches(shown: [], remaining: [])
    /// How many live chats stand under one row, but for those that wait on the owner, which all do; the rest are behind the
    /// last branch.
    public static let most: Int = 3
}

/// Keep every chat waiting on the owner in sight. The row itself already describes a lone live main chat, but for one at
/// work beside other chats: "Working" on the row alone did not say which of them works (item 4414). Its other
/// conversations can still unfold even when all of them are at rest.
public func homeBranches(_ chats: [ThreadRow], opens: ThreadRow?, group: Bool, muted: Bool) -> HomeBranches {
    let live: [ThreadRow] = liveChats(chats, group: group, muted: muted)
    let visible: [ThreadRow] = chats.filter { $0.summary.hiddenAt == nil && (group || isConversation($0.summary)) }
    let shown: [ThreadRow]
    if let first = live.first,
        live.count > 1 || first.summary.id != opens?.summary.id || needsOwner(first) || (visible.count > 1 && rowState(first) != .rest)
    {
        shown = Array(live.prefix(max(HomeBranches.most, live.filter(needsOwner).count)))
    } else {
        shown = []
    }
    let said: Set<String> = Set(shown.map(\.summary.id)).union([opens?.summary.id].compactMap { $0 })
    return HomeBranches(shown: shown, remaining: visible.filter { !said.contains($0.summary.id) })
}

/// What a row over branches says (pure): its main chat, at rest, as each branch says its own state.
public func standOverBranches(opens: ThreadRow?, main: BotMain, unread: Bool) -> RowStand {
    let chat: HomeRowChat = main == .none ? HomeRowChat(why: .empty, row: nil) : HomeRowChat(why: .main, row: opens)
    return RowStand(state: .rest, chat: chat, marked: false, unread: unread)
}

extension Bot {
    public func branches(muted: Bool) -> HomeBranches { homeBranches(chats, opens: opens, group: false, muted: muted) }

    /// Its row on the home's All list: over its branches its main chat, else what `stand` says.
    public func standOnHome(muted: Bool) -> RowStand {
        branches(muted: muted).shown.isEmpty ? stand(muted: muted) : standOverBranches(opens: opens, main: main, unread: unread > 0)
    }
}

extension GroupChat {
    public func branches(muted: Bool) -> HomeBranches { homeBranches(chats, opens: opens, group: true, muted: muted) }

    public func standOnHome(muted: Bool) -> RowStand {
        branches(muted: muted).shown.isEmpty ? stand(muted: muted) : standOverBranches(opens: opens, main: main, unread: unread > 0)
    }
}

/// The chats offered from the name over an open chat (item 4374, pure): the live ones, then those that moved last, the open
/// chat always among them, `most` at most.
public func switchChats(_ chats: [ThreadRow], open: String?, group: Bool, most: Int) -> [ThreadRow] {
    let live: [ThreadRow] = liveChats(chats, group: group, muted: false)
    let liveIds: Set<String> = Set(live.map(\.summary.id))
    let rest: [ThreadRow] = chats.filter { row in
        !liveIds.contains(row.summary.id)
            && (row.summary.id == open || (row.summary.hiddenAt == nil && (group || isConversation(row.summary))))
    }
    let ordered: [ThreadRow] = live + rest
    let kept: [ThreadRow] = Array(ordered.prefix(most))
    guard let current = ordered.first(where: { $0.summary.id == open }), !kept.contains(current) else { return kept }
    return Array(kept.dropLast()) + [current]
}
