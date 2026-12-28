import DotLook
import SwiftUI

/// Where a symbol stands decides its size. The pen is one everywhere (the owner's word of 2026-12-28, items 4361 and 4364:
/// bold, and a little larger than the words beside it), scaling with the text style beside them.
enum SymbolContext: String, CaseIterable, Sendable {
    /// The tab bar: drawn by the system; listed so the sample sheet shows the set.
    case tab
    /// A list row's leading glyph, in a 24 pt slot.
    case row
    /// A navigation bar or composer button.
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

    /// The square an icon stands in, before Dynamic Type scaling.
    var iconSize: CGFloat {
        switch self {
        case .tab: 24
        case .row: Metric.iconSlot
        case .toolbar: 24
        case .chevron: 15
        case .tool: 17
        case .status: 13
        case .feedback: 19
        case .empty: 28
        }
    }

    /// The text style the icon size scales with.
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
        case .tab: String(localized: "Tab bar", comment: "Symbol sample sheet: where the symbols stand")
        case .row: String(localized: "List rows", comment: "Symbol sample sheet: where the symbols stand")
        case .toolbar: String(localized: "Toolbar and composer", comment: "Symbol sample sheet: where the symbols stand")
        case .chevron: String(localized: "Disclosure", comment: "Symbol sample sheet: where the symbols stand")
        case .tool: String(localized: "Work log", comment: "Symbol sample sheet: where the symbols stand")
        case .status: String(localized: "Status", comment: "Symbol sample sheet: where the symbols stand")
        case .feedback: String(localized: "Toast and notice", comment: "Symbol sample sheet: where the symbols stand")
        case .empty: String(localized: "Empty states", comment: "Symbol sample sheet: where the symbols stand")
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

/// A symbol drawn in its context's size, scaled with its text style, hidden from VoiceOver (the row or button names it).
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
        AppGlyph(name: name, size: inDisc ? min(size, Self.largestInDisc) : size)
            .dynamicTypeSize(DynamicTypeSize.xSmall...(inDisc ? DynamicTypeSize.xxxLarge : DynamicTypeSize.accessibility5))
    }
}

/// One glyph by name in a square of a chosen size. Hidden from VoiceOver; the row or button around it names it.
struct AppGlyph: View {
    let name: String
    let size: CGFloat

    var body: some View {
        if let icon = AppSymbol.of(name) {
            icon.view(size: size)
        } else {
            Image(systemName: name).font(.system(size: size * 0.8, weight: .bold)).accessibilityHidden(true)
        }
    }
}

extension Image {
    /// Dot's drawing of the thing a system symbol's `pen` name stands for (`AppSymbol`); it takes a font, a colour and a
    /// place in a menu as the system's own symbol does.
    init(pen name: String) {
        self = AppSymbol.of(name)?.image ?? Image(systemName: name)
    }

    /// The same drawing beside a menu row's words (`DotIcon.menuImage`): every row of a `Menu` or a `.contextMenu` takes this
    /// one, as `init(pen:)` there leaves the row with no name for VoiceOver.
    init(menuPen name: String) {
        self = AppSymbol.of(name)?.menuImage ?? Image(systemName: name)
    }
}

extension Label where Title == Text, Icon == Image {
    init(_ title: String, pen: String) {
        self.init { Text(title) } icon: { Image(menuPen: pen) }
    }
}

extension Button where Label == SwiftUI.Label<Text, Image> {
    init(_ title: String, pen: String, role: ButtonRole? = nil, action: @escaping @MainActor () -> Void) {
        self.init(role: role, action: action) { SwiftUI.Label(title, pen: pen) }
    }
}

/// A button's words with their glyph before them (item 3067). The glyph is a little larger than the words and grows with the
/// text style they are set in. Inside a `Menu`, a `.contextMenu` or `.swipeActions` the scaled glyph of this label is
/// dropped: `AppMenuLabel` is for those.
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

/// A menu item's words with their glyph before them (item 3067): `AppLabel` for the sites SwiftUI turns into a native menu
/// or swipe item, which take their image only from a plain `Image`.
struct AppMenuLabel: View {
    let title: String
    let systemImage: String

    init(_ title: String, systemImage: String) {
        self.title = title
        self.systemImage = systemImage
    }

    var body: some View {
        Label { Text(title) } icon: { Image(menuPen: systemImage) }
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
        Image(menuPen: systemImage)
    }
}

/// What VoiceOver says of a menu line with a second line: the system reads the title of such a line alone (item 4154).
func menuLineWords(_ title: String, detail: String) -> String {
    ([title] + detail.split(separator: "\n").map(String.init)).joined(separator: ", ")
}

/// What Dot draws for a system symbol's name (items 3067 and 4361): the app says its icons by those names, and the table
/// lists every one it uses, in `ios/Next` and in what the engine hands it. A name that is not listed would draw as the
/// system's own symbol, in another pen, so `SymbolMappingTests` fails on one written in the app.
enum AppSymbol {
    static func of(_ name: String) -> DotIcon? { table[name] }

    static let table: [String: DotIcon] = [
        "apple.terminal": .squareTerminal,
        "arrow.clockwise": .rotateCw,
        "arrow.down": .arrowDown,
        "arrow.down.circle": .circleArrowDown,
        "arrow.forward.circle": .circleArrowRight,
        "arrow.left": .arrowLeft,
        "arrow.left.arrow.right": .arrowLeftRight,
        "arrow.right": .arrowRight,
        "arrow.right.to.line": .arrowRightToLine,
        "arrow.triangle.2.circlepath": .refreshCw,
        "arrow.triangle.branch": .gitBranch,
        "arrow.turn.down.right": .cornerDownRight,
        "arrow.turn.up.right": .cornerUpRight,
        "arrow.up": .arrowUp,
        "arrow.up.arrow.down": .arrowUpDown,
        "arrow.up.left.and.arrow.down.right": .maximize2,
        "arrow.up.right": .arrowUpRight,
        "arrow.up.right.square": .squareArrowOutUpRight,
        "arrow.uturn.backward": .undo2,
        "arrow.uturn.forward": .redo2,
        "arrowshape.turn.up.left": .reply,
        "bell": .bell,
        "bell.badge": .bellDot,
        "bell.slash": .bellOff,
        "bolt": .zap,
        "book": .bookOpen,
        "bookmark": .bookmark,
        "bookmark.fill": .bookmarkFilled,
        "brain": .brain,
        "bubble.left": .messageCircle,
        "bubble.left.and.bubble.right": .messagesSquare,
        "cable.connector": .cable,
        "calendar": .calendar,
        "calendar.badge.clock": .calendarClock,
        "camera": .camera,
        "camera.fill": .camera,
        "camera.viewfinder": .scanEye,
        "chart.bar": .chartColumn,
        "checklist": .listChecks,
        "checklist.checked": .listChecks,
        "checkmark": .check,
        "checkmark.circle": .circleCheck,
        "checkmark.circle.fill": .circleCheck,
        "checkmark.message": .messageCircleCheck,
        "checkmark.seal": .badgeCheck,
        "checkmark.seal.fill": .badgeCheck,
        "checkmark.shield": .shieldCheck,
        "checkmark.square.fill": .squareCheck,
        "chevron.down": .chevronDown,
        "chevron.left": .chevronLeft,
        "chevron.left.forwardslash.chevron.right": .codeXml,
        "chevron.right": .chevronRight,
        "chevron.up": .chevronUp,
        "chevron.up.chevron.down": .chevronsUpDown,
        "circle": .circle,
        "circle.dashed": .circleDashed,
        "circle.dotted": .circleDashed,
        "circle.fill": .circleFilled,
        "circle.lefthalf.filled": .contrast,
        "clock": .clock,
        "clock.arrow.circlepath": .history,
        "cpu": .cpu,
        "creditcard": .creditCard,
        "cup.and.saucer": .coffee,
        "cursorarrow.click": .mousePointerClick,
        "delete.left": .delete,
        "desktopcomputer": .monitor,
        "display": .monitor,
        "doc": .file,
        "doc.badge.plus": .filePlus,
        "doc.on.clipboard": .clipboardPaste,
        "doc.on.doc": .copy,
        "doc.questionmark": .fileQuestionMark,
        "doc.richtext": .fileImage,
        "doc.text": .fileText,
        "doc.text.magnifyingglass": .fileSearch,
        "doc.viewfinder": .scanText,
        "dot.radiowaves.left.and.right": .radio,
        "ellipsis": .ellipsis,
        "ellipsis.bubble": .messageCircleMore,
        "ellipsis.circle": .circleEllipsis,
        "envelope": .mail,
        "envelope.badge": .mailPlus,
        "envelope.open": .mailOpen,
        "exclamationmark.bubble": .messageCircleWarning,
        "exclamationmark.circle": .circleAlert,
        "exclamationmark.circle.fill": .circleAlert,
        "exclamationmark.triangle": .triangleAlert,
        "externaldrive": .hardDrive,
        "eye": .eye,
        "eye.slash": .eyeOff,
        "face.smiling": .smile,
        "film": .film,
        "folder": .folder,
        "forward.end": .skipForward,
        "gauge.with.dots.needle.100percent": .gauge,
        "gearshape": .settings,
        "globe": .globe,
        "graduationcap": .graduationCap,
        "hammer": .hammer,
        "hand.point.up.left": .pointer,
        "hand.raised": .hand,
        "hand.raised.fill": .hand,
        "hand.tap": .pointer,
        "headphones": .headphones,
        "heart.text.square": .heartPulse,
        "hourglass": .hourglass,
        "info.circle": .info,
        "internaldrive": .hardDrive,
        "iphone": .smartphone,
        "iphone.badge.exclamationmark": .smartphone,
        "iphone.radiowaves.left.and.right": .vibrate,
        "iphone.slash": .unplug,
        "key": .keyRound,
        "keyboard": .keyboard,
        "keyboard.chevron.compact.down": .keyboardOff,
        "laptopcomputer": .laptop,
        "line.3.horizontal": .menu,
        "line.3.horizontal.decrease": .funnel,
        "line.3.horizontal.decrease.circle.fill": .funnelFilled,
        "link": .link,
        "list.bullet": .list,
        "list.bullet.clipboard": .clipboardList,
        "list.bullet.indent": .listTree,
        "list.bullet.rectangle": .layoutList,
        "list.number": .listOrdered,
        "lock": .lock,
        "lock.shield": .shield,
        "macwindow": .appWindow,
        "magnifyingglass": .search,
        "memorychip": .memoryStick,
        "message": .messageCircle,
        "mic": .mic,
        "mic.fill": .mic,
        "mic.slash.fill": .micOff,
        "minus.circle": .circleMinus,
        "moon": .moon,
        "network": .network,
        "paintbrush": .paintbrush,
        "paperclip": .paperclip,
        "paperplane": .send,
        "pause.circle": .circlePause,
        "pencil": .pencil,
        "person": .userRound,
        "person.2": .usersRound,
        "person.3": .usersRound,
        "person.badge.key": .userRoundKey,
        "person.crop.circle": .circleUserRound,
        "person.crop.circle.badge.checkmark": .userRoundCheck,
        "person.crop.circle.badge.plus": .userRoundPlus,
        "person.crop.circle.badge.xmark": .userRoundX,
        "person.text.rectangle": .idCard,
        "phone": .phone,
        "phone.down.fill": .phoneOff,
        "photo": .image,
        "photo.on.rectangle": .images,
        "pin": .pin,
        "pin.fill": .pinFilled,
        "pin.slash": .pinOff,
        "play": .play,
        "play.circle": .circlePlay,
        "play.display": .monitorPlay,
        "play.fill": .playFilled,
        "plus": .plus,
        "plus.bubble": .messageCirclePlus,
        "plus.circle": .circlePlus,
        "plus.circle.fill": .circlePlus,
        "point.3.connected.trianglepath.dotted": .waypoints,
        "power": .power,
        "powerplug": .plug,
        "puzzlepiece": .puzzle,
        "puzzlepiece.extension": .puzzle,
        "qrcode.viewfinder": .qrCode,
        "questionmark.bubble": .messageCircleQuestionMark,
        "questionmark.circle": .circleQuestionMark,
        "questionmark.circle.fill": .circleQuestionMark,
        "rectangle.landscape.rotate": .rotateCwSquare,
        "rectangle.on.rectangle": .copy,
        "rectangle.portrait.rotate": .rotateCcwSquare,
        "return": .cornerDownLeft,
        "selection.pin.in.out": .textCursor,
        "server.rack": .server,
        "shield": .shield,
        "shippingbox": .package,
        "slider.horizontal.3": .slidersHorizontal,
        "sparkle": .sparkle,
        "sparkles": .sparkles,
        "speaker.wave.2": .volume2,
        "square": .square,
        "square.and.arrow.down": .download,
        "square.and.arrow.up": .share,
        "square.and.pencil": .squarePen,
        "square.grid.2x2": .layoutGrid,
        "square.on.square": .copy,
        "square.stack": .layers,
        "star": .star,
        "star.fill": .starFilled,
        "star.slash": .starOff,
        "stethoscope": .stethoscope,
        "stop.circle": .circleStop,
        "stop.circle.fill": .circleStop,
        "stop.fill": .squareFilled,
        "sun.max": .sun,
        "tablecells": .table,
        "target": .target,
        "terminal": .terminal,
        "text.alignleft": .textAlignStart,
        "text.bubble": .messageCircleMore,
        "text.line.last.and.arrowtriangle.forward": .textAlignEnd,
        "text.word.spacing": .space,
        "textformat.size": .aLargeSmall,
        "timer": .timer,
        "trash": .trash2,
        "tray": .inbox,
        "tray.full": .inbox,
        "wand.and.stars": .wandSparkles,
        "waveform": .audioLines,
        "wifi.exclamationmark": .wifiLow,
        "wifi.slash": .wifiOff,
        "xmark": .x,
        "xmark.circle": .circleX,
        "xmark.circle.fill": .circleX,
        "xmark.octagon": .octagonX,
    ]
}
