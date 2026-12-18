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

/// Whether a cold launch opens the saved chat (pure): only an ordinary launch, only on the Mac it was saved on, and
/// only while the chat is still listed — not deleted and not hidden. Anything else lands on Home.
func lastChatOpens(saved: LastChat?, mac: String?, launch: LastChatLaunch, listed: Bool) -> Bool {
    guard launch == .ordinary, let saved, let mac, saved.mac == mac else { return false }
    return listed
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
