import AVKit
import DotEngine
import SwiftUI
import UIKit
import os

private let playerLogger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "player")

/// The first frame and the length of a video a message carried.
struct VideoPreview {
    let frame: UIImage
    let duration: Double?
}

/// A ``VideoPreview`` for an `NSCache`, which keeps objects and may let them go under memory pressure.
final class VideoPreviewBox {
    let preview: VideoPreview
    init(_ preview: VideoPreview) { self.preview = preview }
}

/// The length of a video as a tile says it: "0:14", "12:03".
func durationWords(_ seconds: Double) -> String {
    Duration.seconds(seconds.rounded()).formatted(.time(pattern: .minuteSecond))
}

/// One tile of a photo, a video or a sound: its picture (the video's first frame), the play glyph over a video, its length
/// at the foot, and while it is being made ready a ring that fills. The composer and the chat draw the same tile, so a
/// video looks as it did when it was added (item 1992).
struct MediaTile: View {
    let preview: UIImage?
    let duration: Double?
    let playable: Bool
    /// The glyph while there is no picture yet.
    let icon: String
    /// 0 to 1 while the file is being prepared or sent; `nil` when it is ready.
    let progress: Double?
    @ScaledMetric(relativeTo: .body) private var side: CGFloat = 96

    var body: some View {
        ZStack {
            Tone.nested
            if let preview {
                // Filling the tile, a wide picture hangs over its sides, where it takes no tap (item 4130).
                Image(uiImage: preview).resizable().scaledToFill().allowsHitTesting(false)
            } else {
                AppGlyph(name: icon, size: 24).foregroundStyle(Tone.secondary)
            }
            if playable && progress == nil {
                Image(pen: "play.fill")
                    .font(.system(.callout, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 36, height: 36)
                    .background(.black.opacity(0.5), in: Circle())
                    .accessibilityHidden(true)
            }
            if let progress {
                ProgressView(value: min(1, max(0, progress)))
                    .progressViewStyle(.circular)
                    .tint(.white)
                    .frame(width: 36, height: 36)
                    .padding(Space.xs)
                    .background(.black.opacity(0.5), in: Circle())
                    .accessibilityIdentifier("tile.progress")
            }
        }
        .frame(width: side, height: side)
        .overlay(alignment: .bottomLeading) {
            if let duration {
                Text(verbatim: durationWords(duration))
                    .textRole(.label).foregroundStyle(.white).monospacedDigit()
                    .padding(.horizontal, Space.xs).padding(.vertical, Space.xxs)
                    .background(.black.opacity(0.5), in: Capsule())
                    .padding(Space.xs)
                    .accessibilityIdentifier("tile.duration")
            }
        }
        .clipShape(rounded(Radius.message))
        .contentShape(rounded(Radius.message))
    }
}

extension View {
    /// The room beside a tile or a card takes its own taps and does nothing with them: a tap on empty room up to about
    /// 28 pt outside a button was given to the button, and opened the video (item 4130). `alignment` is where the view
    /// stands in that room.
    func takesTapsBeside(alignment: Alignment) -> some View {
        frame(maxWidth: .infinity, alignment: alignment).contentShape(Rectangle()).onTapGesture {}
    }
}

/// What the owner's message carried, above its words (item 1992): a photo as its picture, a video as a tile that plays
/// full screen on a tap, a sound or any other file as a chip with its name and size.
struct OwnerFilesView: View {
    let files: [AttachedFile]

    var body: some View {
        let images: [AttachedFile] = chatImages(of: files)
        let videos: [AttachedFile] = files.filter { $0.kind == "video" }
        let chips: [AttachedFile] = files.filter { !["image", "video", "secret"].contains($0.kind) }
        VStack(alignment: .trailing, spacing: Space.xxs) {
            if chatImagesStandAsStack(files) {
                OwnerPictureStack(files: images)
            } else if let image = images.first {
                OwnerPictureTile(file: image)
                    .modifier(GalleryBubbleMenu(source: .attachment, refs: [image.id]))
            }
            if !videos.isEmpty {
                // Videos stay their own tiles beside any picture stack.
                let row = HStack(spacing: Space.xxs) {
                    ForEach(videos, id: \.id) { file in
                        OwnerVideoTile(file: file)
                            .modifier(GalleryBubbleMenu(source: .attachment, refs: [file.id]))
                    }
                }
                ViewThatFits(in: .horizontal) {
                    row
                    ScrollView(.horizontal) { row }.scrollIndicators(.hidden).defaultScrollAnchor(.trailing)
                }
            }
            ForEach(files.filter { $0.kind == "secret" }, id: \.id) { OwnerSecretChip(name: $0.name) }
            ForEach(chips, id: \.id) { file in
                OwnerFileChip(file: file).modifier(GalleryBubbleMenu(source: .attachment, refs: [file.id]))
            }
        }
        .takesTapsBeside(alignment: .trailing)
    }
}

/// A photo the message carried: a tap shows it full screen at its own size, as the Mac keeps it (item 2752).
private struct OwnerPictureTile: View {
    let file: AttachedFile
    @Environment(AppModel.self) private var model: AppModel
    @State private var picture: UIImage?
    @State private var viewing: Bool = false

    var body: some View {
        Button { viewing = true } label: {
            MediaTile(preview: picture, duration: nil, playable: false, icon: "photo", progress: nil)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(String(localized: "Photo \(file.name)", comment: "VoiceOver: a photo the owner's message carried; the argument is its name"))
        .accessibilityIdentifier("owner.file.photo")
        .task(id: file.id) { picture = await model.attachmentPicture(file.id) }
        .fullScreenCover(isPresented: $viewing) {
            PhotoViewerScreen(name: file.name, load: { try await model.wholeAttachmentPicture(file.id) }, close: { viewing = false })
        }
    }
}

private struct OwnerVideoTile: View {
    let file: AttachedFile
    @Environment(AppModel.self) private var model: AppModel
    @State private var preview: VideoPreview?
    @State private var playing: PlayedMedia?
    @State private var failure: String?

    var body: some View {
        Button {
            Task { open(await model.attachmentAsset(file.id)) }
        } label: {
            MediaTile(preview: preview?.frame, duration: preview?.duration, playable: true, icon: "film", progress: nil)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(String(localized: "Play video \(file.name)", comment: "VoiceOver: a video the owner's message carried; the argument is its name"))
        .accessibilityIdentifier("owner.file.video")
        .task(id: file.id) { preview = await model.attachmentVideo(file.id) }
        .playsMedia($playing)
        .openFailure($failure)
    }

    private func open(_ opened: Result<AVURLAsset, FileFailure>) {
        switch opened {
        case .success(let made):
            playing = PlayedMedia(asset: made, kind: .video, label: file.name, reload: { await model.attachmentAsset(file.id) })
        case .failure(let why): failure = why.words
        }
    }
}

/// A secret the message carried (item 4421): its name alone, and nothing to open.
private struct OwnerSecretChip: View {
    let name: String

    var body: some View {
        FileChipLabel(icon: "lock", name: name, detail: secretWords())
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("owner.file.secret")
    }
}

/// The face of a chip in a message: its glyph, its name and a quiet line under it.
private struct FileChipLabel: View {
    let icon: String
    let name: String
    let detail: String

    var body: some View {
        HStack(spacing: Space.xs) {
            Image(pen: icon).foregroundStyle(Tone.secondary).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 0) {
                Text(verbatim: name).textRole(.footnote).lineLimit(1).truncationMode(.middle)
                Text(verbatim: detail).textRole(.label).foregroundStyle(Tone.secondary)
            }
            .frame(maxWidth: 200, alignment: .leading)
        }
        .padding(.horizontal, Space.s)
        .padding(.vertical, Space.xs)
        .background(Tone.nested, in: rounded(Radius.inner))
    }
}

private struct OwnerFileChip: View {
    let file: AttachedFile
    @Environment(AppModel.self) private var model: AppModel
    @State private var playing: PlayedMedia?
    @State private var failure: String?

    @State private var showing: Bool = false

    private var isSound: Bool { file.kind == "audio" }

    var body: some View {
        let chip = FileChipLabel(
            icon: isSound ? "waveform" : "doc", name: file.name, detail: Int64(file.size).formatted(.byteCount(style: .file)))
        if isSound {
            Button {
                Task { open(await model.attachmentAsset(file.id)) }
            } label: { chip }
                .buttonStyle(.plain)
                .accessibilityIdentifier("owner.file.sound")
                .playsMedia($playing)
                .openFailure($failure)
        } else {
            // A document, a table, a page or any other file: its preview in the sheet (item 2781), as a path an answer names.
            Button { showing = true } label: { chip }
                .buttonStyle(.plain)
                .accessibilityIdentifier("owner.file.chip")
                .sheet(isPresented: $showing) { FilePreviewSheet(path: file.name, close: { showing = false }, attachment: file.id) }
        }
    }
}

extension OwnerFileChip {
    fileprivate func open(_ opened: Result<AVURLAsset, FileFailure>) {
        switch opened {
        case .success(let made):
            playing = PlayedMedia(asset: made, kind: .audio, label: file.name, reload: { await model.attachmentAsset(file.id) })
        case .failure(let why): failure = why.words
        }
    }
}

extension View {
    /// Says why a tapped video or sound did not open, instead of leaving the tap without an answer.
    fileprivate func openFailure(_ words: Binding<String?>) -> some View {
        alert(
            String(localized: "The file did not open", comment: "Alert title: a video or a sound of the owner's message could not be played"),
            isPresented: Binding(get: { words.wrappedValue != nil }, set: { if !$0 { words.wrappedValue = nil } })
        ) {
            Button(String(localized: "OK", comment: "Button that dismisses an alert"), role: .cancel) {}
        } message: {
            Text(words.wrappedValue ?? "")
        }
    }
}

/// A video or a sound to play full screen. The cover is made from it, so it never shows before the player has one: a
/// cover opened by a flag, its asset kept beside it, was drawn without it and stayed white (item 4130).
struct PlayedMedia: Identifiable {
    let id: UUID = UUID()
    let asset: AVURLAsset
    let kind: MediaPlaybackKind
    let label: String
    let reload: @MainActor () async -> Result<AVURLAsset, FileFailure>
}

extension View {
    /// The full-screen player over this view while `playing` holds something to play.
    func playsMedia(_ playing: Binding<PlayedMedia?>) -> some View {
        fullScreenCover(item: playing) { shown in
            MediaPlayerScreen(asset: shown.asset, kind: shown.kind, label: shown.label, reload: shown.reload, close: { playing.wrappedValue = nil })
        }
    }
}

/// A video or sound in the full-screen owner attachment viewer, using the same player as a file preview.
struct MediaPlayerScreen: View {
    let asset: AVURLAsset
    let kind: MediaPlaybackKind
    let label: String
    let reload: @MainActor () async -> Result<AVURLAsset, FileFailure>
    let close: () -> Void

    var body: some View {
        ZStack(alignment: .topLeading) {
            Color.black.ignoresSafeArea()
            MediaPlaybackView(asset: asset, kind: kind, label: label, identifier: "player.video", reload: reload)
                .ignoresSafeArea()
            Button(action: close) {
                Image(pen: "xmark")
                    .font(.system(.body, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: Metric.hit, height: Metric.hit)
                    .background(.black.opacity(0.5), in: Circle())
                    .padding(Space.s)
            }
            .accessibilityLabel(String(localized: "Close", comment: "VoiceOver: closes the full-screen video"))
            .accessibilityIdentifier("player.close")
        }
    }
}

enum MediaPlaybackKind {
    case video, audio

    var failureWords: String {
        switch self {
        case .video: String(localized: "The video could not be loaded.", comment: "Player: a video failed to play")
        case .audio: String(localized: "The audio could not be loaded.", comment: "Player: a sound failed to play")
        }
    }
}

/// One player's item, and the identity that all asynchronous changes must still belong to.
@MainActor @Observable final class MediaPlayback {
    let player = AVPlayer()
    private(set) var item: AVPlayerItem?
    private(set) var failed = false
    private(set) var trying = false
    private(set) var detail: String?
    private var retryTask: Task<Void, Never>?
    private(set) var generation = 0
    private var statusObserver: NSKeyValueObservation?
    private var endObserver: NSObjectProtocol?

    func start(_ asset: AVURLAsset) {
        stopObserving()
        generation += 1
        let mine = generation
        failed = false
        detail = nil
        let next = AVPlayerItem(asset: asset)
        item = next
        // Read from the item itself: the change of an Objective-C enum reaches Swift with no new value in it.
        statusObserver = next.observe(\.status, options: [.initial, .new]) { @Sendable [weak self] item, _ in
            let status = item.status
            Task { @MainActor [weak self] in self?.statusChanged(status, for: mine) }
        }
        endObserver = NotificationCenter.default.addObserver(forName: AVPlayerItem.failedToPlayToEndTimeNotification, object: next, queue: nil) { [weak self] _ in
            Task { @MainActor [weak self] in self?.itemFailed(mine) }
        }
        player.replaceCurrentItem(with: next)
        player.play()
    }

    func statusChanged(_ status: AVPlayerItem.Status, for attempt: Int) {
        if status == .failed { itemFailed(attempt) }
    }

    func itemFailed(_ attempt: Int) {
        guard attempt == generation, item != nil, !trying else { return }
        player.pause()
        failed = true
    }

    @discardableResult func retry(_ reload: @escaping @MainActor () async -> Result<AVURLAsset, FileFailure>) -> Task<Void, Never>? {
        guard failed, !trying else { return nil }
        trying = true
        generation += 1
        let mine = generation
        let next = Task { @MainActor in
            let result = await reload()
            guard mine == generation, !Task.isCancelled else { return }
            trying = false
            retryTask = nil
            switch result {
            case .success(let asset): start(asset)
            case .failure(let why): detail = why.words
            }
        }
        retryTask = next
        return next
    }

    private func stopObserving() {
        statusObserver?.invalidate()
        statusObserver = nil
        if let endObserver { NotificationCenter.default.removeObserver(endObserver) }
        endObserver = nil
    }

    func stop() {
        generation += 1
        stopObserving()
        retryTask?.cancel()
        retryTask = nil
        trying = false
        player.pause()
        item = nil
        player.replaceCurrentItem(with: nil)
    }
}

/// The player's own status, not the presence of a screen, tells when it failed. An unknown item is still loading.
/// Both observers are scoped to a replacement item; a queued event from an earlier try cannot change this one.
struct MediaPlaybackView: View {
    let asset: AVURLAsset
    let kind: MediaPlaybackKind
    let label: String
    let identifier: String
    let reload: @MainActor () async -> Result<AVURLAsset, FileFailure>
    @State private var playback = MediaPlayback()
    @State private var before: AudioSessionState?

    var body: some View {
        ZStack {
            VideoPlayer(player: playback.player)
                .accessibilityLabel(label)
                .accessibilityIdentifier(identifier)
            if playback.failed {
                VStack(spacing: Space.s) {
                    Text(kind.failureWords).textRole(.headline)
                    if let detail = playback.detail { Text(detail).textRole(.footnote) }
                    if playback.trying {
                        ProgressView().accessibilityLabel(String(localized: "Loading the file", comment: "VoiceOver: a file preview is being fetched"))
                    } else {
                        Button(String(localized: "Try again", comment: "Under a refused message: sends it again")) { playback.retry(reload) }
                            .buttonStyle(.borderedProminent)
                            .frame(minHeight: Metric.hit)
                            .accessibilityIdentifier("player.retry")
                    }
                }
                .multilineTextAlignment(.center)
                .padding(Space.gutter)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .foregroundStyle(.white)
                .background(Color.black)
                .accessibilityIdentifier("player.failure")
            }
        }
        .onAppear {
            // Played as a movie is: the Ring/Silent switch does not mute it.
            before = AudioSessionState.take(for: .playback)
            playback.start(asset)
        }
        .onDisappear {
            playback.stop()
            before?.restore()
            before = nil
        }
    }
}

/// The audio session as it was, for the player to put back.
struct AudioSessionState {
    let category: AVAudioSession.Category
    let mode: AVAudioSession.Mode
    let options: AVAudioSession.CategoryOptions

    /// Switches the session to ``category`` (movie playback) and answers what it was; `nil` when it could not be switched.
    static func take(for category: AVAudioSession.Category) -> AudioSessionState? {
        let session: AVAudioSession = AVAudioSession.sharedInstance()
        let was: AudioSessionState = AudioSessionState(category: session.category, mode: session.mode, options: session.categoryOptions)
        do {
            try session.setCategory(category, mode: .moviePlayback, options: [])
            try session.setActive(true)
            return was
        } catch {
            playerLogger.warning("the audio session could not be set for playback error=\(String(describing: error), privacy: .public)")
            return nil
        }
    }

    func restore() {
        let session: AVAudioSession = AVAudioSession.sharedInstance()
        do {
            try session.setActive(false, options: .notifyOthersOnDeactivation)
            try session.setCategory(category, mode: mode, options: options)
        } catch {
            playerLogger.warning("the audio session could not be put back error=\(String(describing: error), privacy: .public)")
        }
    }
}
