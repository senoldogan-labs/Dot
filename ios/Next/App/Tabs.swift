import DotEngine
import SwiftUI
import UIKit

/// The iPad decision (review S9, PLAN §27): compact width is a stack (the home → a pushed bot's chat) and regular width a
/// split view (the home as the sidebar, the chat as the detail). The selection is one value, so collapsing to compact
/// keeps the open chat pushed.
struct AdaptiveSplit<Item: Hashable, Sidebar: View, Detail: View, Placeholder: View>: View {
    @Binding var selection: Item?
    @ViewBuilder let sidebar: () -> Sidebar
    @ViewBuilder let detail: (Item) -> Detail
    @ViewBuilder let placeholder: () -> Placeholder
    @Environment(\.horizontalSizeClass) private var sizeClass: UserInterfaceSizeClass?

    var body: some View {
        if sizeClass == .regular {
            NavigationSplitView {
                sidebar()
            } detail: {
                NavigationStack {
                    if let selection { detail(selection) } else { placeholder() }
                }
            }
            .navigationSplitViewStyle(.balanced)
        } else {
            NavigationStack {
                sidebar()
                    .navigationDestination(item: $selection) { item in detail(item) }
            }
        }
    }
}

/// The phone's three roots (item 3615, slice 1): Chats, Today and Settings, under one floating glass bar.
/// There is no Bots root: bots stand in Chats as they did on Home.
enum HomeTab: String, CaseIterable, Hashable, Sendable {
    case chats
    case today
    case settings

    var title: String {
        switch self {
        case .chats: String(localized: "Chats", comment: "Home: the Chats root of the floating bar (item 3615)")
        case .today: String(localized: "Today", comment: "Home: the Today root of the floating bar (item 3615)")
        case .settings: String(localized: "Settings", comment: "Title of the settings tab")
        }
    }

    var systemImage: String {
        switch self {
        case .chats: "bubble.left.and.bubble.right"
        case .today: "sun.max"
        case .settings: "gearshape"
        }
    }
}

/// The root standing behind a chat a notification, a push or a link opened (item 3615): Chats, from whichever
/// root the owner was on — a notification read on Settings lands on the chat, and going back lands on Chats.
func homeTabAfterChatOpens(_ tab: HomeTab) -> HomeTab { .chats }

/// The start the Settings root stands on after a switch of roots (item 3615): leaving Settings forgets a page a
/// first step or a shortcut named, so the bar's Settings tab opens on Settings' own page next time, as each
/// opening of the old sheet did.
func settingsStartAfterSwitch(from old: HomeTab, to new: HomeTab, start: SettingsStart) -> SettingsStart {
    old == .settings && new != .settings
        ? SettingsStart(path: [], query: "", editsFirstSchedule: false, connectApps: .closed)
        : start
}

/// Whether the floating bar stands (item 3615): never over a pushed chat, never while the keyboard is up.
/// The bar is a bottom safe-area inset of the root, so the home indicator is respected where it does stand.
func homeTabBarShows(chatPushed: Bool, keyboardUp: Bool) -> Bool { !chatPushed && !keyboardUp }

/// The floating glass bar of the three roots (item 3615): the chosen root on a darker rounded pill, each
/// root a 44 pt target with its name as the VoiceOver label and the selected trait on the chosen one. The
/// round write button stands beside it, handed in by the shell that owns writing.
struct HomeTabBar<Compose: View>: View {
    @Binding var tab: HomeTab
    @ViewBuilder let compose: () -> Compose

    var body: some View {
        HStack(spacing: Space.s) {
            HStack(spacing: Space.xxs) {
                ForEach(HomeTab.allCases, id: \.self) { root in
                    Button { tab = root } label: {
                        VStack(spacing: 2) {
                            Image(systemName: root.systemImage).font(.system(.body, weight: .medium))
                            Text(root.title).textRole(.footnote).fontWeight(tab == root ? .semibold : .regular).lineLimit(1)
                        }
                        .foregroundStyle(tab == root ? Tone.text : Tone.secondary)
                        .frame(maxWidth: .infinity, minHeight: Metric.hit)
                        .background(tab == root ? Tone.nested : Color.clear, in: Capsule())
                        .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(root.title)
                    .accessibilityAddTraits(tab == root ? [.isSelected] : [])
                    .accessibilityIdentifier("home.tab.\(root.rawValue)")
                }
            }
            .padding(Space.xxs)
            .interactiveGlass(in: Capsule())
            compose()
        }
        .floatingControlGroup(spacing: Space.s)
        .padding(.horizontal, Space.gutter)
        .padding(.bottom, Space.xs)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("home.tabBar")
    }
}

/// A quick panel of a chat (plan §18): the glass capsule of the header and the floating capsule open these sheets.
enum ChatPanel: String, Identifiable, Sendable {
    case agents
    case files
    case screen
    case gallery
    /// The queue's sheet (owner's reference shots).
    case queue
    /// The run inspector.
    case inspector
    /// The model of this chat (`/model`).
    case model
    /// The plan of the chat's newest run (item 1880).
    case plan
    /// The chat's tasks (item 2013).
    case tasks
    /// The bot's chats (item 2722).
    case chats

    var id: String { rawValue }
}
