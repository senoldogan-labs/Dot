import DotEngine
import SwiftUI
import UIKit

// The Mac on the phone (items 1838 and 4028): its live screen, and after one Face ID its mouse and keyboard. Upright, the
// picture stands over a row of keys and a trackpad; on its side, it fills the height between two rails of buttons, so
// that no button ever covers the Mac's own menu bar.

/// The row that opens the Mac's screen: in Settings, and at the end of Activity (which Dot's profile opens too).
struct WatchMacRow: View {
    @State private var watching: Bool = false

    var body: some View {
        Button {
            watching = true
        } label: {
            ListRow(
                systemImage: "play.display",
                title: String(localized: "See and use the Mac", comment: "Activity screen row: opens the Mac's live screen, which the phone can also control"),
                description: nil, accessory: .chevron)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("activity.watchMac")
        .fullScreenCover(isPresented: $watching) { WatchMacScreen(close: { watching = false }) }
    }
}

/// The Mac's screen, full screen, whether a task works or not (item 1838). Nothing is read while it is closed or the app
/// is away, and the Mac is given back when it closes or the phone is locked.
struct WatchMacScreen: View {
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @Environment(\.verticalSizeClass) private var verticalSizeClass: UserInterfaceSizeClass?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @AppStorage("watchQuality") private var choiceRaw: String = WatchQualityChoice.auto.rawValue
    /// The trackpad says what it takes each time the Mac is taken, until it is touched.
    @State private var padUsed: Bool = false
    @State private var feed: ScreenFeed = ScreenFeed()
    @State private var control: MacControl = MacControl()
    @State private var typing: Bool = false
    @State private var fitToken: Int = 0
    @State private var width: CGFloat = 0

    private var wide: Bool { verticalSizeClass == .compact }
    private var pictureIsLive: Bool { feed.state == .live && feed.blackReason == nil }
    private var connecting: String { String(localized: "Connecting to the Mac's screen…", comment: "Watch: the live screen is being opened (web watch.connecting)") }
    private var title: String { model.macName ?? String(localized: "Your Mac", comment: "Watch: title when the Mac's name is not known") }

    private var status: String {
        if let black = feed.blackReason { return blackWords(black) }
        switch control.phase {
        case .on: return String(localized: "You are using it", comment: "Status under the Mac's name while the phone controls it")
        case .reconnecting: return String(localized: "Reconnecting…", comment: "Live picture status: the stream broke and is tried again")
        default: return feedLine(feed.state, connecting: connecting, fps: feed.fps, quality: feed.quality)
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            if !wide { header }
            HStack(spacing: 0) {
                if wide { leadingRail }
                picture
                if wide { trailingRail }
            }
            .layoutPriority(1)
            if control.holding {
                if !wide || typing { MacKeyRow(control: control, typing: $typing).padding(.vertical, Space.xs) }
                if !wide { trackpad }
            }
            if !wide, !control.holding { foot }
        }
        .onGeometryChange(for: CGFloat.self, of: { $0.size.width }, action: { width = $0 })
        .background(Color.black.ignoresSafeArea())
        .background { KeyCatcher(active: typing, taker: control).frame(width: 1, height: 1).opacity(0.01) }
        .environment(\.colorScheme, .dark)
        .statusBarHidden(control.holding || wide)
        .persistentSystemOverlays(control.holding ? .hidden : .automatic)
        .defersSystemGestures(on: control.holding ? .all : [])
        .animation(motionAnimation(.adjust, reduceMotion: reduceMotion), value: control.holding)
        .haptic(.success, trigger: control.feel)
        .haptic(.medium, trigger: control.armed)
        .onAppear(perform: appear)
        .onDisappear(perform: disappear)
        .onChange(of: scenePhase) { _, phase in sceneChanged(phase) }
        .onChange(of: pictureIsLive, initial: true) { _, live in control.pictureIsLive = live }
        .onChange(of: control.holding) { _, holding in
            typing = false
            padUsed = false
            if !holding { fitToken += 1 }
        }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.protectedDataWillBecomeUnavailableNotification)) { _ in control.release() }
    }

    // MARK: The picture

    private var picture: some View {
        ZStack {
            LiveCanvasView(
                picture: feed.picture, pictureSize: feed.pictureSize, control: control.holding ? control : nil,
                spokenValue: "\(title), \(status)", onWatchTap: {}, fitToken: fitToken)
                .opacity(feed.state == .live || feed.state == .idle ? (control.phase == .reconnecting ? 0.5 : 1) : 0.35)
            FeedPlaceholder(state: feed.state, connecting: connecting, retry: start)
            if let black = feed.blackReason {
                Text(blackWords(black)).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text).multilineTextAlignment(.center)
                    .padding(.horizontal, Space.m).padding(.vertical, Space.xs).background(Tone.glassFallback, in: rounded(Radius.inner))
                    .padding(.horizontal, Space.gutter).accessibilityIdentifier("live.blackNotice")
            } else if control.phase == .reconnecting, feed.state == .live {
                ProgressView().controlSize(.large).tint(.white)
                    .accessibilityLabel(String(localized: "Reconnecting…", comment: "Live picture status: the stream broke and is tried again"))
            }
        }
        .overlay(alignment: .bottom) { if wide { notice.padding(Space.s) } }
        .frame(maxWidth: .infinity, maxHeight: control.holding && !wide ? heldHeight : .infinity)
    }

    /// Held upright, the picture takes the height it needs at the screen's whole width, and the trackpad the rest.
    private var heldHeight: CGFloat {
        guard width > 0, feed.pictureSize.width > 0, feed.pictureSize.height > 0 else { return .infinity }
        return (width * feed.pictureSize.height / feed.pictureSize.width).rounded()
    }

    @ViewBuilder private var notice: some View {
        if let words = control.notice {
            Notice(tone: .warn, message: words, dismiss: { control.clearNotice() })
                .frame(maxWidth: 480)
                .transition(.opacity)
                .accessibilityIdentifier("mac.notice")
        }
    }

    // MARK: Around it

    private var header: some View {
        HStack(spacing: Space.s) {
            closeButton
            VStack(alignment: .leading, spacing: 1) {
                Text(title).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(1)
                HStack(spacing: 5) {
                    LiveDot(live: pictureIsLive && control.phase != .reconnecting)
                    Text(status).textRole(.caption).foregroundStyle(Tone.secondary).lineLimit(1).tabularNumbers()
                }
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 0)
            if control.holding {
                menu
                doneButton
            } else {
                rotateButton
                menu
            }
        }
        .floatingControlGroup(spacing: Space.s)
        .padding(.horizontal, Space.gutter)
        .padding(.vertical, Space.xs)
    }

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
                    ChromeButton(systemImage: "keyboard", label: MacKeyRow.keyboardLabel(typing), action: { typing = true })
                        .accessibilityIdentifier("mac.keyboard")
                }
                Spacer(minLength: 0)
                doneButton
            } else {
                Spacer(minLength: 0)
                if control.busy {
                    ProgressView().tint(.white).frame(width: Metric.hit, height: Metric.hit)
                } else {
                    ChromeButton(systemImage: "cursorarrow.click", label: takeTitle, action: take).accessibilityIdentifier("mac.take")
                }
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
            MacTrackpad(control: control, used: { if !padUsed { padUsed = true } })
        }
        .overlay(alignment: .top) { notice.padding(Space.xs) }
        .padding(.horizontal, Space.s)
        .padding(.bottom, Space.xs)
        .frame(minHeight: 120, maxHeight: .infinity)
        .opacity(control.phase == .reconnecting ? 0.5 : 1)
    }

    private var foot: some View {
        VStack(spacing: Space.s) {
            notice
            Button(action: take) {
                WorkingLabel(title: takeTitle, working: workingTitle).frame(maxWidth: .infinity)
            }
            .buttonStyle(PrimaryButtonStyle())
            .disabled(control.busy || !pictureIsLive && feed.blackReason != .displayAsleep && feed.blackReason != .screensaver)
            .accessibilityIdentifier("mac.take")
        }
        .padding(.horizontal, Space.gutter)
        .padding(.vertical, Space.xs)
    }

    /// Gives the Mac back: at the same corner of the header or the rail as long as the phone has it, keyboard or not.
    private var doneButton: some View {
        Button(action: control.release) {
            Text(String(localized: "Finish", comment: "Short button while the phone controls the Mac: gives the mouse and keyboard back"))
                .textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(1).fixedSize()
                .padding(.horizontal, Space.m)
                .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                .interactiveGlass(in: Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(giveBackTitle)
        .accessibilityIdentifier("mac.giveBack")
    }

    private var takeTitle: String { String(localized: "Use the Mac", comment: "Button under the Mac's live screen: takes its mouse and keyboard after Face ID") }
    private var giveBackTitle: String { String(localized: "Done using it", comment: "Button while the phone controls the Mac: gives the mouse and keyboard back") }

    private var workingTitle: String? {
        switch control.phase {
        case .asking: String(localized: "Waiting for Face ID", comment: "Button that takes the Mac: Face ID is asked")
        case .taking: String(localized: "Taking the Mac…", comment: "Button that takes the Mac: the Mac is being asked")
        case .finishing: String(localized: "Dot is finishing a step…", comment: "Button that takes the Mac: Dot's own work on the screen ends first")
        default: nil
        }
    }

    private var closeButton: some View {
        ChromeButton(systemImage: "xmark", label: String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), action: close)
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
                    Button(String(localized: "Spotlight", comment: "Menu while the phone controls the Mac: opens macOS search; Apple's own name")) { control.press(chord: "cmd+space") }
                    Button(String(localized: "Mission Control", comment: "Menu while the phone controls the Mac: shows all windows; Apple's own name")) { control.press(chord: "ctrl+up") }
                    Button(rotateTitle, action: rotate)
                }
            }
            Picker(String(localized: "Quality", comment: "Live viewer: the menu of the picture's quality"), selection: quality) {
                ForEach(WatchQualityChoice.allCases, id: \.self) { choice in Text(qualityTitle(choice)).tag(choice) }
            }
        } label: {
            Image(systemName: "ellipsis")
                .font(.system(.body, weight: .medium))
                .foregroundStyle(Tone.text)
                .frame(width: Metric.hit, height: Metric.hit)
                .interactiveGlass(in: Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(String(localized: "Quality", comment: "Live viewer: the menu of the picture's quality"))
        .accessibilityIdentifier("mac.menu")
    }

    private var quality: Binding<WatchQualityChoice> {
        Binding(get: { feed.choice }, set: { choice in
            choiceRaw = choice.rawValue
            feed.choice = choice
        })
    }

    // MARK: Coming and going

    private func appear() {
        feed.choice = WatchQualityChoice(rawValue: choiceRaw) ?? .auto
        #if DEBUG
            if let sample: MacSample = MacSample.asked {
                feed.showSample(sample.picture)
                control.pictureIsLive = true
                if sample.held { control.holdSample() }
                return
            }
        #endif
        start()
    }

    private func disappear() {
        control.release()
        feed.stop()
        if wide { rotateWindow(to: false) }
    }

    private func sceneChanged(_ phase: ScenePhase) {
        switch phase {
        case .active:
            start()
            control.resume()
        case .inactive where control.busy:
            break  // Face ID's own sheet makes the app inactive
        default:
            feed.stop()
            control.pause()
        }
    }

    private func start() {
        guard let api = model.settingsAPI, !feed.running else { return }
        feed.start(api: api)
    }

    private func take() {
        guard let api = model.settingsAPI else { return }
        control.take(api: api)
    }
}

func qualityTitle(_ choice: WatchQualityChoice) -> String {
    switch choice {
    case .auto: String(localized: "Automatic", comment: "Live viewer menu: the link decides HD or light")
    case .hd: String(localized: "HD", comment: "Live picture status: the full HD quality")
    case .light: String(localized: "Low data", comment: "Live picture status: the phone-sized quality for a weak link")
    }
}

// MARK: The keys

/// The keys a phone's keyboard does not have. A modifier stays down for the next key or click; tapped twice, until it is
/// tapped again.
struct MacKeyRow: View {
    let control: MacControl
    @Binding var typing: Bool

    static func keyboardLabel(_ typing: Bool) -> String {
        typing
            ? String(localized: "Hide the keyboard", comment: "Live viewer: hides the keyboard that types on the page")
            : String(localized: "Type on the Mac", comment: "While the phone controls the Mac: shows the phone's keyboard")
    }

    var body: some View {
        Group {
            if typing {
                // One row above the keyboard, which has Delete and Return itself; it scrolls where it is too narrow.
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Self.gap) { keyboardKey; modifiers; arrows }
                    HStack(spacing: Self.gap) {
                        keyboardKey.fixedSize()
                        ScrollView(.horizontal) {
                            HStack(spacing: Self.gap) { modifiers; arrows }.padding(.trailing, Space.s)
                        }
                        .scrollIndicators(.hidden)
                        .mask(LinearGradient(stops: [.init(color: .black, location: 0.92), .init(color: .clear, location: 1)], startPoint: .leading, endPoint: .trailing))
                    }
                }
            } else {
                VStack(spacing: Self.gap) {
                    HStack(spacing: Self.gap) { keyboardKey; modifiers }
                    HStack(spacing: Self.gap) { arrows; erasing }
                }
            }
        }
        .padding(.horizontal, Space.s)
        .frame(maxWidth: .infinity)
        .environment(\.layoutDirection, .leftToRight)
    }

    private static let gap: CGFloat = 6

    private var keyboardKey: some View {
        Button { typing.toggle() } label: {
            MacKeyFace(on: typing, locked: false) { Image(systemName: typing ? "keyboard.chevron.compact.down" : "keyboard") }
        }
        .buttonStyle(MacKeyStyle())
        .accessibilityLabel(Self.keyboardLabel(typing))
        .accessibilityIdentifier("mac.keyboard")
    }

    @ViewBuilder private var modifiers: some View {
        key("escape", label: String(localized: "Escape", comment: "VoiceOver: the Escape key")) { Text(verbatim: "esc") }
        key("tab", label: String(localized: "Tab", comment: "VoiceOver: the Tab key")) { AppGlyph(name: "arrow.right.to.line", size: 20) }
        ForEach([MacModifier.shift, .ctrl, .alt, .cmd], id: \.self) { modifier($0) }
    }

    @ViewBuilder private var arrows: some View {
        key("left", label: String(localized: "Left arrow", comment: "VoiceOver: an arrow key")) { AppGlyph(name: "arrow.left", size: 20) }
        key("down", label: String(localized: "Down arrow", comment: "VoiceOver: an arrow key")) { AppGlyph(name: "arrow.down", size: 20) }
        key("up", label: String(localized: "Up arrow", comment: "VoiceOver: an arrow key")) { AppGlyph(name: "arrow.up", size: 20) }
        key("right", label: String(localized: "Right arrow", comment: "VoiceOver: an arrow key")) { AppGlyph(name: "arrow.right", size: 20) }
    }

    @ViewBuilder private var erasing: some View {
        key("delete", label: String(localized: "Delete", comment: "VoiceOver: the Mac's Delete key, which erases to the left")) { AppGlyph(name: "delete.left", size: 20) }
        key("return", label: String(localized: "Return", comment: "VoiceOver: the Return key")) { AppGlyph(name: "return", size: 20) }
    }

    private func key(_ name: String, label: String, @ViewBuilder face: @escaping () -> some View) -> some View {
        Button { control.press(key: name) } label: { MacKeyFace(on: false, locked: false, content: face) }
            .buttonStyle(MacKeyStyle())
            .buttonRepeatBehavior(.enabled)
            .accessibilityLabel(label)
    }

    private func modifier(_ modifier: MacModifier) -> some View {
        let latch: MacLatch = control.latches[modifier, default: .off]
        return Button { control.latch(modifier) } label: {
            MacKeyFace(on: latch != .off, locked: latch == .locked) { Text(verbatim: modifier.symbol) }
        }
        .buttonStyle(MacKeyStyle())
        .accessibilityLabel(Self.name(modifier))
        .accessibilityAddTraits(latch == .off ? [] : .isSelected)
        .accessibilityIdentifier("mac.key.\(modifier.rawValue)")
    }

    private static func name(_ modifier: MacModifier) -> String {
        switch modifier {
        case .cmd: String(localized: "Command key", comment: "VoiceOver: a modifier key of the Mac")
        case .alt: String(localized: "Option key", comment: "VoiceOver: a modifier key of the Mac")
        case .ctrl: String(localized: "Control key", comment: "VoiceOver: a modifier key of the Mac")
        case .shift: String(localized: "Shift key", comment: "VoiceOver: a modifier key of the Mac")
        }
    }
}

private struct MacKeyFace<Content: View>: View {
    let on: Bool
    let locked: Bool
    @ViewBuilder let content: () -> Content

    var body: some View {
        content()
            .font(.system(.body, weight: .medium))
            .foregroundStyle(on ? Tone.onAction : Tone.text)
            .frame(minWidth: Metric.hit, maxWidth: .infinity, minHeight: Metric.hit)
            .background(on ? Tone.action : Tone.nested, in: rounded(Radius.inner))
            .overlay(alignment: .bottom) {
                if locked { Capsule().fill(Tone.onAction).frame(width: 14, height: 2.5).padding(.bottom, 5) }
            }
            .contentShape(Rectangle())
    }
}

private struct MacKeyStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.6 : 1).sensoryFeedback(.selection, trigger: configuration.isPressed) { _, now in now }
    }
}

#if DEBUG
    /// The screen with no Mac behind it (`-DotNextScene mac-screen`, `mac-control`): a drawn desktop for the harness.
    struct MacSample {
        let held: Bool

        static var asked: MacSample? {
            switch UserDefaults.standard.string(forKey: "DotNextScene") {
            case "mac-screen": MacSample(held: false)
            case "mac-control": MacSample(held: true)
            default: nil
            }
        }

        @MainActor var picture: UIImage {
            let size: CGSize = CGSize(width: 1710, height: 1112)
            return UIGraphicsImageRenderer(size: size).image { context in
                UIColor(red: 0.16, green: 0.32, blue: 0.47, alpha: 1).setFill()
                context.fill(CGRect(origin: .zero, size: size))
                UIColor(white: 0.95, alpha: 1).setFill()
                context.fill(CGRect(x: 0, y: 0, width: size.width, height: 37))
                let menu: [NSAttributedString.Key: Any] = [.font: UIFont.systemFont(ofSize: 19, weight: .medium), .foregroundColor: UIColor.black]
                ("Notes    File    Edit    View" as NSString).draw(at: CGPoint(x: 40, y: 7), withAttributes: menu)
                for (frame, words) in [
                    (CGRect(x: 180, y: 130, width: 860, height: 760), "Shopping\n\nMilk\nCoffee\nTomatoes\nBread"),
                    (CGRect(x: 900, y: 300, width: 660, height: 620), "Flight to Rome\n\nFriday 09:40\nGate opens 08:50"),
                ] {
                    UIColor.white.setFill()
                    UIBezierPath(roundedRect: frame, cornerRadius: 18).fill()
                    let text: [NSAttributedString.Key: Any] = [.font: UIFont.systemFont(ofSize: 30), .foregroundColor: UIColor.darkText]
                    (words as NSString).draw(in: frame.insetBy(dx: 40, dy: 60), withAttributes: text)
                }
            }
        }
    }
#endif
