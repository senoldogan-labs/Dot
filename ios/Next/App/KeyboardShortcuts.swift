import SwiftUI

// The web's keyboard shortcuts on the phone (item 3556; web `shortcuts.js`): ⌘K searches, ⇧⌘O opens Dot's empty new
// chat, ⌥⌘A opens Settings › Appearance, ⇧⌥⌘A moves to the next colour scheme; "/" searches only on Home while its
// search field is unfocused (`HomeList`). No Ctrl variants (text-editing keys on iOS); touch is unchanged. The
// commands live on the scene (`DotNextApp`), so holding ⌘ on an iPad lists them; what they do is the home shell's
// (`PhoneKeyActions`, a focused scene value), which owns the selection and the sheets.

/// What a hardware key does on the phone (item 3556), with the key and modifiers that ask for it.
enum PhoneKeyAction: CaseIterable, Sendable {
    case search, newChat, appearance, cycleScheme

    var key: Character {
        switch self {
        case .search: "k"
        case .newChat: "o"
        case .appearance, .cycleScheme: "a"
        }
    }

    var modifiers: EventModifiers {
        switch self {
        case .search: .command
        case .newChat: [.command, .shift]
        case .appearance: [.command, .option]
        case .cycleScheme: [.command, .option, .shift]
        }
    }
}

/// The action a key asks for (pure, item 3556): the four above, and "/" alone for search; anything else is none.
func phoneKeyAction(key: Character, modifiers: EventModifiers) -> PhoneKeyAction? {
    let modifiers: EventModifiers = modifiers.subtracting(.capsLock)
    if key == "/", modifiers.isEmpty { return .search }
    return PhoneKeyAction.allCases.first { $0.key == key && $0.modifiers == modifiers }
}

extension ColorSchemeChoice {
    /// The scheme kept under `raw`, the system's when none is.
    static func chosen(_ raw: String) -> ColorSchemeChoice { ColorSchemeChoice(rawValue: raw) ?? .system }

    /// The next scheme ⇧⌥⌘A moves to (item 3556): System, then Light, then Dark, then System again.
    var next: ColorSchemeChoice {
        switch self {
        case .system: .light
        case .light: .dark
        case .dark: .system
        }
    }
}

/// What the keyboard commands do, as the home shell hands them to the scene (item 3556).
struct PhoneKeyActions: Sendable {
    let search: @MainActor @Sendable () -> Void
    let newChat: @MainActor @Sendable () -> Void
    let appearance: @MainActor @Sendable () -> Void
    let cycleScheme: @MainActor @Sendable () -> Void

    @MainActor func perform(_ action: PhoneKeyAction) {
        switch action {
        case .search: search()
        case .newChat: newChat()
        case .appearance: appearance()
        case .cycleScheme: cycleScheme()
        }
    }
}

private struct PhoneKeyActionsKey: FocusedValueKey { typealias Value = PhoneKeyActions }

extension FocusedValues {
    /// The home shell's keyboard actions, while it is on screen (item 3556).
    var phoneKeys: PhoneKeyActions? {
        get { self[PhoneKeyActionsKey.self] }
        set { self[PhoneKeyActionsKey.self] = newValue }
    }
}

/// The phone's keyboard commands (item 3556): one menu for the iPad's ⌘ overlay, disabled with no home shell.
struct PhoneCommands: Commands {
    @FocusedValue(\.phoneKeys) private var actions: PhoneKeyActions?

    var body: some Commands {
        CommandMenu("Dot") {
            Button(String(localized: "Search", comment: "Home: the search of bots, chats and messages")) { actions?.perform(.search) }
                .keyboardShortcut(KeyEquivalent(PhoneKeyAction.search.key), modifiers: PhoneKeyAction.search.modifiers).disabled(actions == nil)
            Button(String(localized: "New chat", comment: "Keyboard: starts a new chat (item 3556)")) { actions?.perform(.newChat) }
                .keyboardShortcut(KeyEquivalent(PhoneKeyAction.newChat.key), modifiers: PhoneKeyAction.newChat.modifiers).disabled(actions == nil)
            Button(String(localized: "Appearance", comment: "Settings row")) { actions?.perform(.appearance) }
                .keyboardShortcut(KeyEquivalent(PhoneKeyAction.appearance.key), modifiers: PhoneKeyAction.appearance.modifiers).disabled(actions == nil)
            Button(String(localized: "Color scheme", comment: "Appearance section: light, dark or system")) { actions?.perform(.cycleScheme) }
                .keyboardShortcut(KeyEquivalent(PhoneKeyAction.cycleScheme.key), modifiers: PhoneKeyAction.cycleScheme.modifiers).disabled(actions == nil)
        }
    }
}

/// One opening of the settings sheet (item 3556): a fresh identity, so ⌥⌘A retargets an open sheet to Appearance.
struct SettingsOpening: Identifiable, Sendable {
    let id: UUID = UUID()
    let start: SettingsStart
}
