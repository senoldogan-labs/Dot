import SwiftUI
import UIKit

/// The faces the phone can draw a text in (item 2779): the system's own and its three designs.
enum TextFace: String, CaseIterable, Sendable {
    case system
    case rounded
    case serif
    case mono

    var design: Font.Design {
        switch self {
        case .system: .default
        case .rounded: .rounded
        case .serif: .serif
        case .mono: .monospaced
        }
    }

    var title: String {
        switch self {
        case .system: String(localized: "System font", comment: "Appearance › text areas: the iPhone's own font")
        case .rounded: String(localized: "Rounded", comment: "Appearance › text areas: the iPhone's rounded font")
        case .serif: String(localized: "Serif", comment: "Appearance › text areas: the iPhone's serif font")
        case .mono: String(localized: "Monospaced", comment: "Appearance › text areas: the iPhone's monospaced font")
        }
    }

    var uiDesign: UIFontDescriptor.SystemDesign {
        switch self {
        case .system: .default
        case .rounded: .rounded
        case .serif: .serif
        case .mono: .monospaced
        }
    }

    /// The face as a `UIFont` at `size`, the one a role measures its natural line height from.
    func uiFont(size: CGFloat, weight: UIFont.Weight) -> UIFont {
        let system: UIFont = UIFont.systemFont(ofSize: size, weight: weight)
        guard let descriptor = system.fontDescriptor.withDesign(uiDesign) else { return system }
        return UIFont(descriptor: descriptor, size: size)
    }
}

/// The three places the phone lets the owner choose a font and a size for: the chat, the
/// chat list and the inspector.
enum TextArea: String, CaseIterable, Sendable {
    case chat
    case list
    case details

    /// The keys the choices are kept under in `UserDefaults`, read with `@AppStorage`.
    var faceKey: String { "textFace.\(rawValue)" }
    var stepsKey: String { "textSteps.\(rawValue)" }

    var title: String {
        switch self {
        case .chat: String(localized: "Chat text", comment: "Appearance section: the font and size of a chat's messages and message box")
        case .list: String(localized: "Chat list text", comment: "Appearance section: the font and size of the chat list")
        case .details: String(localized: "Details text", comment: "Appearance section: the font and size of the details of a chat")
        }
    }

    /// A line to see the choice in, in the area's own words.
    var sample: String {
        switch self {
        case .chat: String(localized: "The report is ready: three files changed, and the tests pass.", comment: "Appearance: the chat text's preview sentence")
        case .list: String(localized: "Fix the login test", comment: "Appearance: the chat list's preview row")
        case .details: String(localized: "Three helpers finished the last step.", comment: "Appearance: the details' preview row")
        }
    }
}

/// An area's size as steps over the app's text size, so that it stays Dynamic Type: the area is that many sizes of the
/// system's scale larger or smaller than the text size the owner (or the iPhone) chose, and moves with it.
enum TextAreaSize {
    /// The steps the slider offers: two smaller, three larger.
    static let steps: ClosedRange<Int> = -2...3

    /// The size `steps` steps from `base` on the Dynamic Type scale (xSmall to accessibility 5), `base` itself at 0; steps
    /// outside `steps` count as its nearest end, and the scale's ends hold.
    static func resolved(base: DynamicTypeSize, steps requested: Int) -> DynamicTypeSize {
        let scale: [DynamicTypeSize] = DynamicTypeSize.allCases
        guard let index = scale.firstIndex(of: base) else { return base }
        let moved: Int = index + min(max(requested, steps.lowerBound), steps.upperBound)
        return scale[min(max(moved, 0), scale.count - 1)]
    }
}

extension EnvironmentValues {
    /// The face the type roles draw in under this view (`TextAreaPreferences`).
    @Entry var textFace: TextFace = .system
    /// The text size of the app (the owner's choice or the iPhone's) that an area's steps count from; nil before the root sets it.
    @Entry var appTextSize: DynamicTypeSize? = nil
}

/// Gives the views beneath it an area's face and size from the owner's choices (`@AppStorage`, per area).
struct TextAreaPreferences: ViewModifier {
    @AppStorage private var faceRaw: String
    @AppStorage private var steps: Int
    @Environment(\.appTextSize) private var appSize: DynamicTypeSize?
    @Environment(\.dynamicTypeSize) private var inherited: DynamicTypeSize

    init(area: TextArea) {
        _faceRaw = AppStorage(wrappedValue: TextFace.system.rawValue, area.faceKey)
        _steps = AppStorage(wrappedValue: 0, area.stepsKey)
    }

    func body(content: Content) -> some View {
        content
            .environment(\.textFace, TextFace(rawValue: faceRaw) ?? .system)
            .dynamicTypeSize(TextAreaSize.resolved(base: appSize ?? inherited, steps: steps))
    }
}

extension View {
    /// The font and size the owner chose for `area`, for this view and everything in it.
    func textArea(_ area: TextArea) -> some View { modifier(TextAreaPreferences(area: area)) }
}
