import DotEngine
import SwiftUI

/// What a chat says of itself on one line beside its title: that it waits on the owner, works, waits for something or ended
/// unseen, in its colour; nothing for one at rest.
struct BranchState: View {
    let chat: ChatRowModel

    var body: some View {
        if let words = rowStateWords(chat.state) {
            Text(words).textRole(.footnote).fontWeight(.semibold).foregroundStyle(color).lineLimit(1)
        } else if let outcome = chat.outcome {
            Text(outcome.word).textRole(.footnote).fontWeight(.semibold).foregroundStyle(outcome.tone.color).lineLimit(1)
        } else if chat.unread {
            UnreadMark(ended: false)
        }
    }

    private var color: Color {
        switch chat.state {
        case .needsYou: Tone.warn
        case .working, .waitingOnHelpers: Tone.live
        case .waiting, .rest: Tone.secondary
        }
    }

    /// The same for VoiceOver.
    static func words(_ chat: ChatRowModel) -> String? {
        rowStateWords(chat.state) ?? chat.outcome?.word
            ?? (chat.unread ? String(localized: "Unread", comment: "Chat list filter: chats with something unread") : nil)
    }
}

/// A chat's face small, before its title (item 4373): Dot's, its bot's or its group's.
struct BranchFace: View {
    let chat: ChatRowModel
    static let size: CGFloat = 24

    var body: some View {
        switch chat.face {
        case .dot: DotFace(size: Self.size)
        case .bot(let id, let look): LivingBotFace(id: id, look: look, size: Self.size, alive: chat.state.isLive)
        case .team(let members): TeamFaces(members: members, size: 16, most: 2).frame(width: Self.size, height: Self.size)
        case .other: AgentAvatar(size: Self.size)
        }
    }
}

/// The line from a bot's face down to a branch: straight past it to the next one, and round the corner to its own row.
private struct BranchLine: Shape {
    let last: Bool

    func path(in rect: CGRect) -> Path {
        let radius: CGFloat = min(10, rect.height / 2, rect.width)
        var path = Path()
        path.move(to: CGPoint(x: rect.minX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.minX, y: rect.midY - radius))
        path.addQuadCurve(to: CGPoint(x: rect.minX + radius, y: rect.midY), control: CGPoint(x: rect.minX, y: rect.midY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.midY))
        if !last {
            path.move(to: CGPoint(x: rect.minX, y: rect.midY - radius))
            path.addLine(to: CGPoint(x: rect.minX, y: rect.maxY))
        }
        return path
    }
}

/// A branch's title and state after its face. At the accessibility sizes the title shows whole, as every name on Home does
/// (item 4268), with the state under it; at the usual ones it is one line. One title through both: with a view of its own
/// for each, the system's audit, which grows the text and looks for it again, found it gone and called it clipped.
struct BranchWords: View {
    let chat: ChatRowModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        let large: Bool = dynamicTypeSize.isAccessibilitySize
        let layout: AnyLayout = large
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(spacing: Space.xs))
        layout {
            Text(chat.title).textRole(.body).foregroundStyle(Tone.text)
                .lineLimit(large ? nil : 1)
                .fixedSize(horizontal: false, vertical: large)
                .accessibilityIdentifier(large ? "home.branchWrappedTitle" : "home.branchTitle")
            if !large { Spacer(minLength: Space.xs) }
            BranchState(chat: chat).layoutPriority(1).accessibilityIdentifier("home.branchState")
        }
    }
}

/// Each owner unfolds independently. Only visible rows need a face, title and state.
struct ChatBranches<MenuContent: View>: View {
    let live: [ThreadRow]
    let others: [ThreadRow]
    let selected: String?
    let open: (String) -> Void
    let describe: (ThreadRow) -> ChatRowModel
    @ViewBuilder let menu: (ThreadRow) -> MenuContent
    @State private var expanded: Bool = false

    /// From the middle of the 44 pt face of the row above to the branch's own face.
    private static var reach: CGFloat { 22 + Space.m - Space.xs }

    var body: some View {
        LazyVStack(spacing: 0) {
            // One list, not one for the live chats and one for the others: a chat that stopped went from the first to the
            // second, and the lazy stack kept its old row, "Working" with it, for as long as the screen stood (item 4414).
            ForEach(expanded ? live + others : live, id: \.summary.id) { chat in
                line(chat, last: others.isEmpty && chat.summary.id == live.last?.summary.id)
            }
            if !others.isEmpty {
                Button { expanded.toggle() } label: {
                    branch(last: true) {
                        Text(expanded
                            ? String(localized: "Show less", comment: "Chats list and Home: folds a section's rows behind Show more again")
                            : String(localized: "\(others.count) more chats", comment: "Home: unfolds the other chats under a bot or group in place. The argument is the number of folded chats"))
                            .textRole(.footnote).foregroundStyle(Tone.secondary)
                        Spacer(minLength: Space.xs)
                        Symbol(name: expanded ? "chevron.up" : "chevron.down", context: .chevron)
                            .foregroundStyle(Tone.glyph).accessibilityHidden(true)
                    }
                }
                .buttonStyle(RowPressStyle())
                .accessibilityIdentifier("home.moreChats")
            }
        }
        .padding(.bottom, Space.xs)
    }

    private func line(_ thread: ThreadRow, last: Bool) -> some View {
        let chat: ChatRowModel = describe(thread)
        let state: String? = needsOwner(thread) ? waitingWords(thread) : BranchState.words(chat)
        return Button { open(chat.id) } label: {
            branch(last: last) {
                BranchFace(chat: chat)
                BranchWords(chat: chat)
            }
            // On what the button shows, as the other rows of Home: on the button itself it stood in the tree twice (item 4453).
            .accessibilityElement(children: .ignore)
            .accessibilityLabel([chat.title, state].compactMap { $0 }.joined(separator: ", "))
            .accessibilityIdentifier(chat.state == .needsYou ? "home.waiting.\(chat.id)" : "home.branch.\(chat.id)")
        }
        .buttonStyle(RowPressStyle())
        .background(selected == chat.id ? Tone.nested : Color.clear)
        .contextMenu { menu(thread) }
    }

    private func branch(last: Bool, @ViewBuilder content: () -> some View) -> some View {
        HStack(spacing: Space.xs) { content() }
            .padding(.vertical, Space.xxs)
            .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
            .padding(.leading, Self.reach)
            .background(alignment: .leading) {
                BranchLine(last: last).stroke(Tone.separator, style: StrokeStyle(lineWidth: 1.5, lineCap: .round))
                    .frame(width: Self.reach - Space.xs)
            }
            .padding(.leading, Space.gutter + 22)
            .padding(.trailing, Space.gutter)
            .contentShape(Rectangle())
    }

}

/// The name in the middle of a bot's or a group's header (item 4374): a tap opens the owner's other chats under it, with a new
/// chat, the whole list and the profile, so that going to another chat takes no way back. What stands left and right of it
/// stays. With no other chat to go to it opens the profile itself.
struct ChatNameButton<Name: View>: View {
    let chat: BotChat
    @ViewBuilder let name: () -> Name
    @Environment(AppModel.self) private var model: AppModel
    @State private var shown: Bool = false

    var body: some View {
        let rows: [ThreadRow] = chat.switchRows(in: model)
        Button {
            if chat.offersSwitch(rows) { shown = true } else { chat.openProfile() }
        } label: { name() }
        .buttonStyle(.plain)
        .popover(isPresented: $shown, arrowEdge: .top) {
            ChatSwitcher(chat: chat, rows: rows, close: { shown = false })
                .presentationCompactAdaptation(.popover)
        }
    }
}

extension BotChat {
    /// How many chats the name offers before **All chats**.
    static let offered: Int = 6

    @MainActor func switchRows(in model: AppModel) -> [ThreadRow] {
        guard let switching, let owner = switching.owner(in: model) else { return [] }
        return switchChats(owner.chats, open: switching.open, group: owner.group, most: Self.offered)
    }

    /// Whether the name has another chat to offer.
    func offersSwitch(_ rows: [ThreadRow]) -> Bool { rows.contains { $0.summary.id != switching?.open } }
}

/// The chats the name offers, and what else it leads to.
private struct ChatSwitcher: View {
    let chat: BotChat
    let rows: [ThreadRow]
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(rows, id: \.summary.id) { row in line(row) }
                Divider().padding(.horizontal, Space.m).padding(.vertical, Space.xs)
                if let offer = chat.freshOffer {
                    action(String(localized: "New chat", comment: "Write picker: opens a new empty chat with the bot"), symbol: "plus", id: "switcher.new") {
                        chat.menu(offer == .startFresh ? .startFresh : .newChat)
                    }
                }
                if let all = chat.openChats {
                    action(String(localized: "All chats", comment: "Chat header: opens the list of every chat of the bot"), symbol: "chevron.right", id: "switcher.all", run: all)
                }
                action(
                    chat.team == nil
                        ? String(localized: "View profile", comment: "Bot chat menu: opens the bot's profile")
                        : String(localized: "Bots and chats", comment: "Group chat: the toolbar button that shows the team's bots and its chats"),
                    symbol: "chevron.right", id: "switcher.profile", run: chat.openProfile)
            }
            .padding(.vertical, Space.s)
        }
        .scrollBounceBehavior(.basedOnSize)
        .frame(minWidth: 290, idealWidth: 320, maxWidth: 360)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityIdentifier("switcher")
    }

    private func line(_ row: ThreadRow) -> some View {
        let open: Bool = row.summary.id == chat.switching?.open
        let owner: String = chat.team?.record.id ?? chat.record.id
        let shown = ChatRowModel(row: row, now: .now, bots: model.bots, owner: owner, groups: model.groups)
        return Button {
            close()
            if !open { chat.switching?.move(.choose(row.summary.id)) }
        } label: {
            HStack(spacing: Space.s) {
                BranchFace(chat: shown)
                Text(shown.title).textRole(.body).fontWeight(open ? .semibold : .regular).foregroundStyle(Tone.text).lineLimit(1)
                Spacer(minLength: Space.xs)
                if open {
                    Symbol(name: "checkmark", context: .row).foregroundStyle(Tone.action)
                } else {
                    BranchState(chat: shown).layoutPriority(1)
                }
            }
            .padding(.horizontal, Space.m).frame(minHeight: 48).contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel([shown.title, open ? nil : BranchState.words(shown)].compactMap { $0 }.joined(separator: ", "))
        .accessibilityAddTraits(open ? [.isButton, .isSelected] : .isButton)
        .accessibilityIdentifier("switcher.chat.\(row.summary.id)")
    }

    private func action(_ title: String, symbol: String, id: String, run: @escaping @MainActor () -> Void) -> some View {
        Button {
            close()
            run()
        } label: {
            HStack(spacing: Space.s) {
                Text(title).textRole(.body).foregroundStyle(Tone.text).lineLimit(1)
                Spacer(minLength: Space.xs)
                Symbol(name: symbol, context: .chevron).foregroundStyle(Tone.secondary).accessibilityHidden(true)
            }
            .padding(.horizontal, Space.m).frame(minHeight: Metric.hit).contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier(id)
    }
}
