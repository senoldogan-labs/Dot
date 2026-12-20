import Foundation

/// Where Dot Next opens on a cold start (item 3619): chats, Dot's main chat, or Tasks. A named target, not a view:
/// 3615's tab bar binds `tasks` and `chats` to its roots.
enum StartScreen: String, Sendable { case chats, dotChat, tasks }

/// The owner's choice in Settings › General (`PrefKey.startScreen`), kept on this phone alone and never sent to the Mac.
enum StartScreenChoice: String, CaseIterable, Sendable {
    case chats, dotChat, tasks
    var title: String {
        switch self {
        case .chats: String(localized: "Chats", comment: "General › Start screen: the chats list (item 3619)")
        case .dotChat: String(localized: "Dot's chat", comment: "General › Start screen: Dot's own main chat (item 3619)")
        case .tasks: String(localized: "Tasks", comment: "General › Start screen: the Tasks root (item 3626)")
        }
    }
    /// A stored "today" (before item 3626) is the Tasks root it became.
    static func chosen(_ raw: String) -> StartScreenChoice { raw == "today" ? .tasks : StartScreenChoice(rawValue: raw) ?? .chats }
}

/// First screen of a cold launch (pure, item 3619): a pending link or a restored last chat wins (its chat opens over
/// Home, so `.chats` stands beneath it); otherwise the choice decides, and Dot's chat falls back to chats without one.
func startScreen(choice: StartScreenChoice, pendingLink: Bool, restoringLastChat: Bool, dotChatExists: Bool) -> StartScreen {
    if pendingLink || restoringLastChat { return .chats }
    switch choice {
    case .chats: return .chats
    case .dotChat: return dotChatExists ? .dotChat : .chats
    case .tasks: return .tasks
    }
}
