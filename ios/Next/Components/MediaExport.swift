import Photos
import SwiftUI
import UIKit
import os

/// Every export takes a copy; it never changes the file the chat or gallery names.
enum MediaExportAction: Equatable {
    case photos, share, files

    var title: String {
        switch self {
        case .photos: String(localized: "Save video", comment: "Video preview: adds a copy to the iPhone photo library")
        case .share: String(localized: "Share", comment: "Long press on a link or a file preview: the share sheet")
        case .files: String(localized: "Save to Files", comment: "File preview: saves a copy in the Files app")
        }
    }
}

struct MediaExportPresentation: Identifiable, Equatable {
    let action: MediaExportAction
    let url: URL
    let id = UUID()
    /// When the copy was whole: of two in one chat, the first one's sheet stands until it is put away.
    let ready: ContinuousClock.Instant = .now
}

/// What the owner can do about a notice with one tap, on the button under it.
enum MediaExportRemedy { case settings, files }

struct MediaExportNotice {
    let tone: NoticeTone
    let words: String
    let remedy: MediaExportRemedy?
}

enum MediaPhotoResult { case saved, denied, failed }

/// The add-only Photo Library transaction. Its result arrives after Photos has finished using the file.
@MainActor struct MediaPhotoWriter {
    let authorize: @MainActor () async -> Bool
    let save: @MainActor (URL) async -> MediaPhotoResult

    static let phone = Self(authorize: {
        switch PHPhotoLibrary.authorizationStatus(for: .addOnly) {
        case .authorized, .limited: return true
        case .notDetermined:
            let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
            return status == .authorized || status == .limited
        default: return false
        }
    }, save: { url in
        do {
            try await PHPhotoLibrary.shared().performChanges {
                PHAssetCreationRequest.forAsset().addResource(with: .video, fileURL: url, options: nil)
            }
            return .saved
        } catch {
            let status = PHPhotoLibrary.authorizationStatus(for: .addOnly)
            if status == .denied || status == .restricted { return .denied }
            Logger(subsystem: "dev.dotagent.phone.next", category: "media-export").warning("Photos refused a video: \(String(describing: error), privacy: .private)")
            return .failed
        }
    })
}

/// Owns the bounded copy, the Photos transaction or the sheet that uses it. One request at a time; cancelling a copy
/// invalidates its result even when the last bytes arrive at the same time. Photos cannot be cancelled after handover.
@MainActor @Observable final class MediaExport {
    private let photos: MediaPhotoWriter
    private let remove: @MainActor (URL) -> Void
    private var task: Task<Void, Never>?
    private var generation = 0
    private var writingPhotos = false
    private var abandoned = false
    private var held: MediaExportPresentation?
    @ObservationIgnored private var acquired: MediaExportPresentation?
    private var fallback: URL?
    private(set) var working: MediaExportAction?
    private(set) var presentation: MediaExportPresentation?
    private(set) var notice: MediaExportNotice?

    init() { photos = .phone; remove = removeFileCopy }
    init(photos: MediaPhotoWriter, remove: @escaping @MainActor (URL) -> Void) {
        self.photos = photos
        self.remove = remove
    }

    var isBusy: Bool { working != nil || held != nil || fallback != nil }
    var canCancel: Bool { working != nil && !writingPhotos }
    var offersFiles: Bool { fallback != nil }

    @discardableResult func start(_ action: MediaExportAction, copy: @escaping @MainActor () async -> Result<URL, FileFailure>) -> Task<Void, Never>? {
        guard !isBusy else { return nil }
        notice = nil
        abandoned = false
        generation += 1
        let mine = generation
        working = action
        let next = Task { @MainActor in
            defer { finish(mine) }
            if action == .photos {
                let allowed = await photos.authorize()
                guard current(mine) else { return }
                guard allowed else { denied(); return }
            }
            guard current(mine) else { return }
            switch await copy() {
            case .success(let url): await use(url, action: action, generation: mine)
            case .failure(let why):
                if current(mine), !why.cancelled { notice = .init(tone: .failure, words: why.words, remedy: nil) }
            }
        }
        task = next
        return next
    }

    private func current(_ mine: Int) -> Bool { mine == generation && !Task.isCancelled && !abandoned }

    private func finish(_ mine: Int) {
        guard mine == generation else { return }
        task = nil
        working = nil
        writingPhotos = false
        abandoned = false
    }

    private func use(_ url: URL, action: MediaExportAction, generation mine: Int) async {
        var retained = false
        defer { if !retained { remove(url) } }
        guard current(mine) else { return }
        switch action {
        case .files, .share:
            present(url, action: action)
            retained = true
        case .photos:
            writingPhotos = true
            let result = await photos.save(url)
            guard current(mine) else { return }
            switch result {
            case .saved:
                notice = .init(tone: .info, words: String(localized: "Video saved to Photos.", comment: "Video export: Photos accepted the copy"), remedy: nil)
            case .denied: denied()
            case .failed:
                fallback = url
                retained = true
                notice = .init(
                    tone: .failure, words: String(localized: "Photos could not save this video. Its format may not be supported.", comment: "Video export: the same original can be saved to Files instead"),
                    remedy: .files)
            }
        }
    }

    private func denied() {
        notice = .init(
            tone: .failure, words: String(localized: "Dot may not add to Photos. Allow it in iOS Settings, then try again.", comment: "Video export: permission to add to the library was denied; a button under it opens iOS Settings"),
            remedy: .settings)
    }

    private func present(_ url: URL, action: MediaExportAction) {
        let copy = MediaExportPresentation(action: action, url: url)
        held = copy
        presentation = copy
    }

    func saveInstead() {
        guard let url = fallback else { return }
        fallback = nil
        notice = nil
        present(url, action: .files)
    }

    func dismissNotice() {
        if let fallback { remove(fallback) }
        fallback = nil
        notice = nil
    }

    /// SwiftUI has asked for a sheet, but only its controller's construction hands the copy to UIKit.
    func acquire(_ copy: MediaExportPresentation) -> Bool {
        guard held == copy, presentation == copy, acquired == nil else { return false }
        acquired = copy
        return true
    }

    func presentationWillDismiss(_ copy: MediaExportPresentation) {
        guard presentation == copy else { return }
        presentation = nil
        discardPending()
    }

    private func discardPending() {
        if let held, acquired == nil { release(held) }
    }

    /// Only the controller that acquired this copy can release it, after it is dismantled.
    func dismissed(_ copy: MediaExportPresentation) {
        guard acquired == copy else { return }
        release(copy)
    }

    private func release(_ copy: MediaExportPresentation) {
        guard held == copy else { return }
        acquired = nil
        held = nil
        presentation = nil
        remove(copy.url)
    }

    func cancelCopy() {
        guard canCancel else { return }
        task?.cancel()
        invalidateWork()
    }

    private func invalidateWork() {
        generation += 1
        task = nil
        working = nil
        writingPhotos = false
    }

    func close() {
        if writingPhotos {
            // Do not cancel or remove what Photos is using. The task owns it through completion; suppress its notice.
            abandoned = true
        } else {
            cancelCopy()
        }
        dismissNotice()
        discardPending()
        // An acquired copy remains the system controller's until it is dismantled.
    }
}

/// The controller owns its temporary file from construction through dismantling, not merely while a sheet was requested.
struct MediaExportSheet: UIViewControllerRepresentable {
    let export: MediaExport
    let copy: MediaExportPresentation

    @MainActor final class Coordinator {
        let export: MediaExport
        let copy: MediaExportPresentation
        var acquired = false

        init(export: MediaExport, copy: MediaExportPresentation) { self.export = export; self.copy = copy }
    }

    func makeCoordinator() -> Coordinator { Coordinator(export: export, copy: copy) }

    func makeUIViewController(context: Context) -> UIViewController {
        guard export.acquire(copy) else { return UIViewController() }
        context.coordinator.acquired = true
        if copy.action == .share { return UIActivityViewController(activityItems: [copy.url], applicationActivities: nil) }
        return UIDocumentPickerViewController(forExporting: [copy.url], asCopy: true)
    }

    func updateUIViewController(_ controller: UIViewController, context: Context) {}

    static func dismantleUIViewController(_ controller: UIViewController, coordinator: Coordinator) {
        guard coordinator.acquired else { return }
        coordinator.acquired = false
        // The controller is gone. Publish the release outside the representable's update cycle, for this identity only.
        Task { @MainActor in coordinator.export.dismissed(coordinator.copy) }
    }
}

/// The button under an export's notice that does what the notice offers.
struct MediaExportRemedyButton: View {
    let export: MediaExport
    let remedy: MediaExportRemedy

    var body: some View {
        switch remedy {
        case .settings:
            Button(String(localized: "Open iOS Settings", comment: "Opens the app's page in iOS Settings")) {
                if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
            }
            .buttonStyle(SecondaryButtonStyle()).accessibilityIdentifier("file.media.openSettings")
        case .files:
            Button(String(localized: "Save to Files", comment: "File preview: saves a copy in the Files app"), action: export.saveInstead)
                .buttonStyle(SecondaryButtonStyle()).accessibilityIdentifier("file.media.saveInstead")
        }
    }
}

extension View {
    /// The share sheet or the Save to Files sheet of the copy `export` holds; none without an export.
    func mediaExportSheet(_ export: MediaExport?) -> some View {
        let copy: MediaExportPresentation? = export?.presentation
        return sheet(item: Binding(get: { export?.presentation }, set: { if $0 == nil, let copy { export?.presentationWillDismiss(copy) } })) { shown in
            if let export {
                // The share sheet stands at half height, as the system's own does.
                MediaExportSheet(export: export, copy: shown).ignoresSafeArea()
                    .presentationDetents(shown.action == .share ? [.medium, .large] : [.large])
            }
        }
    }
}

/// The preview's media buttons. No percent is shown: the bounded streaming transfer does not report a byte count
/// while it runs, and the length a Mac formerly reported may have changed.
struct MediaExportBar: View {
    let export: MediaExport
    let video: Bool
    let openOnMac: (() -> Void)?
    let opening: Bool
    let copy: @MainActor () async -> Result<URL, FileFailure>

    var body: some View {
        Group {
            if export.working != nil {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Space.l) { progress; cancel }.fixedSize(horizontal: true, vertical: false)
                    VStack(spacing: Space.xs) { progress; cancel }
                }
            } else {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Space.m) { buttons }.fixedSize(horizontal: true, vertical: false)
                    VStack(spacing: Space.xs) { buttons }
                }
            }
        }
        .padding(.horizontal, Space.gutter).padding(.vertical, Space.xs)
        .frame(maxWidth: .infinity)
        .background(Tone.sheet)
    }

    @ViewBuilder private var buttons: some View {
        if let openOnMac {
            Button(action: openOnMac) {
                AppLabel(String(localized: "Open on Mac", comment: "File preview: opens the file in its application on the Mac"), systemImage: "desktopcomputer", textStyle: .body)
                    .frame(minHeight: Metric.hit)
            }
            .disabled(opening)
            .accessibilityIdentifier("file.openOnMac")
        }
        if video {
            Button { export.start(.photos, copy: copy) } label: {
                AppLabel(MediaExportAction.photos.title, systemImage: "square.and.arrow.down", textStyle: .body)
                    .frame(minHeight: Metric.hit)
            }
            .disabled(export.isBusy)
            .accessibilityIdentifier("file.media.saveVideo")
        }
        Button { export.start(.share, copy: copy) } label: {
            AppLabel(MediaExportAction.share.title, systemImage: "square.and.arrow.up", textStyle: .body)
                .frame(minHeight: Metric.hit)
        }
        .disabled(export.isBusy)
        .accessibilityIdentifier("file.media.share")
    }

    /// One line as tall as the buttons it stands in for, so the video keeps its place while a copy is made.
    private var progress: some View {
        HStack(spacing: Space.s) {
            ProgressView()
            Text(
                export.canCancel
                    ? String(localized: "Preparing file…", comment: "A video or sound is being copied for an export")
                    : String(localized: "Saving video…", comment: "Photos is writing the video")
            )
            .textRole(.body).foregroundStyle(Tone.secondary)
        }
        .frame(minHeight: Metric.hit)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("file.media.progress")
    }

    @ViewBuilder private var cancel: some View {
        if export.canCancel {
            Button(String(localized: "Cancel", comment: "Stops an operation"), action: export.cancelCopy)
                .frame(minHeight: Metric.hit)
                .accessibilityIdentifier("file.media.cancel")
        }
    }
}
