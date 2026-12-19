import DotLook
import SwiftUI
import UIKit

/// DotType's scale on the phone (item 3067): one source of sizes for both kinds of site. A role named by its meaning
/// (a screen title, a section header, a name pill, a card's title and meta, code) is drawn with `dotRole(_:)`; body
/// text stays on `textRole(_:)`, whose roles take their size and line height from the DotType role they match below.
/// The points are today's, not the system styles': body stays 16/23 and headline 18/23, because moving everything to
/// the system styles (body 16→17, headline 18→17, no explicit line heights) changes how the whole app looks and
/// waits for the owner to see before-and-after screenshots. Weight, tracking and casing are the role's own
/// (`DotType.style`); the design is the area's face (item 2779), which always wins over the role's default design —
/// except `code` and `cardMeta`, which stay monospaced in every face. The area's size steps reach both kinds of site
/// through the `dynamicTypeSize` environment `TextAreaPreferences` sets.
extension DotType {
    /// Size and line height at the default text size (Large).
    var points: (size: CGFloat, lineHeight: CGFloat) {
        switch self {
        case .screenTitle, .profileName: (21, 28)
        case .profileHeaderName, .sheetTitle, .rowTitle, .cardTitle: (18, 23)
        case .body: (16, 23)
        case .namePill: (15, 20)
        case .rowSubtitle: (14, 19)
        case .code: (13, 19)
        case .sectionHeader: (13, 17)
        case .caption, .cardMeta: (12, 16)
        }
    }

    /// The system text style this role scales with: the style `DotType.style` names, as a `UIFont` style.
    var uiTextStyle: UIFont.TextStyle {
        switch style.textStyle {
        case .largeTitle: .largeTitle
        case .title: .title1
        case .title2: .title2
        case .title3: .title3
        case .headline: .headline
        case .subheadline: .subheadline
        case .body: .body
        case .callout: .callout
        case .footnote: .footnote
        case .caption: .caption1
        case .caption2: .caption2
        @unknown default: .body
        }
    }

    /// The role's size and line height at the phone's text size, scaled as `TypeRole.scaled(at:)` scales.
    func scaled(at type: DynamicTypeSize) -> (size: CGFloat, lineHeight: CGFloat) {
        let traits: UITraitCollection = UITraitCollection(preferredContentSizeCategory: UIContentSizeCategory(type))
        let size: CGFloat = UIFontMetrics(forTextStyle: uiTextStyle).scaledValue(for: points.size, compatibleWith: traits)
        return (size, points.lineHeight * size / points.size)
    }
}

/// The design a DotType role is drawn in under an area's face: the face wins over the role's default design, and
/// `code` and `cardMeta` stay monospaced whatever the face choice.
func dotRoleDesign(_ role: DotType, face: TextFace) -> Font.Design {
    role == .code || role == .cardMeta ? .monospaced : face.design
}

/// The design a `TypeRole` is drawn in under an area's face: the same rule, the code role staying monospaced.
func typeRoleDesign(_ role: TypeRole, face: TextFace) -> Font.Design {
    role == .code ? .monospaced : face.design
}

/// The type roles (plan §3): the system font at the reference's sizes, each scaled with Dynamic Type relative to the
/// system text style it stands for, with an explicit line height (body 16/23). A role that matches a DotType role
/// takes its size and line height from that role's scale above, so the two kinds of site cannot drift apart;
/// `micro` (a status word) and `largeTitle` (a shown page's heading) match no DotType role and keep their own step.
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

    /// The DotType role this role matches, whose scale gives it its size and line height; `nil` for the two steps
    /// DotType does not name.
    var dotType: DotType? {
        switch self {
        case .micro, .largeTitle: nil
        case .caption: .caption
        case .label: .sectionHeader
        case .footnote: .rowSubtitle
        case .body: .body
        case .headline: .rowTitle
        case .title: .screenTitle
        case .code: .code
        }
    }

    /// Size and line height at the default text size (Large): the matching DotType role's, or the role's own step.
    var points: (size: CGFloat, lineHeight: CGFloat) {
        if let dotType { return dotType.points }
        switch self {
        case .micro: return (11, 14)
        case .largeTitle: return (26, 32)
        default: return DotType.body.points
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
        font = .system(size: size, weight: role.weight, design: typeRoleDesign(role, face: face))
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

/// Applies a DotType role by name (item 3067): its size and line height from the scale above, its weight, tracking
/// and casing from `DotType.style`, and its design from the area's face (`dotRoleDesign`), all following Dynamic
/// Type. Colour stays the caller's, as with `DotType` itself.
struct DotRoleModifier: ViewModifier {
    let role: DotType
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    /// The face of the area this view is in (item 2779); `code` and `cardMeta` stay monospaced in every face.
    @Environment(\.textFace) private var face: TextFace

    func body(content: Content) -> some View {
        let size: CGFloat = role.scaled(at: dynamicTypeSize).size
        let design: Font.Design = dotRoleDesign(role, face: face)
        let uiFont: UIFont =
            design == .monospaced
            ? UIFont.monospacedSystemFont(ofSize: size, weight: role.style.weight.uiWeight)
            : face.uiFont(size: size, weight: role.style.weight.uiWeight)
        return content
            .font(.system(size: size, weight: role.style.weight, design: design))
            .tracking(role.style.tracking)
            .textCase(role.style.isUppercase ? .uppercase : nil)
            .lineSpacing(
                lineSpacing(
                    roleSize: role.points.size, roleLineHeight: role.points.lineHeight, scaledSize: size,
                    naturalLineHeight: uiFont.lineHeight))
    }
}

extension View {
    func resolvedTextRole(_ style: ResolvedTypeRole) -> some View { font(style.font).lineSpacing(style.leading) }

    func textRole(_ role: TypeRole) -> some View { modifier(TypeRoleModifier(role: role)) }

    /// Draws this view's text in a DotType role named by its meaning (see `DotRoleModifier`).
    func dotRole(_ role: DotType) -> some View { modifier(DotRoleModifier(role: role)) }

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
