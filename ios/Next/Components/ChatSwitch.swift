import DotEngine
import SwiftUI

/// The bot's chats the Chats button of the composer lists (item 2722), as `BotChatScreen` hands them to its chat (`nil` in
/// any other chat); drawn on the screen of `open` and on a task pushed or a helper's chat presented over it (item 3596),
/// which are handed it in turn. `scope` is whose chats the list holds: the bot's, or the group chat's, read live from
/// that owner each time, so the count is the owner's screen's own wherever it stands. `select` shows a chosen chat on
/// the owner's screen; `leave`, set on the copy a pushed task or a helper's sheet is handed, goes back to that screen
/// once one is chosen, so no chat is pushed on a pushed chat.
struct ChatSwitch: Sendable {
    let open: String
    let scope: ChatListScope
    let select: @MainActor @Sendable (String) -> Void
    var leave: (@MainActor @Sendable () -> Void)? = nil

    /// The same switch, going back by `leave` once a chat is chosen over the owner's screen.
    func leaving(_ leave: @escaping @MainActor @Sendable () -> Void) -> ChatSwitch {
        ChatSwitch(open: open, scope: scope, select: select, leave: leave)
    }

    /// The owner's chats as they stand, whether the owner is a group and whether it is muted; `nil` for a scope no
    /// bot or group owns.
    @MainActor func owner(in model: AppModel) -> ChatsOwner? {
        switch scope {
        case .botChats(let bot, _):
            model.bots.first { $0.id == bot }.map { ChatsOwner(chats: $0.chats, group: false, muted: model.mutedBots.contains(bot)) }
        case .groupChats(let team):
            model.groups.first { $0.id == team }.map { ChatsOwner(chats: $0.chats, group: true, muted: model.mutedBots.contains(team)) }
        case .all, .bot:
            nil
        }
    }
}

/// The owner of a Chats entry as it stands: its chats, whether it is a group, whether the owner muted it (item 3596).
struct ChatsOwner {
    let chats: [ThreadRow]
    let group: Bool
    let muted: Bool
}

extension EnvironmentValues {
    @Entry var chatSwitch: ChatSwitch? = nil
    /// In a helper's sheet, the helper's chat it shows.
    @Entry var helperChat: String? = nil
}

/// The bot's chats in a bottom sheet (items 2722 and 2983): the one chats list, `ChatListView` (the Pinned and Needs
/// you heads, the flowing chats, Dot's own work and Hidden, search, Select with Select all, Pin and Delete), the same
/// as the page of a bot's profile; a tap shows that chat in place on the bot's screen and closes the sheet, going back
/// to that screen first from a pushed task or a helper's chat over it (item 3596). The sheet's chrome titles it
/// "Chats", so the list adds no second title (item 3519).
struct BotChatsSheet: View {
    let chatSwitch: ChatSwitch
    let close: () -> Void
    @State private var selection: String?

    var body: some View {
        ChatListView(scope: chatSwitch.scope, selection: $selection, showsTitle: false)
            .textArea(.list)
            .onChange(of: selection) { _, thread in
                guard let thread else { return }
                if thread != chatSwitch.open { chatSwitch.select(thread) }
                close()
                // Back to the owner's screen once this sheet is gone, so the two dismissals do not fight.
                if let leave = chatSwitch.leave {
                    Task {
                        try? await Task.sleep(for: .milliseconds(350))
                        leave()
                    }
                }
            }
            .inspectorSheet(title: String(localized: "Chats", comment: "Title of the chat list"), close: close)
    }
}
