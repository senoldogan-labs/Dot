import AppIntents

// MARK: Siri and Shortcuts phrases

struct DotNextShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        // Both phrases ride in the source list (item 3607): there is no AppShortcuts string catalog in this app
        // (the string sync leaves the extracted shortcuts out), so the Turkish phrase is a phrase of its own rather
        // than a localization of the English one.
        AppShortcut(
            intent: AskDotIntent(),
            phrases: ["Ask \(.applicationName)", "\(.applicationName)'e sor"],
            shortTitle: LocalizedStringResource("Ask Dot", comment: "Ask Dot intent: its title"),
            systemImageName: "text.bubble")
    }
}
