import DotLook
import SwiftUI

/// Where a symbol stands decides its size and weight: one weight per context (owner's decision D6, review S4),
/// monochrome, scaling with the text style beside them. The glyph itself is Dot's own icon where `AppSymbol` maps
/// the name to one (item 3067, from item 3066's table), and the system symbol where the table says to keep it.
enum SymbolContext: String, CaseIterable, Sendable {
    /// The tab bar: drawn by the system; listed so the sample sheet shows the set.
    case tab
    /// A list row's leading glyph, in a 24 pt slot.
    case row
    /// A navigation bar or composer button: semibold since item 2997 (the owner's ask of 2026-12-09: bold, heavier icons).
    case toolbar
    /// A disclosure chevron.
    case chevron
    /// A tool call's glyph in the work log.
    case tool
    /// A status word's mark.
    case status
    /// A toast or notice glyph.
    case feedback
    /// An empty state's still glyph, sized with its title.
    case empty

    var font: Font {
        switch self {
        case .tab: .system(.body, weight: .regular)
        case .row: .system(.body, weight: .regular)
        case .toolbar: .system(.body, weight: .semibold)
        case .chevron: .system(.footnote, weight: .semibold)
        case .tool: .system(.footnote, weight: .medium)
        case .status: .system(.caption2, weight: .semibold)
        case .feedback: .system(.callout, weight: .medium)
        case .empty: .system(.title3, weight: .regular)
        }
    }

    /// The point size a Dot icon draws at in this context, before Dynamic Type scaling: the row's is its 24 pt slot,
    /// the toolbar's a little over the text it stands beside, the chevron's and status mark's smaller, as the system
    /// symbols they replace draw at their context's font.
    var iconSize: CGFloat {
        switch self {
        case .tab: 24
        case .row: 24
        case .toolbar: 24
        case .chevron: 15
        case .tool: 17
        case .status: 13
        case .feedback: 19
        case .empty: 28
        }
    }

    /// The text style the icon size scales with, the one the context's font is set in.
    var textStyle: Font.TextStyle {
        switch self {
        case .tab, .row, .toolbar: .body
        case .chevron, .tool: .footnote
        case .status: .caption2
        case .feedback: .callout
        case .empty: .title3
        }
    }

    var title: String {
        switch self {
        case .tab: String(localized: "Tab bar · regular", comment: "Symbol sample sheet: a context and the symbol weight used there")
        case .row: String(localized: "List rows · regular", comment: "Symbol sample sheet: a context and the symbol weight used there")
        case .toolbar: String(localized: "Toolbar and composer · semibold", comment: "Symbol sample sheet: a context and the symbol weight used there")
        case .chevron: String(localized: "Disclosure · semibold", comment: "Symbol sample sheet: a context and the symbol weight used there")
        case .tool: String(localized: "Work log · medium", comment: "Symbol sample sheet: a context and the symbol weight used there")
        case .status: String(localized: "Status · semibold", comment: "Symbol sample sheet: a context and the symbol weight used there")
        case .feedback: String(localized: "Toast and notice · medium", comment: "Symbol sample sheet: a context and the symbol weight used there")
        case .empty: String(localized: "Empty states · regular", comment: "Symbol sample sheet: a context and the symbol weight used there")
        }
    }

    /// The symbols the app uses in this context.
    var symbols: [String] {
        switch self {
        case .tab: ["bubble.left.and.bubble.right", "person.2", "clock.arrow.circlepath", "gearshape"]
        case .row:
            [
                "desktopcomputer", "bell", "slider.horizontal.3", "textformat.size", "bubble.left", "cpu",
                "calendar.badge.clock", "list.bullet.rectangle", "brain", "puzzlepiece.extension", "lock.shield",
                "stop.circle", "heart.text.square", "info.circle",
            ]
        case .toolbar:
            [
                "square.and.pencil", "line.3.horizontal.decrease", "plus", "arrow.up", "stop.fill", "mic", "waveform",
                "xmark", "checkmark", "ellipsis", "phone", "phone.down.fill", "mic.fill", "mic.slash.fill",
            ]
        case .chevron: ["chevron.right", "chevron.down", "chevron.up"]
        case .tool:
            [
                "terminal", "doc.text", "pencil", "magnifyingglass", "globe", "camera.viewfinder",
                "cursorarrow.click", "keyboard", "macwindow", "envelope", "hourglass", "person.2", "list.bullet",
                "graduationcap", "xmark",
            ]
        case .status: ["circle.fill", "exclamationmark.circle.fill", "xmark.circle.fill", "checkmark.circle.fill"]
        case .feedback: ["checkmark.circle", "exclamationmark.triangle", "info.circle", "arrow.uturn.backward"]
        case .empty: ["bubble.left.and.bubble.right", "hand.raised", "arrow.triangle.2.circlepath", "circle.fill"]
        }
    }
}

/// A symbol drawn in its context's size and weight, hidden from VoiceOver (the row or button names it). A name
/// `AppSymbol` maps to a Dot icon draws that icon at the context's size, scaled with its text style; a name the
/// table keeps as a system symbol draws the system symbol at the context's font, as before.
struct Symbol: View {
    let name: String
    let context: SymbolContext
    @ScaledMetric private var size: CGFloat

    init(name: String, context: SymbolContext) {
        self.name = name
        self.context = context
        _size = ScaledMetric(wrappedValue: context.iconSize, relativeTo: context.textStyle)
    }

    /// The largest glyph of a toolbar's or the composer's button, whose disc is 44 pt at every text size (item 4147).
    private static let largestInDisc: CGFloat = 28

    var body: some View {
        let inDisc: Bool = context == .toolbar
        AppGlyph(name: name, size: inDisc ? min(size, Self.largestInDisc) : size, font: context.font)
            .dynamicTypeSize(DynamicTypeSize.xSmall...(inDisc ? DynamicTypeSize.xxxLarge : DynamicTypeSize.accessibility5))
    }
}

/// One glyph by name at a chosen size: Dot's icon where `AppSymbol` maps the name, the system symbol (at `font`)
/// where it does not. Hidden from VoiceOver; the row or button around it names it.
struct AppGlyph: View {
    let name: String
    let size: CGFloat
    var font: Font = .body

    var body: some View {
        switch AppSymbol.of(name) {
        case .icon(let icon, let rotation, let badge):
            icon.view(size: size)
                .rotationEffect(.degrees(rotation))
                .overlay(alignment: .topTrailing) {
                    if badge {
                        Circle().fill(.foreground)
                            .frame(width: size * 0.32, height: size * 0.32)
                    }
                }
                .accessibilityHidden(true)
        case .keepSF, nil:
            Image(systemName: name)
                .font(font)
                .symbolRenderingMode(.monochrome)
                .accessibilityHidden(true)
        }
    }
}

/// A button's words with their glyph before them (item 3067): what `Button` and `Label` drew from a
/// `systemImage:` name, drawn through `AppSymbol` instead, so a row, a pill and a toolbar button carry Dot's icon
/// where the table maps the name and the system symbol where it keeps it. The glyph is 22 pt at the body size and
/// grows with it, as the system symbol beside the words did; a site whose words are set smaller passes the text
/// style they are set in, and the glyph starts smaller and grows with that style instead. Inside a `Menu`, a
/// `.contextMenu` or `.swipeActions` this label's composed glyph would be dropped (see `AppMenuLabel`), so those
/// sites use that label, not this one.
struct AppLabel: View {
    let title: String
    let systemImage: String
    @ScaledMetric private var size: CGFloat

    init(_ title: String, systemImage: String, textStyle: Font.TextStyle) {
        self.title = title
        self.systemImage = systemImage
        let base: CGFloat =
            switch textStyle {
            case .caption, .caption2: 15
            case .footnote, .subheadline: 18
            default: 22
            }
        _size = ScaledMetric(wrappedValue: base, relativeTo: textStyle)
    }

    var body: some View {
        Label { Text(title) } icon: { AppGlyph(name: systemImage, size: size) }
    }
}

/// A menu item's words with their glyph before them (item 3067): `AppLabel` for the sites SwiftUI turns into a
/// native menu or swipe item — inside a `Menu`, a `.contextMenu` or `.swipeActions`, and in `ChoiceMenuRow`.
/// Those items take their image only from a plain `Image`; `AppGlyph`'s composed view (resizable, framed, rotated,
/// badged) is not carried over, so the item would show its title alone. The icon here is therefore the plain
/// template `DotIcon.image` where `AppSymbol.menuImage` maps the name to one, and the plain system symbol where
/// it does not.
struct AppMenuLabel: View {
    let title: String
    let systemImage: String

    init(_ title: String, systemImage: String) {
        self.title = title
        self.systemImage = systemImage
    }

    var body: some View {
        Label { Text(title) } icon: { AppSymbol.menuImage(systemImage) }
    }
}

/// A menu line with a quiet second line under its title ("Plan" over "1 of 3 done"), as the system draws one from two texts.
struct AppMenuDetailLabel: View {
    let title: String
    let detail: String
    let systemImage: String

    init(_ title: String, detail: String, systemImage: String) {
        self.title = title
        self.detail = detail
        self.systemImage = systemImage
    }

    var body: some View {
        Text(title)
        Text(detail)
        AppSymbol.menuImage(systemImage)
    }
}

/// What VoiceOver says of a menu line with a second line: the system reads the title of such a line alone (item 4154).
func menuLineWords(_ title: String, detail: String) -> String {
    ([title] + detail.split(separator: "\n").map(String.init)).joined(separator: ", ")
}

/// What a system symbol name the app uses draws as (item 3067): Dot's own icon, or the system symbol kept by
/// design. The table is item 3066's mapping (`roadmap/3066.md`) for every name the iPhone interface uses, plus
/// `checklist.checked`, `graduationcap` and `macwindow`, which that table missed. It is explicit, not a silent
/// fallback: a name that is not listed draws as a system symbol today, and `SymbolMappingTests` fails on any
/// `systemName`/`systemImage` literal in `ios/Next` the table does not list, so a new symbol cannot slip in
/// unmapped. Rotation is in degrees, for the arrows and chevron the set draws pointing the other way; `badge` is
/// the dot `bell.badge` carries, drawn over the bell.
enum AppSymbol: Equatable, Sendable {
    case icon(DotIcon, rotation: Double, badge: Bool)
    case keepSF

    static func of(_ name: String) -> AppSymbol? { table[name] }

    /// The Dot icon a native menu or swipe item can draw for `name`, or `nil` where the item keeps the system
    /// symbol: a mapping that needs a rotation (`arrow.down`, `arrow.up.right`, `chevron.up`) or the badge dot
    /// (`bell.badge`) cannot be carried by the plain `Image` those items take, so it keeps its system symbol in
    /// menus, as does every name the table keeps or does not list.
    static func menuIcon(_ name: String) -> DotIcon? {
        if case .icon(let icon, 0, false) = table[name] { icon } else { nil }
    }

    /// The plain image a native menu or swipe item draws for `name`: Dot's template icon where `menuIcon` maps
    /// the name to one, the system symbol otherwise. No frame, rotation or overlay: those are what the native
    /// item drops.
    static func menuImage(_ name: String) -> Image {
        menuIcon(name)?.image ?? Image(systemName: name)
    }

    static let table: [String: AppSymbol] = [
        "apple.terminal": .keepSF,
        "arrow.clockwise": .icon(.refreshCw, rotation: 0, badge: false),
        "arrow.down": .icon(.arrowUp, rotation: 180, badge: false),
        "arrow.down.circle": .keepSF,
        "arrow.forward.circle": .keepSF,
        "arrow.left": .icon(.arrowUp, rotation: 270, badge: false),
        "arrow.left.arrow.right": .keepSF,
        "arrow.right": .icon(.arrowUp, rotation: 90, badge: false),
        "arrow.right.to.line": .keepSF,
        "arrow.triangle.2.circlepath": .icon(.refreshCw, rotation: 0, badge: false),
        "arrow.triangle.branch": .keepSF,
        "arrow.turn.down.right": .keepSF,
        "arrow.turn.up.right": .keepSF,
        "arrow.up": .icon(.arrowUp, rotation: 0, badge: false),
        "arrow.up.arrow.down": .icon(.chevronsUpDown, rotation: 0, badge: false),
        "arrow.up.left.and.arrow.down.right": .icon(.maximize2, rotation: 0, badge: false),
        "arrow.up.right": .icon(.arrowUp, rotation: 45, badge: false),
        "arrow.up.right.square": .icon(.share, rotation: 0, badge: false),
        "arrow.uturn.backward": .keepSF,
        "arrow.uturn.forward": .keepSF,
        "arrowshape.turn.up.left": .keepSF,
        "bell": .keepSF,
        "bell.badge": .icon(.bell, rotation: 0, badge: true),
        "bell.slash": .keepSF,
        "bolt": .icon(.zap, rotation: 0, badge: false),
        "book": .icon(.fileText, rotation: 0, badge: false),
        "bookmark": .keepSF,
        "bookmark.fill": .keepSF,
        "brain": .keepSF,
        "bubble.left": .icon(.messageCircle, rotation: 0, badge: false),
        "bubble.left.and.bubble.right": .icon(.messageCircle, rotation: 0, badge: false),
        "cable.connector": .icon(.plug, rotation: 0, badge: false),
        "calendar": .icon(.calendar, rotation: 0, badge: false),
        "calendar.badge.clock": .icon(.calendar, rotation: 0, badge: false),
        "camera": .keepSF,
        "camera.fill": .keepSF,
        "camera.viewfinder": .keepSF,
        "chart.bar": .keepSF,
        "checklist": .icon(.listChecks, rotation: 0, badge: false),
        "checklist.checked": .icon(.listChecks, rotation: 0, badge: false),
        "checkmark": .icon(.check, rotation: 0, badge: false),
        "checkmark.circle": .icon(.check, rotation: 0, badge: false),
        "checkmark.circle.fill": .icon(.check, rotation: 0, badge: false),
        "checkmark.message": .icon(.messageCircle, rotation: 0, badge: false),
        "checkmark.seal": .icon(.shieldCheck, rotation: 0, badge: false),
        "checkmark.seal.fill": .icon(.shieldCheck, rotation: 0, badge: false),
        "checkmark.shield": .icon(.shieldCheck, rotation: 0, badge: false),
        "checkmark.square.fill": .icon(.squareCheck, rotation: 0, badge: false),
        "chevron.down": .icon(.chevronDown, rotation: 0, badge: false),
        "chevron.left": .icon(.chevronLeft, rotation: 0, badge: false),
        "chevron.left.forwardslash.chevron.right": .keepSF,
        "chevron.right": .icon(.chevronRight, rotation: 0, badge: false),
        "chevron.up": .icon(.chevronDown, rotation: 180, badge: false),
        "chevron.up.chevron.down": .icon(.chevronsUpDown, rotation: 0, badge: false),
        "circle": .keepSF,
        "circle.dashed": .keepSF,
        "circle.dotted": .keepSF,
        "circle.fill": .icon(.circleDot, rotation: 0, badge: false),
        "circle.lefthalf.filled": .keepSF,
        "clock": .keepSF,
        "clock.arrow.circlepath": .icon(.clock, rotation: 0, badge: false),
        "cpu": .keepSF,
        "creditcard": .icon(.wallet, rotation: 0, badge: false),
        "cup.and.saucer": .keepSF,
        "cursorarrow.click": .keepSF,
        "desktopcomputer": .icon(.monitor, rotation: 0, badge: false),
        "display": .keepSF,
        "doc": .icon(.fileText, rotation: 0, badge: false),
        "doc.badge.plus": .icon(.fileText, rotation: 0, badge: false),
        "doc.on.clipboard": .icon(.fileText, rotation: 0, badge: false),
        "delete.left": .keepSF,
        "doc.on.doc": .icon(.fileText, rotation: 0, badge: false),
        "doc.questionmark": .icon(.fileText, rotation: 0, badge: false),
        "doc.richtext": .icon(.fileText, rotation: 0, badge: false),
        "doc.text": .icon(.fileText, rotation: 0, badge: false),
        "doc.text.magnifyingglass": .keepSF,
        "doc.viewfinder": .keepSF,
        "dot.radiowaves.left.and.right": .icon(.vibrate, rotation: 0, badge: false),
        "ellipsis": .icon(.ellipsis, rotation: 0, badge: false),
        "ellipsis.circle": .icon(.ellipsis, rotation: 0, badge: false),
        "envelope": .keepSF,
        "envelope.badge": .keepSF,
        "envelope.open": .keepSF,
        "exclamationmark.bubble": .icon(.messageSquareWarning, rotation: 0, badge: false),
        "exclamationmark.circle": .icon(.circleAlert, rotation: 0, badge: false),
        "exclamationmark.circle.fill": .icon(.circleAlert, rotation: 0, badge: false),
        "exclamationmark.triangle": .icon(.circleAlert, rotation: 0, badge: false),
        "externaldrive": .keepSF,
        "eye": .keepSF,
        "eye.slash": .keepSF,
        "face.smiling": .keepSF,
        "film": .icon(.circlePlay, rotation: 0, badge: false),
        "folder": .keepSF,
        "forward.end": .keepSF,
        "gauge.with.dots.needle.100percent": .keepSF,
        "gearshape": .keepSF,
        "globe": .icon(.globe, rotation: 0, badge: false),
        "graduationcap": .keepSF,
        "hammer": .keepSF,
        "hand.point.up.left": .icon(.hand, rotation: 0, badge: false),
        "hand.raised": .icon(.hand, rotation: 0, badge: false),
        "hand.raised.fill": .icon(.hand, rotation: 0, badge: false),
        "hand.tap": .icon(.hand, rotation: 0, badge: false),
        "headphones": .keepSF,
        "heart.text.square": .icon(.heart, rotation: 0, badge: false),
        "hourglass": .icon(.clock, rotation: 0, badge: false),
        "info.circle": .keepSF,
        "internaldrive": .keepSF,
        "iphone": .icon(.smartphone, rotation: 0, badge: false),
        "iphone.badge.exclamationmark": .icon(.smartphone, rotation: 0, badge: false),
        "iphone.radiowaves.left.and.right": .keepSF,
        "iphone.slash": .icon(.smartphone, rotation: 0, badge: false),
        "key": .icon(.keyRound, rotation: 0, badge: false),
        "keyboard": .keepSF,
        "keyboard.chevron.compact.down": .keepSF,
        "laptopcomputer": .icon(.laptop, rotation: 0, badge: false),
        "line.3.horizontal": .icon(.menu, rotation: 0, badge: false),
        "line.3.horizontal.decrease": .keepSF,
        "line.3.horizontal.decrease.circle.fill": .keepSF,
        "link": .keepSF,
        "list.bullet": .icon(.list, rotation: 0, badge: false),
        "list.bullet.clipboard": .icon(.listChecks, rotation: 0, badge: false),
        "list.bullet.indent": .icon(.list, rotation: 0, badge: false),
        "list.bullet.rectangle": .icon(.list, rotation: 0, badge: false),
        "list.number": .icon(.list, rotation: 0, badge: false),
        "lock": .icon(.lock, rotation: 0, badge: false),
        "lock.shield": .icon(.shieldCheck, rotation: 0, badge: false),
        "macwindow": .icon(.appWindow, rotation: 0, badge: false),
        "magnifyingglass": .icon(.search, rotation: 0, badge: false),
        "memorychip": .keepSF,
        "message": .icon(.messageCircle, rotation: 0, badge: false),
        "mic": .icon(.mic, rotation: 0, badge: false),
        "mic.fill": .icon(.mic, rotation: 0, badge: false),
        "mic.slash.fill": .keepSF,
        "minus.circle": .keepSF,
        "moon": .icon(.moon, rotation: 0, badge: false),
        "network": .icon(.globe, rotation: 0, badge: false),
        "paintbrush": .keepSF,
        "paperplane": .icon(.arrowUp, rotation: 0, badge: false),
        "pause.circle": .keepSF,
        "pencil": .icon(.pencil, rotation: 0, badge: false),
        "person": .keepSF,
        "person.2": .icon(.users, rotation: 0, badge: false),
        "person.3": .icon(.users, rotation: 0, badge: false),
        "person.badge.key": .icon(.keyRound, rotation: 0, badge: false),
        "person.crop.circle": .keepSF,
        "person.crop.circle.badge.checkmark": .keepSF,
        "person.crop.circle.badge.plus": .icon(.userPlus, rotation: 0, badge: false),
        "person.crop.circle.badge.xmark": .keepSF,
        "person.text.rectangle": .keepSF,
        "phone": .keepSF,
        "phone.down.fill": .keepSF,
        "photo": .keepSF,
        "photo.on.rectangle": .keepSF,
        "pin": .keepSF,
        "pin.fill": .keepSF,
        "pin.slash": .keepSF,
        "play": .icon(.circlePlay, rotation: 0, badge: false),
        "play.circle": .icon(.circlePlay, rotation: 0, badge: false),
        "play.display": .icon(.monitor, rotation: 0, badge: false),
        "play.fill": .icon(.circlePlay, rotation: 0, badge: false),
        "plus": .icon(.plus, rotation: 0, badge: false),
        "plus.bubble": .icon(.messageCircle, rotation: 0, badge: false),
        "plus.circle": .icon(.plus, rotation: 0, badge: false),
        "plus.circle.fill": .icon(.plus, rotation: 0, badge: false),
        "point.3.connected.trianglepath.dotted": .keepSF,
        "power": .keepSF,
        "powerplug": .icon(.plug, rotation: 0, badge: false),
        "puzzlepiece": .icon(.plug, rotation: 0, badge: false),
        "puzzlepiece.extension": .icon(.plug, rotation: 0, badge: false),
        "qrcode.viewfinder": .keepSF,
        "questionmark.bubble": .icon(.messageCircle, rotation: 0, badge: false),
        "questionmark.circle": .keepSF,
        "questionmark.circle.fill": .keepSF,
        "rectangle.landscape.rotate": .keepSF,
        "rectangle.on.rectangle": .icon(.panelRight, rotation: 0, badge: false),
        "rectangle.portrait.rotate": .keepSF,
        "return": .keepSF,
        "selection.pin.in.out": .keepSF,
        "server.rack": .keepSF,
        "shield": .icon(.shieldCheck, rotation: 0, badge: false),
        "shippingbox": .keepSF,
        "slider.horizontal.3": .icon(.settings, rotation: 0, badge: false),
        "sparkle": .keepSF,
        "sparkles": .icon(.zap, rotation: 0, badge: false),
        "speaker.wave.2": .keepSF,
        "square": .keepSF,
        "square.and.arrow.down": .keepSF,
        "square.and.arrow.up": .icon(.share, rotation: 0, badge: false),
        "square.and.pencil": .icon(.squarePen, rotation: 0, badge: false),
        "square.grid.2x2": .icon(.shapes, rotation: 0, badge: false),
        "square.on.square": .icon(.fileText, rotation: 0, badge: false),
        "square.stack": .icon(.shapes, rotation: 0, badge: false),
        "star": .keepSF,
        "star.fill": .keepSF,
        "star.slash": .keepSF,
        "stethoscope": .keepSF,
        "stop.circle": .keepSF,
        "stop.circle.fill": .keepSF,
        "stop.fill": .keepSF,
        "sun.max": .icon(.sun, rotation: 0, badge: false),
        "target": .keepSF,
        "tablecells": .keepSF,
        "terminal": .keepSF,
        "text.alignleft": .icon(.list, rotation: 0, badge: false),
        "text.bubble": .icon(.messageCircle, rotation: 0, badge: false),
        "text.line.last.and.arrowtriangle.forward": .keepSF,
        "text.word.spacing": .keepSF,
        "textformat.size": .keepSF,
        "timer": .icon(.alarmClock, rotation: 0, badge: false),
        "trash": .keepSF,
        "tray": .keepSF,
        "tray.full": .keepSF,
        "wand.and.stars": .icon(.zap, rotation: 0, badge: false),
        "waveform": .keepSF,
        "wifi.exclamationmark": .keepSF,
        "wifi.slash": .keepSF,
        "xmark": .icon(.x, rotation: 0, badge: false),
        "xmark.circle": .icon(.x, rotation: 0, badge: false),
        "xmark.circle.fill": .icon(.x, rotation: 0, badge: false),
        "xmark.octagon": .icon(.circleAlert, rotation: 0, badge: false),
    ]
}
