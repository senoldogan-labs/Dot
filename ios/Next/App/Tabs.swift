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

/// The phone's two roots (item 3615; item 4131): Chats and Settings, under one floating glass bar. The bar's middle
/// place is no root: it opens the Mac's screen over the root that stands. There is no Bots root: bots stand in Chats.
enum HomeTab: String, CaseIterable, Hashable, Sendable {
    case chats
    case settings

    var title: String {
        switch self {
        case .chats: String(localized: "Chats", comment: "Home: the Chats root of the floating bar (item 3615)")
        case .settings: String(localized: "Settings", comment: "Title of the settings tab")
        }
    }

    var systemImage: String {
        switch self {
        case .chats: "bubble.left.and.bubble.right"
        case .settings: "gearshape"
        }
    }
}

/// The start the Settings root is given after a switch of roots: what a first step or a shortcut asked for is done once
/// (item 3615), so leaving Settings forgets it. The page itself stays open where the owner left it (item 3648).
func settingsStartAfterSwitch(from old: HomeTab, to new: HomeTab, start: SettingsStart) -> SettingsStart {
    old == .settings && new != .settings
        ? SettingsStart(path: [], query: "", editsFirstSchedule: false, connectApps: .closed)
        : start
}

/// Whether the floating bar stands (item 3615): never over a pushed chat, never while the keyboard is up.
/// The bar is a bottom safe-area inset of the root, so the home indicator is respected where it does stand.
func homeTabBarShows(chatPushed: Bool, keyboardUp: Bool) -> Bool { !chatPushed && !keyboardUp }

/// The chats pushed inside the Settings root (item 3669): Settings' own stack pushes a chat from Agents, a
/// group profile and a schedule's history, and the shell that owns the floating bar stands outside that stack,
/// so each pushed chat notes itself in here while it stands and out as it goes. A set of the standing chats, not a
/// flag or a count: a chat pushed over a chat (a helper's) appears before the one under it disappears, and an
/// appearance or a disappearance SwiftUI repeats (a cancelled swipe back) notes nothing twice, so the bar can
/// neither come back over a chat that still stands nor stay hidden once none does. `chatPushed` changes only when
/// the answer does, so a chat pushed over a chat redraws no shell.
@MainActor @Observable final class SettingsChatPush {
    @ObservationIgnored private var standing: Set<UUID> = []
    private(set) var chatPushed: Bool = false

    func chatAppeared(_ chat: UUID) {
        standing.insert(chat)
        settle()
    }

    func chatDisappeared(_ chat: UUID) {
        standing.remove(chat)
        settle()
    }

    /// The Settings root was retargeted with a chat still pushed (⌥⌘A): the stack that held the chat is gone, so the
    /// set starts again rather than trusting every disappearance to land.
    func reset() {
        standing.removeAll()
        settle()
    }

    private func settle() {
        let pushed: Bool = !standing.isEmpty
        if chatPushed != pushed { chatPushed = pushed }
    }
}

extension EnvironmentValues {
    /// The Settings root's pushed chats (item 3669), handed down by the shell that draws the floating bar;
    /// nil in the sheet form of Settings and everywhere else, where no bar stands over the chat.
    @Entry var settingsChatPush: SettingsChatPush? = nil
}

private struct ReportsSettingsChatPush: ViewModifier {
    @Environment(\.settingsChatPush) private var push: SettingsChatPush?
    /// This chat's own mark in the set, for the life of the screen.
    @State private var mark: UUID = UUID()

    func body(content: Content) -> some View {
        content
            .onAppear { push?.chatAppeared(mark) }
            .onDisappear { push?.chatDisappeared(mark) }
    }
}

extension View {
    /// A chat pushed inside Settings says so while it stands (item 3669), so the floating bar hides over it.
    func reportsSettingsChatPush() -> some View { modifier(ReportsSettingsChatPush()) }
}

/// The gap still missing after the system's safe area and the root's existing insets. Both
/// coordinates are in the same window; a pushed screen or a keyboard can leave no bar to clear.
func homeBarGap(viewportBottom: CGFloat, barTop: CGFloat?, gap: CGFloat) -> CGFloat {
    guard let barTop else { return 0 }
    return max(0, viewportBottom - barTop + gap)
}

extension EnvironmentValues {
    @Entry fileprivate var floatingHomeBarTop: CGFloat? = nil
    /// The floating bar's own height, 0 where none stands.
    @Entry fileprivate var floatingHomeBarHeight: CGFloat = 0
}

private struct FloatingHomeBar<Bar: View>: ViewModifier {
    let visible: Bool
    @ViewBuilder let bar: () -> Bar
    @State private var barTop: CGFloat? = nil
    @State private var barHeight: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .environment(\.floatingHomeBarTop, visible ? barTop : nil)
            .environment(\.floatingHomeBarHeight, visible ? barHeight : 0)
            .safeAreaInset(edge: .bottom, spacing: 0) {
                if visible {
                    bar()
                        .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minY } action: { barTop = $0 }
                        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { barHeight = $0 }
                        // Drawn above the bar's own top, which the pages' room is measured from.
                        .background { FootFade(ground: Tone.ground).padding(.top, -FootFade.rise) }
                }
            }
    }
}

private struct RootScrollEnd: ViewModifier {
    @Environment(\.floatingHomeBarTop) private var barTop: CGFloat?
    @State private var viewportBottom: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .safeAreaPadding(.bottom, homeBarGap(viewportBottom: viewportBottom, barTop: barTop, gap: Space.s))
            // Measure outside our own padding, so the adjustment cannot feed back on itself.
            .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).maxY - $0.safeAreaInsets.bottom } action: { viewportBottom = $0 }
    }
}

/// A page pushed inside a root's stack gets none of the bar's inset (item 3893), so it takes the bar's whole height.
/// It measures nothing on the page: `RootScrollEnd` used there left about half the room the bar needs.
private struct PushedScrollEnd: ViewModifier {
    @Environment(\.floatingHomeBarHeight) private var barHeight: CGFloat

    func body(content: Content) -> some View {
        content.safeAreaPadding(.bottom, barHeight > 0 ? barHeight + Space.s : 0)
    }
}

extension View {
    func floatingHomeBar<Bar: View>(visible: Bool, @ViewBuilder bar: @escaping () -> Bar) -> some View {
        modifier(FloatingHomeBar(visible: visible, bar: bar))
    }

    /// Apply to a root's scroll surface, not the stack that hosts its pushed pages.
    @ViewBuilder func clearHomeBarAtScrollEnd(_ enabled: Bool = true) -> some View {
        if enabled { modifier(RootScrollEnd()) } else { self }
    }

    /// Apply to a page pushed inside a root's stack.
    func clearHomeBarOnPushedPage() -> some View { modifier(PushedScrollEnd()) }
}

/// The floating glass bar (item 3615): icons alone, no words under them (item 3804, the owner's shake report), the
/// chosen root filled on a darker pill. Chats and Settings are roots; the middle place opens the Mac's screen full
/// screen and is never chosen (item 4131). Each place is a 44 pt target with its name as the VoiceOver label, the
/// selected trait on the chosen root, and its name large on a long press at the accessibility text sizes, where a bar's
/// icon does not grow with the text. The round write button stands beside it, handed in by the shell that owns writing.
struct HomeTabBar<Compose: View>: View {
    @Binding var tab: HomeTab
    let watchMac: () -> Void
    @ViewBuilder let compose: () -> Compose

    var body: some View {
        HStack(spacing: Space.s) {
            HStack(spacing: Space.xxs) {
                root(.chats)
                place(title: watchMacTitle, systemImage: "play.display", chosen: false, identifier: "home.mac", action: watchMac)
                root(.settings)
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

    private func root(_ root: HomeTab) -> some View {
        place(title: root.title, systemImage: root.systemImage, chosen: tab == root, identifier: "home.tab.\(root.rawValue)") { tab = root }
    }

    private func place(title: String, systemImage: String, chosen: Bool, identifier: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.system(size: WriteButton.icon, weight: .medium))
                .symbolVariant(chosen ? .fill : .none)
                .foregroundStyle(chosen ? Tone.text : Tone.secondary)
                .frame(maxWidth: .infinity, minHeight: Metric.hit)
                .background(chosen ? Tone.nested : Color.clear, in: Capsule())
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
        .accessibilityShowsLargeContentViewer { Label(title, systemImage: systemImage) }
        .accessibilityAddTraits(chosen ? [.isSelected] : [])
        .accessibilityIdentifier(identifier)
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
    /// The chat of a task whose result reached this one (item 4042).
    case taskResult

    var id: String { rawValue }
}
