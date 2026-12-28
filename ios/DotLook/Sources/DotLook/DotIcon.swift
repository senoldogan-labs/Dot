import OSLog
import SwiftUI
#if canImport(UIKit)
    import UIKit
#endif

/// Every icon Dot draws (item 4361): the symbols of `Icons.xcassets`, one case each, the raw value the asset's name. All
/// are drawn with one pen, a round 2.6 of a 24 grid, by `ios/DotLook/scripts/icons.py` from Lucide (ISC licence, in
/// `Resources/LICENSE-lucide.txt`). A "Filled" one is the same shape filled, for a thing that is on.
public enum DotIcon: String, CaseIterable, Sendable {
    case aLargeSmall = "a-large-small"
    case appWindow = "app-window"
    case arrowDown = "arrow-down"
    case arrowLeft = "arrow-left"
    case arrowLeftRight = "arrow-left-right"
    case arrowRight = "arrow-right"
    case arrowRightToLine = "arrow-right-to-line"
    case arrowUp = "arrow-up"
    case arrowUpDown = "arrow-up-down"
    case arrowUpRight = "arrow-up-right"
    case audioLines = "audio-lines"
    case badgeCheck = "badge-check"
    case bell
    case bellDot = "bell-dot"
    case bellOff = "bell-off"
    case bookOpen = "book-open"
    case bookmark
    case bookmarkFilled = "bookmark-filled"
    case brain
    case cable
    case calendar
    case calendarClock = "calendar-clock"
    case camera
    case chartColumn = "chart-column"
    case check
    case chevronDown = "chevron-down"
    case chevronLeft = "chevron-left"
    case chevronRight = "chevron-right"
    case chevronUp = "chevron-up"
    case chevronsUpDown = "chevrons-up-down"
    case circle
    case circleAlert = "circle-alert"
    case circleArrowDown = "circle-arrow-down"
    case circleArrowRight = "circle-arrow-right"
    case circleCheck = "circle-check"
    case circleDashed = "circle-dashed"
    case circleEllipsis = "circle-ellipsis"
    case circleFilled = "circle-filled"
    case circleMinus = "circle-minus"
    case circlePause = "circle-pause"
    case circlePlay = "circle-play"
    case circlePlus = "circle-plus"
    case circleQuestionMark = "circle-question-mark"
    case circleStop = "circle-stop"
    case circleUserRound = "circle-user-round"
    case circleX = "circle-x"
    case clipboardList = "clipboard-list"
    case clipboardPaste = "clipboard-paste"
    case clock
    case codeXml = "code-xml"
    case coffee
    case contrast
    case copy
    case cornerDownLeft = "corner-down-left"
    case cornerDownRight = "corner-down-right"
    case cornerUpRight = "corner-up-right"
    case cpu
    case creditCard = "credit-card"
    case delete
    case download
    case ellipsis
    case eye
    case eyeOff = "eye-off"
    case file
    case fileImage = "file-image"
    case filePlus = "file-plus"
    case fileQuestionMark = "file-question-mark"
    case fileSearch = "file-search"
    case fileText = "file-text"
    case film
    case folder
    case funnel
    case funnelFilled = "funnel-filled"
    case gauge
    case gitBranch = "git-branch"
    case globe
    case graduationCap = "graduation-cap"
    case hammer
    case hand
    case hardDrive = "hard-drive"
    case headphones
    case heartPulse = "heart-pulse"
    case history
    case hourglass
    case idCard = "id-card"
    case image
    case images
    case inbox
    case info
    case keyRound = "key-round"
    case keyboard
    case keyboardOff = "keyboard-off"
    case laptop
    case layers
    case layoutGrid = "layout-grid"
    case layoutList = "layout-list"
    case lightbulb
    case link
    case list
    case listChecks = "list-checks"
    case listOrdered = "list-ordered"
    case listTree = "list-tree"
    case lock
    case mail
    case mailOpen = "mail-open"
    case mailPlus = "mail-plus"
    case maximize2 = "maximize-2"
    case memoryStick = "memory-stick"
    case menu
    case messageCircle = "message-circle"
    case messageCircleCheck = "message-circle-check"
    case messageCircleMore = "message-circle-more"
    case messageCirclePlus = "message-circle-plus"
    case messageCircleQuestionMark = "message-circle-question-mark"
    case messageCircleWarning = "message-circle-warning"
    case messagesSquare = "messages-square"
    case mic
    case micOff = "mic-off"
    case monitor
    case monitorPlay = "monitor-play"
    case moon
    case mousePointerClick = "mouse-pointer-click"
    case network
    case octagonX = "octagon-x"
    case `package`
    case paintbrush
    case paperclip
    case pencil
    case phone
    case phoneOff = "phone-off"
    case pin
    case pinFilled = "pin-filled"
    case pinOff = "pin-off"
    case play
    case playFilled = "play-filled"
    case plug
    case plus
    case pointer
    case power
    case puzzle
    case qrCode = "qr-code"
    case radio
    case redo2 = "redo-2"
    case refreshCw = "refresh-cw"
    case reply
    case rotateCcwSquare = "rotate-ccw-square"
    case rotateCw = "rotate-cw"
    case rotateCwSquare = "rotate-cw-square"
    case scanEye = "scan-eye"
    case scanText = "scan-text"
    case search
    case send
    case server
    case settings
    case share
    case shield
    case shieldCheck = "shield-check"
    case skipForward = "skip-forward"
    case slidersHorizontal = "sliders-horizontal"
    case smartphone
    case smile
    case space
    case sparkle
    case sparkles
    case square
    case squareArrowOutUpRight = "square-arrow-out-up-right"
    case squareCheck = "square-check"
    case squareFilled = "square-filled"
    case squarePen = "square-pen"
    case squareTerminal = "square-terminal"
    case star
    case starFilled = "star-filled"
    case starOff = "star-off"
    case stethoscope
    case sun
    case table
    case target
    case terminal
    case textAlignEnd = "text-align-end"
    case textAlignStart = "text-align-start"
    case textCursor = "text-cursor"
    case timer
    case trash2 = "trash-2"
    case triangleAlert = "triangle-alert"
    case undo2 = "undo-2"
    case unplug
    case userRound = "user-round"
    case userRoundCheck = "user-round-check"
    case userRoundKey = "user-round-key"
    case userRoundPlus = "user-round-plus"
    case userRoundX = "user-round-x"
    case usersRound = "users-round"
    case vibrate
    case volume2 = "volume-2"
    case wandSparkles = "wand-sparkles"
    case waypoints
    case wifiLow = "wifi-low"
    case wifiOff = "wifi-off"
    case x
    case zap

    /// How much of its font's size an icon's square takes: at the size of the words beside it, it stands a little taller.
    public static let em: CGFloat = 1.2

    /// The icon as a symbol: it takes the font and the foreground style of where it is drawn, as a system symbol does, and
    /// its one weight at every font weight. A bundle that cannot be found is logged once and draws nothing, as the
    /// mascot's still does, rather than stopping the app the way `Bundle.module` would in the Mac window's dynamic library.
    /// VoiceOver passes over it: the row or button around it says what it is.
    public var image: Image {
        Image(decorative: rawValue, bundle: Self.bundle)
    }

    /// The icon beside a menu row's words, not marked as decoration: the system takes such a mark for the whole row, which then
    /// has no name for VoiceOver (item 4386). The words beside it are the row's name.
    public var menuImage: Image {
        Image(rawValue, bundle: Self.bundle)
    }

    /// The icon in a square of `size` points, hidden from VoiceOver: the row or button around it names it. The hit target
    /// is the caller's, never the glyph's.
    public func view(size: CGFloat) -> some View {
        image
            .font(.system(size: size / Self.em))
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }

    #if canImport(UIKit)
        /// The icon as a picture, for what is drawn outside SwiftUI; `nil` when the bundle does not hold it.
        public func picture(_ configuration: UIImage.SymbolConfiguration) -> UIImage? {
            UIImage(named: rawValue, in: Self.bundle, with: configuration)
        }
    #endif

    /// DotLook's resource bundle, found once through `LookResources`; `nil` (and one log line) when it is not in the
    /// app, so a missing bundle shows in the log instead of as a crash.
    static let bundle: Bundle? = {
        do throws(LookResourcesError) {
            return try LookResources.bundle()
        } catch {
            Logger(subsystem: "dev.dot.look", category: "icons")
                .error("icon bundle unavailable: \(error.description, privacy: .public)")
            return nil
        }
    }()
}
