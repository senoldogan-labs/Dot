import DotEngine
import SwiftUI
import UIKit

// The live views (items 1838-1840): the Mac's screen (full screen, from Activity), a run's live picture in its chat (a
// floating mini player while the chat scrolls, full screen on a tap, with what the run does over the picture), and the
// takeover of the run's page from the full screen. Black ground and dark glass chrome whatever the appearance, as a
// photo or video viewer: the picture is the content.

// MARK: Words

/// The status line of a live picture.
func feedLine(_ state: FeedState, connecting: String, fps: Double, quality: WatchQuality?) -> String {
    switch state {
    case .idle: return String(localized: "Paused", comment: "Live picture status: nothing is read (the view is away)")
    case .connecting: return connecting
    case .live:
        var parts: [String] = [String(localized: "Live", comment: "Live picture status: frames are coming")]
        if let quality {
            parts.append(
                quality == .light
                    ? String(localized: "Low data", comment: "Live picture status: the phone-sized quality for a weak link")
                    : String(localized: "HD", comment: "Live picture status: the full HD quality"))
        }
        if fps >= 1 { parts.append(String(localized: "\(Int(fps.rounded())) fps", comment: "Live picture status: frames a second")) }
        return parts.joined(separator: " · ")
    case .noPage: return String(localized: "No page is open.", comment: "Live picture: the run's browser has closed its last tab")
    case .reconnecting: return String(localized: "Reconnecting…", comment: "Live picture status: the stream broke and is tried again")
    case .stopped(let reason): return reason
    case .ended: return String(localized: "Task ended.", comment: "Live picture: the run is over, so there is no page to show")
    }
}

/// Why the Mac's picture is black, in words (item 3779); shown instead of "Live" over a black picture.
func blackWords(_ reason: BlackReason) -> String {
    switch reason {
    case .locked: String(localized: "The Mac is locked, so its screen cannot be shown.", comment: "Live picture: the Mac is locked")
    case .displayAsleep: String(localized: "The Mac's display is asleep.", comment: "Live picture: the display is asleep")
    case .screensaver: String(localized: "The Mac's screen saver is on.", comment: "Live picture: the screen saver is on")
    case .permission: String(localized: "Screen Recording is not granted to Dot on the Mac.", comment: "Live picture: no Screen Recording grant")
    case .hidden: String(localized: "The Mac's screen is hidden from Dot right now.", comment: "Live picture: no GUI session to see")
    case .blackUnknown, .clear:
        String(localized: "The Mac is sending a black picture; the reason is not known.", comment: "Live picture: black for an unknown reason")
    }
}

/// A call the live picture's caption tells, as the chat's work log tells it (item 1996): the same mark and the same
/// plain words, so a step reads alike in the chat and over the picture.
func captionEntry(_ call: HelperStep) -> ToolEntry {
    ToolEntry(
        id: "", tool: call.tool, kind: ToolKind.of(call.tool), target: call.target, args: "", output: "", state: .running, images: [], startedAt: call.at,
        endedAt: nil, waitsAwayUpTo: nil)
}

// MARK: Pieces

/// The dot of a live picture: full ink while frames come, faint otherwise (never red, which is a failure's, D5). It does
/// not pulse: an animation that never ends keeps the app from ever being idle, for VoiceOver's focus and for UI tests.
struct LiveDot: View {
    let live: Bool

    var body: some View {
        Circle()
            .fill(live ? Color.white : Color.white.opacity(0.4))
            .frame(width: 7, height: 7)
            .accessibilityHidden(true)
    }
}

/// What the run does now, over the bottom of the picture: the call at work with the work log's mark and words, or
/// the thinking between calls, on an opaque caption.
struct ActionCaption: View {
    let call: HelperStep?
    let fallback: String?
    let compact: Bool

    var body: some View {
        if let words = call.map({ toolLine(captionEntry($0)) }) ?? fallback {
            HStack(spacing: compact ? 5 : Space.xs) {
                Image(systemName: call.map { toolSymbol(captionEntry($0).kind) } ?? "brain")
                    .font(compact ? .system(.caption2, weight: .semibold) : .system(.footnote, weight: .medium))
                    .symbolRenderingMode(.monochrome)
                    .contentTransition(.symbolEffect(.replace))
                Text(words)
                    .textRole(compact ? .micro : .footnote)
                    .fontWeight(.medium)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .contentTransition(.opacity)
            }
            .foregroundStyle(Tone.text)
            .padding(.horizontal, compact ? 7 : Space.m)
            .padding(.vertical, compact ? 4 : Space.xs)
            .background(Tone.glassFallback, in: Capsule())
            .animation(.easeOut(duration: MotionToken.adjust.seconds), value: words)
            .accessibilityElement(children: .combine)
            .accessibilityLabel(words)
            .accessibilityIdentifier("live.caption")
        }
    }
}

/// A round glass button of the viewer's chrome (✕, rotate, the menu), 44 pt.
struct ChromeButton: View {
    let systemImage: String
    let label: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            AppGlyph(name: systemImage, size: 20, font: .system(.body, weight: .medium))
                .foregroundStyle(Tone.text)
                .frame(width: Metric.hit, height: Metric.hit)
                .interactiveGlass(in: Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// Rotates the window between portrait and landscape (the picture is a wide screen).
@MainActor
func rotateWindow(to landscape: Bool) {
    guard let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first else { return }
    scene.requestGeometryUpdate(.iOS(interfaceOrientations: landscape ? .landscapeRight : .portrait)) { _ in }
}

/// The viewer's frame: the picture on black, the chrome on top (title, status, actions) and at the foot (the caller's),
/// hidden after a few seconds of a live picture and back on a tap.
struct LiveViewer<Foot: View>: View {
    let title: String
    let state: FeedState
    let status: String
    let connecting: String
    let retry: () -> Void
    let picture: UIView
    let pictureSize: CGSize
    let control: (any CanvasControl)?
    let fitToken: Int
    let menu: [LiveMenuItem]
    /// What the menu is for, announced by VoiceOver: the picture's quality on the Mac, the run to follow in a chat.
    let menuLabel: String
    /// Why the picture is black, while it is (item 3779): a banner over the picture, in place of a "Live" status.
    var notice: String?
    let close: () -> Void
    @ViewBuilder let foot: () -> Foot
    @State private var chromeShown: Bool = true
    @State private var hideTask: Task<Void, Never>?
    /// Whether the window is wider than tall now: the owner turns the phone by hand too, and an iPad's size classes are
    /// the same both ways round (item 4203).
    @State private var landscape: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver: Bool

    private var live: Bool { state == .live }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            LiveCanvasView(
                picture: picture, pictureSize: pictureSize, control: control, spokenValue: "\(title), \(status)", onWatchTap: toggleChrome,
                fitToken: fitToken)
                .ignoresSafeArea()
                .opacity(state == .live || state == .idle ? 1 : 0.35)
            FeedPlaceholder(state: state, connecting: connecting, retry: retry)
            if let notice {
                Text(notice).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text).multilineTextAlignment(.center)
                    .padding(.horizontal, Space.m).padding(.vertical, Space.xs).background(Tone.glassFallback, in: Capsule())
                    .padding(.horizontal, Space.gutter).accessibilityIdentifier("live.blackNotice")
            }
            VStack(spacing: 0) {
                // The top bar hides after a few seconds of a live picture; the foot (what the run does, Take over) stays.
                ZStack(alignment: .top) {
                    if chromeShown || control != nil { top.transition(.opacity) }
                }
                .frame(minHeight: Metric.hit + Space.xs, alignment: .top)
                .animation(motionAnimation(chromeShown ? .enter : .exit, reduceMotion: reduceMotion), value: chromeShown)
                Spacer(minLength: 0)
                foot()
                    .padding(.horizontal, Space.gutter)
                    .padding(.bottom, Space.s)
            }
        }
        .onGeometryChange(for: Bool.self) { proxy in
            proxy.size.width + proxy.safeAreaInsets.leading + proxy.safeAreaInsets.trailing
                > proxy.size.height + proxy.safeAreaInsets.top + proxy.safeAreaInsets.bottom
        } action: { wide in
            landscape = wide
        }
        .environment(\.colorScheme, .dark)
        .statusBarHidden(!chromeShown)
        .persistentSystemOverlays(chromeShown ? .automatic : .hidden)
        .onChange(of: live) { _, isLive in if isLive { scheduleHide() } }
        .onAppear { if live { scheduleHide() } }
        .onDisappear { hideTask?.cancel() }
    }

    private var top: some View {
        HStack(spacing: Space.s) {
            ChromeButton(systemImage: "xmark", label: String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), action: close)
            VStack(alignment: .leading, spacing: 1) {
                Text(title).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(1)
                // The status is said once: here while a frame is live (or paused), else in the centre placeholder,
                // which carries the full reason and Retry.
                if live || state == .idle {
                    HStack(spacing: 5) {
                        LiveDot(live: live)
                        Text(status).textRole(.caption).foregroundStyle(Tone.secondary).lineLimit(1).tabularNumbers()
                            .contentTransition(.numericText())
                    }
                }
            }
            .padding(.horizontal, Space.m)
            .frame(minHeight: Metric.hit)
            .background(Tone.glassFallback, in: Capsule())
            .accessibilityElement(children: .combine)
            Spacer(minLength: 0)
            ChromeButton(
                systemImage: landscape ? "rectangle.portrait.rotate" : "rectangle.landscape.rotate",
                label: landscape
                    ? String(localized: "Rotate to portrait", comment: "Live viewer: turns the picture upright")
                    : String(localized: "Rotate to landscape", comment: "Live viewer: turns the picture on its side, as wide as the screen")
            ) {
                // The window says which way it is once it has turned; a turn it refuses leaves the button as it was.
                rotateWindow(to: !landscape)
            }
            if !menu.isEmpty {
                Menu {
                    ForEach(menu) { item in
                        Button {
                            item.action()
                        } label: {
                            if item.chosen { AppMenuLabel(item.title, systemImage: "checkmark") } else { Text(item.title) }
                        }
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .font(.system(.body, weight: .medium))
                        .foregroundStyle(Tone.text)
                        .frame(width: Metric.hit, height: Metric.hit)
                        .interactiveGlass(in: Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(menuLabel)
            }
        }
        .floatingControlGroup(spacing: Space.s)
        .padding(.horizontal, Space.gutter)
        .padding(.top, Space.xs)
    }

    private func toggleChrome() {
        chromeShown.toggle()
        if chromeShown, live { scheduleHide() }
    }

    private func scheduleHide() {
        hideTask?.cancel()
        // VoiceOver keeps the chrome: a control that hides by itself cannot be found by swiping.
        guard !voiceOver else { return }
        hideTask = Task {
            try? await Task.sleep(for: .seconds(3))
            if !Task.isCancelled { chromeShown = false }
        }
    }
}

/// One choice of the viewer's menu.
struct LiveMenuItem: Identifiable {
    let id: String
    let title: String
    let chosen: Bool
    let action: () -> Void
}

/// What stands on the picture while it has no frame: why, and Retry when it stopped.
struct FeedPlaceholder: View {
    let state: FeedState
    let connecting: String
    let retry: () -> Void

    var body: some View {
        switch state {
        case .live, .idle:
            EmptyView()
        case .connecting, .reconnecting:
            VStack(spacing: Space.m) {
                ProgressView().controlSize(.large).tint(.white)
                Text(state == .connecting ? connecting : feedLine(state, connecting: connecting, fps: 0, quality: nil))
                    .textRole(.footnote).foregroundStyle(.white.opacity(0.8))
                if case .reconnecting(let reason) = state {
                    Text(reason).textRole(.caption).foregroundStyle(.white.opacity(0.55)).multilineTextAlignment(.center).lineLimit(3)
                }
            }
            .padding(Space.xl)
            .accessibilityElement(children: .combine)
        case .stopped(let reason):
            VStack(spacing: Space.l) {
                Image(systemName: "exclamationmark.triangle").font(.system(.title2, weight: .medium)).foregroundStyle(.white).accessibilityHidden(true)
                Text(String(localized: "The screen could not be shown", comment: "Live picture: the daemon refused the stream (web watch.failed)"))
                    .textRole(.headline).foregroundStyle(.white)
                Text(reason).textRole(.footnote).foregroundStyle(.white.opacity(0.75)).multilineTextAlignment(.center)
                Button(String(localized: "Try again", comment: "Live picture: reads the stream again (web watch.retry)"), action: retry)
                    .buttonStyle(PrimaryButtonStyle())
            }
            .padding(Space.xxl)
            .accessibilityElement(children: .contain)
        case .noPage:
            VStack(spacing: Space.m) {
                Image(systemName: "globe").font(.system(.title2, weight: .medium)).foregroundStyle(.white).accessibilityHidden(true)
                Text(feedLine(state, connecting: connecting, fps: 0, quality: nil))
                    .textRole(.headline).foregroundStyle(.white)
            }
            .padding(Space.xxl)
            .accessibilityElement(children: .combine)
        case .ended:
            VStack(spacing: Space.m) {
                Image(systemName: "clock").font(.system(.title2, weight: .medium)).foregroundStyle(.white).accessibilityHidden(true)
                Text(String(localized: "Task ended.", comment: "Live picture: the run is over, so there is no page to show"))
                    .textRole(.headline).foregroundStyle(.white)
            }
            .padding(Space.xxl)
            .accessibilityElement(children: .combine)
        }
    }
}
