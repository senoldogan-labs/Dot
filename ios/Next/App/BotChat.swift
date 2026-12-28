import DotEngine
import DotLook
import SwiftUI
import UIKit

// A bot's chat (PLAN §27, item 1883): the chat screen under the bot's own header: the back button, a glass pill with
// the bot's face and name (a tap opens its profile) and the "⋯" menu. Opening a bot opens
// its main chat (item 2609), and Start fresh in the menu leaves it for an empty chat; its other chats are in its
// chats list (Chats in the header's menu, and its profile's Chats). A group chat (a team's, item 2277) is the same
// screen under the team's faces and name (`GroupChatScreen`).

/// What a chat shows of the bot it belongs to, and what its header's menu does. `nil` in the environment: a plain chat
/// (the debug fixtures).
struct BotChat: Sendable {
    /// The bot the chat is with; in a group chat Dot, who leads the team.
    let record: AgentRecord
    /// The team whose group chat this is (item 2277): its bots' faces and its name stand in the pill, which opens its
    /// bots and chats; `nil` for a bot's chat.
    let team: TeamSummary?
    let back: @MainActor @Sendable () -> Void
    let openProfile: @MainActor @Sendable () -> Void
    let menu: @MainActor @Sendable (BotMenuAction) -> Void
    /// What the menu offers in place of a second chat while a chat is open to leave (items 2609 and 2650): Start fresh,
    /// or the phone's own New chat on a Mac from before it (issue 1861); `nil` with no chat to leave.
    let freshOffer: BotFresh?
    /// The owner's chats the name in the header offers (item 4374); `nil` where there is none to go to.
    let switching: ChatSwitch?
    /// Opens the list of all of them; `nil` where the chat has no such list.
    var openChats: (@MainActor @Sendable () -> Void)? = nil

    var isDot: Bool { record.id == dotAgentId }

    /// The same header with another doing for its menu (a pushed new chat answers its own New chat).
    func with(menu: @escaping @MainActor @Sendable (BotMenuAction) -> Void) -> BotChat {
        BotChat(
            record: record, team: team, back: back, openProfile: openProfile, menu: menu,
            freshOffer: freshOffer, switching: switching, openChats: openChats)
    }

    /// The same header, whose name leads to the open chat's own list of chats.
    func with(openChats: (@MainActor @Sendable () -> Void)?) -> BotChat {
        var next = self
        next.openChats = openChats
        return next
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
struct BotRoute: Hashable, Sendable, Identifiable {
    var id: BotRoute { self }
    let bot: String
    let thread: String?
    let find: ChatFind?
    /// On an offline restore the thread is known but its owner may not be. Open it by ID without writing a new owner.
    private(set) var cachedRestoreThread: String?
    /// The task's run a notification, a link or a row of Activity asked for (item 4046): the chat stands at that task's
    /// line. `nil` for every other way into a chat.
    private(set) var task: TaskArrival?
    /// The tap on a notification or a link that made this route (item 4038): a later tap on the same chat is another
    /// route, so its screen is made again and opens at its newest message. `nil` for a route made inside the app.
    private(set) var arrival: UUID?

    /// This route as the tap `arrival` asks for it. Pure.
    func arriving(_ arrival: UUID?) -> BotRoute {
        var route: BotRoute = self
        route.arrival = arrival
        return route
    }

    /// This route standing at the line of `task` (item 4046). Pure.
    func atTask(_ task: TaskArrival?) -> BotRoute {
        var route: BotRoute = self
        route.task = task
        return route
    }

    init(bot: String, thread: String?, find: ChatFind?) {
        self.bot = bot
        self.thread = thread
        self.find = find
    }

    init(restoring saved: LastChat, confirmedOwner: String?) {
        self.init(bot: confirmedOwner ?? saved.bot, thread: saved.thread, find: nil)
        cachedRestoreThread = confirmedOwner == nil ? saved.thread : nil
    }
}

/// An ask for a bot's empty new chat (⇧⌘O for Dot, item 3556; the write picker for any bot, item 3573), counted so
/// a repeat asks again; only the named bot's screen answers it.
struct NewChatRequest: Equatable, Sendable {
    let bot: String
    let count: Int
}

/// A find of the home search a chat opens at: a message's find (item 3577) opens Find in chat on the search's
/// `query`, scrolls to the message `snippet` came from and rings it for a moment; a file's find (`file` set) scrolls
/// to the message that carries the file and rings it, with no Find in chat.
struct ChatFind: Hashable, Sendable {
    /// The words Find in chat opens with: the home search's query (the marked word when it is empty).
    let query: String
    /// The marked word of the snippet, which locates the message when the snippet's piece is not loaded.
    let word: String
    /// The snippet of the message a message find came from; empty for a file's find.
    let snippet: String
    /// A file the search found; nil for a message's find.
    let file: FileFind?

    /// A file's find: its run, the attachment it carries when it is one, and its name.
    struct FileFind: Hashable, Sendable {
        let runId: String
        let attachmentId: String?
        let name: String
    }

    init(query: String, word: String, snippet: String, file: FileFind? = nil) {
        self.query = query
        self.word = word
        self.snippet = snippet
        self.file = file
    }
}

/// The longest piece of a search snippet, its marks and "..." taken out (pure): what a message find looks for in the
/// chat's blocks to find the message itself.
func snippetPiece(_ snippet: String) -> String {
    snippet.replacingOccurrences(of: "[", with: "").replacingOccurrences(of: "]", with: "")
        .components(separatedBy: "...").map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.max { $0.count < $1.count } ?? ""
}

/// The block a message find opens at in the chat's `items` (pure): the first whose words hold the snippet's longest
/// piece, else without a piece the first holding the marked `word`; `nil` when the message is not loaded.
func findBlock(_ items: [TranscriptItem], word: String, snippet: String) -> String? {
    let piece: String = snippetPiece(snippet)
    if !piece.isEmpty { return findMatches(items, words: piece).first }
    return findMatches(items, words: word).first
}

/// The blocks a file find opens at in the chat's `items`, in order (pure): the owner message that carries its
/// `attachmentId`, then its run's answer and that run's owner message.
func fileFindAnchors(runId: String, attachmentId: String?, items: [TranscriptItem]) -> [String] {
    var anchors: [String] = []
    if let attachmentId {
        for case .owner(let id, _, _, let files) in items where files.contains(where: { $0.id == attachmentId }) {
            anchors.append(id)
        }
    }
    anchors += ["r:\(runId)", "u:\(runId)"]
    return anchors
}

/// The chat a bot's screen shows (pure): the one chosen in its profile or begun in it, else the route's, else the one
/// it showed first and holds, the first of them not deleted; the chat the bot opens on (`opens`: its main chat, item
/// 2609) only when it holds none (item 1923: the open chat changes only by the owner's hand, never because a newer chat
/// of the bot came). After Start fresh (`fresh`) only the chat begun since: the empty chat until its first message.
func botChatThread(chosen: String?, route: String?, held: String?, opens: String?, fresh: Bool, deleted: (String) -> Bool) -> String? {
    if fresh { return chosen.flatMap { deleted($0) ? nil : $0 } }
    return [chosen, route, held].compactMap { $0 }.first { !deleted($0) } ?? opens
}

/// Whose header a chat pushed from outside the home opens under (pure, item 3647): the owner the entry already
/// knows (the agent's page, a team's bots, a schedule's run) while that bot or team still stands, else the team
/// that leads the chat, else the bot whose chats hold it, else Dot, whose a deleted bot's chats are. A known
/// owner that is gone is never kept: its screen would say the bot is gone over a chat that still opens.
func routedOwner(
    thread: String, known: String?, bots: Set<String>, groups: Set<String>,
    botOf: (String) -> String?, groupOf: (String) -> String?
) -> String {
    if let known, bots.contains(known) || groups.contains(known) { return known }
    return groupOf(thread) ?? botOf(thread) ?? dotAgentId
}

/// A chat pushed over another page (Agents, Activity, a team's bots, a schedule's history, the new chat's day
/// strip; item 3647): the bot's own screen, header and menu, not a bare chat. `back` clears the push, which is
/// also where deleting the bot from its menu lands. It is not the chat a cold launch comes back to (item 3444): that is
/// Home's, and only Home forgets it as the owner leaves.
struct PushedBotChat: View {
    let route: BotRoute
    let back: () -> Void

    var body: some View {
        BotChatScreen(route: route, back: back, noteShown: { _, _ in }, newChatRequest: NewChatRequest(bot: "", count: 0))
    }
}

/// A bot's chat with its header, its profile pushed from the pill, and the menu's sheets and confirmations.
struct BotChatScreen: View {
    let route: BotRoute
    let back: () -> Void
    let noteShown: (_ owner: String, _ thread: String?) -> Void
    let newChatRequest: NewChatRequest
    @Environment(AppModel.self) private var model: AppModel
    @State private var presentation = LastChatPresentation()

    private var confirmedOwner: String? {
        guard presentation.owner == nil, let thread = route.cachedRestoreThread else { return nil }
        return model.lastChatOwner(savedBot: route.bot, thread: thread)
    }

    var body: some View {
        BotChatContent(route: presentation.route(for: route), back: back, noteShown: noteShown, newChatRequest: newChatRequest)
            .onChange(of: confirmedOwner, initial: true) { _, owner in presentation.confirm(owner) }
    }
}

private struct BotChatContent: View {
    let route: BotRoute
    let back: () -> Void
    /// Told the bot or team and the chat on screen, `nil` for the empty chat, each time it changes.
    let noteShown: (_ owner: String, _ thread: String?) -> Void
    /// An empty new chat was asked for, counted (items 3556 and 3573).
    let newChatRequest: NewChatRequest
    @Environment(AppModel.self) private var model: AppModel
    @State private var showsProfile: Bool = false
    /// A new chat with the bot, pushed above its chat: ⇧⌘O's and the write picker's empty chat (items 3556 and 3573), and the menu's New
    /// chat on a Mac from before Start fresh (issue 1861). Its composer takes the focus when ⇧⌘O pushed it.
    @State private var composing: Bool = false
    @State private var composingFocuses: Bool = false
    @State private var renaming: Bool = false
    @State private var newName: String = ""
    @State private var deleting: Bot?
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

    private var bot: Bot? { route.cachedRestoreThread == nil ? model.bots.first { $0.id == route.bot } : nil }

    /// The group chat the route is of (item 2277): the team it names, or the team that leads the chat it names (a chat
    /// found by the search, a notified run), whatever bot the route carries.
    private var group: GroupChat? { model.groups.first { $0.id == route.bot } ?? route.thread.flatMap { model.group(of: $0) } }

    var body: some View {
        let bot = self.bot
        Group {
            if route.cachedRestoreThread == nil, let group {
                GroupChatScreen(group: group, route: route, back: back, noteShown: noteShown)
            } else if bot != nil || route.cachedRestoreThread != nil {
                content(bot)
                    .environment(\.botChat, bot.map(header))
                    // A destination takes the environment of the stack, not of the view that declares it: the header goes in by hand.
                    .navigationDestination(isPresented: $showsProfile) {
                        if let bot { BotProfile(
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
                    }
                    // The empty chat pushed (⇧⌘O, item 3556; an old Mac's New chat, issue 1861), whose first message
                    // starts the chat it shows in place; back is the chat beneath.
                    .navigationDestination(isPresented: $composing) {
                        if let bot { PushedNewChat(botId: bot.id, header: header(bot), focusesComposer: composingFocuses) }
                    }
                    // The chat shown first is held from the moment the screen appears, before its chat's own screen does
                    // (item 1923's review: a newer chat landing in between must not be the one held).
                    .onAppear { if chosen == nil, route.thread == nil, held == nil { held = bot?.opens?.summary.id } }
                    .onChange(of: bot.map { BotRoute(bot: $0.id, thread: shownThread($0), find: nil) }, initial: true) { _, shown in
                        if let shown { noteShown(shown.bot, shown.thread) }
                    }
                    // A new chat opened under its outbox key becomes the real chat, in place, once the daemon names it.
                    .onChange(of: chosen.flatMap { model.startedChats[$0] }) { _, thread in if let thread { chosen = thread } }
                    .sheet(item: $sharing) { file in ShareSheet(items: [file.url]).presentationDetents([.medium, .large]) }
                    .alert(String(localized: "Rename", comment: "Context menu of a chat"), isPresented: $renaming) {
                        TextField(String(localized: "Name", comment: "Rename alert: the field of the chat's new name"), text: $newName)
                        Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), role: .cancel) {}
                        Button(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits")) { if let bot { rename(bot) } }
                    }
                    .sheet(item: $deleting) { selected in
                        BotDeletionSheet(record: selected.record, deleted: back)
                    }
                    .safeAreaInset(edge: .top) {
                        if let problem {
                            FailureBanner(failure: problem, retry: nil)
                                .padding(.horizontal, Space.gutter)
                        }
                    }
            } else if let failure = model.agentsProblem {
                // The list could not be read (a bot made a moment ago is not in the stale one): not a deleted bot.
                VStack {
                    FailureBanner(failure: failure, retry: { Task { await model.loadAgents() } })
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
        .onChange(of: newChatRequest) { _, request in
            // ⇧⌘O and the write picker (items 3556 and 3573): the bot's empty new chat pushed above its chat, its
            // composer focused. Nothing is asked of the Mac and no main chat moves; sending there starts the chat.
            // A profile pushed above goes first.
            guard route.bot == request.bot, group == nil else { return }
            if showsProfile {
                showsProfile = false
                Task {
                    try? await Task.sleep(for: .milliseconds(400))
                    composingFocuses = true
                    composing = true
                }
            } else {
                composingFocuses = true
                composing = true
            }
        }
    }

    @ViewBuilder private func content(_ bot: Bot?) -> some View {
        let shown: String? = bot.flatMap(shownThread) ?? route.cachedRestoreThread
        if let thread = shown {
            // A chat this phone started keeps the screen's identity from its first send to the daemon's name for it (item
            // 2025): the key, then the thread that key was named; nothing is pushed or drawn anew at the swap.
            ChatScreen(
                thread: thread, initialPanel: nil, editsFirstQueued: false, find: thread == route.thread ? route.find : nil,
                arrivesAt: thread == route.thread ? route.task : nil)
                .id(model.startedChats.first { $0.value == thread }?.key ?? thread)
                // The bot's chats, behind Chats in the header's menu (items 2722 and 4163); a row shows its chat in place.
                .environment(
                    \.chatSwitch,
                    bot.map { owner in
                        ChatSwitch(open: thread, scope: .botChats(bot: owner.id, agent: owner.isDot ? nil : owner.id), select: { chosen = $0 })
                    })
                .onAppear { if chosen == nil, route.thread == nil, held != thread { held = thread } }
        } else if let bot {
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
            back: { back() }, openProfile: { showsProfile = true }, menu: { perform($0, bot: bot) }, freshOffer: freshOffer(bot),
            switching: ChatSwitch(
                open: shownThread(bot) ?? "", scope: .botChats(bot: bot.id, agent: bot.isDot ? nil : bot.id),
                select: { thread in
                    chosen = thread
                    fresh = false
                }))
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
        case .newChat:
            composingFocuses = false
            composing = true
        case .startFresh:
            Task {
                problem = await model.startFresh(bot.id)
                if problem == nil { startedFresh() }
            }
        case .delete: deleting = bot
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
}

/// The header of a bot's chat: the pill and "⋯" beside the system's back button. The pill is always the bot's face and name: how the link stands
/// is told over the composer, and only a lasting problem (the owner's report of 2026-11-27). Under the name one line says what the
/// bot is at, else what it is for (`headerLine`, item 3802), and the call stands beside "⋯", as in a messenger. `find`
/// and `panels` are the chat's own (none on a bot with no chat). A group chat's pill is its team's faces and name, and opens its bots and chats
/// (item 2277).
struct BotHeader: ToolbarContent {
    let chat: BotChat
    /// The chat has a run at work: the face in the pill lives (`LivingBotFace`).
    let alive: Bool
    let find: (() -> Void)?
    let panels: HeaderPanels?
    /// Call <name> (item 2744): starts Talk on the call screen; `nil` where the chat cannot be talked in yet.
    let call: (() -> Void)?
    /// **Send to the chat** (item 2759): a task's newest result goes to the chat it is a task of; `nil` for a chat
    /// that is no task of another.
    let sendResult: (() -> Void)?
    /// Dot in the middle of the header (item 3009) in place of the pill, in a chat with Dot with its mascot shown; `nil`
    /// elsewhere.
    let mascot: MascotHead?
    /// What the pill's line says of the work; `nil` while none is at work.
    let atWork: MascotAtWork?
    /// **Stop the task** (item 3591): stops the whole task at work from the ⋯ menu, so a draft in the composer (which
    /// turned the composer's one button into Send) need not be deleted to reach Stop; `nil` with no task at work.
    var stopTask: (() -> Void)? = nil

    let pillPlacement: ChatPillPlacement

    private var nameHint: String {
        String(localized: "Opens the other chats and the profile", comment: "VoiceOver hint of the name in a bot's or group chat's header")
    }

    /// The bot's face and name in a pill, or a group chat's faces and name; a tap opens the owner's other chats.
    var pill: some View {
        HeaderPill(
            name: chat.team?.record.name ?? chat.record.name,
            line: headerLine(atWork: atWork, team: groupNames(chat.team), role: shownRole(chat.record)),
            hint: nameHint, chat: chat, open: chat.openProfile, placement: pillPlacement
        ) {
            if let team = chat.team {
                TeamFaces(members: team.members ?? [], size: 30, most: 2)
            } else {
                LivingBotFace(id: chat.record.id, look: chat.record.look, size: 32, alive: alive)
            }
        }
    }

    var body: some ToolbarContent {
        // No system platter behind the header's own controls (item 3504): the mascot (or pill) and the ⋯ menu
        // draw only what they draw themselves.
        if pillPlacement == .navigation {
            ToolbarItem(placement: .principal) {
                if let mascot {
                    ChatNameButton(chat: chat) { mascot }
                        .accessibilityLabel(chat.record.name)
                        .accessibilityHint(nameHint)
                        .accessibilityIdentifier("botChat.pill")
                } else {
                    pill
                }
            }
            .sharedBackgroundVisibility(.hidden)
        }
        ToolbarItem(placement: .topBarTrailing) {
            HeaderControls(
                call: call,
                callLabel: String(localized: "Call \(chat.team?.record.name ?? chat.record.name)", comment: "Bot chat menu: starts a spoken conversation on a call screen; the argument is the bot's or group chat's name"),
                marked: panels?.around.wearsDot ?? false
            ) {
                if let panels { AroundMenuLines(around: panels.around) }
                TaskMenuLines(stopTask: stopTask, sendResult: sendResult)
                if chat.team == nil {
                    Button(action: chat.openProfile) { AppMenuLabel(String(localized: "View profile", comment: "Bot chat menu: opens the bot's profile"), systemImage: "person.crop.circle") }
                } else {
                    Button(action: chat.openProfile) { AppMenuLabel(String(localized: "Bots and chats", comment: "Group chat: the toolbar button that shows the team's bots and its chats"), systemImage: "person.3") }
                }
                if !chat.isDot {
                    Button { chat.menu(.rename) } label: { AppMenuLabel(String(localized: "Rename", comment: "Context menu of a chat"), systemImage: "square.and.pencil") }
                }
                if let find { FindMenuLine(find: find) }
                if let panels { PanelMenuLines(panels: panels) }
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
            }
        }
        .sharedBackgroundVisibility(.hidden)
    }
}

/// The header of a chat that is no bot's own: a task's and a helper's (item 3909). It has a bot's header's parts in the
/// same places: a pill with the face of who works in it, the chat's title and one line, then the call and "⋯". The pill
/// opens This chat, as a bot's opens its profile.
struct TaskHeader: ToolbarContent {
    let title: String
    let line: String
    /// Whose face stands in the pill: the chat's bot, or Dot.
    let faceId: String
    let look: AgentLook?
    let alive: Bool
    let find: () -> Void
    let panels: HeaderPanels
    let call: (() -> Void)?
    let sendResult: (() -> Void)?
    let stopTask: (() -> Void)?

    let pillPlacement: ChatPillPlacement

    var pill: some View {
        HeaderPill(
            name: title, line: line,
            hint: String(localized: "Opens what this chat changed", comment: "VoiceOver hint of the pill in a task chat's header"),
            chat: nil, open: panels.openFiles, placement: pillPlacement
        ) {
            LivingBotFace(id: faceId, look: look, size: 32, alive: alive)
        }
    }

    var body: some ToolbarContent {
        if pillPlacement == .navigation {
            ToolbarItem(placement: .principal) { pill }
                .sharedBackgroundVisibility(.hidden)
        }
        ToolbarItem(placement: .topBarTrailing) {
            HeaderControls(
                call: call, callLabel: String(localized: "Call Dot", comment: "Chat menu: starts a spoken conversation with Dot on a call screen"),
                marked: panels.around.wearsDot
            ) {
                AroundMenuLines(around: panels.around)
                TaskMenuLines(stopTask: stopTask, sendResult: sendResult)
                FindMenuLine(find: find)
                PanelMenuLines(panels: panels)
            }
        }
        .sharedBackgroundVisibility(.hidden)
    }
}

/// The sheets of a chat its "⋯" menu opens, the same in every kind of chat.
struct HeaderPanels {
    /// How far the newest run's plan got; `nil` when it keeps none, and the menu then has no Plan line (item 3999).
    let plan: PlanProgress?
    /// How many of the chat's helpers work now, whichever run asked for them (item 4407).
    let helpersAtWork: Int
    let openPlan: () -> Void
    let openHelpers: () -> Void
    let openGallery: () -> Void
    let openFiles: () -> Void
    let around: AroundChat
}

/// What goes on around the chat, the first lines of its ⋯ menu (item 4163): it stood in a pill over the message box, which
/// the owner wants clear.
struct AroundChat {
    /// How many of the owner's other chats work, wait on them or are unread; `nil` with no other chat to go to.
    let chats: Int?
    /// Another chat or a listed sibling task waits on the owner or ended unseen.
    let wearsDot: Bool
    let queued: Int
    /// The chat's tasks that work, wait or ended unseen (item 2013), on a Mac that tells no rows of them.
    let tasks: Int
    let openChats: () -> Void
    let openQueue: () -> Void
    let openTasks: () -> Void
    /// The live picture of what the run drives (item 4039); `nil` while there is none.
    let watchLive: (() -> Void)?
}

enum ChatPillPlacement {
    case navigation, belowBar

    static func ordinary(at size: DynamicTypeSize) -> Self {
        size.isAccessibilitySize ? .belowBar : .navigation
    }
}

/// Place only the pill below the native controls; the scroll edge and the live mini-player keep their own space.
struct ChatHeaderBar<Pill: View>: ViewModifier {
    let placement: ChatPillPlacement
    @ViewBuilder let pill: () -> Pill

    func body(content: Content) -> some View {
        content
            .toolbar(removing: placement == .belowBar ? .title : nil)
            .safeAreaBar(edge: .top, spacing: 0) {
                if placement == .belowBar { pill().padding(.horizontal, Space.gutter) }
            }
    }
}

/// A bot or team before its first open chat, including while its team is loading or could not be read.
struct EmptyBotHeader: ViewModifier {
    let chat: BotChat?
    let mascot: MascotHead?
    @Environment(\.dynamicTypeSize) private var size

    func body(content: Content) -> some View {
        let placement: ChatPillPlacement = chat != nil && mascot == nil ? .ordinary(at: size) : .navigation
        let header = chat.map {
            BotHeader(chat: $0, alive: false, find: nil, panels: nil, call: nil, sendResult: nil,
                      mascot: mascot, atWork: nil, pillPlacement: placement)
        }
        content
            .toolbar { if let header { header } }
            .modifier(ChatHeaderBar(placement: placement) { if let header { header.pill } })
    }
}

/// A face, a name and one line under it on glass: the middle of every chat's header but Dot's own with its mascot.
private struct HeaderPill<Face: View>: View {
    let name: String
    let line: String?
    let hint: String
    /// The bot's chat whose other chats a tap offers (item 4374); `nil` where a tap does `open` itself.
    let chat: BotChat?
    let open: () -> Void
    let placement: ChatPillPlacement
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.textFace) private var textFace: TextFace
    @ViewBuilder let face: () -> Face

    var body: some View {
        Group {
            if let chat {
                ChatNameButton(chat: chat) { glass(offers: chat.offersSwitch(chat.switchRows(in: model))) }
            } else {
                Button(action: open) { glass(offers: false) }.buttonStyle(.plain)
            }
        }
        .accessibilityLabel(name)
        .accessibilityValue(line ?? "")
        .accessibilityHint(hint)
        .accessibilityIdentifier("botChat.pill")
    }

    private func glass(offers: Bool) -> some View {
        HStack(spacing: Space.xs) {
            face()
            VStack(alignment: .leading, spacing: 0) {
                Text(name)
                    .font(.system(.subheadline, design: textFace.design, weight: .semibold))
                    .foregroundStyle(Tone.text).lineLimit(placement == .navigation ? 1 : 2)
                if let line {
                    Text(line)
                        .font(.system(.caption2, design: textFace.design))
                        .foregroundStyle(Tone.secondary).lineLimit(placement == .navigation ? 1 : 2)
                }
            }
            if offers { NameChevron() }
        }
        .padding(.leading, Space.xs)
        .padding(.trailing, Space.m)
        .padding(.vertical, placement == .belowBar ? Space.xs : 0)
        .frame(minHeight: Metric.hit)
        .interactiveGlass(in: Capsule())
    }
}

/// The small arrow after a name that offers other chats (item 4374).
struct NameChevron: View {
    var body: some View {
        Image(pen: "chevron.down").font(.system(.caption2, weight: .bold)).foregroundStyle(Tone.secondary).accessibilityHidden(true)
    }
}

/// The call and "⋯" on one piece of glass, at the end of every chat's header.
private struct HeaderControls<Lines: View>: View {
    let call: (() -> Void)?
    let callLabel: String
    /// Something in the menu asks for the owner (`AroundChat.wearsDot`).
    let marked: Bool
    @ViewBuilder let lines: () -> Lines

    var body: some View {
        HStack(spacing: 0) {
            if let call {
                Button(action: call) { glyph("phone") }
                    .buttonStyle(.plain)
                    .accessibilityLabel(callLabel)
                    .accessibilityIdentifier("botChat.call")
            }
            Menu(content: lines) {
                glyph("ellipsis").overlay(alignment: .topTrailing) {
                    // Clear of the three dots, whose fourth it looked like.
                    if marked {
                        Circle().fill(Tone.action).frame(width: 8, height: 8).padding(.top, Space.xs).padding(.trailing, Space.xxs)
                    }
                }
            }
                .buttonStyle(.plain)
                .accessibilityLabel(String(localized: "More", comment: "VoiceOver: the ⋯ menu of a bot's chat"))
                .accessibilityValue(marked ? String(localized: "Something in it waits for you or is unread", comment: "VoiceOver: the dot on a chat's ⋯ menu") : "")
                .accessibilityIdentifier("botChat.menu")
        }
        .interactiveGlass(in: Capsule())
    }

    private func glyph(_ name: String) -> some View {
        Image(pen: name)
            .foregroundStyle(Tone.text)
            .frame(width: Metric.hit, height: Metric.hit)
            .contentShape(Rectangle())
    }
}

/// The first lines of a chat's "⋯" menu: what can be done with the task at work.
private struct TaskMenuLines: View {
    let stopTask: (() -> Void)?
    let sendResult: (() -> Void)?

    var body: some View {
        if let stopTask {
            Button(action: stopTask) { AppMenuLabel(String(localized: "Stop the task", comment: "Chat menu: stops the whole task at work, keeping the draft in the composer"), systemImage: "stop.fill") }
                .accessibilityHint(String(localized: "Stops the whole task", comment: "VoiceOver hint of Stop: stops the whole task (ask dock and composer)"))
                .accessibilityIdentifier("chat.stopTask")
            Divider()
        }
        if let sendResult {
            Button(action: sendResult) { AppMenuLabel(String(localized: "Send to the chat", comment: "Chat menu of a task: sends the task's result to the chat it is a task of"), systemImage: "arrowshape.turn.up.left") }
                .accessibilityIdentifier("chat.sendResult")
        }
    }
}

private struct FindMenuLine: View {
    let find: () -> Void

    var body: some View {
        Button(action: find) { AppMenuLabel(String(localized: "Find in chat", comment: "Bot chat menu: searches the open chat"), systemImage: "magnifyingglass") }
    }
}

/// The first lines of the ⋯ menu: the other chats, the live picture, what waits in the queue and, from an older Mac, the
/// tasks (item 4163). A line stands only while it leads somewhere.
private struct AroundMenuLines: View {
    let around: AroundChat

    var body: some View {
        if let chats = around.chats {
            let title: String = String(localized: "Chats", comment: "Title of the chat list")
            let detail: String? = chats > 0
                ? String(localized: "\(chats) at work or unread", comment: "Chat menu, under Chats: how many of the other chats work, wait on the owner or are unread") : nil
            line(title, detail: detail, systemImage: "bubble.left.and.bubble.right", identifier: "chat.chats", action: around.openChats)
        }
        if let watchLive = around.watchLive {
            line(
                String(localized: "Watch live", comment: "Chat menu: opens the live picture of what the run does"), detail: nil,
                systemImage: "display", identifier: "chat.watchLive", action: watchLive)
        }
        if around.queued > 0 {
            line(
                String(localized: "Queued", comment: "Title of the queue sheet"), detail: around.queued.formatted(), systemImage: "list.number",
                identifier: "chat.queue", action: around.openQueue)
        }
        if around.tasks > 0 {
            line(
                String(localized: "This chat's tasks", comment: "Title of the sheet of a chat's tasks"), detail: around.tasks.formatted(),
                systemImage: "square.stack", identifier: "chat.tasks", action: around.openTasks)
        }
        if around.chats != nil || around.watchLive != nil || around.queued > 0 || around.tasks > 0 { Divider() }
    }

    private func line(_ title: String, detail: String?, systemImage: String, identifier: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            if let detail { AppMenuDetailLabel(title, detail: detail, systemImage: systemImage) } else { AppMenuLabel(title, systemImage: systemImage) }
        }
        .accessibilityLabel(detail.map { menuLineWords(title, detail: $0) } ?? title)
        .accessibilityIdentifier(identifier)
    }
}

private struct PanelMenuLines: View {
    let panels: HeaderPanels

    var body: some View {
        if let plan = panels.plan {
            let title: String = String(localized: "Plan", comment: "Inspector section: the run's plan")
            Button(action: panels.openPlan) {
                AppMenuDetailLabel(title, detail: plan.detail, systemImage: "checklist")
            }
            .accessibilityLabel(menuLineWords(title, detail: plan.detail))
            .accessibilityIdentifier("chat.plan")
        }
        let title: String = String(localized: "Helpers", comment: "Chat header quick panel: the chat's helpers")
        let working: String? = panels.helpersAtWork == 0
            ? nil : String(localized: "\(panels.helpersAtWork) working", comment: "Chat menu, under Helpers: how many of the chat's helpers work now; the argument is how many")
        Button(action: panels.openHelpers) {
            if let working {
                AppMenuDetailLabel(title, detail: working, systemImage: "person.2")
            } else {
                AppMenuLabel(title, systemImage: "person.2")
            }
        }
        .accessibilityLabel(working.map { menuLineWords(title, detail: $0) } ?? title)
        .accessibilityIdentifier("chat.helpers")
        Button(action: panels.openGallery) { AppMenuLabel(String(localized: "Gallery", comment: "Chat menu and sheet: photos and files from this chat"), systemImage: "photo.on.rectangle") }
        Button(action: panels.openFiles) { AppMenuLabel(String(localized: "Changes and files", comment: "Chat header quick panel: what the run changed"), systemImage: "folder") }
            .accessibilityIdentifier("chat.files")
    }
}

/// The line under a name in a chat's header (pure, item 3802): what is at work, unless the chat below says it better
/// (`MascotAtWork.showsWords`), else a group chat's bots, else the bot's role; `nil` for a bot with none, and for a
/// group whose bots the Mac did not send (an empty `team`), never the role of the bot that leads it.
func headerLine(atWork: MascotAtWork?, team: [String]?, role: String) -> String? {
    if let atWork, atWork.showsWords { return atWork.words }
    let line: String = team?.formatted(.list(type: .and)) ?? role
    return line.isEmpty ? nil : line
}

/// The names of a group chat's bots; none when the Mac did not send them, `nil` for a chat that is no group's.
func groupNames(_ team: TeamSummary?) -> [String]? {
    team.map { $0.members?.map(\.name) ?? [] }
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
    // Another agent's row by what it says folded and by its words (item 4342).
    case .peerNote(_, let note): peerNoteHead(note).localizedStandardContains(wanted) || note.words.localizedStandardContains(wanted)
    // Dot's first words (item 2018) are found as the row says them.
    case .firstWords(_, let text): firstWordsText(text).localizedStandardContains(wanted)
    // A task's line is found by the title it shows (item 4046).
    case .task(_, let line): line.title?.localizedStandardContains(wanted) == true
    case .work(let fold): fold.items.contains { holds($0, wanted) }
    case .runLine(let line): line.items.contains { holds($0, wanted) }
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
    /// Whether the words take the keyboard as the bar appears: the bot menu's Find in chat does; a home search find
    /// does not, so the keyboard never covers the message it scrolled to and ringed (item 3577).
    let focusesWords: Bool
    @FocusState private var focused: Bool

    var body: some View {
        HStack(spacing: Space.xs) {
            HStack(spacing: Space.xs) {
                // The words, how many hold them and the cross share a narrow field: the glass leaves for them.
                if words.isEmpty { Image(pen: "magnifyingglass").foregroundStyle(Tone.secondary) }
                TextField(String(localized: "Find in chat", comment: "Bot chat menu: searches the open chat"), text: $words)
                    .textRole(.body)
                    .focused($focused)
                    .submitLabel(.search)
                    .onSubmit { step(1) }
                    .accessibilityIdentifier("find.words")
                if !words.isEmpty {
                    Text(count == 0 ? String(localized: "None", comment: "Find in chat: no block holds the words") : String(localized: "\(index + 1) of \(count)", comment: "Find in chat: which find is shown of how many"))
                        .textRole(.label).foregroundStyle(Tone.secondary).tabularNumbers()
                    Button {
                        words = ""
                        focused = true
                    } label: {
                        Image(pen: "xmark.circle.fill").foregroundStyle(Tone.tertiary).frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle())
                    }
                    .accessibilityLabel(String(localized: "Clear the search", comment: "VoiceOver: empties the model search"))
                    .accessibilityIdentifier("find.clear")
                }
            }
            .padding(.leading, Space.m)
            .padding(.trailing, words.isEmpty ? Space.m : 0)
            .frame(minHeight: Metric.hit)
            .interactiveGlass(in: Capsule())
            HStack(spacing: 0) {
                Button { step(-1) } label: { AppLabel(String(localized: "Previous", comment: "Find in chat: the find before"), systemImage: "chevron.up", textStyle: .footnote).frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle()) }
                    .labelStyle(.iconOnly).disabled(count == 0)
                Button { step(1) } label: { AppLabel(String(localized: "Next", comment: "Find in chat: the find after"), systemImage: "chevron.down", textStyle: .footnote).frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle()) }
                    .labelStyle(.iconOnly).disabled(count == 0)
                Button(action: close) { Text(String(localized: "Done", comment: "Find in chat: closes the bar")).fontWeight(.medium).frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle()) }
            }
        }
        .foregroundStyle(Tone.text)
        .padding(.horizontal, Space.gutter)
        .padding(.vertical, Space.xs)
        .onAppear { focused = focusesWords }
    }
}
