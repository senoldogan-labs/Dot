import DotEngine
import Foundation

// The chat the owner last had open (item 3444): kept on the phone as metadata alone, so a cold launch opens where
// they left off instead of landing on Home. Leaving to Home, deleting the chat and unpairing all forget it.

/// The last chat open: the paired Mac it belongs to (its host name), the bot or group chat it was open under, and
/// the chat itself. Nothing of the chat's words is kept.
struct LastChat: Codable, Equatable, Sendable {
    let mac: String
    let bot: String
    let thread: String
}

/// How the app came to be open, for the one restore a cold launch makes.
enum LastChatLaunch: Sendable {
    /// The owner opened the app themselves: the last chat may come back.
    case ordinary
    /// A push or a link opened the app: what it names wins, and the last chat stays shut.
    case pushOrLink
    /// A scene the harness named (`-DotNextScene`): it shows what it names, nothing restored over it.
    case scene
}

/// What the chat list as first read (its cache, or the Mac's answer) says of the saved chat.
enum LastChatSeen: Sendable, Equatable {
    /// In the list, and not hidden.
    case listed
    /// Deleted, hidden, or missing from a list that holds every chat of the Mac.
    case gone
    /// Missing from a list that shows only the Mac's newest chats: an older chat opened from search or a profile,
    /// which its own screen says is deleted if it is.
    case beyondWindow
}

/// How the list as first read sees the saved chat (pure): missing from it means gone only when the Mac may have no
/// more chats than the list shows (`AppModel.mayHaveMoreChats`).
func lastChatSeen(inList: Bool, hidden: Bool, deleted: Bool, mayHaveMore: Bool) -> LastChatSeen {
    if deleted || hidden { return .gone }
    if inList { return .listed }
    return mayHaveMore ? .beyondWindow : .gone
}

/// Whether a cold launch opens the saved chat (pure): only an ordinary launch, only on the Mac it was saved on, and
/// only while the chat is not gone. Anything else lands on Home.
func lastChatOpens(saved: LastChat?, mac: String?, launch: LastChatLaunch, seen: LastChatSeen) -> Bool {
    guard launch == .ordinary, let saved, let mac, saved.mac == mac else { return false }
    return seen != .gone
}

/// A failed read is enough to open the saved thread, but cannot prove who still exists.
enum LastChatCatalogRead { case waiting, failed, loaded }

/// A missing owner may only be reassigned to Dot once the Mac has reliably listed both agents and teams.
func confirmedLastChatOwner(
    savedBot: String, botOwner: String?, groupOwner: String?, savedOwnerKnown: Bool, catalogsComplete: Bool
) -> String? {
    if let groupOwner { return groupOwner }
    if let botOwner, botOwner != dotAgentId || catalogsComplete { return botOwner }
    if savedOwnerKnown || savedBot == dotAgentId { return savedBot }
    return catalogsComplete ? dotAgentId : nil
}

/// The selection stays in the navigation stack. A later catalog supplies its owner without pushing another chat.
struct LastChatPresentation {
    private(set) var owner: String?

    mutating func confirm(_ candidate: String?) {
        if owner == nil, let candidate { owner = candidate }
    }

    func route(for selection: BotRoute) -> BotRoute {
        guard let owner, let thread = selection.cachedRestoreThread else { return selection }
        return BotRoute(bot: owner, thread: thread, find: selection.find).arriving(selection.arrival).atTask(selection.task)
    }
}

/// A slow read can complete after the owner has already moved elsewhere.
enum LastChatStartSignal: Equatable {
    case waiting, ready, leaveAlone
}

func lastChatStartSignal(
    tab: HomeTab, sheetOpen: Bool, otherDestination: Bool,
    listRead: Bool, choice: StartScreenChoice, botsRead: Bool
) -> LastChatStartSignal {
    guard tab == .chats, !sheetOpen, !otherDestination else { return .leaveAlone }
    return listRead && (choice != .dotChat || botsRead) ? .ready : .waiting
}

/// Whether a read of the bots or the groups that failed is worth making again: the Mac answers now.
func missesBots(_ list: Freshness, agents: LastChatCatalogRead, teams: LastChatCatalogRead) -> Bool {
    list == .live && (agents == .failed || teams == .failed)
}

struct LastChatGate {
    private(set) var settled = false

    mutating func ownerNavigated() { settled = true }

    mutating func take(_ signal: LastChatStartSignal) -> Bool {
        guard !settled, signal != .waiting else { return false }
        settled = true
        return signal == .ready
    }
}

/// The saved last chat in the app's preferences (`PrefKey.lastChat`, as JSON).
enum LastChatStore {
    static func load(_ defaults: UserDefaults = .standard) -> LastChat? {
        guard let data: Data = defaults.data(forKey: PrefKey.lastChat) else { return nil }
        return try? JSONDecoder().decode(LastChat.self, from: data)
    }

    static func save(_ last: LastChat, _ defaults: UserDefaults = .standard) {
        guard let data: Data = try? JSONEncoder().encode(last) else { return }
        defaults.set(data, forKey: PrefKey.lastChat)
    }

    static func clear(_ defaults: UserDefaults = .standard) {
        defaults.removeObject(forKey: PrefKey.lastChat)
    }

    /// Forgets the saved chat when it is `thread` (the chat was deleted): another chat's memory stays.
    static func clear(thread: String, _ defaults: UserDefaults = .standard) {
        if load(defaults)?.thread == thread { clear(defaults) }
    }
}

extension AppModel {
    /// The chat last open, where a cold launch opens it: what the list as the phone or the Mac has it says of it (item 3444).
    func lastChatRoute() -> BotRoute? {
        guard let saved: LastChat = LastChatStore.load() else { return nil }
        let row: ThreadRow? = list.rows.first { $0.summary.id == saved.thread }
        let seen: LastChatSeen = lastChatSeen(
            inList: row != nil, hidden: row?.summary.hiddenAt != nil, deleted: goneChats.contains(saved.thread), mayHaveMore: mayHaveMoreChats)
        guard lastChatOpens(saved: saved, mac: host?.name, launch: .ordinary, seen: seen) else { return nil }
        return BotRoute(restoring: saved, confirmedOwner: lastChatOwner(savedBot: saved.bot, thread: saved.thread))
    }

    /// The phone's own copies of the bots and groups draw a chat's head (item 4485); whose chat it is, the Mac alone
    /// says: one that was deleted meanwhile has none.
    func lastChatOwner(savedBot: String, thread: String) -> String? {
        let botsTold: Bool = !agents.contains { $0.record.isFace }
        return confirmedLastChatOwner(
            savedBot: savedBot, botOwner: botsTold ? bot(of: thread)?.id : nil, groupOwner: teamsAreKept ? nil : group(of: thread)?.id,
            savedOwnerKnown: (botsTold && agents.contains { $0.record.id == savedBot }) || (!teamsAreKept && teams.contains { $0.record.id == savedBot }),
            catalogsComplete: canConfirmLastChatOwner)
    }

    /// The route a notified or linked run's chat opens by (item 3743): under who has the chat now, as at a cold launch. The
    /// run names the bot it ran as, which may be deleted since; its chats are Dot's then.
    func route(forRunOf agent: String?, in thread: String) -> BotRoute {
        let named: String = agent ?? dotAgentId
        return BotRoute(
            restoring: LastChat(mac: host?.name ?? "", bot: named, thread: thread),
            confirmedOwner: lastChatOwner(savedBot: named, thread: thread))
    }

    /// A chat is on screen under `bot`: it is the one a cold launch comes back to. A model with no paired Mac (a
    /// fixture, the warm-up) keeps nothing.
    func noteLastChat(bot: String, thread: String) {
        guard let host else { return }
        let last: LastChat = LastChat(mac: host.name, bot: bot, thread: thread)
        if LastChatStore.load() != last { LastChatStore.save(last) }
    }

    /// A bot's screen with no chat open (its empty chat, after Start fresh): the owner left the last chat, so a cold
    /// launch lands on Home rather than reopening it.
    func noteNoChatOpen() {
        guard host != nil else { return }
        LastChatStore.clear()
    }
}
