import AVFoundation
import Combine
import OSLog
import SwiftUI
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

/// The mascot playing the transparent clip for its state.
///
/// The view takes `size` square in layout, but the clip frame is larger (`MascotFraming`) and is never clipped, so
/// a jump, a ring or a sparkle draws past the square instead of being cut; the resting character is 80 % of the
/// square tall. Clips cross-fade over about 200 ms. The still shows until a clip's first frame is on screen, and
/// in place of the clip under Reduce Motion, in Low Power, in a hidden window and in the background; the still
/// never stays under a playing clip, so two characters never show at once. Loop states loop; a reaction (a clip
/// that does not loop) calls `onClipEnd` once it has played, or, shown as the still, after a short hold, so the
/// caller can hand back to the underlying state either way. Nothing here runs a repeating timer: a loop is the
/// player's, and the still hold is one sleep.
public struct MascotView: View {
    private let state: MascotClip
    private let size: CGFloat
    private let safeInset: CGFloat
    private let onClipEnd: (MascotClip) -> Void

    /// Whether a clip has had its first frame on screen; the still shows until one has, and stays away across
    /// later crossfades.
    @State private var hasShownFrame = false
    /// The state whose clip file could not be found; the still stands in for it.
    @State private var failedClip: MascotClip?
    /// The reaction `onClipEnd` already fired for, so it fires once.
    @State private var endedClip: MascotClip?
    @State private var lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
    @State private var windowVisible = true
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    public init(state: MascotClip, size: CGFloat, onClipEnd: @escaping (MascotClip) -> Void) {
        self.init(state: state, size: size, safeInset: 0, onClipEnd: onClipEnd)
    }

    /// `safeInset` keeps the top of the square clear of the resting character, for the Mac window buttons; the
    /// character is 80 % of what is left under it and centered there.
    public init(state: MascotClip, size: CGFloat, safeInset: CGFloat, onClipEnd: @escaping (MascotClip) -> Void) {
        self.state = state
        self.size = size
        self.safeInset = safeInset
        self.onClipEnd = onClipEnd
    }

    private var playsVideo: Bool {
        scenePhase == .active && !reduceMotion && !lowPower && windowVisible
    }

    /// Whether the still stands in for the clip right now.
    private var showsStill: Bool {
        !playsVideo || !hasShownFrame || failedClip == state
    }

    public var body: some View {
        let frame = MascotFraming.clipFrame(size: size, safeInset: safeInset)
        mascot
            .frame(width: frame.side, height: frame.side)
            .offset(frame.offset)
            .allowsHitTesting(false)
            // Nothing clips the mascot: the clip frame overhangs this square on purpose.
            .frame(width: size, height: size)
            .background { MascotWindowVisibilityView(onWindowVisible: { windowVisible = $0 }) }
            .onChange(of: state) { _, _ in
                endedClip = nil
                if failedClip != state { failedClip = nil }
            }
            .onChange(of: playsVideo) { _, playing in
                // Coming back from the still, the still stays until the clip's first frame is on screen again.
                if !playing { hasShownFrame = false }
            }
            .onReceive(NotificationCenter.default.publisher(for: .NSProcessInfoPowerStateDidChange)) { _ in
                lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
            }
            .task(id: StillHold(state: state, showsStill: showsStill)) { await finishStillReaction() }
            .accessibilityElement()
            .accessibilityLabel(Text("Dot", comment: "The mascot's accessibility label"))
    }

    /// The state's clip, with the still in its place until a clip has a frame to show. The clips are transparent,
    /// so the still never stays under a playing clip: it would show through as a second character.
    private var mascot: some View {
        ZStack {
            if showsStill {
                if let image = Self.still {
                    image.resizable().scaledToFit()
                } else {
                    Color.clear
                }
            }
            if playsVideo {
                MascotClipView(
                    state: state,
                    onFinished: { finish($0) },
                    onReady: { _, ready in
                        if ready { hasShownFrame = true }
                    },
                    onFailed: { failedClip = $0 }
                )
                .id(state)
                .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.2), value: state)
    }

    /// A reaction shown as the still has no clip end, so it finishes after a short hold.
    private func finishStillReaction() async {
        guard showsStill, !state.loops else { return }
        let clip = state
        do {
            try await Task.sleep(for: .seconds(1.2))
        } catch {
            return  // Cancelled because the state or playback changed.
        }
        finish(clip)
    }

    private func finish(_ clip: MascotClip) {
        guard endedClip != clip else { return }
        endedClip = clip
        onClipEnd(clip)
    }

    /// The still, read once; `nil` (and a log line) when it cannot be read.
    static let still: Image? = {
        switch readStill() {
        case let .success(image): return image
        case let .failure(error):
            Logger(subsystem: "dev.dot.look", category: "mascot")
                .error("mascot still unavailable: \(error.description, privacy: .public)")
            return nil
        }
    }()

    static func readStill() -> Result<Image, LookResourcesError> {
        do {
            let url = try LookResources.file(MascotClip.stillPath)
            #if canImport(UIKit)
            guard let picture = UIImage(contentsOfFile: url.path) else { return .failure(.undecodable(url.path)) }
            return .success(Image(uiImage: picture))
            #else
            guard let picture = NSImage(contentsOf: url) else { return .failure(.undecodable(url.path)) }
            return .success(Image(nsImage: picture))
            #endif
        } catch {
            return .failure(error)
        }
    }
}

/// The identity of the still-reaction hold.
private struct StillHold: Equatable {
    let state: MascotClip
    let showsStill: Bool
}

/// One state's clip, taken from the shared players when it appears and handed back when it goes, so a move between
/// places pauses and resumes a looping clip instead of rebuilding its player.
private struct MascotClipView: View {
    let state: MascotClip
    let onFinished: (MascotClip) -> Void
    /// Whether this state's clip has a frame on screen.
    let onReady: (MascotClip, Bool) -> Void
    /// This state's clip file could not be found.
    let onFailed: (MascotClip) -> Void

    @State private var clip: MascotClipPlayer?

    var body: some View {
        ZStack {
            if let clip {
                MascotPlayerLayerView(player: clip.player, onReady: { ready in onReady(state, ready) })
                if let item = clip.oneShotItem {
                    Color.clear
                        .onReceive(
                            NotificationCenter.default.publisher(
                                for: AVPlayerItem.didPlayToEndTimeNotification, object: item
                            )
                        ) { _ in onFinished(state) }
                }
            }
        }
        .onAppear {
            clip = MascotClipPlayers.shared.acquire(state)
            if clip == nil { onFailed(state) }
        }
        .onDisappear {
            if let clip {
                MascotClipPlayers.shared.release(clip, state: state)
            }
            clip = nil
            onReady(state, false)
        }
    }
}
