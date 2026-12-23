import Foundation

/// An sRGB colour as plain numbers, so that contrast is measured by a pure function and a test, never by eye.
struct RGB: Equatable, Hashable, Sendable {
    let red: Double
    let green: Double
    let blue: Double

    init(hex: UInt32) {
        red = Double((hex >> 16) & 0xFF) / 255
        green = Double((hex >> 8) & 0xFF) / 255
        blue = Double(hex & 0xFF) / 255
    }

    init(red: Double, green: Double, blue: Double) {
        self.red = red
        self.green = green
        self.blue = blue
    }

    /// `self` at `alpha` (0 to 1) over `under`: the colour that shows.
    func over(_ under: RGB, alpha: Double) -> RGB {
        RGB(red: red * alpha + under.red * (1 - alpha), green: green * alpha + under.green * (1 - alpha), blue: blue * alpha + under.blue * (1 - alpha))
    }

    /// This colour with `share` (0 to 1) of `other` mixed in, channel by channel in sRGB, as the web's
    /// `color-mix(in srgb, this, other share)`.
    func mixed(with other: RGB, share: Double) -> RGB {
        other.over(self, alpha: share)
    }
}

/// WCAG 2 contrast, the one rule every ink of the app is held to.
enum Contrast {
    /// Relative luminance of an sRGB colour (WCAG 2.x).
    static func luminance(_ color: RGB) -> Double {
        func linear(_ channel: Double) -> Double {
            channel <= 0.04045 ? channel / 12.92 : pow((channel + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * linear(color.red) + 0.7152 * linear(color.green) + 0.0722 * linear(color.blue)
    }

    /// Contrast ratio from 1 to 21, whichever colour is the lighter.
    static func ratio(_ first: RGB, _ second: RGB) -> Double {
        let a: Double = luminance(first)
        let b: Double = luminance(second)
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }
}

/// The two appearances and the Increase Contrast setting: the four palettes the app draws with.
enum PaletteVariant: String, CaseIterable, Sendable {
    case light
    case dark
    case lightIncreased
    case darkIncreased
}

/// Appearance families: the shared theme ids keep their order and their colours. Obsidian is the phone's default;
/// its light variant is Porcelain. The colour scheme is a separate preference and still follows the system by default.
enum AppTheme: String, CaseIterable, Sendable {
    case neutral
    case paper
    case clean
    case rose
    case grove
    case ocean
    case ember
    case iris
    case midnight
    case nord
    case solarized
    case sepia
    case forest
    case graphite
    case highContrast = "contrast"
    case obsidian

    static let standard: AppTheme = .obsidian

    /// Whether a chat is drawn in the chat look (item 2997): Graphite's, and the web's Neutral, which the web draws it
    /// in; the other themes keep their own ground and bubbles in a chat.
    var hasChatLook: Bool { self == .graphite || self == .neutral }

    /// A saved id wins, including Graphite. An absent or unknown id draws the phone's default.
    static func chosen(_ raw: String) -> AppTheme { AppTheme(rawValue: raw) ?? standard }
}

/// Dot Next’s stable colour roles, shared by every family (item 3338). Each family provides light and dark
/// palettes, each with its own Increase Contrast step. Pick a family and variant with `Palette.of(_:_:)`.
///
/// - Surfaces: `ground` (pages), `card` (a standalone card AND a grouped section: one step for both, review S3),
///   `nested` (a fill inside a card and the pressed row: the owner's bubble, a code block, a chip), `sheet` (a
///   sheet's own ground), `glassFallback` (the opaque fill floating chrome uses under Reduce Transparency).
///   No surface has a stroke.
/// - Ink: `text`, `secondary`, `tertiary` (every one ≥ 4.5:1 on every surface), `glyph` (chevrons and decorative
///   symbols, ≥ 3:1). `action` is the primary control with `onAction` as its label: warm pearl on Obsidian Dark
///   (#E7D5C0 on #050608) and a darker warm action on Porcelain Light (#6D4C36 on #F6F6F8).
/// - Colour means three things only: `warn` (amber) = waits on you, `failure` (red) = failed, `live` (blue) = a helper
///   at work, on its row only (item 1957, the owner's reference of another coding agent's subagents); the run's own
///   work stays in the ink.
struct Palette: Equatable, Sendable {
    let ground: RGB
    let card: RGB
    let nested: RGB
    let sheet: RGB
    let glassFallback: RGB
    let text: RGB
    let secondary: RGB
    let tertiary: RGB
    let glyph: RGB
    let action: RGB
    let onAction: RGB
    let warn: RGB
    let warnFill: RGB
    let failure: RGB
    let live: RGB
    /// The opacity of `text` for a hairline in a dense list (≤ 6 %, plan §3); the only line the app draws.
    let separatorOpacity: Double

    /// The original Graphite palette of `variant`.
    static func of(_ variant: PaletteVariant) -> Palette {
        switch variant {
        case .light: light
        case .dark: dark
        case .lightIncreased: lightIncreased
        case .darkIncreased: darkIncreased
        }
    }

    static let dark: Palette = Palette(
        ground: RGB(hex: 0x121212), card: RGB(hex: 0x1F1F1F), nested: RGB(hex: 0x2C2C2E),
        sheet: RGB(hex: 0x181818), glassFallback: RGB(hex: 0x262626),
        text: RGB(hex: 0xF5F5F5), secondary: RGB(hex: 0xB0B0B0), tertiary: RGB(hex: 0x989898),
        glyph: RGB(hex: 0x808080), action: RGB(hex: 0xF5F5F5), onAction: RGB(hex: 0x121212),
        warn: RGB(hex: 0xF2BC4E), warnFill: RGB(hex: 0x3A2D10), failure: RGB(hex: 0xEE8480),
        live: RGB(hex: 0x5AB0F0), separatorOpacity: 0.06)

    /// Not the dark look inverted: a light grey ground with white cards above it, so a card is never darker than its
    /// ground and the groups read as tonal panels (review S3: white on the reference's light ground is 1.03:1).
    static let light: Palette = Palette(
        ground: RGB(hex: 0xF2F2F2), card: RGB(hex: 0xFFFFFF), nested: RGB(hex: 0xE9E9EB),
        sheet: RGB(hex: 0xF2F2F2), glassFallback: RGB(hex: 0xFAFAFA),
        text: RGB(hex: 0x0D0D0D), secondary: RGB(hex: 0x4A4A4A), tertiary: RGB(hex: 0x636363),
        glyph: RGB(hex: 0x7A7A7A), action: RGB(hex: 0x0D0D0D), onAction: RGB(hex: 0xFFFFFF),
        warn: RGB(hex: 0x7A4500), warnFill: RGB(hex: 0xF6E8CC), failure: RGB(hex: 0xB42318),
        live: RGB(hex: 0x0A5FB8), separatorOpacity: 0.06)

    /// Increase Contrast: the quiet tiers move toward the words, the surfaces spread a little further apart.
    static let darkIncreased: Palette = Palette(
        ground: RGB(hex: 0x000000), card: RGB(hex: 0x1C1C1C), nested: RGB(hex: 0x333336),
        sheet: RGB(hex: 0x111111), glassFallback: RGB(hex: 0x262626),
        text: RGB(hex: 0xFFFFFF), secondary: RGB(hex: 0xD0D0D0), tertiary: RGB(hex: 0xB8B8B8),
        glyph: RGB(hex: 0x9C9C9C), action: RGB(hex: 0xFFFFFF), onAction: RGB(hex: 0x000000),
        warn: RGB(hex: 0xFFC961), warnFill: RGB(hex: 0x3A2D10), failure: RGB(hex: 0xFF9A96),
        live: RGB(hex: 0x8CCBFF), separatorOpacity: 0.14)

    static let lightIncreased: Palette = Palette(
        ground: RGB(hex: 0xEBEBEB), card: RGB(hex: 0xFFFFFF), nested: RGB(hex: 0xDEDEE0),
        sheet: RGB(hex: 0xEBEBEB), glassFallback: RGB(hex: 0xFFFFFF),
        text: RGB(hex: 0x000000), secondary: RGB(hex: 0x2E2E2E), tertiary: RGB(hex: 0x454545),
        glyph: RGB(hex: 0x5C5C5C), action: RGB(hex: 0x000000), onAction: RGB(hex: 0xFFFFFF),
        warn: RGB(hex: 0x5E3500), warnFill: RGB(hex: 0xF6E8CC), failure: RGB(hex: 0x8F1B12),
        live: RGB(hex: 0x004A94), separatorOpacity: 0.14)
}

extension Palette {
    /// Whether this is a dark palette: the ink is lighter than the ground.
    var isDark: Bool { Contrast.luminance(text) > Contrast.luminance(ground) }

    /// What a chat is drawn on (item 2997, the owner's ask of 2026-12-09): the lightest tone in light (the card's white
    /// where the pages are grouped on a grey ground) and the page's own near black in dark. Made of the theme's own colours,
    /// so every theme and appearance has it; the web's `--chat-bg`.
    var chatGround: RGB { isDark ? ground : card }

    /// The raised tone inside a chat, the one step off `chatGround`: Dot's bubble, a card, the picker (the web's
    /// `--chat-surface`). In light it is the grey the pages' ground is, in dark the card's tone.
    var chatCard: RGB { isDark ? card : ground }

    /// The owner's bubble: the ink itself, black in light and white in dark, with `chatGround` for words (`onOwnerBubble`).
    var ownerBubble: RGB { text }
    var onOwnerBubble: RGB { chatGround }

    /// The time and the ticks on the owner's bubble (item 3801): its words' colour, quieter.
    var ownerStamp: RGB { onOwnerBubble.over(ownerBubble, alpha: 0.7) }

    /// The ticks of a message that was read: `live`'s blue of the opposite look, since the bubble is dark in light and light
    /// in dark.
    var ownerSeen: RGB { isDark ? Palette.light.live : Palette.dark.live }
}

extension Palette {
    /// The surface of an attention block (item 2777, the web's `--attention-surface`): the card with a trace (6 %) of the
    /// warning tone, made of the theme's own colours so that every theme and appearance has it with no value of its own.
    /// The text, the quiet ink and the warning tone read on it at 4.5:1 in every palette (`ContrastAudit`).
    var attentionFill: RGB { card.mixed(with: warn, share: 0.06) }
}

/// The two providers whose mark has a colour of its own (item 3568); the others are drawn in the palette's ink.
enum ProviderBrand: String, CaseIterable, Sendable {
    case clay
    case blue

    fileprivate func colour(isDark: Bool) -> RGB {
        switch self {
        case .clay: RGB(hex: 0xD97757)
        case .blue: RGB(hex: isDark ? 0x8AB4F8 : 0x4285F4)
        }
    }
}

/// The twelve body colours (`--character-*` of `themes.css`); ink, brown and cream follow the appearance so a body is
/// never the colour of the ground.
enum BotColour: String, CaseIterable, Sendable {
    case ink, brown, red, orange, amber, green, teal, blue, violet, pink, grey, cream

    func rgb(isDark: Bool) -> RGB {
        switch self {
        case .ink: RGB(hex: isDark ? 0xecebe6 : 0x0a0a0c)
        case .brown: RGB(hex: isDark ? 0xa8744c : 0x8b5e3c)
        case .red: RGB(hex: 0xe8483f)
        case .orange: RGB(hex: 0xf08a24)
        case .amber: RGB(hex: 0xf0b429)
        case .green: RGB(hex: 0x3ecf8e)
        case .teal: RGB(hex: 0x2fbfa0)
        case .blue: RGB(hex: 0x3b93f0)
        case .violet: RGB(hex: 0x8b5cf6)
        case .pink: RGB(hex: 0xe152b0)
        case .grey: RGB(hex: 0xa3a3a3)
        case .cream: RGB(hex: isDark ? 0xf1efe9 : 0xd9d4c6)
        }
    }
}

extension Palette {
    /// How much of a mark in the models' rail shows while its provider is not the chosen one.
    static let restingMark: Double = 0.9

    /// Every surface an ink may stand on.
    var surfaces: [(name: String, colour: RGB)] {
        [("ground", ground), ("card", card), ("nested", nested), ("sheet", sheet), ("glassFallback", glassFallback)]
    }

    /// A provider's mark (item 3697): its brand colour with as little of the ink mixed in as lets it be told from every
    /// surface at 3:1, also while it rests. So every theme and Increase Contrast have it with no value of their own.
    func mark(_ brand: ProviderBrand) -> RGB {
        readable(brand.colour(isDark: isDark), alpha: Palette.restingMark)
    }

    /// A bot's body at the size of a symbol (item 3698), where a pale one is lost on a pale surface: its colour by the
    /// same rule as a provider's mark.
    func smallBody(_ colour: BotColour) -> RGB { readable(colour.rgb(isDark: isDark), alpha: 1) }

    /// `own` with as little of the ink mixed in as lets it be told from every surface at 3:1 while `alpha` of it shows.
    private func readable(_ own: RGB, alpha: Double) -> RGB {
        let shares: [Double] = (0...20).map { Double($0) / 20 }
        let found: RGB? = shares.lazy.map { own.mixed(with: text, share: $0) }.first { ink in
            surfaces.allSatisfy { Contrast.ratio(ink.over($0.colour, alpha: alpha), $0.colour) >= ContrastAudit.glyphMinimum }
        }
        return found ?? text
    }
}

/// One measured pair: an ink over the surface it may be drawn on.
struct ContrastPair: Equatable, Sendable {
    let theme: AppTheme
    let variant: PaletteVariant
    let ink: String
    let surface: String
    let ratio: Double
    let minimum: Double

    var passes: Bool { ratio >= minimum }
}

/// The rendered combinations of a palette (review S3, "test rendered combinations"): every text ink on every surface,
/// every glyph ink on every surface, the action's label on the action, amber ink on the amber fill, the attention
/// block's inks on its surface, and the action as a
/// glyph (send disc, switch track) on the surfaces it sits on.
enum ContrastAudit {
    static let textMinimum: Double = 4.5
    static let glyphMinimum: Double = 3.0

    static func pairs(of theme: AppTheme, _ variant: PaletteVariant) -> [ContrastPair] {
        let palette: Palette = Palette.of(theme, variant)
        let texts: [(String, RGB)] = [
            ("text", palette.text), ("secondary", palette.secondary), ("tertiary", palette.tertiary),
            ("warn", palette.warn), ("failure", palette.failure), ("live", palette.live),
        ]
        let glyphs: [(String, RGB)] = [("glyph", palette.glyph), ("action", palette.action)]
        var result: [ContrastPair] = []
        for (surfaceName, surface) in palette.surfaces {
            for (inkName, ink) in texts {
                result.append(pair(theme, variant, inkName, ink, surfaceName, surface, textMinimum))
            }
            for (inkName, ink) in glyphs {
                result.append(pair(theme, variant, inkName, ink, surfaceName, surface, glyphMinimum))
            }
            // The providers' marks (item 3697), at rest too, when a little of the surface shows through them.
            for (inkName, ink) in ProviderBrand.allCases.map({ ($0.rawValue, palette.mark($0)) }) + [("quiet mark", palette.secondary)] {
                let resting: RGB = ink.over(surface, alpha: Palette.restingMark)
                result.append(pair(theme, variant, inkName, ink, surfaceName, surface, glyphMinimum))
                result.append(pair(theme, variant, "\(inkName) at rest", resting, surfaceName, surface, glyphMinimum))
            }
            // The bots' bodies at the size of a symbol (item 3698).
            for colour in BotColour.allCases {
                result.append(pair(theme, variant, "small \(colour.rawValue)", palette.smallBody(colour), surfaceName, surface, glyphMinimum))
            }
        }
        result.append(pair(theme, variant, "onAction", palette.onAction, "action", palette.action, textMinimum))
        result.append(pair(theme, variant, "warn", palette.warn, "warnFill", palette.warnFill, textMinimum))
        // The attention block (item 2777): its words, its title and its icon on its own surface.
        for (inkName, ink) in [("text", palette.text), ("secondary", palette.secondary), ("warn", palette.warn)] {
            result.append(pair(theme, variant, inkName, ink, "attentionFill", palette.attentionFill, textMinimum))
        }
        // The tab badge: the ground's colour on the amber.
        result.append(pair(theme, variant, "ground", palette.ground, "warn", palette.warn, textMinimum))
        return result
    }

    /// Every pair that fails its minimum, over the four palettes of every theme. Empty is the contract.
    static func failures() -> [ContrastPair] {
        AppTheme.allCases.flatMap { theme in PaletteVariant.allCases.flatMap { pairs(of: theme, $0) } }.filter { !$0.passes }
    }

    private static func pair(
        _ theme: AppTheme, _ variant: PaletteVariant, _ inkName: String, _ ink: RGB, _ surfaceName: String, _ surface: RGB,
        _ minimum: Double
    ) -> ContrastPair {
        ContrastPair(
            theme: theme, variant: variant, ink: inkName, surface: surfaceName, ratio: Contrast.ratio(ink, surface),
            minimum: minimum)
    }
}
