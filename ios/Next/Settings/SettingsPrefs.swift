import DotEngine
import SwiftUI
import UIKit

/// The phone's own preferences (Settings › General, Appearance, Chat): kept in `UserDefaults` under these keys, read
/// by the screens with `@AppStorage`. The values are the raw values of the enums below.
enum PrefKey {
    static let colorScheme: String = "colorScheme"
    static let textSize: String = "textSize"
    static let toolCallMode: String = "toolCallMode"
    static let responseStreaming: String = "responseStreaming"
    static let readingWidth: String = "readingWidth"
    static let timestampFormat: String = "timestampFormat"
    static let confirmDelete: String = "confirmDelete"
    static let haptics: String = "haptics"
    static let dictationLanguage: String = "dictationLanguage"
    /// The language answers are read aloud in (`SpokenLanguage`), absent until the owner chose (item 4134).
    static let spokenLanguage: String = "spokenLanguage"
    /// The identifier of the voice the owner chose to read with, absent for the best installed one.
    static let spokenVoice: String = "spokenVoice"
    /// The monospaced size of what a command or a tool said, in points; 0 follows the text size (item 1769).
    static let terminalFontSize: String = "terminalFontSize"
    /// This chat's sections: their order and which show, as JSON (`SectionChoice`, item 2174).
    static let chatSections: String = "chatSections"
    /// The monospaced size of code blocks and diffs, in points; 0 follows the text size (item 1769).
    static let codeFontSize: String = "codeFontSize"
    /// Whether a long line of code wraps instead of scrolling sideways (item 1769).
    static let codeWordBreak: String = "codeWordBreak"
    /// Whether a chat shows a run's steps (on, the default) or only the messages with one live line (item 1915).
    static let showSteps: String = "showSteps"
    /// Whether a chat with Dot shows Dot's mascot in its header (item 3009, on until turned off); the web keeps its
    /// own under `dot.mascot`, in the browser.
    static let showMascot: String = "showMascot"
    /// How large Dot's mascot stands in a chat with Dot (item 4064), a `MascotSize`; this phone only.
    static let mascotSize: String = "mascotSize"
    /// Whether Dot's mascot and the bots' faces move while they work (item 3548, on until turned off); the web keeps
    /// its own under `dot.characters`, in the browser. This phone only: it never goes to the Mac.
    static let movingFaces: String = "movingFaces"
    /// Whether the welcome of an empty Dot streamed already (item 2185): once, then at once, until a chat exists.
    static let welcomeStreamed: String = "welcomeStreamed"
    /// The theme the app draws in while the screen is light, an `AppTheme` id (item 2282); the web keeps its own
    /// under `dot.theme`, in the browser.
    static let theme: String = "theme"
    /// The theme for a dark screen, an `AppTheme` id (item 3552); absent, the dark screen draws the light pick, as
    /// the web's `dot.themeDark` does in the browser. This phone only: it never goes to the Mac.
    static let themeDark: String = "themeDark"
    /// Whether Dot's messages stand in a bubble or plain on the page (item 2283), a `DotMessageStyle`; the web keeps the
    /// same values under its own key (`dot.messageStyle`, in the browser).
    static let dotMessageStyle: String = "dotMessageStyle"
    /// The phone's copy of developer mode as the Mac last said it (item 3020): the Mac keeps the setting, and this copy
    /// draws the screens before the Mac answers.
    static let developerMode: String = "developerMode"
    /// The chat last open, as JSON (`LastChat`, item 3444): a cold launch opens it again.
    static let lastChat: String = "lastChat"
    /// Dot Next's start screen on a cold start (item 3619), the raw value of `StartScreenChoice`; this phone only.
    static let startScreen: String = "startScreen"
    /// Whether shaking the iPhone opens a problem report with a picture of the screen (item 3138, on until turned off).
    static let shakeToReport: String = "shakeToReport"
    /// Whether a run's alert shows even while its chat is on screen (item 3540, off until turned on; the web keeps
    /// its own under `dot.notify.always`, in the browser). This phone only: it never goes to the Mac.
    static let tellEvenInOpenChat: String = "tellEvenInOpenChat"
    /// Whether a chat shows a line for each action the reviewer approved (item 3541, off until turned on; the web keeps
    /// its own under `dot.autoLines`, in the browser). This phone only: it never goes to the Mac.
    static let showAutoLines: String = "showAutoLines"
    /// Whether a finished task in Hide all keeps its "Worked for …" line (item 3541, off until turned on; the web
    /// keeps its own under `dot.workTime`, in the browser). This phone only: it never goes to the Mac.
    static let showWorkTime: String = "showWorkTime"
    /// The key that sends with a hardware keyboard (item 3542), the raw value of `SendKey`: the web keeps its own
    /// under `dot.sendKey`, in the browser. This phone only: it never goes to the Mac.
    static let sendKey: String = "sendKey"
    /// The rows' density on this phone (item 3554), the raw value of `ListDensity`: the web keeps its own under
    /// `dot.density`, in the browser. This phone only: it never goes to the Mac.
    static let rowDensity: String = "rowDensity"
    /// Whether a new chat with Dot shows the day (item 3553, off until turned on; the web keeps its own under
    /// `dot.homeDay`, in the browser). This phone only: it never goes to the Mac.
    static let showHomeDay: String = "showHomeDay"
    /// The sections opened past their three rows on Home and in the chats list (item 3572), one key a section:
    /// `sectionOpened.` and the section's id; the web keeps its own under `dot.sideOpened`, in the browser.
    static func sectionOpened(_ section: String) -> String { "sectionOpened." + section }
    /// Whether a finished run's steps start folded (item 3575, on until turned off; the web keeps its own under
    /// `dot.foldSteps`, in the browser). This phone only: it never goes to the Mac.
    static let foldSteps: String = "foldSteps"
    /// Whether Home's first steps card was put away for good on this phone (item 3595); the web keeps its own
    /// under `dot.firstSteps`, in the browser. This phone only: it never goes to the Mac.
    static let firstStepsHidden: String = "firstStepsHidden"
}

/// The themes picked for a light screen and a dark one (item 3552, the web's `themePicks()`): the light pick always
/// names a theme (an unknown id is Obsidian, as before), and a dark pick of `nil` — no value kept, or one this build
/// does not know — follows the light pick.
struct ThemePicks: Equatable, Sendable {
    let light: AppTheme
    let dark: AppTheme?

    init(lightRaw: String, darkRaw: String?) {
        light = AppTheme.chosen(lightRaw)
        dark = darkRaw.flatMap { AppTheme(rawValue: $0) }
    }

    /// The theme drawn in `scheme`: the dark pick on a dark screen when one is kept, the light pick otherwise.
    func drawn(scheme: ColorScheme) -> AppTheme { scheme == .dark ? (dark ?? light) : light }
}

extension AppTheme {
    /// The theme's name in Settings › Appearance (Nord and Solarized stay in English there too).
    var title: String {
        switch self {
        case .obsidian: String(localized: "Obsidian", comment: "Appearance › Theme: a warm pearl action on Obsidian Dark, or Porcelain Light")
        case .neutral: String(localized: "Neutral", comment: "Appearance › Theme: Dot's own neutral grey theme")
        case .paper: String(localized: "Paper", comment: "Appearance › Theme: warm paper with a terracotta accent")
        case .clean: String(localized: "Clean", comment: "Appearance › Theme: near-white grey with a blue accent")
        case .rose: String(localized: "Rose", comment: "Appearance › Theme: blush whites with a raspberry accent")
        case .grove: String(localized: "Grove", comment: "Appearance › Theme: sage greys with an ochre accent")
        case .ocean: String(localized: "Ocean", comment: "Appearance › Theme: cool greys with a teal accent")
        case .ember: String(localized: "Ember", comment: "Appearance › Theme: warm stone with a rust accent")
        case .iris: String(localized: "Iris", comment: "Appearance › Theme: lavender greys with a magenta accent")
        case .midnight: String(localized: "Midnight", comment: "Appearance › Theme: ice-blue days and deep navy nights")
        case .nord: "Nord"
        case .solarized: "Solarized"
        case .sepia: String(localized: "Sepia", comment: "Appearance › Theme: old paper and coffee")
        case .forest: String(localized: "Forest", comment: "Appearance › Theme: moss and pine")
        case .graphite: String(localized: "Graphite", comment: "Appearance › Theme: neutral greys with a white action")
        case .highContrast: String(localized: "High contrast", comment: "Appearance › Theme: pure black and white, bold accents")
        }
    }
}

extension ListDensity {
    /// The choice's label in Settings › Appearance › Lists (item 3554).
    var title: String {
        switch self {
        case .comfortable: String(localized: "Comfortable", comment: "Appearance › Lists: room around every row (item 3554)")
        case .compact: String(localized: "Compact", comment: "Appearance › Lists: rows sit closer (item 3554)")
        }
    }

    /// What the choice does, under its label.
    var detail: String {
        switch self {
        case .comfortable: String(localized: "Room around every row.", comment: "Appearance › Lists: what Comfortable does (item 3554)")
        case .compact: String(localized: "Rows sit closer, for more on one screen.", comment: "Appearance › Lists: what Compact does (item 3554)")
        }
    }
}

extension SendKey {
    /// The choice's label in Settings › General › Messages: Apple's key names.
    var title: String {
        switch self {
        case .enter: String(localized: "Return", comment: "General › Messages: Return sends (item 3542)")
        case .modEnter: String(localized: "⌘Return", comment: "General › Messages: ⌘Return sends (item 3542)")
        }
    }

    /// What the choice does, under its label.
    var detail: String {
        switch self {
        case .enter: String(localized: "Return sends; Shift+Return breaks a line.", comment: "General › Messages: what Return does (item 3542)")
        case .modEnter: String(localized: "⌘Return sends; Return breaks a line.", comment: "General › Messages: what ⌘Return does (item 3542)")
        }
    }
}

/// How Dot's messages stand in a chat (item 2283): in a quiet bubble of their own (item 2122, the default) or plain on
/// the page, the words at the column's full width.
enum DotMessageStyle: String, CaseIterable, Sendable {
    case bubble
    case plain

    var title: String {
        switch self {
        case .bubble: String(localized: "In a bubble", comment: "Appearance › Dot's messages: each in a quiet bubble of its own")
        case .plain: String(localized: "Plain", comment: "Appearance › Dot's messages: no bubble, the words on the page at full width")
        }
    }

    /// The style kept under `raw`, the bubble when none is.
    static func chosen(_ raw: String) -> DotMessageStyle { DotMessageStyle(rawValue: raw) ?? .bubble }
}

/// Settings › Chat › Size (item 4064): how large Dot's mascot stands in a chat with Dot, its head and its empty chat.
/// Medium is the size it had before the setting.
enum MascotSize: String, CaseIterable, Sendable {
    case small
    case medium
    case large

    /// The mascot's side in the middle of the header, on no glass at all (items 3504 and 3605).
    var head: CGFloat {
        switch self {
        case .small: 48
        case .medium: 64
        case .large: 88
        }
    }

    /// The mascot's side in an empty chat.
    var hero: CGFloat {
        switch self {
        case .small: 56
        case .medium: 72
        case .large: 104
        }
    }

    /// How far the header's whole head (mascot, name and status word) stands below the bar's centre (items 3605 and
    /// 3629). The larger the mascot the lower, by half of what it grew, so its top stays clear of the status bar.
    var drop: CGFloat { head / 2 - 4 }

    var title: String {
        switch self {
        case .small: String(localized: "Small", comment: "Settings › Chat › Size: Dot's mascot small (item 4064)")
        case .medium: String(localized: "Medium", comment: "Settings › Chat › Size: Dot's mascot as it was (item 4064)")
        case .large: String(localized: "Large", comment: "Settings › Chat › Size: Dot's mascot large (item 4064)")
        }
    }
}

/// Light, dark, or as the iPhone is.
enum ColorSchemeChoice: String, CaseIterable, Sendable {
    case system
    case light
    case dark

    var scheme: ColorScheme? {
        switch self {
        case .system: nil
        case .light: .light
        case .dark: .dark
        }
    }

    var title: String {
        switch self {
        case .system: String(localized: "System", comment: "Appearance: follow the iPhone's light or dark look")
        case .light: String(localized: "Light", comment: "Appearance: the light look")
        case .dark: String(localized: "Dark", comment: "Appearance: the dark look")
        }
    }
}

/// The text size inside the app: the iPhone's own (Dynamic Type) or one of the sizes the slider names.
enum TextSizeChoice: String, CaseIterable, Sendable {
    case system
    case xSmall
    case small
    case medium
    case large
    case xLarge
    case xxLarge
    case xxxLarge

    /// The slider's steps, smallest first (the iPhone's own setting is a switch above it).
    static let steps: [TextSizeChoice] = [.xSmall, .small, .medium, .large, .xLarge, .xxLarge, .xxxLarge]

    var dynamicTypeSize: DynamicTypeSize? {
        switch self {
        case .system: nil
        case .xSmall: .xSmall
        case .small: .small
        case .medium: .medium
        case .large: .large
        case .xLarge: .xLarge
        case .xxLarge: .xxLarge
        case .xxxLarge: .xxxLarge
        }
    }

    /// The body text's size at this step, in points (the system's body style at that size, plus Dot's one point).
    var bodyPoints: Int {
        switch self {
        case .system, .large: 17
        case .xSmall: 14
        case .small: 15
        case .medium: 16
        case .xLarge: 19
        case .xxLarge: 21
        case .xxxLarge: 23
        }
    }
}

/// How a chat's clock reads.
enum TimestampFormat: String, CaseIterable, Sendable {
    /// As the iPhone's region and its 24-hour switch say.
    case system
    case twentyFour
    case twelve

    var title: String {
        switch self {
        case .system: String(localized: "As the iPhone", comment: "General › Timestamps: the iPhone's own 12 or 24-hour clock")
        case .twentyFour: String(localized: "24-hour", comment: "General › Timestamps: 14:05")
        case .twelve: String(localized: "12-hour", comment: "General › Timestamps: 2:05 PM")
        }
    }

    static func current(_ defaults: UserDefaults) -> TimestampFormat {
        TimestampFormat(rawValue: defaults.string(forKey: PrefKey.timestampFormat) ?? "") ?? .system
    }
}

/// A time of day in the chosen format (pure; the locale gives the AM/PM words and the digits).
func clockWords(_ date: Date, format: TimestampFormat, locale: Locale) -> String {
    switch format {
    case .system:
        return date.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(locale))
    case .twentyFour:
        return date.formatted(Date.VerbatimFormatStyle(format: "\(hour: .twoDigits(clock: .twentyFourHour, hourCycle: .zeroBased)):\(minute: .twoDigits)", timeZone: .current, calendar: .current).locale(locale))
    case .twelve:
        return date.formatted(Date.FormatStyle(date: .omitted, time: .omitted).hour(.defaultDigits(amPM: .abbreviated)).minute(.twoDigits).locale(locale))
    }
}

/// How wide a chat's prose runs on a wide screen (iPad), in characters of the body font per line (review S9: 60-75).
enum ReadingWidth: String, CaseIterable, Sendable {
    case narrow
    case standard
    case wide

    var charactersPerLine: Int {
        switch self {
        case .narrow: 60
        case .standard: 68
        case .wide: 75
        }
    }

    var title: String {
        switch self {
        case .narrow: String(localized: "Narrow", comment: "Appearance › Reading width: 60 characters a line")
        case .standard: String(localized: "Standard", comment: "Appearance › Reading width: 68 characters a line")
        case .wide: String(localized: "Wide", comment: "Appearance › Reading width: 75 characters a line")
        }
    }

    static func current(_ raw: String) -> ReadingWidth { ReadingWidth(rawValue: raw) ?? .standard }
}

/// The language dictation listens for.
enum DictationLanguage: String, CaseIterable, Sendable {
    /// The app's own language.
    case app
    case english
    case turkish

    /// The locale of the recognizer; the app's language for `.app`.
    func locale(app: Locale) -> Locale {
        switch self {
        case .app: app
        case .english: Locale(identifier: "en-US")
        case .turkish: Locale(identifier: "tr-TR")
        }
    }

    var title: String {
        switch self {
        case .app: String(localized: "The app's language", comment: "General › Voice › Dictation language: follow the app")
        case .english: String(localized: "English", comment: "A language's name")
        case .turkish: String(localized: "Turkish", comment: "A language's name")
        }
    }

    static func current(_ defaults: UserDefaults) -> DictationLanguage {
        DictationLanguage(rawValue: defaults.string(forKey: PrefKey.dictationLanguage) ?? "") ?? .app
    }
}

/// Applies the appearance preferences to everything beneath (the app's root). The theme drawn (item 3552: the light
/// or the dark pick, by the scheme on screen) goes on every window scene's trait overrides (`ThemeTrait`), so that
/// what the scene presents (sheets, alerts, UIKit's bars) draws in it too.
struct AppearancePreferences: ViewModifier {
    @AppStorage(PrefKey.colorScheme) private var schemeRaw: String = ColorSchemeChoice.system.rawValue
    @AppStorage(PrefKey.textSize) private var sizeRaw: String = TextSizeChoice.system.rawValue
    @AppStorage(PrefKey.theme) private var themeRaw: String = AppTheme.standard.rawValue
    @AppStorage(PrefKey.rowDensity) private var densityRaw: String = ListDensity.comfortable.rawValue
    @AppStorage(PrefKey.themeDark) private var themeDarkRaw: String?
    @Environment(\.dynamicTypeSize) private var systemSize: DynamicTypeSize
    /// The iPhone's own scheme: this modifier stands above its own `preferredColorScheme`, so the environment still
    /// says what the system says, and a forced choice must win over it below.
    @Environment(\.colorScheme) private var systemScheme: ColorScheme

    func body(content: Content) -> some View {
        let scheme: ColorSchemeChoice = ColorSchemeChoice(rawValue: schemeRaw) ?? .system
        let size: TextSizeChoice = TextSizeChoice(rawValue: sizeRaw) ?? .system
        let drawn: AppTheme = ThemePicks(lightRaw: themeRaw, darkRaw: themeDarkRaw).drawn(scheme: scheme.scheme ?? systemScheme)
        Group {
            if let fixed = size.dynamicTypeSize {
                content.preferredColorScheme(scheme.scheme).dynamicTypeSize(fixed)
            } else {
                content.preferredColorScheme(scheme.scheme)
            }
        }
        // The size the text areas (chat, list, details) count their steps from, whatever is presented above one another.
        .environment(\.appTextSize, size.dynamicTypeSize ?? systemSize)
        // The row density of every list (item 3554), from this phone's own choice; comfortable is today's rows.
        .environment(\.listDensity, ListDensity.chosen(densityRaw))
        // A system flip while the app is open (the choice System) moves the environment, so the drawn theme and the
        // trait move with it and every `Tone` colour resolves again.
        .onChange(of: drawn, initial: true) { _, theme in
            for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
                scene.traitOverrides.appTheme = theme
            }
        }
    }
}

extension View {
    func appearancePreferences() -> some View { modifier(AppearancePreferences()) }
}

/// The language Dot Next speaks (item 1966): the iPhone's, or English or Turkish whatever the iPhone's, as the web's
/// Settings › General chooses its own. Kept where iOS keeps an app's own language (the app's `AppleLanguages`, which
/// iOS Settings › Dot Next › Language writes too), so the strings of the catalog follow it from the next start.
enum AppLanguage: String, CaseIterable, Sendable {
    case iPhone
    case english = "en"
    case turkish = "tr"

    var title: String {
        switch self {
        case .iPhone: String(localized: "Same as the iPhone", comment: "General › Language: follow the iPhone's language")
        case .english: "English"
        case .turkish: "Türkçe"
        }
    }

    /// The choice kept in `defaults` (the app's own domain, not the global one), `.iPhone` when none is.
    static func chosen(_ defaults: UserDefaults) -> AppLanguage {
        chosen(kept: defaults.persistentDomain(forName: Bundle.main.bundleIdentifier ?? "")?["AppleLanguages"] as? [String] ?? [])
    }

    /// The choice the app's own `AppleLanguages` say (pure): its first language when the app speaks it, else the iPhone's.
    static func chosen(kept: [String]) -> AppLanguage {
        kept.first.flatMap { code in AppLanguage(rawValue: String(code.prefix(2))) } ?? .iPhone
    }

    /// Whether the app speaks the choice already (pure): the iPhone's always, another once the app started in it.
    func isSpoken(running: String) -> Bool { self == .iPhone || rawValue == running }

    /// Keeps the choice for the next start.
    func keep(_ defaults: UserDefaults) {
        switch self {
        case .iPhone: defaults.removeObject(forKey: "AppleLanguages")
        case .english, .turkish: defaults.set([rawValue], forKey: "AppleLanguages")
        }
    }
}

/// Whether a chat draws a run's words as they are written (item 4117). Off as shipped: a task's words appear once
/// they are whole, and the live line says Writing. The owner can turn streaming on in Appearance.
enum ChatStreaming {
    static let shipped: Bool = false
}
