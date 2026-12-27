import Foundation
import SwiftUI

/// A shown page's share of the app's own look (item 2681): the conversation's colours, type, spacing and corners,
/// written under the CSS variable names a page already takes (`THEME_VARIABLES` and, since item 2672,
/// `LAYOUT_VARIABLES` in `dotagent/agent/pages.py`), with Dot Next's values. A page in the phone's chat
/// is a document from the paired Mac: it reads these through its own `#dot-theme` style, so it is drawn as Dot Next is: the theme chosen on the phone, light or dark, at the phone's
/// text size, on the app's spacing rhythm and corners.
///
/// Only variables are written here, as values: the page's address, its sandbox, its policy and its opaque origin are as
/// they were (item 2028). The viewer alone may add a margin at the sides (item 4346).
enum ShownPageStyle {
    /// The page's variables for the look on screen, in the app's own tokens: the theme's palette and chart palette, then
    /// the nine type sizes with their leadings, the weights and tracking, the spacing rhythm and the corners.
    static func variables(
        scheme: ColorScheme, theme: AppTheme, contrast: ColorSchemeContrast, type: DynamicTypeSize
    ) -> [(String, String)] {
        let palette: Palette = Palette.of(theme, variant(scheme: scheme, contrast: contrast))
        let dark: Bool = scheme == .dark
        let ink: String = hex(palette.text)
        var names: [(String, String)] = [
            ("--background", hex(palette.ground)),
            ("--foreground", ink),
            ("--muted", hex(palette.nested)),
            ("--muted-foreground", hex(palette.secondary)),
            ("--card", hex(palette.card)),
            ("--border", rgba(palette.text, palette.separatorOpacity)),
            // A link in Dot Next is the ink, underlined: no hue is the app's accent (review S3), so a page's links are the
            // conversation's own and a selection is the ink under the page's ground.
            ("--accent", ink),
            ("--accent-foreground", hex(palette.ground)),
            ("--destructive", hex(palette.failure)),
            ("--warning", hex(palette.warn)),
            // The app has no success ink (Palette: colour means a wait, a failure or a helper at work); a page's success
            // is the chart palette's gain, the green it draws a rise in, which is the daemon's own page default too.
            ("--success", hex(dark ? ChartPalette.gain.dark : ChartPalette.gain.light)),
        ]
        names += chartTokens(dark: dark)
        names += [
            // The page's own corner, which the web's colours block also carries.
            ("--radius", px(Radius.inner)),
            ("--font-sans", "-apple-system, \"SF Pro Text\", system-ui, sans-serif"),
            ("--font-mono", "ui-monospace, \"SF Mono\", Menlo, monospace"),
        ]
        names += typeTokens(type)
        names += spaceTokens()
        return names
    }

    /// The rule the page is painted with, `:root{…}`.
    static func rule(
        scheme: ColorScheme, theme: AppTheme, contrast: ColorSchemeContrast, type: DynamicTypeSize
    ) -> String {
        let painted: String = variables(scheme: scheme, theme: theme, contrast: contrast, type: type)
            .map { "\($0.0):\($0.1);" }
            .joined()
        return ":root{color-scheme:\(scheme == .dark ? "dark" : "light");\(painted)}"
    }

    /// The script that puts `rule` into the page's `#dot-theme` style. It runs in
    /// WebKit's isolated client world, so the page's own scripts cannot call it; the values are the app's alone. It
    /// evaluates to whether the page had the style element to paint.
    static func script(rule: String) -> String {
        let escaped: String =
            rule
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
            .replacingOccurrences(of: "\n", with: "\\n")
        return """
            (() => {
              const style = document.getElementById("dot-theme");
              if (style === null) return false;
              style.textContent = "\(escaped)";
              return true;
            })();
            """
    }

    // MARK: The app's tokens

    /// The four palettes, by the appearance and the Increase Contrast setting on screen.
    private static func variant(scheme: ColorScheme, contrast: ColorSchemeContrast) -> PaletteVariant {
        let variant: PaletteVariant =
            switch (scheme == .dark, contrast == .increased) {
            case (true, true): .darkIncreased
            case (true, false): .dark
            case (false, true): .lightIncreased
            case (false, false): .light
            }
        return variant
    }

    /// The chart palette, in the web's order: eight series hues, the one-hue ramp, the diverging poles and the gain and
    /// loss. A page's chart reads as a chart card's does (item 2116).
    private static func chartTokens(dark: Bool) -> [(String, String)] {
        let tone: (ChartTone) -> (String, String) = { ($0.token, hex(dark ? $0.dark : $0.light)) }
        return ChartPalette.series.map(tone) + ChartPalette.sequential.map(tone) + ChartPalette.diverging.map(tone)
            + [ChartPalette.gain, ChartPalette.loss].map(tone)
    }

    /// The nine sizes of the type scale with their leadings, scaled by the phone's text size as `TypeRoleModifier`
    /// scales a role, and the weights and tracking the page's headings and labels are drawn with.
    private static func typeTokens(_ type: DynamicTypeSize) -> [(String, String)] {
        let roles: [(String, TypeRole)] = [
            ("3xs", .micro), ("2xs", .micro), ("xs", .caption), ("sm", .label), ("ui", .footnote),
            ("md", .body), ("lg", .headline), ("xl", .title), ("2xl", .largeTitle),
        ]
        var tokens: [(String, String)] = []
        for (name, role) in roles {
            let metrics: (size: CGFloat, lineHeight: CGFloat) = role.scaled(at: type)
            tokens.append(("--text-\(name)", px(metrics.size)))
            tokens.append(("--leading-\(name)", px(metrics.lineHeight)))
        }
        return tokens + [
            ("--weight-text", "400"),
            ("--weight-label", "500"),
            ("--weight-title", "600"),
            ("--tracking-title", "-0.01em"),
            ("--tracking-caps", "0.04em"),
        ]
    }

    /// The spacing rhythm of `Space` and the corners of `Radius` (all drawn `.continuous`): a page's paragraphs, tables,
    /// boxes and callout sit on the app's own. The web's half step is the app's smallest, `--space-4` the page's gutter,
    /// and `--pad-card` a card's padding.
    private static func spaceTokens() -> [(String, String)] {
        [
            ("--space-half", px(Space.xxs)),
            ("--space-1", px(Space.xxs)),
            ("--space-2", px(Space.xs)),
            ("--space-3", px(Space.s)),
            ("--space-4", px(Space.gutter)),
            ("--space-5", px(Space.l)),
            ("--space-6", px(Space.xl)),
            ("--pad-card", px(Space.m)),
            ("--radius-xs", px(Radius.inner)),
            ("--radius-sm", px(Radius.inner)),
            ("--radius-control", px(Radius.inner)),
            ("--radius-lg", px(Radius.bubble)),
            ("--radius-section", px(Radius.section)),
        ]
    }

    private static func channel(_ value: Double) -> Int { Int((min(1, max(0, value)) * 255).rounded()) }

    private static func hex(_ color: RGB) -> String {
        String(format: "#%02X%02X%02X", channel(color.red), channel(color.green), channel(color.blue))
    }

    private static func rgba(_ color: RGB, _ alpha: Double) -> String {
        let hundredths: Int = Int((min(1, max(0, alpha)) * 100).rounded())
        let opacity: String = hundredths >= 100 ? "1" : (hundredths < 10 ? "0.0\(hundredths)" : "0.\(hundredths)")
        return "rgba(\(channel(color.red)), \(channel(color.green)), \(channel(color.blue)), \(opacity))"
    }

    /// A length in CSS pixels, with no trailing `.0`: 16, 10.5 and 1.75 as the tokens are kept.
    private static func px(_ value: CGFloat) -> String {
        let rounded: CGFloat = (value * 100).rounded() / 100
        return rounded == rounded.rounded() ? "\(Int(rounded))px" : "\(rounded)px"
    }
}
