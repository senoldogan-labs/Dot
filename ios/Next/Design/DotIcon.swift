import SwiftUI

/// Dot Next's Lucide icon set (item 3269), the outline language of the old Max app: 85 SVGs in
/// `Resources/Assets.xcassets`, drawn on a 24 pt grid with a 2.25 pt stroke so they read bold beside semibold words.
/// The raw value is the imageset name; every imageset is a template SVG, so an icon takes the ink of its control.
/// `LICENSE-lucide.txt` in `Resources` holds the ISC licence. Gallery › Symbols shows every icon.
enum DotIcon: String, CaseIterable, Sendable {
    case alarmClock = "alarm-clock"
    case appWindow = "app-window"
    case arrowLeft = "arrow-left"
    case arrowRight = "arrow-right"
    case arrowUp = "arrow-up"
    case bell = "bell"
    case brush = "brush"
    case building2 = "building-2"
    case calendar = "calendar"
    case calendarClock = "calendar-clock"
    case camera = "camera"
    case check = "check"
    case chevronDown = "chevron-down"
    case chevronLeft = "chevron-left"
    case chevronRight = "chevron-right"
    case chevronsUpDown = "chevrons-up-down"
    case circleAlert = "circle-alert"
    case circleDot = "circle-dot"
    case circlePlay = "circle-play"
    case clock = "clock"
    case clock3 = "clock-3"
    case copy = "copy"
    case dollarSign = "dollar-sign"
    case download = "download"
    case ellipsis = "ellipsis"
    case ellipsisVertical = "ellipsis-vertical"
    case externalLink = "external-link"
    case fileSpreadsheet = "file-spreadsheet"
    case fileText = "file-text"
    case fingerprintPattern = "fingerprint-pattern"
    case globe = "globe"
    case hand = "hand"
    case heart = "heart"
    case heartFilled = "heart-filled"
    case image = "image"
    case info = "info"
    case keyRound = "key-round"
    case laptop = "laptop"
    case lightbulb = "lightbulb"
    case list = "list"
    case listChecks = "list-checks"
    case listOrdered = "list-ordered"
    case lock = "lock"
    case mapPin = "map-pin"
    case maximize2 = "maximize-2"
    case menu = "menu"
    case messageCircle = "message-circle"
    case messageCircleFilled = "message-circle-filled"
    case messageSquareWarning = "message-square-warning"
    case mic = "mic"
    case monitor = "monitor"
    case moon = "moon"
    case newspaper = "newspaper"
    case palette = "palette"
    case panelLeft = "panel-left"
    case panelRight = "panel-right"
    case paperclip = "paperclip"
    case pencil = "pencil"
    case pin = "pin"
    case play = "play"
    case plug = "plug"
    case plus = "plus"
    case presentation = "presentation"
    case refreshCw = "refresh-cw"
    case reply = "reply"
    case scanFace = "scan-face"
    case search = "search"
    case settings = "settings"
    case shapes = "shapes"
    case share = "share"
    case shieldCheck = "shield-check"
    case shoppingBag = "shopping-bag"
    case smartphone = "smartphone"
    case squareCheck = "square-check"
    case squarePen = "square-pen"
    case squarePlus = "square-plus"
    case sun = "sun"
    case userPlus = "user-plus"
    case users = "users"
    case vibrate = "vibrate"
    case video = "video"
    case wallet = "wallet"
    case x = "x"
    case zap = "zap"
    case zapFilled = "zap-filled"

    /// The stroke width of the shipped SVGs at 24 pt, in points.
    static let strokeWidth: CGFloat = 2.25

    /// The size the SVGs are drawn at, in points.
    static let renderedSize: CGFloat = 24

    /// The icon as a template image that follows the surrounding ink; VoiceOver skips it.
    var image: Image {
        Image(decorative: rawValue)
    }

    /// The icon at `size` points, scaled from its 24 pt canvas.
    func view(size: CGFloat = 24) -> some View {
        image.renderingMode(.template).resizable().scaledToFit().frame(width: size, height: size)
    }
}
