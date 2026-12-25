import DotEngine
import ImageIO
import PDFKit
import Photos
import QuickLook
import SwiftUI
import UIKit

private let galleryTitle: String = String(localized: "Gallery", comment: "Chat menu and sheet: photos and files from this chat")
private let galleryLimit: Int = 200 * 1024 * 1024

/// A gallery item to show in its chat, asked for outside that chat's screen (a bot's profile, item 3781).
struct GalleryShow: Equatable {
    let thread: String
    let item: GalleryItem
}

/// The two tabs share one cursor, so switching tabs never starts an overlapping read.
struct ChatGallery: View {
    let thread: String
    let close: () -> Void
    let show: (GalleryItem) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var photos = true
    @State private var loading = false
    @State private var failure: (reason: SettingsFailure, refresh: Bool)?
    @State private var photo: GalleryItem?
    @State private var file: GalleryItem?
    @State private var reads = PageReads()

    private var listing: GalleryListing? { model.galleryCache[thread] }

    var body: some View {
        VStack(spacing: Space.s) {
            Picker(galleryTitle, selection: $photos) {
                Text(String(localized: "Photos", comment: "Gallery tab")).tag(true)
                Text(String(localized: "Files", comment: "Search chip and section: the files attached to the chats or made by their runs")).tag(false)
            }
            .pickerStyle(.segmented)
            .padding(.horizontal, Space.gutter)
            ScrollView {
                if let failure {
                    FailureBanner(failure: failure.reason, retry: { Task { await load(refresh: failure.refresh) } })
                }
                if let listing, listing.items.isEmpty && listing.nextBefore == nil {
                    Text(String(localized: "No photos or files in this chat yet", comment: "Gallery empty state"))
                        .foregroundStyle(Tone.secondary)
                } else if photos {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 96))], spacing: Space.s) {
                        ForEach(listing?.photos ?? []) { item in
                            Button { photo = item } label: {
                                GalleryPicture(transfer: item.thumbnailURL.map(GalleryTransfer.address), name: item.name, thumb: true)
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(item.name)
                            .overlay(alignment: .topTrailing) {
                                GalleryFileActions(thread: thread, item: item, show: { show(item) })
                                    .background(.regularMaterial, in: Circle())
                            }
                        }
                    }
                } else {
                    LazyVStack(spacing: Space.s) {
                        ForEach(listing?.files ?? []) { item in
                            Button { file = item } label: {
                                Label {
                                    VStack(alignment: .leading) {
                                        Text(verbatim: item.name).foregroundStyle(Tone.text)
                                        Text(verbatim: fileMeta(item)).textRole(.footnote).foregroundStyle(Tone.secondary)
                                    }
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                } icon: {
                                    Image(systemName: item.kind == "video" ? "film" : "doc").foregroundStyle(Tone.secondary)
                                }
                                .frame(minHeight: Metric.hit).contentShape(Rectangle())
                                .padding(.trailing, Metric.hit + Space.s)
                            }
                            .buttonStyle(.plain)
                            .overlay(alignment: .topTrailing) {
                                GalleryFileActions(thread: thread, item: item, show: { show(item) })
                                    .background(.regularMaterial, in: Circle())
                            }
                        }
                    }
                }
                if loading {
                    ProgressView().padding(Space.s)
                } else if failure == nil && listing?.nextBefore != nil {
                    Button { Task { await load() } } label: { AppLabel(String(localized: "Load more", comment: "Gallery: reads another page"), systemImage: "ellipsis", textStyle: .body) }
                        .buttonStyle(SecondaryButtonStyle())
                }
            }
            .padding(.horizontal, Space.gutter)
            .pullsToRefresh { await load(refresh: true) }
        }
        .task {
            // The cached listing shows at once; the first page is read again on every open, as the web reads it.
            model.reuseGallery(thread)
            await load(refresh: true)
        }
        .inspectorSheet(title: galleryTitle, close: close)
        .fullScreenCover(item: $photo) { start in
            GalleryPhotoPages(photos: listing?.photos ?? [], thread: { _ in thread }, selected: start.id, close: { photo = nil })
        }
        .sheet(item: $file) { item in
            GalleryFileSheet(thread: thread, item: item, close: { file = nil })
        }
    }

    private func load(refresh: Bool = false) async {
        let cursor = refresh ? nil : listing?.nextBefore
        // A pull is never dropped for a read still on its way (item 3990): the model joins a first-page read or
        // lets a "Load more" go for it, and only the newest load writes the failure or ends the wait.
        guard refresh || (!loading && (listing == nil || cursor != nil)) else { return }
        let mine: Int = reads.begin()
        loading = true
        defer { if reads.isNewest(mine) { loading = false } }
        let reason = await model.readGallery(thread, before: cursor)
        if reads.accepts(mine) { failure = reason.map { ($0, refresh) } }
    }

    private func fileMeta(_ item: GalleryItem) -> String {
        let bytes = Int64(item.size).formatted(.byteCount(style: .file))
        let date = Date(timeIntervalSince1970: item.at).formatted(date: .abbreviated, time: .omitted)
        return "\(bytes) · \(date)"
    }
}

/// A gallery file, opened: a shown page as a page, what Quick Look reads in Quick Look, anything else in the view a
/// file named in the chat opens in. The Library opens its files with it too.
struct GalleryFileSheet: View {
    let thread: String
    let item: GalleryItem
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        if item.source == .page, let page = ShownPage(id: item.sourceRef, title: item.name), let host = model.pageHost {
            PageSurface(url: page.url(on: host), fittedHeight: nil, answer: nil) { EmptyView() }
                .inspectorSheet(title: item.name, close: close)
        } else if opensInQuickLook(item.name) {
            GalleryFilePreview(item: item, close: close)
        } else {
            // The view a file named in the chat opens in: Quick Look shows a Markdown file with its marks (item 4143).
            FilePreviewSheet(
                path: item.source == .path ? item.sourceRef : item.name, close: close,
                attachment: item.source == .attachment ? item.sourceRef : nil)
                .environment(\.fileThread, thread)
        }
    }
}

struct GalleryPhotoPages: View {
    let photos: [GalleryItem]
    /// The chat of each picture: one chat's in its gallery, any chat's in the Library.
    let thread: (GalleryItem) -> String
    @State var selected: String
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        PhotoPagesScreen(
            pages: photos.map { item in
                PhotoPage(
                    id: item.id, name: item.name,
                    load: {
                        guard let address = item.downloadURL else { return nil }
                        return await model.galleryPicture(.address(address), pixels: 3200)
                    },
                    loadThumb: {
                        guard let address = item.thumbnailURL ?? item.downloadURL else { return nil }
                        return await model.galleryPicture(.address(address), pixels: 350)
                    })
            },
            selected: selected,
            close: close
        ) { current in
            if let item = photos.first(where: { $0.id == current }) {
                GalleryFileActions(thread: thread(item), item: item).id(item.id)
                    .padding(Space.s)
                    .background(.black.opacity(0.55), in: Circle())
            }
        }
    }
}

enum GalleryTransfer: Equatable, Sendable {
    case address(String)
    case saved(String)

    func fetch(_ api: DaemonAPI, to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        switch self {
        case .address(let address): try await api.downloadGalleryFile(address, to: destination, limit: limit)
        case .saved(let id): try await api.downloadSavedFile(id: id, to: destination, limit: limit)
        }
    }
}

private func galleryDestination(_ name: String) -> URL {
    let last = (name as NSString).lastPathComponent
    let safe = last.isEmpty || [".", "..", "/"].contains(last) ? "file" : last
    return URL.temporaryDirectory.appending(path: UUID().uuidString, directoryHint: .isDirectory).appending(path: safe)
}

private extension AppModel {
    func galleryPicture(_ transfer: GalleryTransfer, pixels: Int) async -> UIImage? {
        let key: NSString? = if case .address(let address) = transfer, pixels <= 350 { "gallery:\(address)" as NSString } else { nil }
        if let key, let image = images.object(forKey: key) { return image }
        guard let api = settingsAPI else { return nil }
        let epoch = galleryEpoch
        let file = galleryDestination("photo")
        defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        let limit = pixels <= 350 ? 16 * 1024 * 1024 : galleryLimit
        do {
            try await transfer.fetch(api, to: file, limit: limit)
        } catch { return nil }
        guard !Task.isCancelled else { return nil }
        let decoding = Task.detached(priority: .userInitiated) { readGalleryFrame(file, pixels: pixels) }
        let frame = await withTaskCancellationHandler { await decoding.value } onCancel: { decoding.cancel() }
        guard !Task.isCancelled, galleryEpoch == epoch, let frame else { return nil }
        let image = UIImage(cgImage: frame)
        if let key { images.setObject(image, forKey: key, cost: frame.bytesPerRow * frame.height) }
        return image
    }
}

private nonisolated func readGalleryFrame(_ file: URL, pixels: Int) -> CGImage? {
    guard !Task.isCancelled, let source = CGImageSourceCreateWithURL(file as CFURL, [
        kCGImageSourceShouldCache: false,
    ] as CFDictionary) else { return nil }
    return CGImageSourceCreateThumbnailAtIndex(source, 0, [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceShouldCacheImmediately: true,
        kCGImageSourceThumbnailMaxPixelSize: pixels,
    ] as CFDictionary)
}

struct GalleryPicture: View {
    let transfer: GalleryTransfer?
    let name: String
    var thumb = false
    @Environment(AppModel.self) private var model: AppModel
    @State private var picture: UIImage?
    @State private var failed = false

    var body: some View {
        Group {
            if thumb {
                Color.clear.aspectRatio(1, contentMode: .fit).overlay {
                    if let picture { Image(uiImage: picture).resizable().scaledToFill() }
                    else { Tone.nested.overlay { Image(systemName: "photo").foregroundStyle(Tone.secondary) } }
                }
                .clipShape(rounded(Radius.inner))
            } else if let picture {
                Image(uiImage: picture).resizable().scaledToFit().accessibilityLabel(name)
            } else if failed {
                Text(String(localized: "The image could not be read.", comment: "Composer attachment error"))
            } else {
                ProgressView()
            }
        }
        .task(id: transfer) {
            picture = nil
            failed = false
            let loaded = if let transfer { await model.galleryPicture(transfer, pixels: thumb ? 350 : 3200) } else { nil as UIImage? }
            guard !Task.isCancelled else { return }
            picture = loaded
            failed = loaded == nil
        }
    }
}

/// A copy is downloaded only on request, and kept until the phone's share sheet is closed.
struct GalleryFileActions: View {
    let transfer: GalleryTransfer?
    let name: String
    let image: Bool
    var item: GalleryItem?
    var thread: String?
    var show: (() -> Void)?
    @Environment(AppModel.self) private var model: AppModel
    @State private var saved = false
    @State private var saving = false
    @State private var copying = false
    @State private var shared: GalleryShare?
    @State private var problem: String?

    init(thread: String, item: GalleryItem, show: (() -> Void)? = nil) {
        self.init(transfer: item.downloadURL.map(GalleryTransfer.address), name: item.name, image: item.isPhoto)
        self.thread = thread
        self.item = item
        self.show = show
    }

    init(transfer: GalleryTransfer?, name: String, image: Bool) {
        self.transfer = transfer
        self.name = name
        self.image = image
    }

    var body: some View {
        Menu {
            if let thread, let item {
                Button {
                    saving = true
                    Task {
                        defer { saving = false }
                        switch await model.write({ api throws(DaemonRequestError) in try await api.saveGalleryItem(thread: thread, id: item.id) }) {
                        case .success: saved = true
                        case .failure(let why): problem = failureWords(why.failure)
                        }
                    }
                } label: { AppMenuLabel(saved ? String(localized: "Saved", comment: "Settings row and page: the pages the owner saved from a chat")
                    : String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "bookmark") }
                .disabled(saved)
            }
            if transfer != nil {
                Button { copying = true } label: { AppMenuLabel(image ? String(localized: "Save to Photos", comment: "Gallery: writes a copy to the iPhone photo library")
                    : String(localized: "Share", comment: "Long press on a link or a file preview: the share sheet"), systemImage: "square.and.arrow.up") }
            }
            if let show {
                Button(action: show) { AppMenuLabel(String(localized: "Show in chat", comment: "Gallery: jumps to the message with this file"), systemImage: "bubble.left") }
            }
        } label: {
            Image(systemName: saved ? "bookmark.fill" : "ellipsis").frame(width: Metric.hit, height: Metric.hit)
        }
        .accessibilityLabel(name)
        .disabled(copying || saving)
        .task(id: copying) { if copying { await copy() } }
        .sheet(item: $shared) { item in
            ShareSheet(items: [item.url])
                .onDisappear { try? FileManager.default.removeItem(at: item.url.deletingLastPathComponent()) }
        }
        .alert(String(localized: "The file could not be saved.", comment: "Gallery: saving a file to Saved failed"), isPresented: Binding(
            get: { problem != nil }, set: { if !$0 { problem = nil } }
        )) {
            Button(String(localized: "OK", comment: "Button that dismisses an alert")) { problem = nil }
        } message: { Text(verbatim: problem ?? "") }
    }

    private func copy() async {
        defer { copying = false }
        let destination = galleryDestination(name)
        defer { if shared == nil { try? FileManager.default.removeItem(at: destination.deletingLastPathComponent()) } }
        do {
            guard let api = model.settingsAPI, let transfer else { throw URLError(.notConnectedToInternet) }
            try await transfer.fetch(api, to: destination, limit: galleryLimit)
            try Task.checkCancellation()
            if image {
                try await PHPhotoLibrary.shared().performChanges {
                    PHAssetCreationRequest.forAsset().addResource(with: .photo, fileURL: destination, options: nil)
                }
                AccessibilityNotification.Announcement(String(localized: "Saved", comment: "Settings row and page: the pages the owner saved from a chat")).post()
            } else {
                shared = GalleryShare(url: destination)
            }
        } catch {
            if !Task.isCancelled { problem = String(localized: "The copy could not be saved.", comment: "Gallery: saving a copy to the iPhone failed") }
        }
    }
}

/// Whether a file of this name opens in Quick Look: the kinds it reads and the app's own file view does not, PDF, office
/// files and web pages. Pure.
func opensInQuickLook(_ name: String) -> Bool {
    let kinds: Set<String> = ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "pages", "numbers", "key", "rtf", "html", "htm"]
    return kinds.contains((name as NSString).pathExtension.lowercased())
}

/// Whether the Mac draws a file of this name for the phone (item 4271): a Word document and a presentation, which iOS
/// draws without their borders, column widths, colours and fonts. A workbook stays in Quick Look, which scrolls a sheet
/// whole where paper would cut it. Pure.
func printsOnMac(_ name: String) -> Bool {
    ["docx", "pptx"].contains((name as NSString).pathExtension.lowercased())
}

/// The pages of the file `name` as the Mac prints them (`read`); `nil` for a kind it does not print and when it made
/// none (no LibreOffice there, or an older Dot): Quick Look then draws the file itself.
@MainActor func printedPages(of name: String, read: () async throws(DaemonRequestError) -> Data) async -> PDFDocument? {
    guard printsOnMac(name) else { return nil }
    do throws(DaemonRequestError) {
        return PDFDocument(data: try await read())
    } catch {
        answersLogger.info("a document is drawn by the phone, not the Mac error=\(String(describing: error), privacy: .public)")
        return nil
    }
}

/// Quick Look reads only a bounded temporary copy from the gallery's scoped file URL.
private struct GalleryFilePreview: View {
    let item: GalleryItem
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var kept: URL?
    @State private var pages: PDFDocument?
    @State private var failure: String?

    var body: some View {
        Group {
            if let pages {
                PDFPages(document: pages)
            } else if let kept {
                GalleryQuickLook(file: kept)
            } else if let failure {
                Text(verbatim: failure)
            } else {
                ProgressView()
            }
        }
        .inspectorSheet(title: item.name, close: close)
        .task {
            guard let api = model.settingsAPI else { failure = failureWords(.unreachable); return }
            guard let address = item.downloadURL else {
                failure = String(localized: "Files of this kind are not shown here.", comment: "File preview: a file of a kind neither the Mac nor the phone shows")
                return
            }
            let epoch = model.galleryEpoch
            let printed = await printedPages(of: item.name) { () async throws(DaemonRequestError) in try await api.printedGalleryFile(address) }
            guard !Task.isCancelled, epoch == model.galleryEpoch else { return }
            if let printed {
                pages = printed
                return
            }
            let file = galleryDestination(item.name)
            defer { if kept != file { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) } }
            do throws(MediaSaveFailure) {
                try await api.downloadGalleryFile(address, to: file, limit: galleryLimit)
                if !Task.isCancelled, epoch == model.galleryEpoch { kept = file }
            } catch {
                guard !Task.isCancelled, epoch == model.galleryEpoch else { return }
                switch error {
                case .cancelled: break
                case .tooLarge:
                    failure = String(localized: "The file is too large for the phone; open it on the Mac.", comment: "File preview: an image or a PDF too large to show")
                case .request(let request): failure = failureWords(settingsFailure(request))
                }
            }
        }
        .onDisappear {
            if let kept { try? FileManager.default.removeItem(at: kept.deletingLastPathComponent()) }
        }
    }
}

struct GalleryQuickLook: UIViewControllerRepresentable {
    let file: URL

    final class Source: NSObject, QLPreviewControllerDataSource {
        let file: URL
        init(file: URL) { self.file = file }
        func numberOfPreviewItems(in controller: QLPreviewController) -> Int { 1 }
        func previewController(_ controller: QLPreviewController, previewItemAt index: Int) -> any QLPreviewItem { file as NSURL }
    }

    func makeCoordinator() -> Source { Source(file: file) }

    func makeUIViewController(context: Context) -> QLPreviewController {
        let controller = QLPreviewController()
        controller.dataSource = context.coordinator
        return controller
    }

    func updateUIViewController(_ controller: QLPreviewController, context: Context) {}
}

private struct GalleryShare: Identifiable {
    let url: URL
    var id: URL { url }
}

/// The files' source is the row's; the toast is the open chat's.
struct GalleryBubbleSave {
    let model: AppModel
    let origin: TranscriptFileSource
    let toast: Binding<ToastMessage?>

    @MainActor func callAsFunction(_ source: GalleryItem.Source, _ refs: [String]) {
        Task { toast.wrappedValue = await saveGalleryBubble(model, origin: origin, source: source, refs: refs) }
    }
}

extension EnvironmentValues {
    @Entry var galleryBubbleSave: GalleryBubbleSave? = nil
}

/// Save the file of an attachment tile or a generated image in the transcript, or every picture of a stack.
struct GalleryBubbleMenu: ViewModifier {
    let source: GalleryItem.Source
    let refs: [String]
    @Environment(\.galleryBubbleSave) private var save

    func body(content: Content) -> some View {
        if let save {
            content.contextMenu {
                Button {
                    save(source, refs)
                } label: {
                    AppMenuLabel(
                        refs.count == 1
                            ? String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits")
                            : String(localized: "Save all", comment: "Chat: the menu of a stack of pictures; saves every one of them"),
                        systemImage: "bookmark")
                }
            }
        } else { content }
    }
}

/// Saves each of `refs` in turn and says how it went: the first one that fails ends it with its reason. The Mac keeps
/// a file saved twice once, so another try saves what is left.
@MainActor func saveGalleryBubble(_ model: AppModel, origin: TranscriptFileSource, source: GalleryItem.Source, refs: [String]) async -> ToastMessage {
    for ref in refs {
        let result = await model.write { api throws(DaemonRequestError) in
            try await api.saveGalleryReference(thread: origin.thread, source: source, ref: ref, run: source == .attachment ? nil : origin.run)
        }
        if case .failure(let why) = result {
            return ToastMessage(id: UUID(), text: failureWords(why.failure), systemImage: "exclamationmark.triangle", actionTitle: nil)
        }
    }
    return ToastMessage(
        id: UUID(), text: String(localized: "Saved", comment: "Settings row and page: the pages the owner saved from a chat"),
        systemImage: "checkmark", actionTitle: nil)
}
