import DotEngine
import SwiftUI

// A screen used by hand (items 4028 and 4090): upright, the picture stands over a row of the keys a phone lacks and a
// trackpad; on its side, it fills the height between two rails of buttons, so that no button covers it. "See and use the
// Mac" and a held run's page are both it.

/// What holds a screen by hand: the Mac (`MacControl`) or a run's page (`RunControl`).
@MainActor
protocol HandControl: CanvasControl, KeyTaker {
    /// Whether the screen is this phone's now.
    var holding: Bool { get }
    var latches: KeyLatches { get }
    /// Why the last touch did nothing, or what failed.
    var notice: String? { get }
    /// Bumped when a finger on the trackpad is ready to drag.
    var armed: Int { get }
    func latch(_ modifier: MacModifier)
    func press(_ key: RowKey)
    func pad(_ actions: [PadAction])
    func clearNotice()
}

/// What the screen says of itself and of its controls, and the names its tests know them by.
struct HandChrome {
    let title: String
    let status: String
    /// Which end of the status gives way when it does not fit.
    let statusCut: Text.TruncationMode
    /// What the keyboard key does while the keyboard is hidden.
    let typeLabel: String
    let keyboardID: String
    let menuLabel: String
    let menuID: String
    /// The button at the header's end, or the rail's, that gives the screen back.
    let giveBack: String
    let giveBackLabel: String
    let giveBackID: String
    let givingBack: Bool
}

/// The status of a screen that this phone uses.
var usingItWords: String {
    String(localized: "You are using it", comment: "Status under the Mac's name while the phone controls it")
}

struct HandScreen<Picture: View, Notices: View, Actions: View, Choices: View, Take: View, Foot: View>: View {
    let control: any HandControl
    let chrome: HandChrome
    /// Whether frames come now, for the dot beside the status.
    let live: Bool
    /// The link is away for a moment: the trackpad is faint.
    let reconnecting: Bool
    /// Whether a touch on the trackpad reaches the screen now, which its VoiceOver hint promises or not (item 4204).
    let reaches: Bool
    let pictureSize: CGSize
    let close: () -> Void
    let giveBack: () -> Void
    @ViewBuilder let picture: () -> Picture
    /// What is said over the trackpad, or over the picture's foot on its side.
    @ViewBuilder let notices: () -> Notices
    /// The menu's entries while held, above Rotate.
    @ViewBuilder let actions: () -> Actions
    /// The menu's entries below them.
    @ViewBuilder let choices: () -> Choices
    /// The rail's button and the foot while the screen is only watched.
    @ViewBuilder let take: () -> Take
    @ViewBuilder let foot: () -> Foot
    @Environment(\.verticalSizeClass) private var verticalSizeClass: UserInterfaceSizeClass?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var typeSize: DynamicTypeSize
    /// The trackpad says what it takes each time the screen is taken, until it is touched.
    @State private var padUsed: Bool = false
    @State private var typing: Bool = false
    @State private var width: CGFloat = 0

    private var wide: Bool { verticalSizeClass == .compact }

    var body: some View {
        VStack(spacing: 0) {
            if !wide { header }
            HStack(spacing: 0) {
                if wide { leadingRail }
                framedPicture
                if wide { trailingRail }
            }
            .layoutPriority(1)
            if control.holding {
                if !wide || typing {
                    MacKeyRow(control: control, typing: $typing, typeLabel: chrome.typeLabel, keyboardID: chrome.keyboardID)
                        .padding(.vertical, Space.xs)
                }
                if !wide { trackpad }
            }
            if !wide, !control.holding { foot() }
        }
        .onGeometryChange(for: CGFloat.self, of: { $0.size.width }, action: { width = $0 })
        .background(Color.black.ignoresSafeArea())
        .background { KeyCatcher(active: typing, taker: control).frame(width: 1, height: 1).opacity(0.01) }
        // What was dictated and not sent as the link goes, or while it is away, is dropped, never sent once it is back.
        .onChange(of: reconnecting) { _, _ in control.keys?.forget() }
        .environment(\.colorScheme, .dark)
        .statusBarHidden(control.holding || wide)
        .persistentSystemOverlays(control.holding ? .hidden : .automatic)
        .defersSystemGestures(on: control.holding ? .all : [])
        .animation(motionAnimation(.adjust, reduceMotion: reduceMotion), value: control.holding)
        .haptic(.medium, trigger: control.armed)
        .onChange(of: control.holding) { _, _ in
            typing = false
            padUsed = false
        }
    }

    private var framedPicture: some View {
        picture()
            .overlay(alignment: .bottom) { if wide { notices().padding(Space.s) } }
            .frame(maxWidth: .infinity, maxHeight: control.holding && !wide ? heldHeight : .infinity)
    }

    /// Held upright, the picture takes the height it needs at the screen's whole width, and the trackpad the rest.
    private var heldHeight: CGFloat {
        guard width > 0, pictureSize.width > 0, pictureSize.height > 0 else { return .infinity }
        return (width * pictureSize.height / pictureSize.width).rounded()
    }

    /// At the accessibility text sizes the title and the status have a row of their own, where they wrap.
    private var header: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            HStack(spacing: Space.s) {
                closeButton
                if !typeSize.isAccessibilitySize { titleAndStatus }
                Spacer(minLength: 0)
                if control.holding {
                    menu
                    giveBackButton
                } else {
                    rotateButton
                    menu
                }
            }
            .floatingControlGroup(spacing: Space.s)
            if typeSize.isAccessibilitySize { titleAndStatus }
        }
        .padding(.horizontal, Space.gutter)
        .padding(.vertical, Space.xs)
    }

    private var titleAndStatus: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(chrome.title).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(titleLines)
            HStack(spacing: 5) {
                LiveDot(live: live)
                Text(chrome.status).textRole(.caption).foregroundStyle(Tone.secondary).lineLimit(titleLines)
                    .truncationMode(chrome.statusCut).tabularNumbers()
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var titleLines: Int? { typeSize.isAccessibilitySize ? nil : 1 }

    private var leadingRail: some View {
        VStack(spacing: Space.s) {
            closeButton
            Spacer(minLength: 0)
            if !typing {  // the keyboard leaves room for one button on each side
                menu
                if !control.holding { rotateButton }
            }
        }
        .padding(.horizontal, Space.xs)
        .padding(.vertical, Space.s)
    }

    private var trailingRail: some View {
        VStack(spacing: Space.s) {
            if control.holding {
                if !typing {  // the row of keys has it then
                    ChromeButton(systemImage: "keyboard", label: chrome.typeLabel, action: { typing = true })
                        .accessibilityIdentifier(chrome.keyboardID)
                }
                Spacer(minLength: 0)
                giveBackButton
            } else {
                Spacer(minLength: 0)
                take()
                Spacer(minLength: 0)
            }
        }
        .padding(.horizontal, Space.xs)
        .padding(.vertical, Space.s)
    }

    private var trackpad: some View {
        ZStack {
            rounded(Radius.section).fill(Tone.card)
            if !padUsed {
                Text(String(
                    localized: "Slide: pointer · Tap: click · Hold: drag\nTwo fingers: slide to scroll, tap for right click",
                    comment: "On the trackpad for the Mac until it is touched; two lines"))
                    .textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center).padding(Space.m)
                    .accessibilityHidden(true)
            }
            MacTrackpad(control: control, reaches: reaches, used: { if !padUsed { padUsed = true } })
        }
        .overlay(alignment: .top) { notices().padding(Space.xs) }
        .padding(.horizontal, Space.s)
        .padding(.bottom, Space.xs)
        .frame(minHeight: 120, maxHeight: .infinity)
        .opacity(reconnecting ? 0.5 : 1)
    }

    /// Gives the screen back: at the same corner of the header or the rail as long as the phone has it, keyboard or not.
    private var giveBackButton: some View {
        Button(action: giveBack) {
            Text(chrome.giveBack)
                .textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(1).fixedSize()
                .padding(.horizontal, Space.m)
                .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                .interactiveGlass(in: Capsule())
        }
        .buttonStyle(.plain)
        .disabled(chrome.givingBack)
        .accessibilityLabel(chrome.giveBackLabel)
        .accessibilityIdentifier(chrome.giveBackID)
    }

    private var closeButton: some View {
        ChromeButton(systemImage: "xmark", label: String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet")) {
            // Closing gives the screen back: words that still wait are dropped with it.
            control.keys?.forget()
            close()
        }
    }

    private var rotateButton: some View {
        ChromeButton(
            systemImage: wide ? "rectangle.portrait.rotate" : "rectangle.landscape.rotate",
            label: rotateTitle, action: rotate)
    }

    private var rotateTitle: String {
        wide
            ? String(localized: "Rotate to portrait", comment: "Live viewer: turns the picture upright")
            : String(localized: "Rotate to landscape", comment: "Live viewer: turns the picture on its side, as wide as the screen")
    }

    private func rotate() {
        typing = false
        rotateWindow(to: !wide)
    }

    private var menu: some View {
        Menu {
            if control.holding {
                Section {
                    actions()
                    Button(rotateTitle, action: rotate)
                }
            }
            choices()
        } label: {
            Image(systemName: "ellipsis")
                .font(.system(.body, weight: .medium))
                .foregroundStyle(Tone.text)
                .frame(width: Metric.hit, height: Metric.hit)
                .interactiveGlass(in: Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(chrome.menuLabel)
        .accessibilityIdentifier(chrome.menuID)
    }
}
