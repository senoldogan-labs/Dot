import Foundation

/// Where Dot Next opens on a cold start (item 3619): chats or Dot's main chat. A named target, not a view. The Mac's
/// screen is never one: it opens by the owner's tap alone (item 4131).
enum StartScreen: String, Sendable { case chats, dotChat }

/// The owner's choice in Settings › General (`PrefKey.startScreen`), kept on this phone alone and never sent to the Mac.
enum StartScreenChoice: String, CaseIterable, Sendable {
    case chats, dotChat
    var title: String {
        switch self {
        case .chats: String(localized: "Chats", comment: "General › Start screen: the chats list (item 3619)")
        case .dotChat: String(localized: "Dot's chat", comment: "General › Start screen: Dot's own main chat (item 3619)")
        }
    }
    /// A stored "tasks" or "today", the root that is gone (item 4131), opens Chats as an unknown value does.
    static func chosen(_ raw: String) -> StartScreenChoice { StartScreenChoice(rawValue: raw) ?? .chats }
}

/// First screen of a cold launch (pure, item 3619): a pending link or a restored last chat wins (its chat opens over
/// Home, so `.chats` stands beneath it); otherwise the choice decides, and Dot's chat falls back to chats without one.
func startScreen(choice: StartScreenChoice, pendingLink: Bool, restoringLastChat: Bool, dotChatExists: Bool) -> StartScreen {
    if pendingLink || restoringLastChat { return .chats }
    switch choice {
    case .chats: return .chats
    case .dotChat: return dotChatExists ? .dotChat : .chats
    }
}
