import DotEngine
import DotLook
import SwiftUI

// One profile for a bot and a group chat (item 2289). A bot's profile and a team's page had grown apart: the bot's held
// its work, its routines, its model, its activity and its notifications, the team's a title, its bots and its chats (the
// owner's report of 2026-12-01: "why are they different, why have we no standard?"). `ProfileLayout` holds the order and
// the look of every section, so that the two screens cannot drift again:
//
//   header (face, name, one line, Edit) · Chats (Start fresh, Chats) · notices · Library + Computer · Configure · what is
//   only one of them's (an agent's settings, Dot's Mac) · Notifications
//
// `BotProfile` and `GroupProfile` fill it.

/// The height of a profile's face: a bot's, and the overlapping faces of a group chat's bots.
let profileFaceSize: CGFloat = 64

/// The statuses of a chat whose run is at work (queued, running or ending): a chat that only waits on the owner is not.
private let workingStatuses: Set<String> = ["queued", "running", "ending"]

/// Whether one of `chats` has a run at work.
func chatsAreWorking(_ chats: [ThreadSummary]) -> Bool {
    chats.contains { workingStatuses.contains($0.latestStatus) }
}

/// "2 on": how many of a profile's routines are switched on.
func routinesOnWords(_ schedules: [ScheduleView]) -> String {
    let on: Int = schedules.filter { $0.record.enabled }.count
    return String(localized: "\(on) on", comment: "Bot profile: how many of its routines are switched on")
}

/// The first row of a profile's Chats (items 2609 and 2650).
enum ProfileStart {
    /// A bot's or a group chat's Start fresh: its main chat left for an empty one; `nil` while it has none to leave.
    case startFresh((() -> Void)?)
}

/// The row of a bot's profile that opens a chat with it (item 3647), the first of its Chats; `busy` while the Mac is
/// asked for that chat.
struct ProfileChatRow {
    let title: String
    let busy: Bool
    let open: () -> Void
}

/// A profile's Gallery (item 3781): the photos and files of `thread`, the bot's main chat, else the one that moved
/// last, so it holds what that chat's menu shows. `open` opens the chat, for Show in chat.
struct ProfileGallery {
    let thread: String
    let open: (String) -> Void
}

/// A profile, section by section in the one order: its header, Chats (Start fresh and the chats list), its notices, Library and Computer, the Configure
/// section (`configureTitle`, its rows `configure`), the Notifications switch (the phone's own unread count, keyed by
/// `muteKey`, a bot's or a team's id) and `more`. Chats (`start`, the chats list) stand at the top, under the header (item 2730).
struct ProfileLayout<Face: View, Notices: View, Configure: View, ChatsList: View, More: View>: View {
    let name: String
    /// The one line under the name: a bot's role, a group chat's purpose or how many bots it has; `nil` for none.
    let line: String?
    /// Opens the edit page; `nil` where the profile is not edited here (Dot's).
    let edit: (() -> Void)?
    /// Its chats, the one that moved last first: Changes and files is the latest's, the Computer row follows their runs.
    let chats: [ThreadSummary]
    /// Opens one of `chats` in the chat screen (and closes the profile).
    let open: (String) -> Void
    let configureTitle: String
    let muteKey: String
    let notificationsFooter: String
    /// The first row of Chats: Start fresh.
    let start: ProfileStart
    var botStatus: BotProfileStatus? = nil
    /// The Gallery row (item 3781); `nil` (a group chat, a bot with no chat) draws none.
    var gallery: ProfileGallery? = nil
    /// Chat with the bot; `nil` (a group chat, a bot with nothing to open) draws none.
    var openChat: ProfileChatRow? = nil
    @ViewBuilder let face: () -> Face
    @ViewBuilder let notices: () -> Notices
    @ViewBuilder let configure: () -> Configure
    /// The one chats list of the bot or the group chat (`ChatListView`, item 2983): the same page as the sheet over the composer.
    @ViewBuilder let chatsList: () -> ChatsList
    @ViewBuilder let more: () -> More

    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @State private var library: String?
    @State private var showsLibrary: Bool = false
    /// A chat that is not one of `chats`, pushed for the Library's Show in chat.
    @State private var elsewhere: BotRoute?
    @State private var showsGallery: Bool = false

    var body: some View {
        header
        chatsSection
        notices()
        places
        GroupedSection(header: configureTitle, footer: nil) { configure() }
        more()
        GroupedSection(header: nil, footer: notificationsFooter) {
            ToggleRow(
                systemImage: nil, title: String(localized: "Notifications", comment: "Settings row"), description: nil,
                isOn: Binding(get: { !model.mutedBots.contains(muteKey) }, set: { _ in model.toggleMute(muteKey) }), footnote: nil)
            .accessibilityIdentifier("profile.notifications")
        }
    }

    // MARK: Sections

    private var header: some View {
        VStack(spacing: Space.s) {
            face().frame(height: profileFaceSize)
            Text(name).dotRole(.profileName).foregroundStyle(Tone.text).multilineTextAlignment(.center)
            if let line, !line.isEmpty {
                Text(line).textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
                    // A bot's purpose may be long: three lines of it, whole at the accessibility sizes.
                    .lineLimit(botStatus == nil || dynamicTypeSize.isAccessibilitySize ? nil : 3)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let botStatus { BotProfileStatusLabel(status: botStatus) }
            if let edit {
                Button(String(localized: "Edit", comment: "Bot profile: opens the bot's edit page"), action: edit)
                    .buttonStyle(SecondaryButtonStyle())
                    .padding(.top, Space.xs)
                    .accessibilityIdentifier("profile.edit")
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, Space.s)
    }

    /// What it made and what it does on the Mac.
    private var places: some View {
        GroupedSection(header: nil, footer: nil) {
            Button { showsLibrary = true } label: {
                ListRow(systemImage: "folder", title: String(localized: "Library", comment: "Bot chat menu: the files and pages this bot made"), description: nil, accessory: .chevron)
            }
            .buttonStyle(RowPressStyle())
            .accessibilityIdentifier("profile.library")
            .sheet(isPresented: $showsLibrary) {
                LibraryScreen(close: { showsLibrary = false }, show: showInChat)
            }
            .navigationDestination(item: $elsewhere) { route in PushedBotChat(route: route) { elsewhere = nil } }
            if let latest = chats.first {
                Button { library = latest.id } label: {
                    ListRow(systemImage: "doc.text.magnifyingglass", title: String(localized: "Changes and files", comment: "Chat header quick panel: what the run changed"), description: nil, accessory: .chevron)
                }
                .buttonStyle(RowPressStyle())
                .accessibilityIdentifier("profile.inspector")
                .sheet(item: Binding(get: { library.map(LibraryChat.init) }, set: { library = $0?.id })) { chat in
                    RunInspector(thread: chat.id, close: { library = nil })
                }
            }
            if let gallery {
                Button { showsGallery = true } label: {
                    ListRow(
                        systemImage: "photo.on.rectangle",
                        title: String(localized: "Gallery", comment: "Chat menu and sheet: photos and files from this chat"),
                        description: nil, accessory: .chevron)
                }
                .buttonStyle(RowPressStyle())
                .accessibilityIdentifier("profile.gallery")
                .sheet(isPresented: $showsGallery) {
                    ChatGallery(
                        thread: gallery.thread, close: { showsGallery = false },
                        show: { item in
                            showsGallery = false
                            model.galleryShow = GalleryShow(thread: gallery.thread, item: item)
                            gallery.open(gallery.thread)
                        })
                }
            }
            ComputerRow(chats: chats)
        }
    }

    /// The Library's Show in chat, as the Gallery's (item 3781). The Library holds every chat's files: one of this
    /// profile's chats opens as its rows do, any other is pushed under its own bot's header.
    private func showInChat(_ row: OwnerLibraryItem) {
        showsLibrary = false
        model.galleryShow = GalleryShow(thread: row.threadId, item: row.item)
        if chats.contains(where: { $0.id == row.threadId }) {
            open(row.threadId)
        } else {
            elsewhere = model.route(for: row.threadId, knownOwner: nil)
        }
    }

    /// Start fresh and Chats (items 2609, 2650, 2730 and 2983): the first section under the header. The main chat is the chat
    /// screen's, and the chats Start fresh moved aside are in the chats list, with every other chat. No recent chats are
    /// listed here (item 3505): the chats list holds them all.
    private var chatsSection: some View {
        GroupedSection(header: String(localized: "Chats", comment: "Title of the chat list"), footer: nil) {
            if let openChat {
                Button(action: openChat.open) {
                    ListRow(systemImage: "bubble.left", title: openChat.title, description: nil, accessory: .none)
                }
                .buttonStyle(RowPressStyle())
                .disabled(openChat.busy)
                .accessibilityIdentifier("profile.openChat")
            }
            switch start {
            case .startFresh(let action):
                // A bot and a group chat have one chat (items 2609 and 2650): Start fresh leaves it for an empty one,
                // there while it has one to leave.
                Button { action?() } label: {
                    ListRow(
                        systemImage: "plus.bubble",
                        title: String(localized: "Start fresh", comment: "Bot chat menu: leaves the bot's one chat for an empty one; the old chat stays in its chats"),
                        description: nil, accessory: .none)
                }
                .buttonStyle(RowPressStyle())
                .disabled(action == nil)
                .opacity(action == nil ? 0.45 : 1)
                .accessibilityIdentifier("profile.chatsStart")
            }
            if chats.isEmpty {
                ListRow(systemImage: nil, title: String(localized: "No chat yet", comment: "Home: a bot that has no chat"), description: nil, accessory: .none)
            } else {
                NavigationRow(
                    systemImage: "bubble.left.and.bubble.right", title: String(localized: "Chats", comment: "Title of the chat list"),
                    description: nil, detail: nil, destination: chatsList)
                .accessibilityIdentifier("profile.chats")
            }
        }
    }
}

/// A chat whose library is open.
private struct LibraryChat: Identifiable {
    let id: String
}

// MARK: Computer

/// The profile's Computer row (item 1963): "Working" while a run of one of its chats works, else "Idle". A tap opens what
/// it does on the Mac: the live picture of the run's browser or desktop with Take over, when one of the chats is following
/// a run that uses them, else the Mac's own screen. A group chat's runs are Dot's, leading its team, on the same Mac.
struct ComputerRow: View {
    let chats: [ThreadSummary]
    @Environment(AppModel.self) private var model: AppModel
    @State private var live: LiveCover?
    @State private var watching: Bool = false
    @State private var watchesMacNext: Bool = false

    var body: some View {
        Button(action: open) {
            ListRow(
                systemImage: "desktopcomputer", title: String(localized: "Computer", comment: "Bot profile: what the bot does on the Mac"), description: nil,
                accessory: .detailAndChevron(
                    chatsAreWorking(chats)
                        ? String(localized: "Working", comment: "Bot profile: the bot has a run at work")
                        : String(localized: "Idle", comment: "Bot profile: the bot has no run at work")))
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("profile.computer")
        .fullScreenCover(isPresented: $watching) { WatchMacScreen(close: { watching = false }) }
        .fullScreenCover(
            item: $live,
            onDismiss: {
                watching = watching || watchesMacNext
                watchesMacNext = false
            }
        ) { cover in
            LiveCoverScreen(
                cover: cover,
                showMac: {
                    watchesMacNext = true
                    live = nil
                },
                close: { live = nil })
        }
    }

    private func open() {
        for chat in chats {
            if let facts = liveRunFacts(model.chat(chat.id), chosen: nil) {
                live = LiveCover(thread: chat.id, follow: LiveFollow(run: facts.run, surface: facts.surface), facts: facts)
                return
            }
        }
        watching = true
    }
}
