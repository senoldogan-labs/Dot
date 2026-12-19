import SwiftUI
import UIKit

/// The type roles (plan §3): the system font at the reference's sizes, each scaled with Dynamic Type relative to the
/// system text style it stands for, with an explicit line height (body 16/23).
enum TypeRole: String, CaseIterable, Sendable {
    case micro
    case caption
    case label
    case footnote
    case body
    case headline
    case title
    case largeTitle
    case code

    /// Size and line height at the default text size (Large).
    var points: (size: CGFloat, lineHeight: CGFloat) {
        switch self {
        case .micro: (11, 14)
        case .caption: (12, 16)
        case .label: (13, 17)
        case .footnote: (14, 19)
        case .body: (16, 23)
        case .headline: (18, 23)
        case .title: (21, 28)
        case .largeTitle: (26, 32)
        case .code: (13, 19)
        }
    }

    var weight: Font.Weight {
        switch self {
        case .headline, .title: .semibold
        case .largeTitle: .bold
        default: .regular
        }
    }

    var design: Font.Design {
        self == .code ? .monospaced : .default
    }

    /// The system text style this role scales with.
    var textStyle: Font.TextStyle {
        switch self {
        case .micro: .caption2
        case .caption: .caption
        case .label: .footnote
        case .footnote: .subheadline
        case .body: .callout
        case .headline: .headline
        case .title: .title3
        case .largeTitle: .title
        case .code: .footnote
        }
    }

    var uiTextStyle: UIFont.TextStyle {
        switch self {
        case .micro: .caption2
        case .caption: .caption1
        case .label: .footnote
        case .footnote: .subheadline
        case .body: .callout
        case .headline: .headline
        case .title: .title3
        case .largeTitle: .title1
        case .code: .footnote
        }
    }

    /// The role's size and line height at the phone's text size, as `TypeRoleModifier` draws them: the same
    /// `UIFontMetrics` scaling, so a page's CSS sizes (item 2681) cannot drift from the app's.
    func scaled(at type: DynamicTypeSize) -> (size: CGFloat, lineHeight: CGFloat) {
        let traits: UITraitCollection = UITraitCollection(preferredContentSizeCategory: UIContentSizeCategory(type))
        let size: CGFloat = UIFontMetrics(forTextStyle: uiTextStyle).scaledValue(for: points.size, compatibleWith: traits)
        return (size, points.lineHeight * size / points.size)
    }
}

/// The extra leading that turns a font's natural line height into the role's line height, scaled together.
/// `naturalLineHeight` is the font's own (`UIFont.lineHeight`); never negative.
func lineSpacing(roleSize: CGFloat, roleLineHeight: CGFloat, scaledSize: CGFloat, naturalLineHeight: CGFloat) -> CGFloat {
    let scale: CGFloat = scaledSize / roleSize
    return max(0, roleLineHeight * scale - naturalLineHeight)
}

/// Font and leading for the current text size and face. One table of plain cells can share this value while each
/// cell still applies it inside its own header weight, colour and selection modifiers.
@MainActor
struct ResolvedTypeRole {
    let font: Font
    let leading: CGFloat

    init(_ role: TypeRole, size dynamicTypeSize: DynamicTypeSize, face: TextFace) {
        let size: CGFloat = role.scaled(at: dynamicTypeSize).size
        let uiFont: UIFont =
            role == .code
            ? UIFont.monospacedSystemFont(ofSize: size, weight: .regular)
            : face.uiFont(size: size, weight: role.weight.uiWeight)
        font = .system(size: size, weight: role.weight, design: role == .code ? role.design : face.design)
        leading = lineSpacing(
            roleSize: role.points.size, roleLineHeight: role.points.lineHeight, scaledSize: size,
            naturalLineHeight: uiFont.lineHeight)
    }
}

/// Applies a role: font, weight, design (the face of the area the view is in) and line height, all following Dynamic Type.
struct TypeRoleModifier: ViewModifier {
    let role: TypeRole
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.textFace) private var face: TextFace

    func body(content: Content) -> some View {
        content.resolvedTextRole(ResolvedTypeRole(role, size: dynamicTypeSize, face: face))
    }
}

extension View {
    func resolvedTextRole(_ style: ResolvedTypeRole) -> some View { font(style.font).lineSpacing(style.leading) }

    func textRole(_ role: TypeRole) -> some View { modifier(TypeRoleModifier(role: role)) }

    /// Clocks and counts: digits of one width, so a ticking time does not jitter.
    func tabularNumbers() -> some View { monospacedDigit() }
}

extension Font.Weight {
    var uiWeight: UIFont.Weight {
        switch self {
        case .semibold: .semibold
        case .bold: .bold
        case .medium: .medium
        default: .regular
        }
    }
}

extension UIContentSizeCategory {
    init(_ size: DynamicTypeSize) {
        switch size {
        case .xSmall: self = .extraSmall
        case .small: self = .small
        case .medium: self = .medium
        case .large: self = .large
        case .xLarge: self = .extraLarge
        case .xxLarge: self = .extraExtraLarge
        case .xxxLarge: self = .extraExtraExtraLarge
        case .accessibility1: self = .accessibilityMedium
        case .accessibility2: self = .accessibilityLarge
        case .accessibility3: self = .accessibilityExtraLarge
        case .accessibility4: self = .accessibilityExtraExtraLarge
        case .accessibility5: self = .accessibilityExtraExtraExtraLarge
        @unknown default: self = .large
        }
    }
}

/// The reading column on a wide screen (review S9): the width that holds about `charactersPerLine` characters of the
/// body font, measured from the font itself rather than guessed.
enum ProseColumn {
    /// A sample of ordinary English prose, so the average glyph width is that of real text.
    static let sample: String =
        "Dot read the three files you named, ran the tests twice and found the failing case in the parser; "
        + "it now waits for your word before it pushes the branch and opens the pull request for review."

    static func averageCharacterWidth(font: UIFont) -> CGFloat {
        let width: CGFloat = (sample as NSString).size(withAttributes: [.font: font]).width
        return width / CGFloat(sample.count)
    }

    static func width(charactersPerLine: Int, font: UIFont) -> CGFloat {
        (averageCharacterWidth(font: font) * CGFloat(charactersPerLine)).rounded(.up)
    }

    /// The body font at a Dynamic Type size, in `face` (the system's by default): the font `TypeRoleModifier` draws the body
    /// role with, so the width measured is the width drawn.
    static func bodyFont(_ size: DynamicTypeSize, face: TextFace = .system) -> UIFont {
        face.uiFont(size: TypeRole.body.scaled(at: size).size, weight: TypeRole.body.weight.uiWeight)
    }

    /// The width of the chat's column on a wide screen (item 2838): the character cap measured in the font the chat is drawn
    /// in, which is the Chat text choice (`TextArea.chat`: its face, and its steps over the app's text size `base`), not
    /// the system face at the outer Dynamic Type size, so that a larger or monospaced Chat setting keeps the cap's characters
    /// per line. Pure.
    static func chatWidth(charactersPerLine: Int, base: DynamicTypeSize, steps: Int, face: TextFace) -> CGFloat {
        width(charactersPerLine: charactersPerLine, font: bodyFont(TextAreaSize.resolved(base: base, steps: steps), face: face))
    }

    /// The target: 68 characters, the middle of the 60-75 band.
    static let target: Int = 68
}
