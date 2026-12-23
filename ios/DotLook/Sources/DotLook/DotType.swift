import Foundation
import SwiftUI

/// Dot's text styles (item 3066), shared by the iPhone app and the Mac window: the owner's chosen roles, each one a
/// system text style with a weight and a design, so Dynamic Type comes with the style and no role carries a point
/// size of its own. The phone app reads the points table for its own roles; nothing draws with the
/// `View.dotType(_:)` extension yet.
///
/// A role is data first (`style`): the text style, weight, design, tracking, whether its words are uppercased and
/// which colour role they take. `font` and `View.dotType(_:)` derive from that table, and the tests hold every role
/// to it. DotType sets no colour itself: an app reads `colourRole` and picks its palette's tone for it, so light,
/// dark and Increase Contrast stay the palette's business. No role sets a minimum scale factor either, so a long
/// Turkish or English label wraps onto another line rather than shrinking to fit.
///
/// `screenTitle` is the one role that differs by platform: `.title` semibold on the iPhone, `.largeTitle` bold on
/// the Mac, where `.title` (22 pt) reads as a heading in a wide window rather than as the screen's title.
public enum DotType: String, CaseIterable, Sendable {
    case screenTitle
    case profileName
    case profileHeaderName
    case sheetTitle
    case rowTitle
    case body
    case rowSubtitle
    case caption
    case sectionHeader
    case cardTitle
    case cardMeta
    case code
    case namePill

    /// Which of an app's text tones a role's words take. The app maps each case to a tone in its own palette;
    /// `card` is the tone for words drawn on a card.
    public enum ColourRole: String, CaseIterable, Sendable {
        case primary
        case secondary
        case card
    }

    /// One role as data: everything the font, the modifier and the casing need, and everything the tests check.
    /// Only DotType makes these; an app reads them.
    public struct Style: Equatable, Sendable {
        public let textStyle: Font.TextStyle
        public let weight: Font.Weight
        public let design: Font.Design
        /// Extra space between letters, in points; 0 leaves the font's own spacing alone.
        public let tracking: CGFloat
        public let isUppercase: Bool
        public let colourRole: ColourRole
    }

    /// The owner's scale, role by role. SF Mono (`monospaced`) is for code and for a card's metadata; every other
    /// role is the system design. Tracking and uppercasing belong to the three label roles only.
    public var style: Style {
        switch self {
        case .screenTitle: Self.screenTitleStyle
        case .profileName:
            Style(textStyle: .title2, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)
        case .profileHeaderName:
            Style(textStyle: .title3, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)
        case .sheetTitle:
            Style(textStyle: .headline, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)
        case .rowTitle:
            Style(textStyle: .headline, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)
        case .body:
            Style(textStyle: .body, weight: .regular, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)
        case .rowSubtitle:
            Style(textStyle: .subheadline, weight: .regular, design: .default, tracking: 0, isUppercase: false, colourRole: .secondary)
        case .caption:
            Style(textStyle: .footnote, weight: .regular, design: .default, tracking: 0, isUppercase: false, colourRole: .secondary)
        case .sectionHeader:
            Style(textStyle: .footnote, weight: .medium, design: .default, tracking: 0.5, isUppercase: true, colourRole: .secondary)
        case .cardTitle:
            Style(textStyle: .title2, weight: .bold, design: .default, tracking: 0, isUppercase: true, colourRole: .card)
        case .cardMeta:
            Style(textStyle: .caption, weight: .regular, design: .monospaced, tracking: 1.5, isUppercase: true, colourRole: .card)
        case .code:
            Style(textStyle: .subheadline, weight: .regular, design: .monospaced, tracking: 0, isUppercase: false, colourRole: .primary)
        case .namePill:
            Style(textStyle: .subheadline, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)
        }
    }

    /// The screen title on each platform, as the owner's scale has it (see the note on `DotType`).
    private static var screenTitleStyle: Style {
        #if os(macOS)
        Style(textStyle: .largeTitle, weight: .bold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)
        #else
        Style(textStyle: .title, weight: .semibold, design: .default, tracking: 0, isUppercase: false, colourRole: .primary)
        #endif
    }

    /// The role's font: its system text style at its weight and design, following the environment's Dynamic Type
    /// size as system styles do.
    public var font: Font {
        .system(style.textStyle, design: style.design, weight: style.weight)
    }

    /// The words as this role cases them: uppercased in `locale` for an uppercase role, unchanged otherwise. The
    /// locale matters — under a Turkish locale "i" uppercases to "İ", not "I" — so callers pass the current one
    /// (`DotText` does) and the tests pass the one they mean.
    public func cased(_ text: String, locale: Locale) -> String {
        style.isUppercase ? text.uppercased(with: locale) : text
    }
}

/// Applies a role's font and tracking. It cannot rewrite the words inside the view it is applied to, so an
/// uppercase role's words go through `DotType.cased(_:locale:)` first — or through `DotText`, which does both.
/// Colour stays the caller's, chosen by the role's `colourRole`.
public struct DotTypeModifier: ViewModifier {
    let role: DotType

    public init(role: DotType) {
        self.role = role
    }

    public func body(content: Content) -> some View {
        content
            .font(role.font)
            .tracking(role.style.tracking)
    }
}

extension View {
    /// Draws this view's text in a Dot type role. See `DotTypeModifier` for the uppercasing and colour that stay
    /// with the caller.
    public func dotType(_ role: DotType) -> some View {
        modifier(DotTypeModifier(role: role))
    }
}

/// A line of text in a Dot type role, cased as the role asks in the environment's locale (the app's chosen
/// language, which may differ from the system's). The words are the caller's, already in the language to show;
/// colour is the caller's too, picked by the role's `colourRole`.
public struct DotText: View {
    let text: String
    let role: DotType
    @Environment(\.locale) private var locale

    public init(_ text: String, role: DotType) {
        self.text = text
        self.role = role
    }

    public var body: some View {
        Text(role.cased(text, locale: locale))
            .dotType(role)
    }
}
