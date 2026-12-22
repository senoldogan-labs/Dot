import Foundation

// The chat a home row opens (item 2840, issue 1958: "Chats, Tasks and Unread are too mixed; we keep jumping between
// them"). A row's preview or its ask came from one chat while a tap opened the bot's main chat, so the row said one thing
// and the tap showed another. A row now opens the chat it describes, and says that chat's last line.

/// Why a row's chat is the one it is, strongest first.
public enum HomeRowWhy: Sendable, Hashable {
    /// An ask waits in it.
    case needsYou
    /// Its newest run, or one of its tasks', ended with something the owner has not seen.
    case unread
    /// The row's main chat (item 2608), or the chat that moved last where the Mac names no main chat.
    case main
    /// The row has no main chat (none yet, or after Start fresh): it opens on an empty chat.
    case empty
}

/// The chat a home row opens and describes.
public struct HomeRowChat: Sendable, Hashable {
    public let why: HomeRowWhy
    /// The chat; `nil` for the empty chat a row without a main chat opens.
    public let row: ThreadRow?

    /// The thread a tap on the row names: the chat that needs the owner or holds the unread one, so that the tap opens
    /// that chat and not the main one; `nil` for the main chat and the empty one, which the screen opens by itself (and
    /// holds, so that a chat that moves later never takes its place, item 1923). An unread row whose chat itself is
    /// read and whose one unseen thing is a single task (a lane, item 3126) names that lane, so the tap lands on the
    /// unseen end itself instead of its parent chat, where the owner still had to find it through the capsule.
    public var thread: String? {
        switch why {
        case .needsYou: row?.summary.id
        case .unread: row.map { singleUnseenLane($0) ?? $0.summary.id }
        case .main, .empty: nil
        }
    }

    public init(why: HomeRowWhy, row: ThreadRow?) {
        self.why = why
        self.row = row
    }
}

/// The chat a row of `chats` (the one that moved last first) opens (pure): the chat that needs the owner, else the one
/// with something unread (`unread` says which chats count), else `main` (`opens`, the chat a row opened on before this
/// rule). Of several, the one that moved last. An ask is never left out of the choice, whatever chat it is in; what needs the
/// owner and what is unread are `needsOwner` and `ordinaryUnread`, the one rule of item 2843.
public func homeRowChat(chats: [ThreadRow], opens: ThreadRow?, main: BotMain, unread: (ThreadRow) -> Bool) -> HomeRowChat {
    if let asking = chats.first(where: needsOwner) { return HomeRowChat(why: .needsYou, row: asking) }
    if let unseen = chats.first(where: unread) { return HomeRowChat(why: .unread, row: unseen) }
    if main == .none { return HomeRowChat(why: .empty, row: nil) }
    return HomeRowChat(why: .main, row: opens)
}

extension Bot {
    /// The chat its row opens and describes (`homeRowChat`): where it needs the owner, else where something is unread
    /// (its conversations, as `unread` counts them), else its main chat. A tap on its profile's Chats and the chat's own
    /// screen still use `opens`: the main chat does not change. A muted bot's unread is not counted, so it points at
    /// no unread chat (an ask still does).
    public func rowChat(muted: Bool) -> HomeRowChat {
        homeRowChat(chats: chats, opens: opens, main: main) { !muted && ordinaryUnread($0, group: false) }
    }
}

extension GroupChat {
    /// The chat its row opens and describes, as a bot's (`homeRowChat`); every chat of a group is a conversation.
    public func rowChat(muted: Bool) -> HomeRowChat {
        homeRowChat(chats: chats, opens: opens, main: main) { !muted && ordinaryUnread($0, group: true) }
    }
}

/// What a home row says of its bot or group (item 3907): where it stands, the chat it opens and describes, whether it
/// wears the unread dot, and whether anything of it is unread (which a muted row says to VoiceOver alone).
public struct RowStand: Sendable, Hashable {
    public let state: RowState
    public let chat: HomeRowChat
    public let marked: Bool
    public let unread: Bool
}

/// Where a row stands on a list that gives each waiting chat a row of its own (pure, item 3907): its other chats' state,
/// line and unread mark, so that one wait is said once. The main chat is still the one it opens on when nothing of the
/// others is unread, whether that chat waits or not.
private func standBesideWaits(
    chats: [ThreadRow], opens: ThreadRow?, main: BotMain, muted: Bool, counts: (ThreadRow) -> Bool, unread: (ThreadRow) -> Bool
) -> RowStand {
    let others: [ThreadRow] = chats.filter { !needsOwner($0) }
    let unseen: Bool = others.contains(where: unread)
    return RowStand(
        state: strongestState(others.filter(counts)),
        chat: homeRowChat(chats: others, opens: opens, main: main) { !muted && unread($0) },
        marked: unseen && !muted, unread: unseen)
}

extension Bot {
    /// Its row where nothing else says that it waits: the search, the Hidden page.
    public func stand(muted: Bool) -> RowStand {
        RowStand(state: botState(self), chat: rowChat(muted: muted), marked: asks > 0 || (unread > 0 && !muted), unread: unread > 0)
    }

    /// Its row under or over the waiting chats' own rows, on the home's All list.
    public func standBesideWaits(muted: Bool) -> RowStand {
        DotEngine.standBesideWaits(
            chats: chats, opens: opens, main: main, muted: muted, counts: { isConversation($0.summary) },
            unread: { ordinaryUnread($0, group: false) })
    }
}

extension GroupChat {
    /// Its row on the home's All list, as a bot's.
    public func standBesideWaits(muted: Bool) -> RowStand {
        DotEngine.standBesideWaits(
            chats: chats, opens: opens, main: main, muted: muted, counts: { _ in true }, unread: { ordinaryUnread($0, group: true) })
    }

    /// Its row where nothing else says that it waits, as a bot's.
    public func stand(muted: Bool) -> RowStand {
        RowStand(state: groupState(self), chat: rowChat(muted: muted), marked: asks > 0 || (unread > 0 && !muted), unread: unread > 0)
    }
}

/// Whether the home narrowed to the unread chats stays so (item 2840, pure): it goes back to every chat once nothing is
/// unread, or when the app comes back to the front, so that the narrowed list is never left behind as the home.
public func staysNarrowed(unreadChats: Int, cameToFront: Bool) -> Bool {
    unreadChats > 0 && !cameToFront
}

/// The one task of `row` whose end the owner has not seen, when it is the chat's only unseen thing (item 3126, pure):
/// the chat itself is read and exactly one lane ended unseen, so a tap can open that lane directly. `nil` when the
/// chat itself is unread (its own end is unseen too) or when several lanes wait (the parent chat's Tasks sheet is
/// where the owner picks among them).
public func singleUnseenLane(_ row: ThreadRow) -> String? {
    guard !row.summary.unread, let lanes = row.summary.unreadTasks else { return nil }
    let distinct: Set<String> = Set(lanes)
    return distinct.count == 1 ? distinct.first : nil
}
