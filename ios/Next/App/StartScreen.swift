import Foundation

/// Where Dot Next opens on a cold start (item 3619): chats, Dot's main chat, or Today. A named target, not a view: 3615's
/// tab bar binds `today` and `chats` to its tabs; until then `today` opens Home's Today side for this launch, never changing Show Today on Home.
enum StartScreen: String, Sendable { case chats, dotChat, today }

/// The owner's choice in Settings › General (`PrefKey.startScreen`), kept on this phone alone and never sent to the Mac.
enum StartScreenChoice: String, CaseIterable, Sendable {
    case chats, dotChat, today
    var title: String {
        switch self {
        case .chats: String(localized: "Chats", comment: "General › Start screen: the chats list (item 3619)")
        case .dotChat: String(localized: "Dot's chat", comment: "General › Start screen: Dot's own main chat (item 3619)")
        case .today: String(localized: "Today", comment: "General › Start screen: Today on Home (item 3619)")
        }
    }
    static func chosen(_ raw: String) -> StartScreenChoice { StartScreenChoice(rawValue: raw) ?? .chats }
}

/// First screen of a cold launch (pure, item 3619): a pending link or a restored last chat wins (its chat opens over
/// Home, so `.chats` stands beneath it); otherwise the choice decides, and Dot's chat falls back to chats without one.
func startScreen(choice: StartScreenChoice, pendingLink: Bool, restoringLastChat: Bool, dotChatExists: Bool) -> StartScreen {
    if pendingLink || restoringLastChat { return .chats }
    switch choice {
    case .chats: return .chats
    case .dotChat: return dotChatExists ? .dotChat : .chats
    case .today: return .today
    }
}
