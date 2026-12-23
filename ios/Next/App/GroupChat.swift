import DotEngine
import SwiftUI

// A group chat (a team's, items 610 and 2277): the chat screen under the team's own header, as a bot's chat is under the
// bot's. A chat a team leads stood among Dot's: it opened under Dot's face and name, Dot's row on the home said Working
// for it, and the team's own row said nothing (the owner's report of 2026-11-30). Dot still leads the team in it; the
// chat is the team's.

/// A team's bots' faces, overlapping, the first `most` of them: on the home's row and in a group chat's pill.
struct TeamFaces: View {
    let members: [TeamMember]
    let size: CGFloat
    let most: Int

    var body: some View {
        if members.isEmpty {
            Symbol(name: "person.3", context: .tool).foregroundStyle(Tone.secondary)
        } else {
            HStack(spacing: -size * 0.38) {
                ForEach(members.prefix(most), id: \.id) { member in BotFace(id: member.id, look: member.look, size: size) }
            }
        }
    }
}

/// A group chat with its header, its bots and chats pushed from the pill, and Start fresh in its menu. It opens on the
/// team's main chat (item 2650, as a bot's opens on its own, item 2609), and holds the chat it showed first as a bot's
/// screen does (item 1923); a team with no main chat (none yet, or after Start fresh) shows its empty chat in place, whose
/// first message starts the team's new main chat.
struct GroupChatScreen: View {
    let group: GroupChat
    let route: BotRoute
    let back: () -> Void
    /// Told the team and the chat on screen, `nil` for the empty chat, each time it changes.
    let noteShown: (_ owner: String, _ thread: String?) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var showsDetails: Bool = false
    /// Start fresh was pressed on this screen (item 2650): it shows the empty chat, then the chat its first message began.
    @State private var fresh: Bool = false
    @State private var problem: SettingsFailure?
    /// A chat chosen among the team's chats or begun here, in place of the route's.
    @State private var chosen: String?
    /// The chat the screen showed first when the route named none, held so that a newer chat of the team never takes
    /// its place by itself.
    @State private var held: String?
    /// Whether a Start fresh is on its way (item 4007): its offer stays on screen, and a second press does nothing.
    @State private var startingFresh: Bool = false

    var body: some View {
        content
            .environment(\.botChat, header)
            // A destination takes the environment of the stack, not of the view that declares it: the header goes in by hand.
            .navigationDestination(isPresented: $showsDetails) {
                TeamProfile(
                    id: group.id,
                    open: { thread in
                        chosen = thread
                        fresh = false
                        showsDetails = false
                    },
                    startedFresh: {
                        startedFresh()
                        showsDetails = false
                    }
                )
                .environment(\.botChat, header)
            }
            .onAppear { if chosen == nil, route.thread == nil, held == nil { held = group.opens?.summary.id } }
            .onChange(of: shownThread, initial: true) { _, thread in noteShown(group.id, thread) }
            // A new chat opened under its outbox key becomes the real chat, in place, once the daemon names it.
            .onChange(of: chosen.flatMap { model.startedChats[$0] }) { _, thread in if let thread { chosen = thread } }
            .safeAreaInset(edge: .top) {
                if let problem {
                    FailureBanner(failure: problem, retry: nil)
                        .padding(.horizontal, Space.gutter)
                }
            }
    }

    /// The chat the screen shows (`botChatThread`); `nil` for the team's empty chat.
    private var shownThread: String? {
        botChatThread(
            chosen: chosen, route: route.thread, held: held, opens: group.opens?.summary.id, fresh: fresh,
            deleted: { model.goneChats.contains($0) || model.chat($0)?.freshness == .deleted })
    }

    @ViewBuilder private var content: some View {
        if let thread = shownThread {
            ChatScreen(
                thread: thread, initialPanel: nil, editsFirstQueued: false, find: thread == route.thread ? route.find : nil,
                arrivesFromHome: route.arrivesFromHome && thread == route.thread)
                .id(model.startedChats.first { $0.value == thread }?.key ?? thread)
                // The team's chats, behind the Chats button of the composer, as a bot's are (item 2722).
                .environment(
                    \.chatSwitch,
                    ChatSwitch(
                        open: thread, scope: .groupChats(team: group.id),
                        select: { chosen = $0 }))
                .onAppear { if chosen == nil, route.thread == nil, held != thread { held = thread } }
        } else {
            TeamNewChat(id: group.id, opened: { chosen = $0 })
        }
    }

    /// What the chat shows of the team and what its header's menu does: Dot leads the team, so the words of the chat
    /// are Dot's; the pill is the team's.
    private var header: BotChat {
        BotChat(
            record: model.bots.first?.record ?? AppModel.fallbackDot, team: group.team,
            back: { back() }, openProfile: { showsDetails = true },
            // A team is renamed in its profile's Edit (item 2289), and shared and removed on the Mac: the menu shows none
            // of those. Start fresh leaves its main chat (item 2650); New chat begins one on a Mac from before it (issue
            // 1861).
            menu: { action in
                switch action {
                case .startFresh: startFresh()
                case .newChat: startedFresh()
                default: break
                }
            },
            freshOffer: freshOffer)
    }

    /// What the ⋯ menu offers while a chat is open: Start fresh where the Mac has it, the phone's own New chat on a Mac
    /// from before item 2650 (issue 1861: it has no Start fresh route).
    private var freshOffer: BotFresh? {
        guard shownThread != nil else { return nil }
        return group.main.canStartFresh ? .startFresh : .newChat
    }

    private func startFresh() {
        guard !startingFresh else { return }
        startingFresh = true
        Task {
            defer { startingFresh = false }
            problem = await model.startFreshTeam(group.id)
            if problem == nil { startedFresh() }
        }
    }

    /// The team's main chat was left, or the menu's New chat was pressed (issue 1861): the screen shows the empty chat,
    /// whose first message begins the team's next chat; nothing is asked of the Mac first.
    private func startedFresh() {
        fresh = true
        chosen = nil
        held = nil
    }
}

/// A team's empty chat (item 2225), the team read from the Mac first: its bots' faces over the composer, which takes
/// photos and files and carries the model chip and the chat's settings; the first message starts the chat with the team.
struct TeamNewChat: View {
    let id: String
    /// The chat was kept in the outbox under this key.
    let opened: (String) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.botChat) private var botChat: BotChat?
    @State private var state: Loadable<TeamDetail> = .loading
    @State private var reads = PageReads()

    var body: some View {
        Group {
            if case .loaded(let team) = state {
                BotNewChat(botId: dotAgentId, team: team, opened: opened)
            } else {
                SettingsScroll(title: botChat?.team?.record.name ?? String(localized: "Group chat", comment: "Group chat: the title before its team is read")) {
                    LoadedPage(state: state, retry: { Task { await load() } }) { _ in EmptyView() }
                }
                .toolbar { if let botChat { BotHeader(chat: botChat, alive: false, find: nil, panels: nil, call: nil, sendResult: nil, mascot: nil, atWork: nil) } }
                .toolbarBackground(.hidden, for: .navigationBar)
            }
        }
        .task { await load() }
    }

    private func load() async {
        guard let fresh: Loadable<TeamDetail> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.team(id) }
        }) else { return }
        state = fresh
    }
}

/// A group chat's profile (`GroupProfile`), the team read from the Mac, pushed from its group chat's pill or from Settings ›
/// Agents; a chat of it opens in the screen beneath (`open`), and its Start fresh (item 2650) is told to that screen
/// (`startedFresh`). Read again when a run starts or ends, as its chats' states and its Computer row follow them.
struct TeamProfile: View {
    let id: String
    let open: (String) -> Void
    let startedFresh: () -> Void
    var clearPushes: Bool = true
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<TeamDetail> = .loading
    @State private var reads = PageReads()

    var body: some View {
        Group {
            if case .loaded(let team) = state {
                GroupProfile(team: team, open: open, startedFresh: startedFresh, reload: { await load() })
            } else {
                SettingsScroll(title: String(localized: "Group chat", comment: "Group chat: the title before its team is read")) {
                    LoadedPage(state: state, retry: { Task { await load() } }) { _ in EmptyView() }
                }
            }
        }
        .pushedPageChrome(clearPushes)
        .task(id: model.heard) { await load() }
    }

    private func load() async {
        // Only the newest ask lands (item 3995): the wake read, a pull and a retry can overlap, and a pull's or a
        // retry's task is never cancelled, so an older answer must not land over a newer one. A cancelled wake
        // read still ends quietly: its failure as "unreachable" is no news, and the newer read follows.
        guard let fresh: Loadable<TeamDetail> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.team(id) }
        }) else { return }
        state = fresh
    }
}
