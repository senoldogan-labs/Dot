import DotEngine
import SwiftUI
import UIKit

extension PaletteVariant {
    /// The palette a trait collection draws with: its appearance and its Increase Contrast setting.
    static func of(_ traits: UITraitCollection) -> PaletteVariant {
        let increased: Bool = traits.accessibilityContrast == .high
        switch (traits.userInterfaceStyle == .dark, increased) {
        case (true, true): return .darkIncreased
        case (true, false): return .dark
        case (false, true): return .lightIncreased
        case (false, false): return .light
        }
    }
}

/// The theme a trait collection draws with (item 2282): one trait, set on each window scene's `traitOverrides` from the
/// owner's choice, so that every `Tone` colour resolves again when it changes, as it does for the appearance, with no
/// view of its own reading it. Bridged to SwiftUI's environment as `appTheme`. The app uses the phone's family
/// until a saved choice is applied; the share extension explicitly sets its own Graphite override.
struct ThemeTrait: UITraitDefinition {
    static let defaultValue: AppTheme = .standard
    static let affectsColorAppearance: Bool = true
    static let name: String = "AppTheme"
    static let identifier: String = "dev.dotagent.phone.next.theme"
}

extension UITraitCollection {
    var appTheme: AppTheme { self[ThemeTrait.self] }
}

extension UIMutableTraits {
    var appTheme: AppTheme {
        get { self[ThemeTrait.self] }
        set { self[ThemeTrait.self] = newValue }
    }
}

/// The theme in SwiftUI's environment, read from (and written to) the trait.
struct AppThemeKey: UITraitBridgedEnvironmentKey {
    static let defaultValue: AppTheme = .standard

    static func read(from traitCollection: UITraitCollection) -> AppTheme { traitCollection.appTheme }

    static func write(to mutableTraits: inout UIMutableTraits, value: AppTheme) { mutableTraits.appTheme = value }
}

extension EnvironmentValues {
    var appTheme: AppTheme {
        get { self[AppThemeKey.self] }
        set { self[AppThemeKey.self] = newValue }
    }
}

/// The list row density in SwiftUI's environment (item 3554), set once at the root by `AppearancePreferences` from the
/// phone's own choice. Every row list reads it; the choice never goes to the Mac.
private struct ListDensityKey: EnvironmentKey {
    static let defaultValue: ListDensity = .comfortable
}

extension EnvironmentValues {
    var listDensity: ListDensity {
        get { self[ListDensityKey.self] }
        set { self[ListDensityKey.self] = newValue }
    }
}

/// The pure pitches of a density (`DotEngine`'s `listRowMetrics`) in SwiftUI's points (item 3554). The comfortable
/// values are the tokens the rows drew with before the choice: `Space.s`, `Metric.row`, `Metric.rowWithDescription`
/// and the 72 pt home pitch.
extension ListRowMetrics {
    var padding: CGFloat { CGFloat(rowPadding) }
    var rowHeight: CGFloat { CGFloat(rowMinHeight) }
    var describedHeight: CGFloat { CGFloat(describedMinHeight) }
    var homeHeight: CGFloat { CGFloat(homePitch) }
}

extension ListDensity {
    /// The row pitches this choice draws (item 3554).
    var metrics: ListRowMetrics { listRowMetrics(self) }
}

extension UIColor {
    convenience init(rgb: RGB) {
        self.init(red: rgb.red, green: rgb.green, blue: rgb.blue, alpha: 1)
    }

    /// A colour that follows the theme, the appearance and Increase Contrast, picked from the palette by `role`.
    static func dynamic(_ role: @escaping @Sendable (Palette) -> RGB) -> UIColor {
        UIColor { traits in UIColor(rgb: role(Palette.of(traits.appTheme, PaletteVariant.of(traits)))) }
    }
}

extension UIColor {
    /// A colour of the chat look (item 2997): `look` in a theme that has it (`AppTheme.hasChatLook`), `other` in the rest.
    static func dynamicChat(look: @escaping @Sendable (Palette) -> RGB, other: @escaping @Sendable (Palette) -> RGB) -> UIColor {
        UIColor { traits in
            let theme: AppTheme = traits.appTheme
            let palette: Palette = Palette.of(theme, PaletteVariant.of(traits))
            return UIColor(rgb: theme.hasChatLook ? look(palette) : other(palette))
        }
    }
}

/// The palette as SwiftUI colours. Every view draws with these and nothing else (no `Color.blue`, no system tints);
/// a provider's mark alone wears its brand colour, through `providerMark`.
enum Tone {
    static let ground: Color = Color(uiColor: .dynamic(\.ground))
    static let card: Color = Color(uiColor: .dynamic(\.card))
    static let nested: Color = Color(uiColor: .dynamic(\.nested))
    static let sheet: Color = Color(uiColor: .dynamic(\.sheet))
    /// The chat look (item 2997): what a chat is drawn on, the raised tone inside it (Dot's bubble, a card), and the owner's
    /// solid bubble with its words. The web's `--chat-bg`, `--chat-surface`, `--msg-me` and `--on-msg-me`.
    /// A theme that has no chat look draws them as before (the page, the card, the nested fill and the ink).
    static let chatGround: Color = Color(uiColor: .dynamicChat(look: \.chatGround, other: \.ground))
    static let chatCard: Color = Color(uiColor: .dynamicChat(look: \.chatCard, other: \.card))
    static let ownerBubble: Color = Color(uiColor: .dynamicChat(look: \.ownerBubble, other: \.nested))
    static let onOwnerBubble: Color = Color(uiColor: .dynamicChat(look: \.onOwnerBubble, other: \.text))
    /// The time and the ticks on the owner's bubble, and the ticks once the message was read (item 3801).
    static let ownerStamp: Color = Color(uiColor: .dynamicChat(look: \.ownerStamp, other: \.tertiary))
    static let ownerSeen: Color = Color(uiColor: .dynamicChat(look: \.ownerSeen, other: \.live))
    static let glassFallback: Color = Color(uiColor: .dynamic(\.glassFallback))
    static let text: Color = Color(uiColor: .dynamic(\.text))
    static let secondary: Color = Color(uiColor: .dynamic(\.secondary))
    static let tertiary: Color = Color(uiColor: .dynamic(\.tertiary))
    static let glyph: Color = Color(uiColor: .dynamic(\.glyph))
    static let action: Color = Color(uiColor: .dynamic(\.action))
    static let onAction: Color = Color(uiColor: .dynamic(\.onAction))
    static let warn: Color = Color(uiColor: .dynamic(\.warn))
    /// The attention block's surface (item 2777): the card with a trace of the warning tone, in every theme. Every mark that
    /// says something waits for the owner wears it, never a fixed amber (item 2890; the web's `--attention-surface`).
    static let attentionFill: Color = Color(uiColor: .dynamic(\.attentionFill))
    static let failure: Color = Color(uiColor: .dynamic(\.failure))
    /// A helper at work, on its row (item 1957).
    static let live: Color = Color(uiColor: .dynamic(\.live))
    /// The paper a store's product photo is shot on (item 2123): white in both looks, as the web's `--paper`, so that a
    /// photo's own white ground meets it with no edge.
    static let paper: Color = Color(uiColor: .white)
    /// The dark disc a control stands on over a picture or a live cast (item 3646): the same in every theme, as the
    /// picture under it does not follow the theme.
    static let overMedia: Color = Color.black.opacity(0.55)
    static let separator: Color = Color(
        uiColor: UIColor { traits in
            let palette: Palette = Palette.of(traits.appTheme, PaletteVariant.of(traits))
            return UIColor(rgb: palette.text).withAlphaComponent(palette.separatorOpacity)
        })

    /// A provider's mark in its brand colour (item 3568), as each palette can show it (`Palette.mark`). The rest are
    /// monochrome ink, and a provider with no mark of its own is quiet.
    static func providerMark(_ provider: String) -> Color {
        switch provider {
        case "anthropic", "claude_code":
            Color(uiColor: .dynamic { $0.mark(.clay) })
        case "google", "antigravity":
            Color(uiColor: .dynamic { $0.mark(.blue) })
        case "openai", "opencode", "opencode_go", "openrouter", "ollama":
            text
        default:
            secondary
        }
    }
}

/// Spacing on the reference's 3.5 pt rhythm, with the gutters the plan fixes (16 on a phone page, 14 in grouped lists).
enum Space {
    static let hair: CGFloat = 1
    static let xxs: CGFloat = 3.5
    static let xs: CGFloat = 7
    static let s: CGFloat = 10.5
    static let m: CGFloat = 14
    static let l: CGFloat = 17.5
    static let xl: CGFloat = 21
    static let xxl: CGFloat = 28
    /// The page's side margin on a phone.
    static let gutter: CGFloat = 16
    /// The inset of grouped lists and the gap between their sections.
    static let groupedGutter: CGFloat = 14
}

/// Corner radii, all drawn `.continuous`.
enum Radius {
    /// An inner element: a code block, a notice, a nested field.
    static let inner: CGFloat = 12
    /// A message's bubble (item 3801): a single line is close to a pill.
    static let message: CGFloat = 18
    /// An ask card, a notice of the chat.
    static let bubble: CGFloat = 20
    /// A grouped section, a card.
    static let section: CGFloat = 24
    /// The composer, and the ask card and the product sheet's box that stand with it. The phone keeps its round
    /// composer; only the desktop's composer has the small corner of an input (the owner, 2026-12-08).
    static let composer: CGFloat = 27
}

/// Sizes that are a contract: the 44 pt hit floor and the visual pitches of the reference's density (review S4).
enum Metric {
    /// The phone's 44 pt hit floor; `DotEngine`'s `ListRowMetrics.hit` holds the same number for list rows (item 3554).
    static let hit: CGFloat = 44
    /// The edge of a card and the line that parts what it holds.
    static let hair: CGFloat = 0.5
    static let row: CGFloat = 49
    static let rowWithDescription: CGFloat = 63
    /// A quiet line's visual pitch: a static work-log line, and a chip's pill drawn inside a `hit` target (item 3646).
    /// A row that answers a tap stands on `hit` or, in the work log, on `stepRow`, never on this.
    static let toolRow: CGFloat = 28
    /// The pitch of the work log's rows, which is also how tall each answers a tap (item 4036): on `hit` a run of steps
    /// was mostly empty. Rows stand on one another, so a taller target would take its neighbour's words.
    static let stepRow: CGFloat = 30
    static let iconSlot: CGFloat = 22
    static let sendDisc: CGFloat = 30
    /// The height of the inline navigation bar, on whose middle a chat's head is centred.
    static let navigationBar: CGFloat = 52
    /// The face at the head of a chat (item 2997).
    static let heroFace: CGFloat = 72
    /// The widest that a name and status word stand under the mascot: what the bar has room for in its middle between Back
    /// and the two controls on a 375 pt phone. Wider, the bar moves the whole head aside (item 4039).
    static let headerHeadWidth: CGFloat = 150
    static let floatingControl: CGFloat = 38.5
    /// Dot's mascot in the middle of a chat's header, on no glass at all: the character stands on the chat
    /// itself, bigger than the round glass circle it sat in before (item 3504), and larger still at the
    /// owner's ask (item 3605).
    static let headerMascot: CGFloat = 64
    /// How far the header's whole head — mascot, name and status word — stands below the bar's centre
    /// (items 3605 and 3629): lower, clear of the Dynamic Island and the status bar, so the mascot's whole
    /// animation shows while a run works, with the 44 pt target kept.
    static let headerMascotDrop: CGFloat = 28
    static let bubbleFraction: CGFloat = 0.85
    /// Dot's bubble may be wider than the owner's: its answers are longer, and fewer lines read faster (item 2122).
    static let answerBubbleFraction: CGFloat = 0.92
    /// A collapsed tool's expanded detail scrolls past this height.
    static let toolDetailMax: CGFloat = 210
}

/// The slot a row's leading mark stands in (item 4006): `Metric.iconSlot` wide at the default text size, and wider
/// as the text grows, the way the list rows' slot already scales, so a grown icon keeps its distance from the words
/// beside it. One shared width for the slot and for the indents under it, so the words of every row still start on
/// one line.
private struct IconSlot: ViewModifier {
    @ScaledMetric(relativeTo: .body) private var width: CGFloat = Metric.iconSlot

    func body(content: Content) -> some View {
        content.frame(width: width)
    }
}

/// The indent of what stands under a row's words, past the scaled slot and the gap beside it (item 4006).
private struct IconSlotIndent: ViewModifier {
    @ScaledMetric(relativeTo: .body) private var width: CGFloat = Metric.iconSlot

    func body(content: Content) -> some View {
        content.padding(.leading, width + Space.xs)
    }
}

extension View {
    /// Stand in the row's scaled icon slot (item 4006).
    func iconSlot() -> some View {
        modifier(IconSlot())
    }

    /// A lone line of the chat that takes a step row's room and answers a tap on `hit`, over the gap around it (item 4036).
    func loneStepLine() -> some View {
        padding(.vertical, (Metric.stepRow - Metric.hit) / 2)
    }

    /// Stand under a row's words, past its scaled icon slot (item 4006).
    func iconSlotIndent() -> some View {
        modifier(IconSlotIndent())
    }
}

/// The continuous rounded rectangle of a radius token.
func rounded(_ radius: CGFloat) -> RoundedRectangle {
    RoundedRectangle(cornerRadius: radius, style: .continuous)
}
