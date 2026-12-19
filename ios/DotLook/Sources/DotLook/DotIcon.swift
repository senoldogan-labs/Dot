import OSLog
import SwiftUI

/// Dot's own monochrome icons (items 3066 and 3341): the 69 template assets in `Icons.xcassets`, one case each, the
/// raw value the asset's name. Most are solid shapes with at most one lighter tone; simple glyphs are 2.4 pt strokes,
/// and some of those keep the earlier outline set's shapes, so its licence ships beside them (`LICENSE-lucide.txt`).
/// The system-symbol mapping is in `roadmap/3066.md`.
public enum DotIcon: String, CaseIterable, Sendable {
    case alarmClock = "alarm-clock"
    case appWindow = "app-window"
    case arrowUp = "arrow-up"
    case bell
    case bill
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
    case gift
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
    case morningBrief = "morning-brief"
    case newspaper
    case palette
    case panelRight = "panel-right"
    case pencil
    case plane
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
