import DotEngine
import SwiftUI

// The chat switcher (item 2241): one strip under a chat's header with this chat's helpers when two or more work for its
// newest run (a team's bots, the parts Dot handed out), one tap each. Inside a helper's chat the strip holds its main
// chat and its sister helpers. The bot's own chats are no part of it: the Chats button on the composer opens their sheet
// (item 2722, `BotChatsSheet`).

/// Where a chip of the switcher goes.
enum SwitchTarget: Hashable {
    /// A helper's chat of this chat, or of the chat whose helper's chat is open.
    case helper(String)
    /// From a helper's chat back to the chat that started it.
    case main
}

/// One chip as the strip draws it.
struct SwitcherChip: Identifiable, Equatable {
    let target: SwitchTarget
    let title: String
    let agentId: String?
    let look: AgentLook?
    let mark: SwitchMark?
    let current: Bool

    var id: SwitchTarget { target }
}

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

/// A helper's chat in its sheet, with its sisters: the sheet hops between them in place, and the main chip closes it.
struct HelperHop: Sendable {
    let parent: String
    let current: String
    let select: @MainActor @Sendable (String) -> Void
    let back: @MainActor @Sendable () -> Void
}

extension EnvironmentValues {
    @Entry var chatSwitch: ChatSwitch? = nil
    @Entry var helperHop: HelperHop? = nil
}

/// The word of how a chip's chat stands, for VoiceOver.
func switchMarkWord(_ mark: SwitchMark) -> String {
    switch mark {
    case .needsYou: ChatStatus.waitingOnYou.word
    case .working: ChatStatus.working.word
    case .failed: ChatStatus.failed.word
    case .done: ChatStatus.done.word
    }
}

/// The strip as a chat screen places it under its header (item 2241): it builds its chips from the chat's own helpers, or,
/// in a helper's sheet, the main chat's helpers. A view of its own,
/// so that reading the main chat redraws the strip alone, never the helper's transcript (the review of item 2241: the
/// helper's screen had come to depend on its main chat's slot, which item 2239 had just taken away).
struct ChatSwitcherBar: View {
    let thread: String
    /// The chat's own helpers and its newest run.
    let helpers: [HelperView]
    let run: String?
    let openHelper: (String) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.helperHop) private var helperHop: HelperHop?

    var body: some View {
        let chips: [SwitcherChip] = self.chips
        if !chips.isEmpty { ChatSwitcher(chips: chips, select: go) }
    }

    /// The parent chat and this chat's helpers (in a helper's sheet, the parent chat and its sisters); empty when there is
    /// nowhere to go.
    private var chips: [SwitcherChip] {
        let untitled: String = String(localized: "New chat", comment: "Chat list toolbar: starts a new chat")
        var chips: [SwitcherChip] = []
        let hop: HelperHop? = helperHop.flatMap { $0.current == thread ? $0 : nil }
        let helperChats: [SwitchChat]
        if let hop {
            let main: ThreadView? = model.chat(hop.parent)?.view
            helperChats = helperSwitchChats(main?.helpers ?? [], run: main.map(DotEngine.ownRuns(of:))?.last?.id)
        } else {
            helperChats = helperSwitchChats(helpers, run: run)
        }
        guard !helperChats.isEmpty else { return chips }
        let looks: [String: AgentLook] = Dictionary(
            model.agents.compactMap { agent in agent.record.look.map { (agent.record.id, $0) } }, uniquingKeysWith: { first, _ in first })
        // The parent chat comes first: in a helper's sheet it goes back, on the parent chat its chip stands for this screen.
        chips.append(
            SwitcherChip(
                target: .main, title: String(localized: "Parent chat", comment: "Chat switcher: the chip of the chat that started the helpers (item 2241)"),
                agentId: nil, look: nil, mark: nil, current: hop == nil))
        chips += helperChats.map { chat in
            SwitcherChip(
                target: .helper(chat.id), title: chat.title.isEmpty ? untitled : chat.title, agentId: chat.agentId,
                look: chat.agentId.flatMap { looks[$0] }, mark: chat.mark, current: chat.id == thread)
        }
        return chips
    }

    /// Goes where a chip points.
    private func go(_ target: SwitchTarget) {
        let hop: HelperHop? = helperHop.flatMap { $0.current == thread ? $0 : nil }
        switch target {
        case .helper(let helper):
            if let hop {
                if helper != thread { hop.select(helper) }
            } else {
                openHelper(helper)
            }
        case .main: hop?.back()
        }
    }
}

/// The strip: chips that scroll sideways, the current one filled, kept in sight as it changes. Nothing in it moves on
/// its own (no shimmer, no clock): a strip drawn on every chat must cost nothing while the chats stream.
struct ChatSwitcher: View {
    let chips: [SwitcherChip]
    let select: (SwitchTarget) -> Void

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.horizontal) {
                HStack(spacing: Space.xs) {
                    ForEach(chips) { chip in
                        SwitcherChipView(chip: chip) { select(chip.target) }.id(chip.id)
                    }
                }
                .padding(.horizontal, Space.gutter)
            }
            .scrollIndicators(.hidden)
            // The transcript scrolls under the header's top bar (item 3570): the strip stands on the page's ground, as the home's chips do.
            .background(Tone.ground)
            .onAppear { scrollToCurrent(proxy) }
            .onChange(of: chips.first { $0.current }?.id) { _, _ in scrollToCurrent(proxy) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Switch chat", comment: "VoiceOver: the strip of chats under a chat's header (item 2241)"))
        .accessibilityIdentifier("switcher")
    }

    private func scrollToCurrent(_ proxy: ScrollViewProxy) {
        guard let current = chips.first(where: \.current) else { return }
        proxy.scrollTo(current.id, anchor: .center)
    }
}

/// One chip: the bot's face or how the chat stands, its title; filled when it is the chat on screen.
private struct SwitcherChipView: View {
    let chip: SwitcherChip
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: Space.xs) {
                lead
                Text(chip.title).textRole(.footnote).fontWeight(.medium).lineLimit(1).frame(maxWidth: 160, alignment: .leading).fixedSize(horizontal: true, vertical: false)
            }
            .foregroundStyle(chip.current ? Tone.onAction : Tone.text)
            .padding(.leading, Space.s)
            .padding(.trailing, Space.m)
            .frame(minHeight: 34)
            .background(chip.current ? Tone.action : Tone.nested, in: Capsule())
            .contentShape(HitArea())
        }
        .buttonStyle(.plain)
        .frame(minHeight: Metric.hit)
        .accessibilityLabel(chip.title)
        .accessibilityValue(chip.mark.map(switchMarkWord) ?? "")
        .accessibilityAddTraits(chip.current ? [.isSelected] : [])
        .accessibilityIdentifier("switcher.chip")
    }

    @ViewBuilder private var lead: some View {
        if let agentId = chip.agentId {
            BotFace(id: agentId, look: chip.look, size: 20)
                .overlay(alignment: .bottomTrailing) { if let mark = chip.mark, mark != .done { badge(mark).offset(x: 4, y: 3) } }
                .accessibilityHidden(true)
        } else if let mark = chip.mark {
            badge(mark).frame(width: 20).accessibilityHidden(true)
        }
    }

    /// Each state its own shape as well as its colour (item 3895), on a disc of the page's ground, which every tone
    /// reads on, the filled chip's brown too: the hand of "needs you", the arc of the home's working ring (still:
    /// nothing in the strip moves), the cross of a failure and the check of an end.
    private func badge(_ mark: SwitchMark) -> some View {
        Group {
            switch mark {
            case .needsYou: AppGlyph(name: "hand.raised.fill", size: 10).foregroundStyle(Tone.warn)
            case .working:
                Circle().trim(from: 0, to: 0.7).stroke(Tone.live, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                    .frame(width: 8, height: 8)
            case .failed: AppGlyph(name: "xmark.circle.fill", size: 10).foregroundStyle(Tone.failure)
            case .done: AppGlyph(name: "checkmark.circle.fill", size: 10).foregroundStyle(Tone.tertiary)
            }
        }
        .frame(width: 13, height: 13)
        .background(Tone.ground, in: Circle())
    }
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
