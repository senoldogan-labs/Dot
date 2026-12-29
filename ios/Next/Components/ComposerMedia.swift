import AVFoundation
import CoreTransferable
import DotEngine
import os
import SwiftUI
import UIKit
import UniformTypeIdentifiers

private let composerLogger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "composer")

/// How far a video's re-encoding has got (item 1992), for its tile's ring.
@MainActor @Observable final class ExportProgress: Equatable {
    var fraction: Double = 0
    nonisolated static func == (left: ExportProgress, right: ExportProgress) -> Bool { left === right }
}

struct ComposerAttachment: Identifiable, Equatable {
    enum Content: Equatable {
        case ready(OutgoingAttachment)
        case needsTrim(MovieFile, name: String, bytes: Int)
        /// A video being re-encoded: its tile is on show at once, with the first frame and a ring that fills.
        case exporting(name: String, ExportProgress)
    }

    let id: UUID
    let content: Content
    let preview: UIImage?
    let duration: Double?
    let icon: String
    /// The temporary file a ready video or sound is sent from: it is removed when this is let go, so the chip holds it.
    var holds: MovieFile? = nil

    var outgoing: OutgoingAttachment? {
        if case .ready(let file) = content { return file }
        return nil
    }

    var name: String {
        switch content {
        case .ready(let file): file.name
        case .needsTrim(_, let name, _): name
        case .exporting(let name, _): name
        }
    }

    /// The bytes of the photo as it goes with the message, for the full-screen photo at its own size (item 2752); `nil`
    /// for a video, a sound or a file that is no picture.
    var photoBytes: Data? {
        guard icon != "film", preview != nil, case .ready(let file) = content, case .bytes(let data) = file.content else { return nil }
        return data
    }

    /// The ring of a video still being prepared; `nil` once it is ready.
    var exportProgress: ExportProgress? {
        if case .exporting(_, let progress) = content { return progress }
        return nil
    }

    var size: String {
        let bytes: Int
        switch content {
        case .ready(let file) where file.secretId != nil: return secretWords()
        case .ready(let file): bytes = file.byteCount
        case .needsTrim(_, _, let count): bytes = count
        case .exporting: return ""
        }
        return Int64(bytes).formatted(.byteCount(style: .file))
    }

    var length: String? {
        duration.map { Duration.seconds($0).formatted(.time(pattern: .minuteSecond)) }
    }

    static func photo(_ image: UIImage) throws -> ComposerAttachment {
        // A picture goes at the upload size (a camera's 12 MP photo as about 1,600 px, not as itself), with a preview of the
        // composer's size (item 1926).
        let sized: UIImage = ImageSizing.fitted(image, longest: ImageSizing.upload)
        guard let data: Data = sized.jpegData(compressionQuality: ImageSizing.quality) else { throw ComposerMediaError.invalidImage }
        try ComposerMediaError.checkSize(data.count, name: "Photo.jpg")
        return ComposerAttachment(
            id: UUID(), content: .ready(OutgoingAttachment(name: "Photo.jpg", mediaType: "image/jpeg", data: data)), preview: ImageSizing.fitted(sized, longest: ImageSizing.preview),
            duration: nil, icon: "photo")
    }

    /// A file taken back from a message that was not sent (Edit), as the composer holds it again (item 3075): a photo or a
    /// document with the bytes it was kept with, a video or a sound copied out of the outbox's folder (which lets go of its
    /// own copy next). `nil` when the copy cannot be made, with the file and the error logged: the caller must then not
    /// release the message, so the file stays in the outbox, not lost.
    static func restored(_ file: OutgoingAttachment) -> ComposerAttachment? {
        switch file.content {
        case .bytes where file.secretId != nil:
            return secret(file)
        case .bytes(let data):
            let type: UTType? = UTType(mimeType: file.mediaType)
            let isImage: Bool = type?.conforms(to: .image) == true
            let preview: UIImage? = isImage ? ImageSizing.decoded(data, longest: ImageSizing.preview) : nil
            let icon: String = isImage ? "photo" : type?.conforms(to: .pdf) == true ? "doc.richtext" : "doc"
            return ComposerAttachment(id: UUID(), content: .ready(file), preview: preview, duration: nil, icon: icon)
        case .file(let url):
            let copy: MovieFile
            do {
                copy = try MovieFile.copy(url)
            } catch {
                composerLogger.warning("A file could not be copied back for Edit name=\(file.name, privacy: .public) error=\(String(describing: error), privacy: .public)")
                return nil
            }
            let again: OutgoingAttachment = OutgoingAttachment(name: file.name, mediaType: file.mediaType, file: copy.url, byteCount: file.byteCount)
            let icon: String = file.mediaType.hasPrefix("video/") ? "film" : "waveform"
            return ComposerAttachment(id: UUID(), content: .ready(again), preview: nil, duration: nil, icon: icon, holds: copy)
        case .kept:
            composerLogger.warning("A kept file was not resolved for Edit name=\(file.name, privacy: .public)")
            return nil
        }
    }

    /// A secret the Mac holds for the message (item 4421): a chip with its name.
    static func secret(_ sent: OutgoingAttachment) -> ComposerAttachment {
        ComposerAttachment(id: UUID(), content: .ready(sent), preview: nil, duration: nil, icon: "lock")
    }

    /// A file of a rewound message as the composer holds it again (item 3535): Edit from here and a Retry left in the
    /// box put the message's words and files back, so its files are fetched from the Mac and held as a fresh pick
    /// (sent again, they are new attachments there). The rewind names no media type, so the name's ending says it,
    /// and the kind stands in where the ending says nothing.
    static func rewound(_ file: AttachedFile, bytes: Data) -> ComposerAttachment? {
        restored(OutgoingAttachment(name: file.name, mediaType: mediaType(of: file), data: bytes))
    }

    /// The same for a video or a sound, fetched to a file of the phone's: ``restored(_:)`` copies it into the pick's
    /// own hold, so the fetched file may go once this returns.
    static func rewound(_ file: AttachedFile, at url: URL, byteCount: Int) -> ComposerAttachment? {
        restored(OutgoingAttachment(name: file.name, mediaType: mediaType(of: file), file: url, byteCount: byteCount))
    }

    private static func mediaType(of file: AttachedFile) -> String {
        let ending: String = (file.name as NSString).pathExtension
        if let type: UTType = UTType(filenameExtension: ending), let mime: String = type.preferredMIMEType { return mime }
        return switch file.kind {
        case "image": "image/jpeg"
        case "pdf": "application/pdf"
        case "text": "text/plain"
        case "video": "video/mp4"
        case "audio": "audio/mpeg"
        default: "application/octet-stream"
        }
    }

    static func document(_ url: URL) async throws -> ComposerAttachment {
        let scoped: Bool = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let info: URLResourceValues = try url.resourceValues(forKeys: [.fileSizeKey, .contentTypeKey, .isRegularFileKey])
        let name: String = url.lastPathComponent
        guard info.isRegularFile == true, let bytes = info.fileSize, bytes > 0 else { throw ComposerMediaError.invalidDocument(name) }
        let type: UTType = info.contentType ?? .data
        if type.conforms(to: .movie) || type.conforms(to: .video) {
            let movie: MovieFile = try MovieFile.copy(url)
            return try await video(movie, name: name, id: UUID(), progress: nil)
        }
        if type.conforms(to: .audio) {
            // A sound goes as it is, as a file (item 1933): the daemon keeps it for watch_video up to the video's limit.
            guard bytes <= OutgoingAttachment.maximumMediaBytes else { throw ComposerMediaError.tooLargeMedia(name, bytes) }
            let copy: MovieFile = try MovieFile.copy(url)
            let sound: OutgoingAttachment = OutgoingAttachment(name: name, mediaType: type.preferredMIMEType ?? "audio/mpeg", file: copy.url, byteCount: bytes)
            return ComposerAttachment(id: UUID(), content: .ready(sound), preview: nil, duration: nil, icon: "waveform", holds: copy)
        }
        try ComposerMediaError.checkSize(bytes, name: name)
        let data: Data = try Data(contentsOf: url)
        try ComposerMediaError.checkSize(data.count, name: name)
        let file: OutgoingAttachment = OutgoingAttachment(name: name, mediaType: type.preferredMIMEType ?? "application/octet-stream", data: data)
        let icon: String = type.conforms(to: .audio) ? "waveform" : type.conforms(to: .pdf) ? "doc.richtext" : "doc"
        let thumbnail: UIImage? = type.conforms(to: .image) ? ImageSizing.decoded(data, longest: ImageSizing.preview) : nil
        return ComposerAttachment(id: UUID(), content: .ready(file), preview: thumbnail, duration: nil, icon: icon)
    }

    /// The tile of a video on show before it is re-encoded: its first frame and length, read from the source.
    @MainActor static func exportingVideo(_ source: MovieFile, name: String, id: UUID) async throws -> ComposerAttachment {
        let asset: AVURLAsset = AVURLAsset(url: source.url)
        let duration: Double = try await asset.load(.duration).seconds
        guard duration.isFinite, duration > 0 else { throw ComposerMediaError.invalidVideo(name) }
        let generator: AVAssetImageGenerator = AVAssetImageGenerator(asset: asset)
        generator.appliesPreferredTrackTransform = true
        generator.maximumSize = CGSize(width: 240, height: 240)
        let frame: CGImage = try await generator.image(at: .zero).image
        let shown: String = URL(fileURLWithPath: name).deletingPathExtension().lastPathComponent + ".mp4"
        return ComposerAttachment(
            id: id, content: .exporting(name: shown, ExportProgress()), preview: UIImage(cgImage: frame), duration: duration, icon: "film")
    }

    /// A video made ready to send: re-encoded to the target bitrate, as ``id``'s tile (the one ``exportingVideo`` showed, whose ring
    /// is ``progress``).
    static func video(_ source: MovieFile, name: String, id: UUID, progress: ExportProgress?) async throws -> ComposerAttachment {
        defer { withExtendedLifetime(source) {} }
        let asset: AVURLAsset = AVURLAsset(url: source.url)
        let duration: Double = try await asset.load(.duration).seconds
        guard duration.isFinite, duration > 0 else { throw ComposerMediaError.invalidVideo(name) }
        let output: MovieFile = MovieFile(fileExtension: "mp4")
        // Re-encoded for a target bitrate (item 1992, `VideoTarget`), not to a preset: a minute is about 14 MB.
        let ring: Ring = Ring(progress)
        do {
            try await VideoTranscoder.export(from: source.url, to: output.url, progress: { ring.set($0) })
        } catch is CancellationError {
            throw CancellationError()
        } catch {
            composerLogger.error("Video export failed: \(String(describing: error), privacy: .public)")
            throw ComposerMediaError.invalidVideo(name)
        }
        let outputAsset: AVURLAsset = AVURLAsset(url: output.url)
        let generator: AVAssetImageGenerator = AVAssetImageGenerator(asset: outputAsset)
        generator.appliesPreferredTrackTransform = true
        generator.maximumSize = CGSize(width: 240, height: 240)
        let frame: CGImage = try await generator.image(at: .zero).image
        guard let bytes = try output.url.resourceValues(forKeys: [.fileSizeKey]).fileSize else {
            throw ComposerMediaError.invalidVideo(name)
        }
        let exportedName: String = URL(fileURLWithPath: name).deletingPathExtension().lastPathComponent + ".mp4"
        guard bytes > OutgoingAttachment.maximumMediaBytes else {
            let video: OutgoingAttachment = OutgoingAttachment(name: exportedName, mediaType: "video/mp4", file: output.url, byteCount: bytes)
            return ComposerAttachment(id: id, content: .ready(video), preview: UIImage(cgImage: frame), duration: duration, icon: "film", holds: output)
        }
        return ComposerAttachment(id: id, content: .needsTrim(output, name: exportedName, bytes: bytes), preview: UIImage(cgImage: frame), duration: duration, icon: "film")
    }
}

/// Hands an export's progress to the main actor, a step of 2 % at a time: a frame at 30 a second is not a change of the ring.
/// `@unchecked` because `progress` is the main actor's observable, touched only through a main-actor task below;
/// `last` itself is touched only under `lock`.
private final class Ring: @unchecked Sendable {
    private let progress: ExportProgress?
    private let lock: NSLock = NSLock()
    private var last: Double = 0

    init(_ progress: ExportProgress?) { self.progress = progress }

    func set(_ fraction: Double) {
        guard let progress else { return }
        let step: Bool = lock.withLock {
            guard fraction - last >= 0.02 else { return false }
            last = fraction
            return true
        }
        if step { Task { @MainActor in progress.fraction = fraction } }
    }
}

/// Which of a rewound message's files come back to the composer and which are left out (item 3535): `room` is how
/// many more files the box holds, a file past its kind's limit (a video or a sound the media limit, any other the
/// document one) is not fetched at all, and a fetch that gives no pick leaves its file out. The left-out files keep
/// their order, so the toast can name them; nothing is dropped in silence. Pure but for `fetch`; on the main actor,
/// as the picks it makes hold previews.
@MainActor
func rewoundFiles(
    _ files: [AttachedFile], room: Int, fetch: @MainActor (AttachedFile) async -> ComposerAttachment?
) async -> (picks: [ComposerAttachment], left: [AttachedFile]) {
    var picks: [ComposerAttachment] = []
    var left: [AttachedFile] = []
    for file in files {
        let limit: Int = file.kind == "video" || file.kind == "audio" ? OutgoingAttachment.maximumMediaBytes : OutgoingAttachment.maximumBytes
        guard picks.count < room, file.size <= limit, let pick: ComposerAttachment = await fetch(file) else {
            left.append(file)
            continue
        }
        picks.append(pick)
    }
    return (picks, left)
}

/// A recovered rewind's files still to fetch (item 3539): one already in the box under the same name and size is
/// back already — an earlier recovery put it there but could not end the note — so it is not fetched or put back
/// twice. Each file in the box stands for one of the message's, so two of a name and size both come back when
/// only one is in the box. A file of the same name and size the owner attached counts as back too: a missed fetch
/// is the cautious side, a second copy sent is not. Pure.
func rewindFilesNotInBox(_ files: [AttachedFile], box: [ComposerAttachment]) -> [AttachedFile] {
    var held: [String: Int] = [:]
    for pick in box {
        if let outgoing = pick.outgoing {
            held["\(outgoing.name)\u{1}\(OutgoingAttachment.sizeOnMac(mediaType: outgoing.mediaType, byteCount: outgoing.byteCount))", default: 0] += 1
        }
    }
    return files.filter { file in
        let key: String = "\(file.name)\u{1}\(file.size)"
        guard let count: Int = held[key], count > 0 else { return true }
        held[key] = count - 1
        return false
    }
}

/// Owns a temporary media copy beyond the system picker's callback.
final class MovieFile: Sendable, Equatable, Transferable {
    let url: URL
    let originalName: String

    init(fileExtension: String) {
        let name: String = UUID().uuidString + "." + fileExtension
        url = FileManager.default.temporaryDirectory.appending(path: name)
        originalName = name
    }

    private init(source: URL) {
        url = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString).appendingPathExtension(source.pathExtension)
        originalName = source.lastPathComponent
    }

    static func copy(_ source: URL) throws -> MovieFile {
        let file: MovieFile = MovieFile(source: source)
        try FileManager.default.copyItem(at: source, to: file.url)
        return file
    }

    deinit {
        // A cancelled export may never have created its destination.
        if FileManager.default.fileExists(atPath: url.path) {
            do { try FileManager.default.removeItem(at: url) }
            catch { composerLogger.error("Temporary video cleanup failed: \(error.localizedDescription, privacy: .public)") }
        }
    }

    static func == (left: MovieFile, right: MovieFile) -> Bool { left.url == right.url }

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .movie) { try MovieFile.copy($0.file) }
    }
}

enum ComposerMediaError: LocalizedError {
    case invalidImage
    case invalidDocument(String)
    case invalidVideo(String)
    case tooLarge(String, Int)
    case tooLargeMedia(String, Int)
    case tooMany

    static func checkSize(_ bytes: Int, name: String) throws {
        guard bytes <= OutgoingAttachment.maximumBytes else { throw Self.tooLarge(name, bytes) }
    }

    var errorDescription: String? {
        switch self {
        case .invalidImage:
            String(localized: "The image could not be read.", comment: "Composer attachment error")
        case .invalidDocument(let name):
            String(localized: "Could not read \(name). Choose a file.", comment: "Composer attachment error; argument is the file name")
        case .invalidVideo(let name):
            String(localized: "Could not prepare \(name) as a video.", comment: "Composer attachment error; argument is the file name")
        case .tooLarge(let name, let bytes):
            String(localized: "\(name) is \(Int64(bytes).formatted(.byteCount(style: .file))). The limit is 20 MiB per attachment.", comment: "Composer attachment error; arguments are file name and size")
        case .tooLargeMedia(let name, let bytes):
            String(localized: "\(name) is \(Int64(bytes).formatted(.byteCount(style: .file))). The limit is 200 MiB for a video or a sound.", comment: "Composer attachment error; arguments are file name and size")
        case .tooMany:
            String(localized: "At most 10 attachments can go with a message.", comment: "Composer attachment count limit")
        }
    }
}

struct VideoTrimmer: UIViewControllerRepresentable {
    let file: MovieFile
    let maximumDuration: Double
    let done: (Result<MovieFile?, Error>) -> Void

    func makeUIViewController(context: Context) -> UIVideoEditorController {
        let editor: UIVideoEditorController = UIVideoEditorController()
        editor.videoPath = file.url.path
        editor.videoQuality = .typeHigh
        editor.videoMaximumDuration = maximumDuration
        editor.delegate = context.coordinator
        return editor
    }

    func updateUIViewController(_ controller: UIVideoEditorController, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator(done: done) }

    final class Coordinator: NSObject, UIVideoEditorControllerDelegate, UINavigationControllerDelegate {
        let done: (Result<MovieFile?, Error>) -> Void

        init(done: @escaping (Result<MovieFile?, Error>) -> Void) { self.done = done }

        func videoEditorController(_ editor: UIVideoEditorController, didSaveEditedVideoToPath path: String) {
            done(Result { try MovieFile.copy(URL(fileURLWithPath: path)) })
        }

        func videoEditorControllerDidCancel(_ editor: UIVideoEditorController) { done(.success(nil)) }
        func videoEditorController(_ editor: UIVideoEditorController, didFailWithError error: Error) { done(.failure(error)) }
    }
}

struct ComposerAttachmentChip: View {
    let attachment: ComposerAttachment
    let trim: () -> Void
    let remove: () -> Void

    @ScaledMetric(relativeTo: .caption) private var nameWidth: CGFloat = 160
    @State private var viewing: Bool = false

    var body: some View {
        if attachment.preview != nil {
            tile
        } else {
            fileChip
        }
    }

    /// A photo or a video: its picture as a tile, with the play glyph, the length and the ring over it, and the × at its corner
    /// (item 1992); a video still too big says so under it, with the way to trim it. A tap on a photo shows it full screen
    /// at its own size, as it will go (item 2752).
    private var tile: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            picture
                .overlay(alignment: .topTrailing) {
                    Button(action: remove) {
                        Image(pen: "xmark.circle.fill")
                            .symbolRenderingMode(.palette).foregroundStyle(.white, .black.opacity(0.6))
                            .frame(width: Metric.hit, height: Metric.hit)
                            // Without its own shape the tap falls through to the photo, which opens (item 4423).
                            .contentShape(Rectangle())
                    }
                    .accessibilityLabel(String(localized: "Remove \(attachment.name)", comment: "VoiceOver: removes an attachment from the message"))
                    .accessibilityIdentifier("composer.remove")
                }
                .accessibilityElement(children: .contain)
                .accessibilityLabel(tileWords)
                .accessibilityIdentifier(attachment.icon == "film" ? "composer.videoTile" : "composer.photoTile")
            if attachment.outgoing == nil && attachment.exportProgress == nil {
                Text(String(localized: "Over the 200 MiB limit", comment: "On a video chip when the exported video is still too big"))
                    .textRole(.label).foregroundStyle(Tone.failure)
                if case .needsTrim(let file, _, _) = attachment.content, UIVideoEditorController.canEditVideo(atPath: file.url.path) {
                    Button(String(localized: "Trim video", comment: "Composer button: opens the video trimmer"), action: trim)
                        .textRole(.footnote).frame(minHeight: Metric.hit)
                }
            }
            if attachment.icon == "film" {
                Text(verbatim: attachment.size).textRole(.label).foregroundStyle(Tone.secondary)
                    .accessibilityIdentifier("composer.videoSize")
            }
        }
        .buttonStyle(.plain)
        .fullScreenCover(isPresented: $viewing) {
            PhotoViewerScreen(name: attachment.name, load: { attachment.photoBytes.flatMap(UIImage.init(data:)) }, close: { viewing = false })
        }
    }

    /// The tile's picture: a photo's is a button that shows it full screen.
    @ViewBuilder private var picture: some View {
        let shown: MediaTile = MediaTile(
            preview: attachment.preview, duration: attachment.duration, playable: attachment.icon == "film",
            icon: attachment.icon, progress: attachment.exportProgress.map(\.fraction))
        if attachment.photoBytes != nil {
            Button { viewing = true } label: { shown }
                .accessibilityLabel(String(localized: "Show photo \(attachment.name)", comment: "VoiceOver: shows a photo of the composer full screen; the argument is its name"))
                .accessibilityIdentifier("composer.showPhoto")
        } else {
            shown
        }
    }

    /// What VoiceOver says of the tile: the kind, its name, and a video's length.
    private var tileWords: String {
        if attachment.icon == "film", let length = attachment.length {
            return String(localized: "Video \(attachment.name), \(length)", comment: "VoiceOver: a video in the composer; the arguments are its name and its length")
        }
        return attachment.icon == "film"
            ? String(localized: "Video \(attachment.name)", comment: "VoiceOver: a video in the composer that is being prepared; the argument is its name")
            : String(localized: "Photo \(attachment.name)", comment: "VoiceOver: a photo the owner's message carried; the argument is its name")
    }

    private var fileChip: some View {
        HStack(spacing: Space.xs) {
            AppGlyph(name: attachment.icon, size: 18).foregroundStyle(Tone.secondary)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(verbatim: attachment.name).textRole(.footnote).lineLimit(1).truncationMode(.middle)
                    .frame(maxWidth: nameWidth, alignment: .leading)
                Text(verbatim: attachment.size).textRole(.label).foregroundStyle(Tone.secondary)
            }
            Button(action: remove) {
                Image(pen: "xmark.circle.fill").foregroundStyle(Tone.secondary).frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle())
            }
            .accessibilityLabel(String(localized: "Remove \(attachment.name)", comment: "VoiceOver: removes an attachment from the message"))
        }
        .buttonStyle(.plain)
        .padding(.leading, Space.xs)
        .padding(.vertical, Space.xxs)
        .background(Tone.nested, in: rounded(Radius.inner))
    }
}

/// Under a secret's name, where a file has its size.
func secretWords() -> String {
    String(localized: "Secret", comment: "On the chip of a secret a message carries, under its name")
}

func attachmentMessage() -> String {
    String(localized: "See the attachments.", comment: "Message text for a send with only attached files")
}

func messageStorageFailure() -> String {
    String(localized: "The message could not be saved on this phone. Try again.", comment: "Shown when the outbox could not keep a message or attachment")
}

/// What a sent file shows in its message's bubble before the Mac has it (item 2109): the composer's preview, at once.
struct SentFile: Identifiable {
    let id: UUID
    let name: String
    let preview: UIImage?
    let duration: Double?
    let icon: String

    init(_ attachment: ComposerAttachment) {
        id = attachment.id
        name = attachment.name
        preview = attachment.preview
        duration = attachment.duration
        icon = attachment.icon
    }
}

struct SentFiles {
    let files: [SentFile]
    let at: Date
}

/// A message's files in its bubble while it goes (item 2109): each as its tile, with a quiet ring of the share sent while
/// it uploads, so the message stands as sent at once and no line of its own says "uploading".
struct SentFilesView: View {
    let files: [SentFile]
    /// Each file's share sent, 0 to 1, or `nil` once the Mac has it (``uploadShares``).
    let shares: [Double?]

    var body: some View {
        let row = HStack(spacing: Space.xxs) {
            ForEach(Array(files.enumerated()), id: \.element.id) { index, file in
                MediaTile(
                    preview: file.preview, duration: file.duration, playable: file.duration != nil, icon: file.icon,
                    progress: index < shares.count ? shares[index] : nil
                )
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(file.name)
                .accessibilityIdentifier("owner.file.sent")
            }
        }
        ViewThatFits(in: .horizontal) {
            row
            ScrollView(.horizontal) { row }.scrollIndicators(.hidden).defaultScrollAnchor(.trailing)
        }
    }
}

/// Under a message whose files are on their way: it is pending, and the upload can be stopped (the message stays for
/// Try again).
struct AttachmentTransferLine: View {
    let key: String
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        HStack(spacing: Space.xs) {
            Text(deliveryWords(.sending)).textRole(.label).foregroundStyle(Tone.tertiary)
            Button(String(localized: "Cancel upload", comment: "Stops the current attachment upload and keeps the message available for retry")) {
                model.cancelUpload(key)
            }
            .textRole(.label)
            .frame(minHeight: Metric.hit)
        }
    }
}
