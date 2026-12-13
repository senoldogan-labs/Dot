import AVFoundation
import OSLog
import SwiftUI
#if canImport(AppKit)
import AppKit
#endif

/// Plays one state's clip: looped for continuous states, once for reactions.
@MainActor
final class MascotClipPlayer {
    let player: AVQueuePlayer
    /// The item whose end marks a reaction as finished; nil for looping clips.
    let oneShotItem: AVPlayerItem?
    private let looper: AVPlayerLooper?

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
    }
}

/// The looping clips the mascots on screen share: one player per state.
///
/// A mascot moves between places (the Mac sidebar opening and closing, a tab switch on the phone) and one surface
/// disappears as the next appears. Sharing the player means the move only pauses and resumes it, keeping its play
/// time, instead of building a new player and loading its clip each time; one player can feed every layer that
/// shows it, and each visible surface still has its own layer. The last view to stop showing a loop pauses it and
/// keeps it for the next view; it is dropped once another state starts. A reaction plays once for the view that
/// asked for it, so it is never shared: each view gets its own and drops it when it goes.
@MainActor
final class MascotClipPlayers {
    static let shared = MascotClipPlayers()

    private struct Entry {
        let clip: MascotClipPlayer
        var viewers: Int
    }

    private var loops: [MascotClip: Entry] = [:]

    /// The clip for one more view showing `state`, playing; nil when its file cannot be found.
    func acquire(_ state: MascotClip) -> MascotClipPlayer? {
        guard state.loops else {
            guard let clip = MascotClipPlayer(clip: state) else { return nil }
            clip.player.play()
            return clip
        }
        let entry: Entry
        if let kept = loops[state] {
            entry = kept
        } else {
            guard let clip = MascotClipPlayer(clip: state) else { return nil }
            entry = Entry(clip: clip, viewers: 0)
        }
        if entry.viewers == 0 {
            loops = loops.filter { $0.key == state || $0.value.viewers > 0 }
        }
        loops[state] = Entry(clip: entry.clip, viewers: entry.viewers + 1)
        entry.clip.player.play()
        return entry.clip
    }

    /// One view stopped showing `state`'s clip.
    func release(_ clip: MascotClipPlayer, state: MascotClip) {
        guard state.loops, let entry = loops[state], entry.clip === clip else {
            clip.player.pause()
            return
        }
        let viewers = max(0, entry.viewers - 1)
        loops[state] = Entry(clip: entry.clip, viewers: viewers)
        if viewers == 0 {
            clip.player.pause()
        }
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
