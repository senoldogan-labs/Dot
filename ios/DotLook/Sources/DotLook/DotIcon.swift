import OSLog
import SwiftUI

/// Dot's outline icons (item 3066): the 65 template assets item 3056 shipped in `Icons.xcassets`, one case each, the
/// raw value the asset's name. Every asset is a 24 pt vector drawn with a 1.75 pt stroke and round caps, marked as a
/// template in the catalogue, so the foreground style a view sets is the colour it draws in, in light and dark alike.
/// The licence ships beside them (`LICENSE-lucide.txt` in the bundle; the tests hold it there).
///
/// Nothing draws these yet: the apps still use system symbols, and the integration items swap them over. The mapping
/// from every system symbol the apps use today to a case here (or to keeping the symbol, with the reason) is in
/// `roadmap/3066.md`.
public enum DotIcon: String, CaseIterable, Sendable {
    case alarmClock = "alarm-clock"
    case appWindow = "app-window"
    case arrowUp = "arrow-up"
    case bell
    case brush
    case building2 = "building-2"
    case calendar
    case check
    case chevronDown = "chevron-down"
    case chevronLeft = "chevron-left"
    case chevronRight = "chevron-right"
    case chevronsUpDown = "chevrons-up-down"
    case circleAlert = "circle-alert"
    case circleDot = "circle-dot"
    case circlePlay = "circle-play"
    case clock
    case clock3 = "clock-3"
    case dollarSign = "dollar-sign"
    case ellipsis
    case ellipsisVertical = "ellipsis-vertical"
    case fileText = "file-text"
    case fingerprintPattern = "fingerprint-pattern"
    case globe
    case hand
    case heart
    case heartFilled = "heart-filled"
    case keyRound = "key-round"
    case laptop
    case lightbulb
    case list
    case listChecks = "list-checks"
    case lock
    case maximize2 = "maximize-2"
    case menu
    case messageCircle = "message-circle"
    case messageCircleFilled = "message-circle-filled"
    case messageSquareWarning = "message-square-warning"
    case mic
    case monitor
    case moon
    case newspaper
    case palette
    case panelRight = "panel-right"
    case pencil
    case plug
    case plus
    case refreshCw = "refresh-cw"
    case scanFace = "scan-face"
    case search
    case settings
    case shapes
    case share
    case shieldCheck = "shield-check"
    case smartphone
    case squareCheck = "square-check"
    case squarePen = "square-pen"
    case squarePlus = "square-plus"
    case sun
    case userPlus = "user-plus"
    case users
    case vibrate
    case wallet
    case x
    case zap
    case zapFilled = "zap-filled"

    /// The size every asset is drawn at, and the size `view(size:)` is asked for unless a context says otherwise.
    public static let standardSize: CGFloat = 24

    /// The stroke the assets are drawn with, in points at `standardSize`. It is baked into the vectors; a view that
    /// draws an icon larger gets a proportionally heavier stroke, as a scaled symbol would.
    public static let strokeWidth: CGFloat = 1.75

    /// The icon as a template image at its natural 24 pt, tinted by the foreground style where it is drawn. A bundle
    /// that cannot be found is logged once and draws nothing, as the mascot's still does, rather than stopping the app
    /// the way `Bundle.module` would in the Mac window's dynamic library.
    public var image: Image {
        Image(rawValue, bundle: Self.bundle).renderingMode(.template)
    }

    /// The icon drawn at `size` points square, hidden from VoiceOver: the row or button around it names it, as the
    /// system symbols it replaces are hidden today. The hit target is the caller's, never the glyph's.
    public func view(size: CGFloat) -> some View {
        image
            .resizable()
            .scaledToFit()
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }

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
