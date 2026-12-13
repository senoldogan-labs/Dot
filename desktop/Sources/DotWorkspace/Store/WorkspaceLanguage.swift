import DotEngine
import Foundation

/// Dot's selected language can differ from the system's. The English text stands in when no table supplies a key.
func localized(_ key: String, in locale: Locale) -> String {
    localized(key, fallback: key, in: locale, bundle: .main)
}

private func localized(_ key: String, fallback: String, in locale: Locale, bundle: Bundle) -> String {
    guard let code = locale.language.languageCode?.identifier,
        let path = bundle.path(forResource: code, ofType: "lproj"),
        let table = Bundle(path: path)
    else { return fallback }
    return table.localizedString(forKey: key, value: fallback, table: nil)
}

func workspaceMascotAccessibilityValue(_ state: MascotState, in locale: Locale, bundle: Bundle) -> String {
    let english: String
    switch state {
    case .idle: english = "Ready"
    case .thinking: english = "Thinking"
    case .searching: english = "Searching"
    case .browserUse: english = "Using the browser"
    case .desktopAct: english = "Working on the Mac"
    case .writing: english = "Writing"
    case .creating: english = "Creating"
    case .voiceLive: english = "Listening"
    case .askRisky: english = "Waiting for approval"
    case .scheduleRun: english = "Running a scheduled task"
    case .sleeping: english = "Offline"
    case .memorySaving: english = "Saving to memory"
    case .completed: english = "Task completed"
    case .goalAchieved: english = "Goal reached"
    case .blocked: english = "Blocked"
    }
    return localized(state.accessibilityLabelKey, fallback: english, in: locale, bundle: bundle)
}
