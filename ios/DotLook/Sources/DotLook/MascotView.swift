import AVFoundation
import Combine
import OSLog
import SwiftUI
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

/// The key of `EnvironmentValues.mascotStill`.
private struct MascotStillKey: EnvironmentKey {
    static let defaultValue: Bool = false
}

extension EnvironmentValues {
    /// Whether the caller holds the mascot still whatever its state (item 3548: the phone's Moving faces switch
    /// off, or Reduce Motion, which the view also reads itself); the still stands in for the clip, as it does in
    /// Low Power. Unset, the mascot moves.
    public var mascotStill: Bool {
        get { self[MascotStillKey.self] }
        set { self[MascotStillKey.self] = newValue }
    }
}

/// The mascot playing the transparent clip for its state.
///
/// `playID` names one play of `state`: a new play of the same state (a second reaction in a row) gets a new
/// `playID`, and `onClipEnd` hands back the `playID` that ended, so the caller can tell which play finished. The
/// view takes `size` square in layout, but the clip frame is larger (`MascotFraming`) and is never clipped, so a
/// jump, a ring or a sparkle draws past the square instead of being cut; the resting character is 80 % of the
/// square tall. Clips cross-fade over about 200 ms: the outgoing clip stays on screen until the incoming clip's
/// first frame is ready, and the still stands in until any clip has a frame, and in place of the clip under Reduce
/// Motion, held still by the caller (`mascotStill`), in Low Power, in a hidden window and in the background; the
/// still never stays under a playing clip, so
/// two characters never show at once. Loop states loop; a reaction (a clip that does not loop) calls `onClipEnd`
/// once it has played, or, with the still standing in for it, after a short hold, so the caller can hand back to
/// the underlying state either way; a clip that is only still loading holds nothing, so a slow first frame never
/// uses a reaction up, and a clip whose first frame never comes gives up after a few seconds and the still stands
/// in for it. Nothing here runs a repeating timer: a loop is the player's, and each wait is one sleep.
public struct MascotView: View {
    private let state: MascotClip
    private let playID: String
    private let size: CGFloat
    private let safeInset: CGFloat
    /// When set, the idle clip rests after one round and a new value wakes it for another: the chat header's, whose
    /// loop took 2.55 s of processor time in 20 s of a chat at rest (item 4305). `nil` loops it for as long as it shows.
    private let restKey: Int?
    private let onClipEnd: (String) -> Void

    @State private var playback = MascotPlayback()
    @State private var lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
    @State private var windowVisible = true
    #if !os(macOS)
    @Environment(\.scenePhase) private var scenePhase
    #endif
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.mascotStill) private var heldStill

    public init(state: MascotClip, playID: String, size: CGFloat, onClipEnd: @escaping (String) -> Void) {
        self.init(state: state, playID: playID, size: size, safeInset: 0, restKey: nil, onClipEnd: onClipEnd)
    }

    /// `safeInset` keeps the top of the square clear of the resting character, for the Mac window buttons; the
    /// character is 80 % of what is left under it and centered there.
    public init(
        state: MascotClip, playID: String, size: CGFloat, safeInset: CGFloat, restKey: Int?,
        onClipEnd: @escaping (String) -> Void
    ) {
        self.state = state
        self.playID = playID
        self.size = size
        self.safeInset = safeInset
        self.restKey = restKey
        self.onClipEnd = onClipEnd
    }

    private var play: MascotPlay { MascotPlay(state: state, playID: playID) }

    private var playsVideo: Bool {
        // On the Mac the window's occlusion alone decides: a visible window that is not frontmost still plays,
        // where its scene phase would say inactive. On the phone the scene phase says when the app backgrounds.
        #if os(macOS)
        let scenePlays = true
        #else
        let scenePlays = scenePhase == .active
        #endif
        return scenePlays && !reduceMotion && !heldStill && !lowPower && windowVisible
    }

    /// Whether the still stands in for this play's clip: nothing may move, or the clip could not be found or never
    /// became ready. A clip that is only still loading is not stood in for, so its reaction is not used up by
    /// the wait for its first frame.
    private var stillStandsIn: Bool {
        !playsVideo || playback.failedPlayID == playID
    }

    /// Whether the still is on screen right now: it stands in for the clip, or no clip has a frame yet. While an
    /// incoming clip loads, the outgoing clip shows instead.
    private var showsStill: Bool {
        stillStandsIn || playback.shown == nil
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
            .onChange(of: playsVideo) { _, playing in
                // Coming back from the still, the still stays until the clip's first frame is on screen again.
                if !playing { playback.resetShown() }
            }
            .onReceive(
                NotificationCenter.default.publisher(for: .NSProcessInfoPowerStateDidChange)
                    .receive(on: DispatchQueue.main)
            ) { _ in
                lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
            }
            .task(id: StillHold(playID: playID, stillStandsIn: stillStandsIn)) { await finishStillReaction() }
            .task(id: ClipWait(playID: playID, waiting: waitingForFrame)) { await giveUpOnClip() }
            .accessibilityElement()
            .accessibilityLabel(Text("Dot", comment: "The mascot's accessibility label"))
    }

    /// The current play's clip, over the outgoing clip until its first frame is ready, with the still in place of
    /// both until any clip has a frame to show. The clips are transparent, so the still never stays under a
    /// playing clip: it would show through as a second character.
    private var mascot: some View {
        ZStack {
            if showsStill {
                if let image = Self.still {
                    image.resizable().scaledToFit().transition(.opacity)
                } else {
                    Color.clear
                }
            }
            if playsVideo {
                // One ForEach keyed by playID, so the clip that turns from current into outgoing keeps its view (and
                // its layer's frame) instead of being rebuilt in another slot, which would blank it for a frame.
                ForEach(clipPlays, id: \.playID) { clipPlay in
                    clipView(clipPlay)
                        .opacity(clipPlay == play && playback.shown != play ? 0 : 1)
                        .transition(.opacity)
                }
            }
        }
        .animation(.easeInOut(duration: 0.2), value: playback.shown)
    }

    /// The outgoing play (kept until the current one has a frame) and the current play, in drawing order.
    private var clipPlays: [MascotPlay] {
        guard let outgoing = playback.outgoing(current: play), outgoing.playID != playID,
            playback.failedPlayID != playID
        else { return [play] }
        return [outgoing, play]
    }

    private func clipView(_ clipPlay: MascotPlay) -> MascotClipView {
        MascotClipView(
            state: clipPlay.state,
            playID: clipPlay.playID,
            restKey: clipPlay == play ? restKey : nil,
            onFinished: { finish($0) },
            onReady: { playback.markReady($0, current: play) },
            onFailed: { playback.markFailed($0, current: play) }
        )
    }

    /// A reaction the still stands in for has no clip end, so it finishes after a short hold. A reaction whose
    /// clip is only still loading is not finished here: its own clip end finishes it, however slow the load.
    private func finishStillReaction() async {
        guard stillStandsIn, !state.loops else { return }
        let endedPlayID = playID
        do {
            try await Task.sleep(for: .seconds(1.2))
        } catch {
            return  // Cancelled because the play or playback changed.
        }
        finish(endedPlayID)
    }

    /// Whether this play's clip may move but its first frame has not come yet, and it has not failed either.
    private var waitingForFrame: Bool {
        playsVideo && playback.shown != play && playback.failedPlayID != playID
    }

    /// A clip whose first frame never comes would leave the still (or the outgoing clip) up for good, and a
    /// reaction would never end, so after a few seconds the play counts as failed and the still stands in for it,
    /// which finishes a reaction through the hold above. The clips are local files, so a frame that has not come
    /// in five seconds is not coming.
    private func giveUpOnClip() async {
        guard waitingForFrame else { return }
        let waitedPlay = play
        do {
            try await Task.sleep(for: .seconds(5))
        } catch {
            return  // Cancelled because the frame came, the play changed, or playback stopped.
        }
        Logger(subsystem: "dev.dot.look", category: "mascot")
            .error("mascot clip never became ready: \(waitedPlay.state.rawValue, privacy: .public)")
        playback.markFailed(waitedPlay, current: play)
    }

    private func finish(_ endedPlayID: String) {
        guard playback.finish(playID: endedPlayID, current: play) else { return }
        onClipEnd(endedPlayID)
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

/// Which play is on screen, and which play ended or failed, keyed by `playID` so a second play of the same state
/// is a new play and not the one before it. Readiness, failure and the end count only from the current play: a
/// late report from the outgoing clip changes nothing.
struct MascotPlayback: Equatable {
    /// The play whose first frame is on screen; while it is not the current play it is the outgoing clip, kept
    /// until the incoming clip is ready so the character never vanishes between states.
    private(set) var shown: MascotPlay?
    /// The play whose clip file could not be found; the still stands in for it.
    private(set) var failedPlayID: String?
    /// The play `onClipEnd` already fired for, so it fires once.
    private var endedPlayID: String?

    init() {}

    /// The clip kept on screen while the current play's first frame loads, if it is another play.
    func outgoing(current: MascotPlay) -> MascotPlay? {
        guard let shown, shown != current else { return nil }
        return shown
    }

    mutating func markReady(_ ready: MascotPlay, current: MascotPlay) {
        guard ready == current else { return }
        shown = ready
        // A frame that comes after the play was given up on takes the still's place again, so the still never
        // stays under the clip that did arrive.
        if failedPlayID == ready.playID {
            failedPlayID = nil
        }
    }

    mutating func markFailed(_ failed: MascotPlay, current: MascotPlay) {
        guard failed == current else { return }
        failedPlayID = failed.playID
    }

    /// Playback stopped and the still stands in; the next clip shows only once its first frame is ready.
    mutating func resetShown() {
        shown = nil
    }

    /// Whether this end is the current play's first, and so `onClipEnd` fires for it.
    mutating func finish(playID: String, current: MascotPlay) -> Bool {
        guard playID == current.playID, endedPlayID != playID else { return false }
        endedPlayID = playID
        return true
    }
}

/// The identity of the still-reaction hold.
private struct StillHold: Equatable {
    let playID: String
    let stillStandsIn: Bool
}

/// The identity of the wait for a clip's first frame.
private struct ClipWait: Equatable {
    let playID: String
    let waiting: Bool
}

/// One play's clip, taken from the shared players when it appears and handed back when it goes, so a move between
/// places pauses and resumes the play instead of rebuilding its player.
private struct MascotClipView: View {
    let state: MascotClip
    let playID: String
    /// See `MascotView.restKey`: set only on the current play, so the outgoing clip never rests or wakes.
    let restKey: Int?
    /// This play's clip played to its end.
    let onFinished: (String) -> Void
    /// This play's clip has a frame on screen.
    let onReady: (MascotPlay) -> Void
    /// This play's clip file could not be found.
    let onFailed: (MascotPlay) -> Void

    @State private var holding = MascotClipHolding()

    var body: some View {
        ZStack {
            if let clip = holding.clip {
                MascotPlayerLayerView(
                    player: clip.player,
                    onReady: { ready in
                        if ready { onReady(MascotPlay(state: state, playID: playID)) }
                    }
                )
                if let item = clip.oneShotItem {
                    Color.clear
                        .onReceive(
                            NotificationCenter.default.publisher(
                                for: AVPlayerItem.didPlayToEndTimeNotification, object: item
                            )
                            .receive(on: DispatchQueue.main)
                        ) { _ in onFinished(playID) }
                }
            }
        }
        .task(id: "\(restKey.map(String.init) ?? "-")/\(state.rawValue)/\(playID)") { await restWhenIdle() }
        .onAppear { start() }
        .onChange(of: MascotPlay(state: state, playID: playID)) { _, _ in start() }
        .onDisappear { holding.release(players: .shared) }
    }

    /// The idle clip rests at the end of a round, on the still's pose, so nothing jumps or fades. It is shared: while
    /// another surface shows it too (a profile over the chat) it plays on, and rests at the end of a later round.
    @MainActor
    private func restWhenIdle() async {
        guard restKey != nil, state == .idle else { return }
        // `onAppear` takes the clip, and may run a moment after this.
        for _ in 0..<50 where holding.clip == nil && !Task.isCancelled {
            try? await Task.sleep(for: .milliseconds(100))
        }
        guard let clip = holding.clip, !Task.isCancelled else { return }
        clip.player.play()
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(clip.round.untilRest))
            if !Task.isCancelled, clip.round.isAtSeam, MascotClipPlayers.shared.hasOneViewer(clip, state: state) {
                clip.player.pause()
            }
        }
    }

    /// Taking the clip is idempotent, so a second `onAppear` for the same play counts no second viewer. A
    /// reaction that already ended before this surface took it (it moved after the end) finishes at once.
    @MainActor
    private func start() {
        let clip = holding.acquire(state: state, playID: playID, players: .shared)
        if let clip {
            if clip.hasEnded { onFinished(playID) }
        } else {
            onFailed(MascotPlay(state: state, playID: playID))
        }
    }
}
