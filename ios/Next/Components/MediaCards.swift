import AVKit
import DotEngine
import SwiftUI
import UIKit

// The videos and pictures an answer names stand under its bubble as cards (item 4057): the first frame or the picture in a
// frame of one height, which is there before the picture comes, and under a video Save video, Share and ⋯.

/// The most cards under one answer; more stay names.
private let cardsPerAnswer: Int = 3
/// The longest side of a card's picture, in pixels: a card is at most 320 pt wide.
private let cardPixels: CGFloat = 720
/// How long a video's first frame is waited for, so that a Mac gone to sleep leaves words on the card, not a spinner.
private let frameWait: Duration = .seconds(30)

struct MediaCardKey: Hashable {
    let thread: String
    let name: String
}

/// What one card keeps while the app runs, so that a row scrolling away ends none of it: the Mac's facts of its file, why
/// it cannot be shown, what its menu last said and the copy under way.
@MainActor @Observable final class MediaCardSlot {
    let key: MediaCardKey
    let export: MediaExport = MediaExport()
    var notice: (tone: NoticeTone, words: String)?
    private(set) var file: ShownFile?
    private(set) var failure: String?
    /// The run that had ended when the facts were read last: a later one may have written the file anew.
    @ObservationIgnored private var asOf: String?

    init(key: MediaCardKey) { self.key = key }

    /// Reads the file's facts as they are once the run `after` ended, then its first frame or picture; `nil` when the Mac
    /// gives none, with why in `failure`.
    func read(_ model: AppModel, after: String?) async -> VideoPreview? {
        if file != nil, asOf != after { model.forgetFacts(key.name, thread: key.thread) }
        asOf = after
        failure = nil
        let facts: Result<ShownFile, FileFailure> = await model.shownFile(key.name, attachment: nil, thread: key.thread)
        guard !Task.isCancelled else { return nil }
        let shown: ShownFile
        switch facts {
        case .success(let file): shown = file
        case .failure(let why):
            // A file that is gone, or a Mac that cannot be asked, has nothing to save or share.
            file = nil
            failure = why.words
            return nil
        }
        file = shown
        let picture: Result<VideoPreview, FileFailure> = await model.cardPicture(shown, thread: key.thread)
        guard !Task.isCancelled else { return nil }
        switch picture {
        case .success(let preview): return preview
        case .failure(let why):
            failure = why.words
            return nil
        }
    }
}

/// The cards of every chat, held by the app.
@MainActor @Observable final class MediaCardShelf {
    @ObservationIgnored private var slots: [MediaCardKey: MediaCardSlot] = [:]
    /// First frames and pictures, by chat, path and when the file changed, up to about 32 MB of them.
    @ObservationIgnored private let pictures: NSCache<NSString, VideoPreviewBox> = {
        let cache: NSCache<NSString, VideoPreviewBox> = NSCache()
        cache.totalCostLimit = 32 * 1024 * 1024
        return cache
    }()
    /// The cards a copy was asked of: the chat's screen presents their sheets, so a row out of sight loses none.
    private(set) var copying: [MediaCardSlot] = []

    func slot(_ key: MediaCardKey) -> MediaCardSlot {
        if let held: MediaCardSlot = slots[key] { return held }
        let made: MediaCardSlot = MediaCardSlot(key: key)
        slots[key] = made
        return made
    }

    func picture(of file: ShownFile, thread: String) -> VideoPreview? {
        pictures.object(forKey: pictureKey(file, thread))?.preview
    }

    func keep(_ preview: VideoPreview, of file: ShownFile, thread: String) {
        let cost: Int = preview.frame.cgImage.map { $0.bytesPerRow * $0.height } ?? 0
        pictures.setObject(VideoPreviewBox(preview), forKey: pictureKey(file, thread), cost: cost)
    }

    private func pictureKey(_ file: ShownFile, _ thread: String) -> NSString {
        "\(thread)\n\(file.path)\n\(file.modified)" as NSString
    }

    func copies(_ slot: MediaCardSlot) {
        if !copying.contains(where: { $0 === slot }) { copying.append(slot) }
    }

    /// The export of this chat's card whose copy waits to be shared or kept in Files: the one that was whole first, so
    /// that the next waits until its sheet is put away.
    func presenting(_ thread: String) -> MediaExport? {
        let waiting: [(ready: ContinuousClock.Instant, export: MediaExport)] = copying.filter { $0.key.thread == thread }
            .compactMap { slot in slot.export.presentation.map { ($0.ready, slot.export) } }
        return waiting.min { $0.ready < $1.ready }?.export
    }

    /// The chat left the screen: a copy to share or to keep in Files is dropped, as closing the preview sheet drops it; one
    /// on its way to Photos goes on.
    func leave(_ thread: String) {
        for slot in copying where slot.key.thread == thread && slot.export.working != .photos { slot.export.close() }
        copying.removeAll { $0.key.thread == thread && $0.export.working == nil }
    }

    func forget() {
        for slot in copying { slot.export.close() }
        copying = []
        slots = [:]
        pictures.removeAllObjects()
    }
}

extension AppModel {
    /// A card's first frame or picture, read once for each version of the file.
    func cardPicture(_ file: ShownFile, thread: String) async -> Result<VideoPreview, FileFailure> {
        if let held: VideoPreview = mediaCards.picture(of: file, thread: thread) { return .success(held) }
        let made: Result<VideoPreview, FileFailure>
        switch file.preview {
        case .video: made = await cardFrame(file, thread: thread)
        case .image: made = await macPicture(file, thread: thread, longest: cardPixels).map { VideoPreview(frame: $0, duration: nil) }
        case .unshown(let reason): return .failure(FileFailure(words: reason))
        default:
            return .failure(FileFailure(words: String(localized: "Files of this kind are not shown here.", comment: "File preview: a file of a kind neither the Mac nor the phone shows")))
        }
        if case .success(let preview) = made { mediaCards.keep(preview, of: file, thread: thread) }
        return made
    }

    private func cardFrame(_ file: ShownFile, thread: String) async -> Result<VideoPreview, FileFailure> {
        switch await freshFileAsset(file, thread: thread) {
        case .failure(let why): return .failure(why)
        case .success(let asset):
            do {
                return .success(try await firstFrame(of: asset, longest: cardPixels))
            } catch {
                answersLogger.warning("a video's first frame was not read path=\(file.path, privacy: .public) error=\(String(describing: error), privacy: .public)")
                return .failure(FileFailure(words: MediaPlaybackKind.video.failureWords))
            }
        }
    }

    /// The first frame and the length of a video, at most `longest` pixels on a side; it gives up after `frameWait`.
    func firstFrame(of asset: AVURLAsset, longest: CGFloat) async throws -> VideoPreview {
        let generator: AVAssetImageGenerator = AVAssetImageGenerator(asset: asset)
        generator.appliesPreferredTrackTransform = true
        generator.maximumSize = CGSize(width: longest, height: longest)
        let deadline: Task<Void, any Error> = Task {
            try await Task.sleep(for: frameWait)
            asset.cancelLoading()
            generator.cancelAllCGImageGeneration()
        }
        defer { deadline.cancel() }
        let duration: Double = try await asset.load(.duration).seconds
        let frame: CGImage = try await generator.image(at: .zero).image
        return VideoPreview(frame: UIImage(cgImage: frame), duration: duration.isFinite ? duration : nil)
    }

    /// The picture of the Mac at `file`, decoded at most `longest` pixels on a side.
    func macPicture(_ file: ShownFile, thread: String, longest: CGFloat) async -> Result<UIImage, FileFailure> {
        guard file.size <= phoneImageBytes else { return .failure(FileFailure(words: tooLargeWords)) }
        guard let api: DaemonAPI = settingsAPI else { return .failure(FileFailure(words: fileFailureWords(.transport(path: file.path, underlying: URLError(.notConnectedToInternet))))) }
        do throws(DaemonRequestError) {
            let data: Data = try await api.fileImage(path: file.path, thread: thread)
            switch await ImageSizing.preparedMediaPreviewResult(data, longest: longest) {
            case .success(let image): return .success(image)
            case .failure(.tooLarge): return .failure(FileFailure(words: tooLargeWords))
            case .failure(.unreadable): return .failure(FileFailure(words: String(localized: "The image could not be read.", comment: "Composer attachment error")))
            }
        } catch {
            answersLogger.warning("a picture was not read path=\(file.path, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return .failure(FileFailure(words: fileFailureWords(error)))
        }
    }
}

/// The cards under an answer's bubble. None while the answer is being written, and none in the focus overlay, which draws
/// the bubble alone. `shown` are the pictures the chat shows already.
struct AnswerMediaCards: View {
    let markdown: String
    let shown: () -> [String]
    @Environment(\.fileThread) private var thread: String?
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        if let thread {
            let names: [String] = DrawnAnswers.names(of: markdown)
            if names.contains(where: { mediaCardKind($0) != nil }) {
                let files: FileChips = NamedFileBook.shared.chips(names, thread: thread)
                ForEach(mediaCards(names, files: files, shown: shown(), most: cardsPerAnswer)) { card in
                    MediaCardView(card: card, slot: model.mediaCards.slot(MediaCardKey(thread: thread, name: card.name)))
                }
            }
        }
    }
}

private struct MediaCardView: View {
    let card: MediaCardName
    let slot: MediaCardSlot
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.filesAsOf) private var after: String?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @ScaledMetric(relativeTo: .body) private var height: CGFloat = 220
    @State private var preview: VideoPreview?
    @State private var attempt: Int = 0
    @State private var playing: Playing?
    @State private var viewing: Bool = false

    /// The video being played full screen; the cover is made from it, so it never shows before the player has one.
    private struct Playing: Identifiable {
        let id: UUID = UUID()
        let asset: AVURLAsset
        let file: ShownFile
    }

    private struct Reading: Hashable {
        let after: String?
        let online: Bool
        let attempt: Int
    }

    private var name: String { slot.file?.name ?? (card.name as NSString).lastPathComponent }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            picture
            if card.kind == .video { MediaCardButtons(slot: slot) }
        }
        .frame(maxWidth: dynamicTypeSize.isAccessibilitySize ? .infinity : 320, alignment: .leading)
        .task(id: Reading(after: after, online: model.online, attempt: attempt)) {
            let read: VideoPreview? = await slot.read(model, after: after)
            if !Task.isCancelled { preview = read }
        }
        .fullScreenCover(item: $playing) { shown in
            MediaPlayerScreen(
                asset: shown.asset, kind: .video, label: shown.file.name, reload: { await model.freshFileAsset(shown.file, thread: slot.key.thread) },
                close: { playing = nil })
        }
        .fullScreenCover(isPresented: $viewing) {
            if let file = slot.file {
                PhotoViewerScreen(
                    name: file.name, load: { try await model.macPicture(file, thread: slot.key.thread, longest: ImageSizing.zoom).get() }, close: { viewing = false })
            }
        }
    }

    private var picture: some View {
        let shown: VideoPreview? = preview ?? slot.file.flatMap { model.mediaCards.picture(of: $0, thread: slot.key.thread) }
        let ready: Bool = shown != nil && slot.failure == nil
        return Button(action: open) {
            ZStack {
                Tone.nested
                if let shown {
                    Image(uiImage: shown.frame).resizable().scaledToFit()
                } else if slot.failure == nil {
                    ProgressView()
                }
                if ready && card.kind == .video {
                    Image(systemName: "play.fill")
                        .font(.system(.title3, weight: .semibold)).foregroundStyle(.white)
                        .frame(width: Metric.hit, height: Metric.hit)
                        .background(.black.opacity(0.5), in: Circle())
                }
            }
            .frame(maxWidth: .infinity)
            .frame(height: min(height, 320))
            .overlay(alignment: .bottomLeading) {
                // A notice stands at the foot of the frame, where the length is.
                if let duration = shown?.duration, slot.export.notice == nil, slot.notice == nil {
                    Text(verbatim: durationWords(duration))
                        .textRole(.label).foregroundStyle(.white).monospacedDigit()
                        .padding(.horizontal, Space.xs).padding(.vertical, Space.xxs)
                        .background(.black.opacity(0.5), in: Capsule())
                        .padding(Space.xs)
                }
            }
            .clipShape(rounded(Radius.inner))
            .contentShape(rounded(Radius.inner))
        }
        .buttonStyle(.plain)
        .disabled(!ready)
        .accessibilityLabel(label(shown))
        .accessibilityIdentifier(card.kind == .video ? "answer.video" : "answer.picture")
        .overlay { cover }
    }

    private func label(_ shown: VideoPreview?) -> String {
        guard card.kind == .video else {
            return String(localized: "Photo \(name)", comment: "VoiceOver: a photo the owner's message carried; the argument is its name")
        }
        guard let seconds: Double = shown?.duration else {
            return String(localized: "Play video \(name)", comment: "VoiceOver: a video the owner's message carried; the argument is its name")
        }
        let length: String = Duration.seconds(seconds.rounded()).formatted(.units(allowed: [.minutes, .seconds], width: .wide))
        return String(localized: "Play video \(name), \(length)", comment: "VoiceOver: a video an answer names; the arguments are its name and its length")
    }

    /// What lies over the frame: why there is no picture, with Try again, or what the last copy or menu choice came to.
    @ViewBuilder private var cover: some View {
        if let failure = slot.failure {
            MediaCardCover(alignment: .center) {
                Text(failure).textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
                Button(String(localized: "Try again", comment: "Under a refused message: sends it again")) {
                    model.forgetFacts(slot.key.name, thread: slot.key.thread)
                    attempt += 1
                }
                .buttonStyle(SecondaryButtonStyle())
                .accessibilityIdentifier("answer.media.retry")
            }
            .background(Tone.chatCard, in: rounded(Radius.inner))
        } else if let notice = slot.export.notice {
            // At the foot of the frame, so that the picture stays in sight above it.
            MediaCardCover(alignment: .bottom) {
                VStack(spacing: Space.xs) {
                    Notice(tone: notice.tone, message: notice.words, dismiss: slot.export.dismissNotice)
                    if let remedy = notice.remedy { MediaExportRemedyButton(export: slot.export, remedy: remedy) }
                }
                .background(Tone.chatCard, in: rounded(Radius.inner))
            }
        } else if let notice = slot.notice {
            MediaCardCover(alignment: .bottom) {
                Notice(tone: notice.tone, message: notice.words, dismiss: { slot.notice = nil })
                    .background(Tone.chatCard, in: rounded(Radius.inner))
            }
        }
    }

    private func open() {
        guard let file = slot.file else { return }
        guard card.kind == .video else {
            viewing = true
            return
        }
        Task {
            switch await model.freshFileAsset(file, thread: slot.key.thread) {
            case .success(let made): playing = Playing(asset: made, file: file)
            case .failure(let why): slot.notice = (.failure, why.words)
            }
        }
    }
}

/// Words and buttons over a card's frame, which scroll when a large text size makes them taller than it.
private struct MediaCardCover<Content: View>: View {
    let alignment: Alignment
    @ViewBuilder let content: Content

    var body: some View {
        let stack = VStack(spacing: Space.xs) { content }.padding(Space.s).frame(maxWidth: .infinity)
        ViewThatFits(in: .vertical) {
            stack
            ScrollView { stack }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: alignment)
    }
}

/// Save video, Share and ⋯ under a video's card. While a copy is made, Save shows its progress and a tap cancels it.
private struct MediaCardButtons: View {
    let slot: MediaCardSlot
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Space.m) { buttons }.fixedSize(horizontal: true, vertical: false)
            VStack(alignment: .leading, spacing: 0) { buttons }
        }
        .buttonStyle(.plain)
        .foregroundStyle(Tone.text)
        // A copy under way can be cancelled even once the Mac no longer gives the file's facts.
        .disabled(slot.file == nil && slot.export.working == nil)
    }

    @ViewBuilder private var buttons: some View {
        let copying: Bool = slot.export.working != nil
        Button {
            if copying { slot.export.cancelCopy() } else { start(.photos) }
        } label: {
            AppLabel(MediaExportAction.photos.title, systemImage: "square.and.arrow.down", textStyle: .subheadline)
                .textRole(.footnote)
                .opacity(copying ? 0 : 1)
                .overlay(alignment: .leading) {
                    if copying {
                        HStack(spacing: Space.xs) {
                            ProgressView()
                            if slot.export.canCancel { Text(String(localized: "Cancel", comment: "Stops an operation")).textRole(.footnote) }
                        }
                    }
                }
                .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                .contentShape(Rectangle())
        }
        .disabled(copying ? !slot.export.canCancel : slot.export.isBusy)
        .accessibilityLabel(saveLabel)
        .accessibilityIdentifier("answer.media.save")
        Button { start(.share) } label: {
            AppLabel(MediaExportAction.share.title, systemImage: "square.and.arrow.up", textStyle: .subheadline)
                .textRole(.footnote)
                .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                .contentShape(Rectangle())
        }
        .disabled(slot.export.isBusy)
        .accessibilityIdentifier("answer.media.share")
        Menu {
            if let file = slot.file {
                FileMenuItems(
                    file: file, saveToFiles: { start(.files) }, saveDisabled: slot.export.isBusy,
                    reveal: { tell { await model.revealNotice(file.path, thread: slot.key.thread) } },
                    openOnMac: file.opens ? { tell { await model.openNotice(file.path, thread: slot.key.thread) } } : nil
                ) {}
            }
        } label: {
            Image(systemName: "ellipsis")
                .frame(width: Metric.hit, height: Metric.hit)
                .contentShape(Rectangle())
        }
        .accessibilityLabel(String(localized: "File actions", comment: "VoiceOver: the menu of a file preview's actions"))
        .accessibilityIdentifier("answer.media.more")
    }

    private var saveLabel: String {
        guard slot.export.working != nil else { return MediaExportAction.photos.title }
        return slot.export.canCancel
            ? String(localized: "Cancel", comment: "Stops an operation")
            : String(localized: "Saving video…", comment: "Photos is writing the video")
    }

    private func start(_ action: MediaExportAction) {
        guard let file = slot.file else { return }
        slot.notice = nil
        model.mediaCards.copies(slot)
        slot.export.start(action) { await model.keptMedia(file, thread: slot.key.thread) }
    }

    private func tell(_ said: @escaping @MainActor () async -> (tone: NoticeTone, words: String)) {
        Task { slot.notice = await said() }
    }
}

/// The sheets of the copies this chat's cards made, presented from the chat's screen: the row that asked may be out of
/// sight by the time its copy is whole.
struct MediaCardSheets: ViewModifier {
    let thread: String
    @Environment(AppModel.self) private var model: AppModel

    func body(content: Content) -> some View {
        content.mediaExportSheet(model.mediaCards.presenting(thread))
    }
}

/// The names of videos and pictures the chat's answers hold, asked about before their rows are drawn, so that a card is
/// there when its row first is.
@MainActor func namedMedia(_ items: [TranscriptItem]) -> [String] {
    items.flatMap { item -> [String] in
        let words: String
        switch item {
        case .answer(_, let text, false, _): words = text
        case .helperReport(_, let report) where report.isMemberMessage: words = report.report
        default: return []
        }
        guard mayNameMedia(words) else { return [] }
        return DrawnAnswers.names(of: words).filter { mediaCardKind($0) != nil }
    }
}
