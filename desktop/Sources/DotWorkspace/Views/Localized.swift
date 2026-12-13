import SwiftUI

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
