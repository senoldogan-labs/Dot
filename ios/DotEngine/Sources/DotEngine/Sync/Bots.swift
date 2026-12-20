import Foundation

/// A bot of the phone's home (PLAN §27, item 1881): Dot or one of the owner's agents, with the chats it wears. A chat
/// belongs to the agent whose face it wears (`actor_id`); a chat a team leads is the team's (`GroupChat`, item 2277);
/// every other chat (Dot's own, a schedule's, a code review's) belongs to Dot.
/// What the Mac says of a bot's main chat (item 2608), read with the agents (`AgentSummary.home`).
public enum BotMain: Sendable, Hashable {
    /// The agents were not read with this bot yet, or its Mac names no main chat (a Mac from before item 2608): it opens
    /// on its conversation that moved last, as before item 2608.
    case unread
    /// It has none (before its first chat, or after Start fresh): it opens on an empty chat.
    case none
    /// The id of its main chat.
    case chat(String)
}

extension BotMain {
    /// Whether the Mac has Start fresh for a team (items 2608 and 2650): a team's answer from a Mac before item 2650
    /// carries no `home`, read `.unread`, and that Mac has no `/api/teams/{id}/fresh`; one that names no chat (`.none`)
    /// or names it has. A bot's capability is `Bot.canStartFresh` (issue 1861), read from its agents' answers.
    public var canStartFresh: Bool { self != .unread }
}

public struct Bot: Sendable, Hashable, Identifiable {
    public let record: AgentRecord
    /// Its chats, the one that moved last first.
    public let chats: [ThreadRow]
    /// Its main chat (item 2608); `.unread` when the agents were not read with it and on a Mac from before it, which
    /// names no main chat (issue 1861).
    public let main: BotMain
    /// Whether the Mac has Start fresh for it (items 2608 and 2650, issue 1861): its agents' answers say it keeps main
    /// chats (`macStartsFresh`), or, before they are read, the Mac is assumed to have it. A Mac from before those items
    /// has no route for it, and the phone offers its own New chat there.
    public let canStartFresh: Bool
    /// How many of its conversations (`isConversation`) hold something the owner has not seen since it ended: the chat's
    /// own newest run, or one of its tasks' (`ThreadSummary.hasUnread`, item 2756), the chats the owner hid aside
    /// (`ordinaryUnread`, item 2843).
    public let unread: Int
    /// How many asks wait on the owner across its chats, whatever chat they are in (`needsOwner`, item 2843).
    public let asks: Int
    /// What it carries and why it is overloaded (item 2067); `nil` before the agents were read.
    public let load: BotLoad?
    /// Whether it exists only as a member of its team (item 2892): the Mac's `team_only`. It has no row of its own in the
    /// home's list (`listsAsRow`) and is reached inside its team.
    public let teamOnly: Bool

    public var id: String { record.id }
    public var isDot: Bool { record.id == dotAgentId }
    /// Its conversation that moved last, or its chat that moved last when it has none.
    public var latest: ThreadRow? { chats.first { isConversation($0.summary) } ?? chats.first }
    /// The chat a tap on the bot opens (item 2609): its main chat; `nil` when it has none, which opens an empty chat whose
    /// first message starts it. Before the agents are read with it, the conversation that moved last.
    public var opens: ThreadRow? {
        switch main {
        case .unread: latest
        case .none: nil
        case .chat(let id): chats.first { $0.summary.id == id }
        }
    }
    /// When it last moved, for the home's order (its record's birth when it has no chat yet).
    public var movedAt: Double { chats.first?.summary.updatedAt ?? record.createdAt }

    /// Whether it carries too much (item 2067): its reasons are on its profile.
    public var overloaded: Bool { !(load?.reasons.isEmpty ?? true) }

    public init(
        record: AgentRecord, chats: [ThreadRow], main: BotMain, canStartFresh: Bool, unread: Int, asks: Int, load: BotLoad?, teamOnly: Bool = false
    ) {
        self.teamOnly = teamOnly
        self.record = record
        self.chats = chats
        self.main = main
        self.canStartFresh = canStartFresh
        self.unread = unread
        self.asks = asks
        self.load = load
    }
}

/// Whether the Mac that sent `agents` has Start fresh (items 2608 and 2650, issue 1861), read from its own answers: every
/// agent that names a home chat names it with `main_of`, the key item 2608 added. A Mac from before it names the bot's
/// newest chat (item 1233) with no `main_of`, or names no home at all, and has no route for it; that chat is not the bot's
/// main one, so the bot still opens the chat that moved last. The agents not read yet say nothing, and the Mac is assumed
/// to have it, so a current Mac never offers New chat while its list loads. A bot with no home (`home: null`) tells
/// nothing either way, and the other answers say for it.
public func macStartsFresh(_ agents: [AgentSummary]) -> Bool {
    agents.isEmpty || !agents.contains { $0.mainChat == .unmarked }
}

/// The sources of the chats Dot holds of its own work, which the web folds under sections of their own (`sidebar.js`
/// `CHANNEL_SECTIONS`): its initiative's and its schedules', the work it sends the agents, and the pre-push hook's code
/// reviews (item 1912: the hook writes one on every push, so Dot's face always wore an unread mark and a tap on it
/// opened the latest review), which the Mac lists in no list since items 2464 and 2761 (a review asks nobody).
let workSources: Set<String> = ["initiative", "schedule", "team", "review"]

/// Whether a chat is one the owner holds with the bot, not one of Dot's own work (pure).
public func isConversation(_ chat: ThreadSummary) -> Bool { !workSources.contains(chat.source) }

/// A group chat of the home (item 2277): one of the owner's teams with the chats it leads, the one that moved last
/// first. A chat a team leads wears the team as its actor (`actor_id` is the team's id). It stood among Dot's chats: a
/// group chat opened under Dot's name, Dot's row said Working for it, and the team's own row said nothing of it (the
/// owner's report of 2026-11-30).
public struct GroupChat: Sendable, Hashable, Identifiable {
    public let team: TeamSummary
    public let chats: [ThreadRow]
    /// Its main chat (item 2650), as a bot's (item 2608).
    public let main: BotMain
    /// How many of its chats hold something the owner has not seen since it ended, a task's among them (item 2756), the
    /// chats the owner hid aside (`ordinaryUnread`, item 2843).
    public let unread: Int
    /// How many asks wait on the owner across its chats, whatever chat they are in (`needsOwner`, item 2843).
    public let asks: Int

    public var id: String { team.record.id }
    /// The chat that moved last; `nil` for a team with no chat yet.
    public var latest: ThreadRow? { chats.first }
    /// The chat a tap on the group opens (item 2650, as a bot's, item 2609): its main chat; `nil` when it has none, which
    /// opens an empty chat whose first message starts it. From a Mac before item 2650, the chat that moved last.
    public var opens: ThreadRow? {
        switch main {
        case .unread: latest
        case .none: nil
        case .chat(let id): chats.first { $0.summary.id == id }
        }
    }

    public init(team: TeamSummary, chats: [ThreadRow], main: BotMain, unread: Int, asks: Int) {
        self.team = team
        self.chats = chats
        self.main = main
        self.unread = unread
        self.asks = asks
    }
}

/// The owner's group chats, those `pinned` names first in its order (item 2326: a group is pinned by its team's id, as a
/// bot is by its own), then the others in the order of `teams` (`GET /api/teams`); each with the chats of `rows` it
/// leads but those `gone` names (pure). `rows` holds only the newest chats the list read; a team's older chats are on
/// its page, but its main chat (`TeamSummary.home`, item 2650), which stands among its chats however many are newer,
/// unless `gone` names it, and is the chat it opens on (`main`).
public func groupChats(teams: [TeamSummary], rows: [ThreadRow], gone: Set<String>, pinned: [String]) -> [GroupChat] {
    var led: [String: [ThreadRow]] = [:]
    for row in rows where !gone.contains(row.summary.id) {
        if let actor = row.summary.actorId { led[actor, default: []].append(row) }
    }
    let groups: [GroupChat] = teams.map { team in
        var held: [ThreadRow] = led[team.record.id] ?? []
        if let home = team.home, !gone.contains(home.id), !held.contains(where: { $0.summary.id == home.id }) {
            // `GET /api/teams` counts no asks: a home whose run is blocked waits on the owner, as the list says of it.
            held.append(ThreadRow(summary: home, revision: 0, asks: home.latestStatus == "blocked" ? 1 : 0, helpers: nil, background: nil))
        }
        let chats: [ThreadRow] = held.sorted { $0.summary.updatedAt > $1.summary.updatedAt }
        // A main chat deleted here meanwhile is none.
        let main: BotMain = if case .chat(let id) = team.main, gone.contains(id) { .none } else { team.main }
        return GroupChat(team: team, chats: chats, main: main, unread: chats.filter { ordinaryUnread($0, group: true) }.count, asks: chats.reduce(0) { $0 + askCount($1) })
    }
    let rank: [String: Int] = Dictionary(pinned.enumerated().map { ($1, $0) }, uniquingKeysWith: { first, _ in first })
    let held: [GroupChat] = groups.filter { rank[$0.id] != nil }.sorted { (rank[$0.id] ?? 0) < (rank[$1.id] ?? 0) }
    return held + groups.filter { rank[$0.id] == nil }
}

/// Dot first, then pinned rows in the owner's pin order, then rows needing attention, then the rest.
/// Within an unpinned tier, latest activity first, with the id breaking ties (same rule as sidebotwords.js).
public func orderedChatIDs(bots: [Bot], groups: [GroupChat], pinned: [String]) -> [String] {
    typealias Entry = (id: String, attention: Bool, at: Double)
    let rank: [String: Int] = Dictionary(pinned.enumerated().map { ($1, $0) }, uniquingKeysWith: { first, _ in first })
    let botEntries: [Entry] = bots.map { bot in
        let state: RowState = botState(bot)
        return (bot.id, bot.unread > 0 || state == .needsYou || state.isLive, bot.movedAt)
    }
    let groupEntries: [Entry] = groups.map { group in
        let state: RowState = groupState(group)
        // A group with no chat yet stands where its team was made, as a bot with none does.
        let at: Double = max(
            group.latest?.summary.updatedAt ?? 0, group.team.latest?.updatedAt ?? 0, group.team.record.createdAt ?? 0)
        return (group.id, group.unread > 0 || state == .needsYou || state.isLive, at)
    }
    return (botEntries + groupEntries).sorted { left, right in
        if left.id == dotAgentId || right.id == dotAgentId { return left.id == dotAgentId && right.id != dotAgentId }
        switch (rank[left.id], rank[right.id]) {
        case (let l?, let r?): return l < r
        case (.some, nil): return true
        case (nil, .some): return false
        case (nil, nil): break
        }
        if left.attention != right.attention { return left.attention }
        if left.at != right.at { return left.at > right.at }
        return left.id.utf8.lexicographicallyPrecedes(right.id.utf8)
    }.map(\.id)
}

/// How many group chats other than `current` have something unread or waiting on the owner (pure): counted with the bots'
/// in a chat's "‹ N". A group is muted by its team's id, as a bot is by its own (item 2289); a muted group's unread is
/// not counted, an ask in it is (item 2843).
public func unreadGroups(_ groups: [GroupChat], except current: String?, muted: Set<String>) -> Int {
    groups.filter { $0.id != current && (($0.unread > 0 && !muted.contains($0.id)) || $0.asks > 0) }.count
}

/// The bots of the home: Dot first, then the agents, pinned ones first (in the order `pinned` lists them), then the
/// one that moved last. `agents` is `GET /api/agents` (Dot first); with no Dot among them (not read yet), Dot is drawn
/// from `fallbackDot` so its chats are never lost. `rows` holds only the newest chats the list read (the daemon's
/// window); a bot's home chat (`AgentSummary.home`, its main chat since item 2608, found however many chats are newer)
/// stands among its chats when the window left it out, unless `gone` names it, and is the chat the bot opens on (`main`). A chat one of `teams` leads (the ids of the owner's teams) is no bot's:
/// it stands in its group chat (`groupChats`, item 2277).
public func bots(
    agents: [AgentSummary], rows: [ThreadRow], pinned: [String], fallbackDot: AgentRecord, gone: Set<String>, teams: Set<String>
) -> [Bot] {
    let dotRecord: AgentRecord = agents.first { $0.record.id == dotAgentId }?.record ?? fallbackDot
    let others: [AgentRecord] = agents.map(\.record).filter { $0.id != dotAgentId }
    let known: Set<String> = Set(others.map(\.id))
    var byBot: [String: [ThreadRow]] = [:]
    for row in rows {
        if let actor = row.summary.actorId, teams.contains(actor) { continue }
        let owner: String = row.summary.actorId.flatMap { known.contains($0) ? $0 : nil } ?? dotAgentId
        byBot[owner, default: []].append(row)
    }
    let homes: [String: ThreadSummary] = Dictionary(
        agents.compactMap { summary in summary.home.map { (summary.record.id, $0) } }, uniquingKeysWith: { first, _ in first })
    // The bots the agents were read with: what they say of each one's main chat is known.
    let read: Set<String> = Set(agents.map(\.record.id))
    let loads: [String: BotLoad] = Dictionary(
        agents.compactMap { summary in summary.load.map { (summary.record.id, $0) } }, uniquingKeysWith: { first, _ in first })
    // What each answer says of the Mac's main chats, and whether that Mac has Start fresh (issue 1861).
    let answers: [String: MacMainChat] = Dictionary(
        agents.map { ($0.record.id, $0.mainChat) }, uniquingKeysWith: { first, _ in first })
    let startsFresh: Bool = macStartsFresh(agents)
    let teamOnly: Set<String> = Set(agents.filter(\.teamOnly).map(\.record.id))
    func bot(_ record: AgentRecord) -> Bot {
        var held: [ThreadRow] = byBot[record.id] ?? []
        // A home read with the agents is dropped once it went (deleted here, on the Mac or on another phone) or is going
        // (item 1965: Dot's profile still listed a chat the owner had deleted).
        if let home = homes[record.id], !gone.contains(home.id), !held.contains(where: { $0.summary.id == home.id }) {
            // `GET /api/agents` counts no asks: a home whose run is blocked waits on the owner, as the list says of it.
            held.append(ThreadRow(summary: home, revision: 0, asks: home.latestStatus == "blocked" ? 1 : 0, helpers: nil, background: nil))
        }
        let chats: [ThreadRow] = held.sorted { $0.summary.updatedAt > $1.summary.updatedAt }
        // Its main chat (item 2608) as the agents say it; one deleted here meanwhile is none. A Mac from before Start
        // fresh names no main chat (issue 1861): its `home` is item 1233's newest chat, not a main one, and the bot opens
        // the chat that moved last, as it did before item 2608. Only a marked home is the main chat.
        let main: BotMain =
            if !read.contains(record.id) {
                .unread
            } else if answers[record.id] == .unmarked {
                .unread
            } else if let home = homes[record.id], !gone.contains(home.id) {
                .chat(home.id)
            } else {
                .none
            }
        return Bot(
            record: record, chats: chats, main: main, canStartFresh: startsFresh,
            unread: chats.filter { ordinaryUnread($0, group: false) }.count, asks: chats.reduce(0) { $0 + askCount($1) },
            load: loads[record.id], teamOnly: teamOnly.contains(record.id))
    }
    let rank: [String: Int] = Dictionary(pinned.enumerated().map { ($1, $0) }, uniquingKeysWith: { first, _ in first })
    let agentBots: [Bot] = others.map(bot).sorted { left, right in
        switch (rank[left.id], rank[right.id]) {
        case (let l?, let r?): return l < r
        case (.some, nil): return true
        case (nil, .some): return false
        case (nil, nil): return left.movedAt > right.movedAt
        }
    }
    return [bot(dotRecord)] + agentBots
}

/// Whether a bot has a row of its own in the home's list (item 2892, pure): not one that exists only as a member of its
/// team (made with the team, no chat of its own with the owner, the Mac's `team_only`), which is reached inside the team;
/// unless something of it waits on the owner. Dot always has one. A bot with a chat of its own, and one made on its own
/// and added to a team later, are not `teamOnly`, so they keep theirs.
public func listsAsRow(_ bot: Bot) -> Bool {
    bot.isDot || !bot.teamOnly || bot.asks > 0
}

/// How many bots other than `current` have something unread or waiting on the owner: the "‹ N" of a bot's chat and the
/// home's "N unread" pill (with `current` `nil`). A muted bot's unread is not counted, an ask in it is (item 2843).
public func unreadBots(_ bots: [Bot], except current: String?, muted: Set<String>) -> Int {
    bots.filter { $0.id != current && (($0.unread > 0 && !muted.contains($0.id)) || $0.asks > 0) }.count
}

/// A chat with something unread or waiting on the owner (item 2756), with the bot or group chat it stands under
/// (`owner`: a bot's id, or a team's for a group chat): a row of the home's list of unread chats.
public struct UnreadChat: Sendable, Hashable, Identifiable {
    public let owner: String
    public let row: ThreadRow

    public var id: String { row.summary.id }

    public init(owner: String, row: ThreadRow) {
        self.owner = owner
        self.row = row
    }
}

// One rule for what needs the owner and what counts as unread (item 2843). The phone counted the chats the owner hid as
// unread, and the web hid a chat that waits as soon as its newest run was not the one that waited. Now:
//
// - A chat needs the owner (`needsOwner`) when an ask waits in it, a helper's or a task's among them, or its newest run
//   is blocked on one. It always shows, whatever the chat is: hidden, muted, one of Dot's own work, found in a task.
// - A chat counts as ordinarily unread (`ordinaryUnread`) when its newest run, or one of its tasks', ended unseen
//   (`hasUnread`, item 2756), unless the owner hid it. A muted bot's or group's unread is never counted, and a bot's own
//   work (`isConversation`) is not the owner's conversation.
//
// `tests/fixtures/needs_owner.json` holds the cases once; the web (`sidebotwords.js`) reads the same file in a Node
// test, this engine in `NeedsOwnerTests`.

/// Whether a chat needs the owner (pure): an ask waits in it, whatever else it is, or its newest run is blocked on one.
public func needsOwner(_ row: ThreadRow) -> Bool {
    row.asks > 0 || row.summary.latestStatus == "blocked"
}

/// How many asks wait in a chat (pure): the daemon's count, or one for a blocked run it has not counted yet.
func askCount(_ row: ThreadRow) -> Int {
    row.asks > 0 ? row.asks : (row.summary.latestStatus == "blocked" ? 1 : 0)
}

/// Whether a chat holds something unread that counts (pure): `hasUnread`, the owner's own chats only (a bot's work is not
/// theirs, `isConversation`; a group's chats all are, `group`), and not a chat the owner hid. It never makes a chat
/// that needs the owner stand out more or less: that is `needsOwner`.
public func ordinaryUnread(_ row: ThreadRow, group: Bool) -> Bool {
    row.summary.hasUnread && row.summary.hiddenAt == nil && (group || isConversation(row.summary))
}

/// The targets of Mark as read for one bot or group. Keep marking the parents that were unread themselves;
/// a task contributes its own thread id, not its parent's, when the badge counts it.
public func threadsToMarkRead(_ chats: [ThreadRow], group: Bool) -> [String] {
    var marked = Set<String>()
    var targets: [String] = []
    for row in chats {
        if ordinaryUnread(row, group: group) {
            for id in row.summary.unreadTasks ?? [] where marked.insert(id).inserted {
                targets.append(id)
            }
        }
        let parent = row.summary.id
        if row.summary.unread, marked.insert(parent).inserted { targets.append(parent) }
    }
    return targets
}

/// The chats that need the owner, muted or not, but the chat `open`, the one that moved last first (pure).
public func needsOwnerChats(bots: [Bot], groups: [GroupChat], except open: String?) -> [UnreadChat] {
    sortedChats(
        bots.flatMap { bot in bot.chats.filter(needsOwner).map { UnreadChat(owner: bot.id, row: $0) } }
            + groups.flatMap { group in group.chats.filter(needsOwner).map { UnreadChat(owner: group.id, row: $0) } },
        except: open)
}

/// The chats with something unread that counts, muted bots and group chats aside, but the chat `open`, the one that moved
/// last first (pure).
public func ordinaryUnreadChats(bots: [Bot], groups: [GroupChat], muted: Set<String>, except open: String?) -> [UnreadChat] {
    sortedChats(
        bots.filter { !muted.contains($0.id) }.flatMap { bot in
            bot.chats.filter { ordinaryUnread($0, group: false) }.map { UnreadChat(owner: bot.id, row: $0) }
        }
            + groups.filter { !muted.contains($0.id) }.flatMap { group in
                group.chats.filter { ordinaryUnread($0, group: true) }.map { UnreadChat(owner: group.id, row: $0) }
            },
        except: open)
}

private func sortedChats(_ chats: [UnreadChat], except open: String?) -> [UnreadChat] {
    chats
        .filter { $0.id != open }
        .sorted { ($0.row.summary.updatedAt, $0.id) > ($1.row.summary.updatedAt, $1.id) }
}

/// The chats with something unread or waiting on the owner (item 2756), but the chat `open` (the one on screen), the one
/// that moved last first (pure): the home narrowed to the unread chats lists them, a row each. A chat that needs the
/// owner is in it whatever else it is (muted, hidden, a bot's own work); a chat only unread is not when it is hidden
/// or its bot or group is muted (item 2843). They are the
/// same chats the bots' and the group chats' marks count (`Bot.unread`, `Bot.asks`, `GroupChat.unread`, `GroupChat.asks`).
public func unreadChats(bots: [Bot], groups: [GroupChat], muted: Set<String>, except open: String?) -> [UnreadChat] {
    var seen: Set<String> = []
    return (needsOwnerChats(bots: bots, groups: groups, except: open) + ordinaryUnreadChats(bots: bots, groups: groups, muted: muted, except: open))
        .filter { seen.insert($0.id).inserted }
        .sorted { ($0.row.summary.updatedAt, $0.id) > ($1.row.summary.updatedAt, $1.id) }
}

/// The chats that wait on the owner (pure, item 3590): one list for Home's Needs you list, its waiting band and the
/// Chats badge, from the one rule `needsOwner`.
public func waitingChats(bots: [Bot], groups: [GroupChat]) -> [UnreadChat] {
    needsOwnerChats(bots: bots, groups: groups, except: nil)
}

/// How many chats wait on the owner (pure, item 3590): the Needs you word and the waiting band's heading, the same
/// count as `waitingChats`.
public func waitingCount(bots: [Bot], groups: [GroupChat]) -> Int {
    waitingChats(bots: bots, groups: groups).count
}

/// How many rows wait on the owner (pure, item 3590): the Chats badge and the Needs-you section (`ListProjection`),
/// from the same `needsOwner` rule as `waitingChats`.
public func waitingCount(rows: [ThreadRow]) -> Int {
    rows.filter(needsOwner).count
}

/// How many chats the one Unread list holds (pure, item 3590): Home's "N unread" pill and its Unread filter, the chats
/// that wait on the owner and the ordinarily unread together, each once, a muted bot's unread left out.
public func unreadCount(bots: [Bot], groups: [GroupChat], muted: Set<String>) -> Int {
    unreadChats(bots: bots, groups: groups, muted: muted, except: nil).count
}

/// What the home's search finds (PLAN §27: bots, chats, messages, files): the bots whose name or role holds every word
/// and the group chats whose name does (item 2277, shown with the bots), the chats whose title or last line does, the
/// daemon's finds in what the chats say (a chat named once), and the files of the chats whose name holds the words.
public struct HomeFinds: Sendable, Equatable {
    public let bots: [Bot]
    public let groups: [GroupChat]
    public let chats: [ThreadRow]
    public let messages: [ChatHit]
    public let files: [FileHit]

    public init(bots: [Bot], groups: [GroupChat], chats: [ThreadRow], messages: [ChatHit], files: [FileHit]) {
        self.bots = bots
        self.groups = groups
        self.chats = chats
        self.messages = messages
        self.files = files
    }

    public var isEmpty: Bool { bots.isEmpty && groups.isEmpty && chats.isEmpty && messages.isEmpty && files.isEmpty }
}

public func homeFinds(_ query: String, bots: [Bot], groups: [GroupChat], hits: [ChatHit], files: [FileHit]) -> HomeFinds {
    let words: [String] = query.split(whereSeparator: \.isWhitespace).map(String.init)
    guard !words.isEmpty else { return HomeFinds(bots: [], groups: [], chats: [], messages: [], files: []) }
    func holds(_ texts: [String]) -> Bool {
        words.allSatisfy { word in texts.contains { $0.range(of: word, options: [.caseInsensitive, .diacriticInsensitive]) != nil } }
    }
    let foundBots: [Bot] = bots.filter { holds([$0.record.name, $0.record.role]) }
    let foundGroups: [GroupChat] = groups.filter { holds([$0.team.record.name, $0.team.record.role ?? ""]) }
    // The group chats' own chats are found by their titles as the bots' are (item 2277).
    let foundChats: [ThreadRow] = (bots.flatMap(\.chats) + groups.flatMap(\.chats)).filter { holds([$0.summary.title, $0.summary.lastMessage]) }
    let named: Set<String> = Set(foundChats.map(\.summary.id))
    var seen: Set<String> = named
    let messages: [ChatHit] = hits.filter { seen.insert($0.threadId).inserted }
    return HomeFinds(bots: foundBots, groups: foundGroups, chats: foundChats, messages: messages, files: files)
}

/// The chips over the search's finds (the owner's ask of 2026-11-27): everything, what the chats say (their titles and
/// their messages), the bots, or the files. A group chat found by its name stands with the bots.
public enum SearchScope: String, CaseIterable, Sendable {
    case all, messages, bots, files
}

/// How many finds of each kind All shows before its "See all" (the kind's chip).
public let searchAllShown: Int = 3

/// The finds a chip shows (pure): All a few of each kind, the others every find of their kind and nothing else.
public func scopedFinds(_ finds: HomeFinds, scope: SearchScope) -> HomeFinds {
    switch scope {
    case .all:
        HomeFinds(
            bots: Array(finds.bots.prefix(searchAllShown)), groups: Array(finds.groups.prefix(searchAllShown)),
            chats: Array(finds.chats.prefix(searchAllShown)),
            messages: Array(finds.messages.prefix(searchAllShown)), files: Array(finds.files.prefix(searchAllShown)))
    case .messages: HomeFinds(bots: [], groups: [], chats: finds.chats, messages: finds.messages, files: [])
    case .bots: HomeFinds(bots: finds.bots, groups: finds.groups, chats: [], messages: [], files: [])
    case .files: HomeFinds(bots: [], groups: [], chats: [], messages: [], files: finds.files)
    }
}

/// The scope whose chip shows every find of a kind All cut short ("See all"), for each of the kinds All shows (pure).
public func cutShort(_ finds: HomeFinds) -> Set<SearchScope> {
    var scopes: Set<SearchScope> = []
    if finds.bots.count > searchAllShown || finds.groups.count > searchAllShown { scopes.insert(.bots) }
    if finds.chats.count > searchAllShown || finds.messages.count > searchAllShown { scopes.insert(.messages) }
    if finds.files.count > searchAllShown { scopes.insert(.files) }
    return scopes
}

/// The word of a search snippet to find in its chat when the find opens it (the first the daemon marked `[...]`), so
/// that the chat opens at that message; `nil` for a snippet with no mark (pure).
public func markedWord(_ snippet: String) -> String? {
    guard let open = snippet.firstIndex(of: "["), let close = snippet[open...].firstIndex(of: "]") else { return nil }
    let word: String = String(snippet[snippet.index(after: open)..<close]).trimmingCharacters(in: .whitespaces)
    return word.isEmpty ? nil : word
}
