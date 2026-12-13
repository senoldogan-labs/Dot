import SwiftUI
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

/// Dot's text styles (item 3066), shared by the iPhone app and the Mac window: the system font (SF Pro, and SF Mono
/// for code and metadata; no font files ship) at the sizes, weights and line heights the iPhone app already draws
/// with, each scaled with Dynamic Type relative to the system text style it stands for. Nothing draws with these
/// yet; the integration items move the apps onto them, and because the scale is the one already in use, that move
/// reflows nothing at the default text size.
///
/// A role follows the text size in the environment, so the owner's existing choices keep working: the system text
/// size, the app's own text-size setting and the per-area steps all arrive as `dynamicTypeSize`, and the appearance
/// (light, dark, Increase Contrast) is the colours' business, never the type's. Long words wrap rather than shrink:
/// no role sets a minimum scale, so Turkish and English labels alike take the lines they need at larger sizes.
public enum DotType: String, CaseIterable, Sendable {
    case micro
    case caption
    case label
    case meta
    case footnote
    case body
    case headline
    case title
    case largeTitle
    case code

    /// Size and line height at the default text size (Large).
    public var points: (size: CGFloat, lineHeight: CGFloat) {
        switch self {
        case .micro: (11, 14)
        case .caption: (12, 16)
        case .label: (13, 17)
        case .meta: (13, 17)
        case .footnote: (14, 19)
        case .body: (16, 23)
        case .headline: (18, 23)
        case .title: (21, 28)
        case .largeTitle: (26, 32)
        case .code: (13, 19)
        }
    }

    public var weight: Font.Weight {
        switch self {
        case .headline, .title: .semibold
        case .largeTitle: .bold
        default: .regular
        }
    }

    /// SF Mono for code and for metadata (times, counts, identifiers); SF Pro for everything read as words.
    public var design: Font.Design {
        switch self {
        case .code, .meta: .monospaced
        default: .default
        }
    }

    /// The system text style this role scales with as Dynamic Type changes.
    public var textStyle: Font.TextStyle {
        switch self {
        case .micro: .caption2
        case .caption: .caption
        case .label, .meta, .code: .footnote
        case .footnote: .subheadline
        case .body: .callout
        case .headline: .headline
        case .title: .title3
        case .largeTitle: .title
        }
    }

    /// The role's font at its default size, for the places that take a `Font` rather than a view (a symbol beside
    /// text, a control's label). Text itself goes through `View.dotType(_:)`, which scales.
    public var font: Font {
        .system(size: points.size, weight: weight, design: design)
    }

    /// The extra leading that turns the font's natural line height into the role's line height at `scaledSize`,
    /// scaled together and never negative (pure). `naturalLineHeight` is the drawn font's own line height.
    public func lineSpacing(scaledSize: CGFloat, naturalLineHeight: CGFloat) -> CGFloat {
        max(0, points.lineHeight * scaledSize / points.size - naturalLineHeight)
    }

    /// The natural line height of the font this role draws at `size`, measured from the platform font itself so the
    /// line spacing above lands on the role's line height rather than near it.
    func naturalLineHeight(size: CGFloat) -> CGFloat {
        #if canImport(UIKit)
        let font: UIFont =
            design == .monospaced
            ? UIFont.monospacedSystemFont(ofSize: size, weight: weight.uiWeight)
            : UIFont.systemFont(ofSize: size, weight: weight.uiWeight)
        return font.lineHeight
        #else
        let font: NSFont =
            design == .monospaced
            ? NSFont.monospacedSystemFont(ofSize: size, weight: weight.nsWeight)
            : NSFont.systemFont(ofSize: size, weight: weight.nsWeight)
        return font.ascender - font.descender + font.leading
        #endif
    }
}

#if canImport(UIKit)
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
#elseif canImport(AppKit)
extension Font.Weight {
    var nsWeight: NSFont.Weight {
        switch self {
        case .semibold: .semibold
        case .bold: .bold
        case .medium: .medium
        default: .regular
        }
    }
}
#endif

/// Applies a role: font, weight, design and line height, all following the environment's Dynamic Type size through
/// `ScaledMetric`, so the app's text-size setting and the system's both reach it the same way.
public struct DotTypeModifier: ViewModifier {
    let role: DotType
    @ScaledMetric private var scaledSize: CGFloat

    public init(role: DotType) {
        self.role = role
        _scaledSize = ScaledMetric(wrappedValue: role.points.size, relativeTo: role.textStyle)
    }

    public func body(content: Content) -> some View {
        content
            .font(.system(size: scaledSize, weight: role.weight, design: role.design))
            .lineSpacing(role.lineSpacing(scaledSize: scaledSize, naturalLineHeight: role.naturalLineHeight(size: scaledSize)))
    }
}

extension View {
    /// Draws this text in a Dot type role, scaled with Dynamic Type. Colour stays the caller's (the palette's text
    /// tones, which carry light, dark and Increase Contrast); a role never sets one.
    public func dotType(_ role: DotType) -> some View {
        modifier(DotTypeModifier(role: role))
    }
}
