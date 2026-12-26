import AVFoundation
import OSLog
import SwiftUI
#if canImport(AppKit)
import AppKit
#endif

/// One play of a clip: the state it shows and the identity the caller gave this play, so a second play of the
/// same state is told apart from the one before it.
struct MascotPlay: Equatable, Sendable {
    let state: MascotClip
    let playID: String
}

/// Where a looping clip is in its round, in seconds; a clip that has not said its length yet is taken as 8 s long, as
/// every one is.
struct MascotRound: Equatable, Sendable {
    let length: Double
    let at: Double

    init(length: Double, at: Double) {
        self.length = length.isFinite && length > 0 ? length : 8
        self.at = at.isFinite ? at.truncatingRemainder(dividingBy: self.length) : 0
    }

    /// Until this round ends, or the next when the end is at hand, so a chat that opens always shows some movement.
    var untilRest: Double { length - at < 1 ? 2 * length - at : length - at }

    var isAtSeam: Bool { at < 0.5 || length - at < 0.5 }
}

/// Plays one state's clip: looped for continuous states, once for reactions.
@MainActor
final class MascotClipPlayer {
    let player: AVQueuePlayer
    /// The item whose end marks a reaction as finished; nil for looping clips.
    let oneShotItem: AVPlayerItem?
    /// Whether a reaction has played to its end, so a surface that takes it after the end still finishes it.
    private(set) var hasEnded = false
    private let looper: AVPlayerLooper?
    private var endObserver: NSObjectProtocol?

    /// Nil (and a log line) when the clip cannot be found in DotLook's bundle, so a bundle shipped without its
    /// resources shows in the log and the still stays up instead of the process stopping.
    init?(clip: MascotClip) {
        let url: URL
        do {
            url = try LookResources.file(clip.relativePath)
        } catch {
            Logger(subsystem: "dev.dot.look", category: "mascot")
                .error("mascot clip unavailable: \(error.description, privacy: .public)")
            return nil
        }
        let item = AVPlayerItem(url: url)
        let player = AVQueuePlayer()
        player.isMuted = true
        player.preventsDisplaySleepDuringVideoPlayback = false
        if clip.loops {
            looper = AVPlayerLooper(player: player, templateItem: item)
            oneShotItem = nil
        } else {
            player.actionAtItemEnd = .pause
            player.insert(item, after: nil)
            looper = nil
            oneShotItem = item
        }
        self.player = player
        if !clip.loops {
            endObserver = NotificationCenter.default.addObserver(
                forName: AVPlayerItem.didPlayToEndTimeNotification, object: item, queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated { self?.hasEnded = true }
            }
        }
    }

    var round: MascotRound {
        MascotRound(length: player.currentItem?.duration.seconds ?? 0, at: player.currentTime().seconds)
    }

    /// The end observer goes with the player, so a reaction's dropped player leaves nothing in the notification centre.
    isolated deinit {
        if let endObserver {
            NotificationCenter.default.removeObserver(endObserver)
        }
    }
}

/// The clips the mascots on screen share: one player per looping state, and one per reaction play.
///
/// A mascot moves between places (the Mac sidebar opening and closing, a tab switch on the phone) and one surface
/// disappears as the next appears. Sharing the player means the move only pauses and resumes it, keeping its play
/// time, instead of building a new player and loading its clip each time; one player can feed every layer that
/// shows it, and each visible surface still has its own layer. The last view to stop showing a clip pauses it and
/// keeps it for the next view; it is dropped once another clip of its kind starts. A reaction is shared by its
/// `playID`, so moving mid-reaction resumes that play instead of restarting it, while a second reaction of the
/// same state under a new `playID` gets its own player and plays from its start.
@MainActor
final class MascotClipPlayers {
    static let shared = MascotClipPlayers()

    private struct Entry {
        let state: MascotClip
        let clip: MascotClipPlayer
        var viewers: Int
    }

    private var loops: [MascotClip: Entry] = [:]
    private var reactions: [String: Entry] = [:]

    /// The clip for one more view showing this play, playing; nil when its file cannot be found.
    func acquire(_ state: MascotClip, playID: String) -> MascotClipPlayer? {
        if state.loops {
            return acquireLoop(state)
        }
        if let kept = reactions[playID] {
            if kept.state == state {
                if kept.viewers == 0 {
                    reactions = reactions.filter { $0.key == playID || $0.value.viewers > 0 }
                }
                reactions[playID] = Entry(state: state, clip: kept.clip, viewers: kept.viewers + 1)
                kept.clip.player.play()
                return kept.clip
            }
            if kept.viewers > 0 {
                // One playID naming another clip while it shows: that play keeps its player, this one is unshared.
                guard let clip = MascotClipPlayer(clip: state) else { return nil }
                clip.player.play()
                return clip
            }
        }
        guard let clip = MascotClipPlayer(clip: state) else { return nil }
        reactions = reactions.filter { $0.value.viewers > 0 }
        reactions[playID] = Entry(state: state, clip: clip, viewers: 1)
        clip.player.play()
        return clip
    }

    private func acquireLoop(_ state: MascotClip) -> MascotClipPlayer? {
        let entry: Entry
        if let kept = loops[state] {
            entry = kept
        } else {
            guard let clip = MascotClipPlayer(clip: state) else { return nil }
            entry = Entry(state: state, clip: clip, viewers: 0)
        }
        if entry.viewers == 0 {
            loops = loops.filter { $0.key == state || $0.value.viewers > 0 }
        }
        loops[state] = Entry(state: state, clip: entry.clip, viewers: entry.viewers + 1)
        entry.clip.player.play()
        return entry.clip
    }

    /// Whether a looping clip is shown in one place alone, which may then pause it.
    func hasOneViewer(_ clip: MascotClipPlayer, state: MascotClip) -> Bool {
        guard let entry = loops[state], entry.clip === clip else { return false }
        return entry.viewers == 1
    }

    /// One view stopped showing this play's clip.
    func release(_ clip: MascotClipPlayer, state: MascotClip, playID: String) {
        if state.loops {
            guard let entry = loops[state], entry.clip === clip else {
                clip.player.pause()
                return
            }
            let viewers = max(0, entry.viewers - 1)
            loops[state] = Entry(state: state, clip: entry.clip, viewers: viewers)
            if viewers == 0 {
                clip.player.pause()
            }
            return
        }
        guard let entry = reactions[playID], entry.clip === clip else {
            clip.player.pause()
            return
        }
        let viewers = max(0, entry.viewers - 1)
        reactions[playID] = Entry(state: entry.state, clip: entry.clip, viewers: viewers)
        if viewers == 0 {
            clip.player.pause()
        }
    }
}

/// The clip one surface holds. Taking the same play twice counts one viewer, so a surface that appears twice
/// cannot leak a viewer and keep a loop playing after it goes; taking another play hands the held one back.
struct MascotClipHolding {
    private var held: MascotPlay?
    private(set) var clip: MascotClipPlayer?

    @MainActor
    mutating func acquire(state: MascotClip, playID: String, players: MascotClipPlayers) -> MascotClipPlayer? {
        let play = MascotPlay(state: state, playID: playID)
        if held == play {
            return clip
        }
        release(players: players)
        held = play
        clip = players.acquire(state, playID: playID)
        return clip
    }

    @MainActor
    mutating func release(players: MascotClipPlayers) {
        if let held, let clip {
            players.release(clip, state: held.state, playID: held.playID)
        }
        held = nil
        clip = nil
    }
}

/// The player layer settings every mascot clip needs: BGRA output so the clip's alpha survives decoding,
/// aspect-fit so the whole frame shows, and no backdrop of its own.
@MainActor
func configureMascotPlayerLayer(_ layer: AVPlayerLayer, player: AVPlayer) {
    layer.pixelBufferAttributes = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
    layer.videoGravity = .resizeAspect
    layer.backgroundColor = nil
    layer.isOpaque = false
    layer.player = player
}

/// Reports when a player layer has its first frame, so the still under it can go.
@MainActor
final class MascotLayerReadiness {
    var onReady: (Bool) -> Void
    private var observation: NSKeyValueObservation?

    init(onReady: @escaping (Bool) -> Void) {
        self.onReady = onReady
    }

    func observe(_ layer: AVPlayerLayer) {
        observation = layer.observe(\.isReadyForDisplay, options: [.initial, .new]) { [weak self] layer, _ in
            let ready = layer.isReadyForDisplay
            Task { @MainActor in self?.onReady(ready) }
        }
    }
}

#if os(macOS)
/// A transparent `AVPlayerLayer` without playback controls, fitting its frame.
struct MascotPlayerLayerView: NSViewRepresentable {
    let player: AVPlayer
    let onReady: (Bool) -> Void

    func makeCoordinator() -> MascotLayerReadiness {
        MascotLayerReadiness(onReady: onReady)
    }

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        let layer = AVPlayerLayer()
        configureMascotPlayerLayer(layer, player: player)
        view.layer = layer
        view.wantsLayer = true
        context.coordinator.observe(layer)
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {
        context.coordinator.onReady = onReady
        (view.layer as? AVPlayerLayer)?.player = player
    }
}

/// Reports whether its window is visible, so a hidden window shows the still instead of playing to nobody. It
/// stays in the hierarchy while the still shows, so the window showing again is reported too.
struct MascotWindowVisibilityView: NSViewRepresentable {
    let onWindowVisible: (Bool) -> Void

    /// The view that watches its window come and go, and hide and show.
    final class ReporterView: NSView {
        var onWindowVisible: (Bool) -> Void = { _ in }
        private var occlusion: NSObjectProtocol?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let occlusion {
                NotificationCenter.default.removeObserver(occlusion)
                self.occlusion = nil
            }
            // Leaving the window (a move between places) says nothing about visibility: only a window the view
            // is in can hide it.
            guard let window else { return }
            occlusion = NotificationCenter.default.addObserver(
                forName: NSWindow.didChangeOcclusionStateNotification, object: window, queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated { self?.reportWindowVisible() }
            }
            reportWindowVisible()
        }

        private func reportWindowVisible() {
            guard let window else { return }
            onWindowVisible(window.occlusionState.contains(.visible))
        }
    }

    func makeNSView(context: Context) -> ReporterView {
        let view = ReporterView()
        view.onWindowVisible = onWindowVisible
        return view
    }

    func updateNSView(_ view: ReporterView, context: Context) {
        view.onWindowVisible = onWindowVisible
    }
}
#else
/// A transparent `AVPlayerLayer` without playback controls, fitting its frame.
struct MascotPlayerLayerView: UIViewRepresentable {
    let player: AVPlayer
    let onReady: (Bool) -> Void

    final class PlayerView: UIView {
        override static var layerClass: AnyClass { AVPlayerLayer.self }

        var playerLayer: AVPlayerLayer {
            guard let layer = layer as? AVPlayerLayer else {
                preconditionFailure("PlayerView.layerClass must be AVPlayerLayer")
            }
            return layer
        }
    }

    func makeCoordinator() -> MascotLayerReadiness {
        MascotLayerReadiness(onReady: onReady)
    }

    func makeUIView(context: Context) -> PlayerView {
        let view = PlayerView()
        view.isOpaque = false
        view.backgroundColor = .clear
        view.isUserInteractionEnabled = false
        configureMascotPlayerLayer(view.playerLayer, player: player)
        context.coordinator.observe(view.playerLayer)
        return view
    }

    func updateUIView(_ view: PlayerView, context: Context) {
        context.coordinator.onReady = onReady
        view.playerLayer.player = player
    }
}

/// On iOS the scene phase already says when the app is in the background, so this reports nothing.
struct MascotWindowVisibilityView: UIViewRepresentable {
    let onWindowVisible: (Bool) -> Void

    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        view.isOpaque = false
        view.backgroundColor = .clear
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ view: UIView, context: Context) {}
}
#endif
