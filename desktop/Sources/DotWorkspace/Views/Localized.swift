import SwiftUI

/// `key` in Dot's own language rather than the system's. `String(localized:)` follows the
/// system languages, while the window follows the language chosen in Dot. English is the
/// development language: its keys are the text, so it has no table of its own.
func localized(_ key: String, in locale: Locale) -> String {
    guard let code = locale.language.languageCode?.identifier,
        let path = Bundle.main.path(forResource: code, ofType: "lproj"),
        let table = Bundle(path: path)
    else { return key }
    return table.localizedString(forKey: key, value: key, table: nil)
}

/// The window title in Dot's language. AppKit draws it from the bundle's own language,
/// which follows the system, not the SwiftUI environment.
private struct LocalTitle: ViewModifier {
    let key: String
    @Environment(\.locale) private var locale

    func body(content: Content) -> some View {
        content.navigationTitle(Text(verbatim: localized(key, in: locale)))
    }
}

extension View {
    func localTitle(_ key: String) -> some View { modifier(LocalTitle(key: key)) }
}
