import DotEngine
import DotLook
import SwiftUI
import UIKit

// A bot's chat (PLAN §27, item 1883): the chat screen under the bot's own header: "‹ N" back with the unread of the
// other bots, a glass pill with the bot's face and name (a tap opens its profile) and the "⋯" menu. Opening a bot opens
// its main chat (item 2609), and Start fresh in the menu leaves it for an empty chat; its other chats are in its
// chats list (the Chats button of the composer, and its profile's Chats). A group chat (a team's, item 2277) is the same
// screen under the team's faces and name (`GroupChatScreen`).

/// What a chat shows of the bot it belongs to, and what its header's menu does. `nil` in the environment: a plain chat
/// (the debug fixtures).
struct BotChat: Sendable {
    /// The bot the chat is with; in a group chat Dot, who leads the team.
    let record: AgentRecord
    /// The team whose group chat this is (item 2277): its bots' faces and its name stand in the pill, which opens its
    /// bots and chats; `nil` for a bot's chat.
    let team: TeamSummary?
    /// The chats with something unread or waiting on the owner, the one on screen aside (`unreadChats`, item 2756): their
    /// count is "‹ N".
    let unread: [UnreadChat]
    var unreadOthers: Int { unread.count }
    /// Whether the chat is pushed on a phone (the iPad's detail column has no back): the unread count stands beside the
    /// system's back button.
    let drawsBack: Bool
    let back: @MainActor @Sendable () -> Void
    /// What a tap on the unread count beside the back button does with `unread` (items 2731 and 2756): opens the one
    /// unread chat, or goes back to the list of the unread chats (`unreadTap`).
    let showUnread: @MainActor @Sendable ([UnreadChat]) -> Void
    let openProfile: @MainActor @Sendable () -> Void
    let menu: @MainActor @Sendable (BotMenuAction) -> Void
    /// What the menu offers in place of a second chat while a chat is open to leave (items 2609 and 2650): Start fresh,
    /// or the phone's own New chat on a Mac from before it (issue 1861); `nil` with no chat to leave.
    let freshOffer: BotFresh?

    var isDot: Bool { record.id == dotAgentId }

    /// The same header with another doing for its menu (a pushed new chat answers its own New chat).
    func with(menu: @escaping @MainActor @Sendable (BotMenuAction) -> Void) -> BotChat {
        BotChat(
            record: record, team: team, unread: unread, drawsBack: drawsBack, back: back, showUnread: showUnread, openProfile: openProfile, menu: menu,
            freshOffer: freshOffer)
    }
}

/// The doings of a bot's "⋯" menu that the bot's screen carries out (Find in chat and Library are the chat's own).
enum BotMenuAction: Sendable {
    case rename
    case shareTemplate
    /// A new chat (`PushedNewChat`): the menu's own on a Mac from before Start fresh (issue 1861), and the doing of the
    /// New chat screen pushed there.
    case newChat
    /// A bot's or a group chat's Start fresh (items 2609 and 2650): its main chat is left for an empty one; nothing is
    /// deleted.
    case startFresh
    case delete
}

/// What a bot's or a group chat's ⋯ menu offers in place of a second chat: Start fresh where the Mac has it (items 2609
/// and 2650), or the phone's own New chat on a Mac from before it, whose Start fresh route it lacks (issue 1861).
enum BotFresh: Sendable {
    case startFresh
    case newChat
}

extension EnvironmentValues {
    @Entry var botChat: BotChat? = nil
}

/// Where the home goes: a bot, on a chat of its own (`thread` `nil`: its latest), at a find of the search when the
/// search's find was a message (`find`). `bot` is the id of an agent, or of a team for its group chat (item 2277).
struct BotRoute: Hashable, Sendable {
    let bot: String
    let thread: String?
    let find: ChatFind?
}

/// A message the search found: the chat opens with Find in chat on its marked `word`, at the find whose words hold the
/// `snippet`'s.
struct ChatFind: Hashable, Sendable {
    let word: String
    let snippet: String
}

/// Which of the finds of a search's word (`found`, the ids `findMatches` gave) is the search's message (pure): the
/// first whose words hold the longest piece of the snippet (its marks and "..." taken out), else the newest, the one
/// nearest the end where the chat opens.
func findStart(_ items: [TranscriptItem], found: [String], snippet: String) -> Int {
    guard !found.isEmpty else { return 0 }
    let piece: String = snippet.replacingOccurrences(of: "[", with: "").replacingOccurrences(of: "]", with: "")
        .components(separatedBy: "...").map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.max { $0.count < $1.count } ?? ""
    let holding: Set<String> = Set(findMatches(items, words: piece))
    return found.firstIndex { holding.contains($0) } ?? found.count - 1
}

/// The chat a bot's screen shows (pure): the one chosen in its profile or begun in it, else the route's, else the one
/// it showed first and holds, the first of them not deleted; the chat the bot opens on (`opens`: its main chat, item
/// 2609) only when it holds none (item 1923: the open chat changes only by the owner's hand, never because a newer chat
/// of the bot came). After Start fresh (`fresh`) only the chat begun since: the empty chat until its first message.
func botChatThread(chosen: String?, route: String?, held: String?, opens: String?, fresh: Bool, deleted: (String) -> Bool) -> String? {
    if fresh { return chosen.flatMap { deleted($0) ? nil : $0 } }
    return [chosen, route, held].compactMap { $0 }.first { !deleted($0) } ?? opens
}

/// A bot's chat with its header, its profile pushed from the pill, and the menu's sheets and confirmations.
struct BotChatScreen: View {
    let route: BotRoute
    let drawsBack: Bool
    let back: () -> Void
    let showUnread: ([UnreadChat]) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var showsProfile: Bool = false
    /// A new chat with the bot, pushed above its chat (issue 1861: a Mac from before items 2608 and 2650 has no Start
    /// fresh route, so the phone starts the chat itself, as it did before item 2609).
    @State private var composing: Bool = false
    @State private var renaming: Bool = false
    @State private var newName: String = ""
    @State private var deleting: Bool = false
    /// Start fresh was pressed on this screen (item 2609): it shows the empty chat, then the chat its first message
    /// began, whatever the route or the held chat named.
    @State private var fresh: Bool = false
    @State private var sharing: SharedFile?
    @State private var problem: SettingsFailure?
    /// A chat chosen in the profile, in place of the route's.
    @State private var chosen: String?
    /// The chat the screen showed first when the route named none (the bot's latest then), held so that a newer chat
    /// of the bot (a code review Dot starts, a chat begun on the Mac) never takes its place by itself (item 1923).
    @State private var held: String?

    private var bot: Bot? { model.bots.first { $0.id == route.bot } }

    /// The group chat the route is of (item 2277): the team it names, or the team that leads the chat it names (a chat
    /// found by the search, a notified run), whatever bot the route carries.
    private var group: GroupChat? { model.groups.first { $0.id == route.bot } ?? route.thread.flatMap { model.group(of: $0) } }

    var body: some View {
        Group {
            if let group {
                GroupChatScreen(group: group, route: route, drawsBack: drawsBack, back: back, showUnread: showUnread)
            } else if let bot {
                content(bot)
                    .environment(\.botChat, header(bot))
                    // A destination takes the environment of the stack, not of the view that declares it: the header goes in by hand.
                    .navigationDestination(isPresented: $showsProfile) { BotProfile(
                            botId: bot.id,
                            open: { thread in
                                chosen = thread
                                fresh = false
                                showsProfile = false
                            },
                            startedFresh: {
                                startedFresh()
                                showsProfile = false
                            }).environment(\.botChat, header(bot)) }
                    // New chat on a Mac from before Start fresh (issue 1861): the empty chat pushed, whose first message
                    // starts the chat it shows in place.
                    .navigationDestination(isPresented: $composing) { PushedNewChat(botId: bot.id, header: header(bot)) }
                    // The chat shown first is held from the moment the screen appears, before its chat's own screen does
                    // (item 1923's review: a newer chat landing in between must not be the one held).
                    .onAppear { if chosen == nil, route.thread == nil, held == nil { held = bot.opens?.summary.id } }
                    // The chat on screen is the one a cold launch comes back to (item 3444); the empty chat, none.
                    .onChange(of: shownThread(bot), initial: true) { _, thread in
                        if let thread { model.noteLastChat(bot: bot.id, thread: thread) } else { model.noteNoChatOpen() }
                    }
                    // A new chat opened under its outbox key becomes the real chat, in place, once the daemon names it.
                    .onChange(of: chosen.flatMap { model.startedChats[$0] }) { _, thread in if let thread { chosen = thread } }
                    .sheet(item: $sharing) { file in ShareSheet(items: [file.url]).presentationDetents([.medium, .large]) }
                    .alert(String(localized: "Rename", comment: "Context menu of a chat"), isPresented: $renaming) {
                        TextField(String(localized: "Name", comment: "Rename alert: the field of the chat's new name"), text: $newName)
                        Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), role: .cancel) {}
                        Button(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits")) { rename(bot) }
                    }
                    .confirmationDialog(
                        String(localized: "Delete \(bot.record.name)?", comment: "Confirmation of deleting a bot; the argument is its name"), isPresented: $deleting,
                        titleVisibility: .visible
                    ) {
                        Button(String(localized: "Delete", comment: "Confirmation button that deletes a chat"), role: .destructive) { delete(bot) }
                    } message: {
                        Text(String(localized: "Its chats stay, as Dot's. Its face, role and instructions go, and its schedules are switched off.", comment: "Confirmation of deleting a bot: what happens"))
                    }
                    .safeAreaInset(edge: .top) {
                        if let problem {
                            FailureBanner(failure: problem, macPlace: agentsOnTheMac, retry: nil)
                                .padding(.horizontal, Space.gutter)
                        }
                    }
            } else if let failure = model.agentsProblem {
                // The list could not be read (a bot made a moment ago is not in the stale one): not a deleted bot.
                VStack {
                    FailureBanner(failure: failure, macPlace: agentsOnTheMac, retry: { Task { await model.loadAgents() } })
                        .padding(.horizontal, Space.gutter)
                    Spacer()
                }
                .background(Tone.ground)
            } else {
                EmptyState(
                    title: String(localized: "This bot is gone", comment: "A bot's chat when the bot was deleted"), systemImage: "person.crop.circle.badge.xmark",
                    detail: String(localized: "It was deleted on your Mac or another device; its chats are with Dot.", comment: "A bot's chat when the bot was deleted: detail"),
                    actionTitle: nil, action: {}
                )
                .background(Tone.ground)
            }
        }
    }

    @ViewBuilder private func content(_ bot: Bot) -> some View {
        let shown: String? = shownThread(bot)
        if let thread = shown {
            // A chat this phone started keeps the screen's identity from its first send to the daemon's name for it (item
            // 2025): the key, then the thread that key was named; nothing is pushed or drawn anew at the swap.
            ChatScreen(thread: thread, initialPanel: nil, editsFirstQueued: false, find: thread == route.thread ? route.find : nil)
                .id(model.startedChats.first { $0.value == thread }?.key ?? thread)
                // The bot's chats, behind the Chats button of the composer (item 2722); a row shows its chat in place.
                .environment(
                    \.chatSwitch,
                    ChatSwitch(
                        open: thread, scope: .botChats(bot: bot.id, agent: bot.isDot ? nil : bot.id), chats: botChatRows(bot.chats, open: thread, group: false, muted: model.mutedBots.contains(bot.id)),
                        select: { chosen = $0 }))
                .onAppear { if chosen == nil, route.thread == nil, held != thread { held = thread } }
        } else {
            // A bot with no main chat (none yet, or after Start fresh): the empty chat in place; its first message opens
            // the chat, which becomes the bot's main chat (item 2608).
            BotNewChat(botId: bot.id, team: nil, opened: { chosen = $0 })
        }
    }

    /// The chat the screen shows (`botChatThread`); `nil` for the bot's empty chat.
    private func shownThread(_ bot: Bot) -> String? {
        botChatThread(
            chosen: chosen, route: route.thread, held: held, opens: bot.opens?.summary.id, fresh: fresh,
            // A chat being deleted is gone from the moment the delete is under way, not once its own stream says so (item
            // 1985: while twenty chats were deleted, Dot's screen opened the one it held and waited on it, "Syncing…").
            deleted: { model.goneChats.contains($0) || model.chat($0)?.freshness == .deleted })
    }

    /// What the chat shows of the bot and what its header's menu does.
    private func header(_ bot: Bot) -> BotChat {
        BotChat(
            record: bot.record, team: nil,
            unread: unreadChats(bots: model.bots, groups: model.groups, muted: model.mutedBots, except: shownThread(bot)), drawsBack: drawsBack,
            back: { back() }, showUnread: { showUnread($0) }, openProfile: { showsProfile = true }, menu: { perform($0, bot: bot) }, freshOffer: freshOffer(bot))
    }

    /// What the ⋯ menu offers while a chat is open: Start fresh where the Mac has it, the phone's own New chat on a Mac
    /// from before items 2608 and 2650 (issue 1861).
    private func freshOffer(_ bot: Bot) -> BotFresh? {
        guard shownThread(bot) != nil else { return nil }
        return bot.canStartFresh ? .startFresh : .newChat
    }

    private func perform(_ action: BotMenuAction, bot: Bot) {
        switch action {
        case .rename:
            newName = bot.record.name
            renaming = true
        case .shareTemplate:
            Task {
                switch await model.exportBot(bot.record) {
                case .success(let file):
                    problem = nil
                    sharing = SharedFile(url: file)
                case .failure(let box): problem = box.failure
                }
            }
        case .newChat: composing = true
        case .startFresh:
            Task {
                problem = await model.startFresh(bot.id)
                if problem == nil { startedFresh() }
            }
        case .delete: deleting = true
        }
    }

    /// The bot's main chat was left (item 2609): the screen shows the empty chat, whose first message begins the next.
    private func startedFresh() {
        fresh = true
        chosen = nil
        held = nil
    }

    private func rename(_ bot: Bot) {
        let name: String = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name != bot.record.name else { return }
        Task { problem = await model.renameBot(bot.record, to: name) }
    }

    private func delete(_ bot: Bot) {
        Task {
            problem = await model.deleteBot(bot.id)
            if problem == nil { back() }
        }
    }
}

/// The header of a bot's chat: "‹ N", the pill, "⋯". The pill is always the bot's face and name: how the link stands
/// is the capsule's, and only a lasting problem (the owner's report of 2026-11-27). `find` and `library` are the chat's
/// own (none on a bot with no chat). A group chat's pill is its team's faces and name, and opens its bots and chats
/// (item 2277).
struct BotHeader: ToolbarContent {
    let chat: BotChat
    /// The chat has a run at work: the face in the pill lives (`LivingBotFace`).
    let alive: Bool
    let find: (() -> Void)?
    let library: (() -> Void)?
    var gallery: (() -> Void)? = nil
    /// Call <name> (item 2744): starts Talk on the call screen; `nil` where the chat cannot be talked in yet.
    let call: (() -> Void)?
    /// **Send to the chat** (item 2759): a task's newest result goes to the chat it is a task of; `nil` for a chat
    /// that is no task of another.
    let sendResult: (() -> Void)?
    /// Dot in the middle of the header (item 3009) in place of the pill, in a chat with Dot with its mascot shown; `nil`
    /// elsewhere.
    let mascot: MascotHead?

    /// The bot's face and name in a pill, or a group chat's faces and name; a tap opens the profile or the team's sheet.
    private var pill: some View {
        Button(action: chat.openProfile) {
            HStack(spacing: Space.xs) {
                if let team = chat.team {
                    TeamFaces(members: team.members ?? [], size: 26, most: 2)
                    Text(team.record.name).dotRole(.namePill).foregroundStyle(Tone.text).lineLimit(1)
                } else {
                    LivingBotFace(id: chat.record.id, look: chat.record.look, size: 26, alive: alive)
                    Text(chat.record.name).dotRole(.namePill).foregroundStyle(Tone.text).lineLimit(1)
                }
            }
            .padding(.leading, Space.xs)
            .padding(.trailing, Space.m)
            .frame(minHeight: Metric.hit)
            .interactiveGlass(in: Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(chat.team?.record.name ?? chat.record.name)
        .accessibilityHint(
            chat.team == nil
                ? String(localized: "Opens the bot's profile", comment: "VoiceOver hint of the pill in a bot's chat header")
                : String(localized: "Opens the group chat's bots and chats", comment: "VoiceOver hint of the pill in a group chat's header"))
        .accessibilityIdentifier("botChat.pill")
    }

    var body: some ToolbarContent {
        // The system's own back button stays (with its swipe); beside it, how many other bots have something unread. A tap
        // on the number opens the list of the unread chats, not just the list (item 2731).
        if chat.drawsBack, chat.unreadOthers > 0 {
            ToolbarItem(placement: .topBarLeading) {
                Button { chat.showUnread(chat.unread) } label: {
                    Text(verbatim: "\(chat.unreadOthers)")
                        .textRole(.label).fontWeight(.semibold).tabularNumbers()
                        .foregroundStyle(Tone.onAction)
                        .padding(.horizontal, 6)
                        .frame(minWidth: 20, minHeight: 20)
                        .background(Tone.action, in: Capsule())
                }
                .accessibilityIdentifier("botChat.unread")
                .accessibilityLabel(
                    String(
                        localized: "\(chat.unreadOthers) unread, show them",
                        comment: "VoiceOver: the number beside a chat's back button, how many other chats have something unread; a tap lists them, or opens the one"))
            }
        }
        ToolbarItem(placement: .principal) {
            if let mascot {
                Button(action: chat.openProfile) { mascot }
                    .buttonStyle(.plain)
                    .accessibilityLabel(chat.record.name)
                    .accessibilityHint(String(localized: "Opens the bot's profile", comment: "VoiceOver hint of the pill in a bot's chat header"))
                    .accessibilityIdentifier("botChat.pill")
            } else {
                pill
            }
        }
        ToolbarItem(placement: .topBarTrailing) {
            Menu {
                if let call {
                    Button(action: call) { AppMenuLabel(String(localized: "Call \(chat.team?.record.name ?? chat.record.name)", comment: "Bot chat menu: starts a spoken conversation on a call screen; the argument is the bot's or group chat's name"), systemImage: "phone") }
                    .accessibilityIdentifier("botChat.call")
                }
                if let sendResult {
                    Button(action: sendResult) { AppMenuLabel(String(localized: "Send to the chat", comment: "Chat menu of a task: sends the task's result to the chat it is a task of"), systemImage: "arrowshape.turn.up.left") }
                        .accessibilityIdentifier("chat.sendResult")
                }
                if chat.team == nil {
                    Button(action: chat.openProfile) { AppMenuLabel(String(localized: "View profile", comment: "Bot chat menu: opens the bot's profile"), systemImage: "person.crop.circle") }
                } else {
                    Button(action: chat.openProfile) { AppMenuLabel(String(localized: "Bots and chats", comment: "Group chat: the toolbar button that shows the team's bots and its chats"), systemImage: "person.3") }
                }
                if !chat.isDot {
                    Button { chat.menu(.rename) } label: { AppMenuLabel(String(localized: "Rename", comment: "Context menu of a chat"), systemImage: "square.and.pencil") }
                }
                if let find { Button(action: find) { AppMenuLabel(String(localized: "Find in chat", comment: "Bot chat menu: searches the open chat"), systemImage: "magnifyingglass") } }
                if let gallery { Button(action: gallery) { AppMenuLabel(String(localized: "Gallery", comment: "Chat menu and sheet: photos and files from this chat"), systemImage: "photo.on.rectangle") } }
                if let library { Button(action: library) { AppMenuLabel(String(localized: "Library", comment: "Bot chat menu: the files and pages this bot made"), systemImage: "folder") } }
                if !chat.isDot {
                    Button {
                        chat.menu(.shareTemplate)
                    } label: { AppMenuLabel(String(localized: "Share as template…", comment: "Bot chat menu: shares the agent as a file others can import"), systemImage: "square.and.arrow.up") }
                }
                if let offer = chat.freshOffer {
                    switch offer {
                    case .startFresh:
                        // A bot and a group chat have one chat (items 2609 and 2650): Start fresh leaves it for an empty one,
                        // and it stays in its chats.
                        Button {
                            chat.menu(.startFresh)
                        } label: { AppMenuLabel(String(localized: "Start fresh", comment: "Bot chat menu: leaves the bot's one chat for an empty one; the old chat stays in its chats"), systemImage: "plus.bubble") }
                        .accessibilityIdentifier("botChat.startFresh")
                    case .newChat:
                        // A Mac from before Start fresh has no route for it (issue 1861): the phone starts the chat itself.
                        Button {
                            chat.menu(.newChat)
                        } label: { AppMenuLabel(String(localized: "New chat", comment: "Bot chat menu: starts a new chat with the bot or the group, on a Mac from before Start fresh"), systemImage: "plus.bubble") }
                        .accessibilityIdentifier("botChat.newChat")
                    }
                }
                if !chat.isDot {
                    Divider()
                    Button(role: .destructive) { chat.menu(.delete) } label: { AppMenuLabel(String(localized: "Delete…", comment: "Context menu of a chat: asks before deleting"), systemImage: "trash") }
                }
            } label: {
                Image(systemName: "ellipsis")
            }
            .buttonStyle(.glass)
            .accessibilityLabel(String(localized: "More", comment: "VoiceOver: the ⋯ menu of a bot's chat"))
            .accessibilityIdentifier("botChat.menu")
        }
    }
}

/// The system's share sheet for a file.
struct ShareSheet: UIViewControllerRepresentable {
    let items: [URL]

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: items, applicationActivities: nil)
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}

/// A file handed to the share sheet.
struct SharedFile: Identifiable {
    let url: URL
    var id: String { url.absoluteString }
}

/// The blocks of a chat whose words hold `words` (Find in chat), in order: the owner's messages, the answers, the notes,
/// the thoughts and Dot's first words, also those a finished run folded into its work (the fold is what a find scrolls to); a tool's output
/// is not searched. Empty words find nothing.
func findMatches(_ items: [TranscriptItem], words: String) -> [String] {
    let wanted: String = words.trimmingCharacters(in: .whitespaces)
    guard !wanted.isEmpty else { return [] }
    return items.filter { holds($0, wanted) }.map(\.id)
}

/// Whether an item, or an item a fold holds, has the words.
private func holds(_ item: TranscriptItem, _ wanted: String) -> Bool {
    switch item {
    case .owner(_, let text, _, _), .note(_, let text), .answer(_, let text, _, _), .thought(_, let text, _):
        text.localizedStandardContains(wanted)
    // A routine's row is found by the title it shows and by its words.
    case .automation(_, let title, let prompt): title.localizedStandardContains(wanted) || prompt.localizedStandardContains(wanted)
    // Dot's first words (item 2018) are found as the row says them.
    case .firstWords(_, let text): firstWordsText(text).localizedStandardContains(wanted)
    case .work(let fold): fold.items.contains { holds($0, wanted) }
    default: false
    }
}

/// The bar of Find in chat, above the transcript: the words, "2 of 5", up and down, Done.
struct FindBar: View {
    @Binding var words: String
    let index: Int
    let count: Int
    let step: (Int) -> Void
    let close: () -> Void
    @FocusState private var focused: Bool

    var body: some View {
        HStack(spacing: Space.s) {
            HStack(spacing: Space.xs) {
                Image(systemName: "magnifyingglass").foregroundStyle(Tone.secondary)
                TextField(String(localized: "Find in chat", comment: "Bot chat menu: searches the open chat"), text: $words)
                    .textRole(.body)
                    .focused($focused)
                    .submitLabel(.search)
                    .onSubmit { step(1) }
                if !words.isEmpty {
                    Text(count == 0 ? String(localized: "None", comment: "Find in chat: no block holds the words") : String(localized: "\(index + 1) of \(count)", comment: "Find in chat: which find is shown of how many"))
                        .textRole(.label).foregroundStyle(Tone.secondary).tabularNumbers()
                }
            }
            .padding(.horizontal, Space.m)
            .frame(minHeight: Metric.hit)
            .interactiveGlass(in: Capsule())
            Button { step(-1) } label: { AppLabel(String(localized: "Previous", comment: "Find in chat: the find before"), systemImage: "chevron.up", textStyle: .footnote) }
                .labelStyle(.iconOnly).disabled(count == 0)
            Button { step(1) } label: { AppLabel(String(localized: "Next", comment: "Find in chat: the find after"), systemImage: "chevron.down", textStyle: .footnote) }
                .labelStyle(.iconOnly).disabled(count == 0)
            Button(String(localized: "Done", comment: "Find in chat: closes the bar"), action: close).fontWeight(.medium)
        }
        .foregroundStyle(Tone.text)
        .padding(.horizontal, Space.gutter)
        .padding(.vertical, Space.xs)
        .onAppear { focused = true }
    }
}
