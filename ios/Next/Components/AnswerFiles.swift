import AVKit
import DotEngine
import PDFKit
import SwiftUI
import UIKit

/// A size in bytes in the phone's words (`2,4 MB`).
func fileSize(_ bytes: Int) -> String {
    ByteCountFormatter.string(fromByteCount: Int64(bytes), countStyle: .file)
}

/// The symbol of a kind of file.
func fileSymbol(_ kind: AnswerFileKind) -> String {
    switch kind {
    case .image: "photo"
    case .video: "film"
    case .audio: "waveform"
    case .pdf: "doc.richtext"
    case .code: "chevron.left.forwardslash.chevron.right"
    case .text, .document: "doc.text"
    case .table: "tablecells"
    case .slides: "rectangle.on.rectangle"
    case .page: "globe"
    case .other: "doc"
    }
}

/// The largest image and the most PDF pages the phone shows; a larger file shows its facts and "Open on Mac".
let phoneImageBytes: Int = BoundedMedia.pictureBytes
/// The most pixels of one page of a PDF the phone draws.
private let pagePixels: Int = 16_000_000
let phonePdfPages: Int = 40
/// How many pages of a PDF are asked for at once (item 3690): each is a request to the Mac, which draws it.
private let pdfPagesAtOnce: Int = 3

/// The pages of a PDF as the Mac draws them, asked for a few ahead of the one that is wanted and handed out in order.
@MainActor private final class PdfPagesAhead {
    private let load: @MainActor (Int) async throws(DaemonRequestError) -> Data
    private let count: Int
    private var asked: [Int: Task<Result<Data, DaemonRequestError>, Never>] = [:]

    init(count: Int, load: @escaping @MainActor (Int) async throws(DaemonRequestError) -> Data) {
        self.count = count
        self.load = load
    }

    /// The page ``number``, from 1; each is taken once.
    func page(_ number: Int) async throws(DaemonRequestError) -> Data {
        for ahead in number..<min(number + pdfPagesAtOnce, count + 1) where asked[ahead] == nil {
            asked[ahead] = Task { [load] in
                do throws(DaemonRequestError) { return .success(try await load(ahead)) } catch { return .failure(error) }
            }
        }
        guard let task = asked.removeValue(forKey: number) else {
            throw .undecodable(path: "", detail: "page \(number) of the PDF was not asked for")
        }
        let arrived: Result<Data, DaemonRequestError> = await withTaskCancellationHandler { await task.value } onCancel: { task.cancel() }
        return try arrived.get()
    }

    /// Lets go of the pages asked for and no longer wanted.
    func cancel() {
        for task in asked.values { task.cancel() }
        asked = [:]
    }
}
/// The largest video or sound the phone copies for export: streamed to disk, and stopped at this many bytes
/// whatever the Mac says (`DaemonAPI.saveFileMedia`).
let phoneMediaSaveBytes: Int = 200 * 1024 * 1024

/// What the preview sheet shows: its content kept as a file on the phone, for Share and Save to Files.
enum FileContent {
    case image(UIImage, URL)
    /// A PDF, or the pages of a document the Mac printed (item 4271), whose file is the document itself.
    case pdf(PDFDocument, URL)
    /// A video or a sound (`video` false), streamed from the Mac in ranges as it plays (item 2671): no file kept, so
    /// export actions ask for their own bounded copy.
    case media(AVURLAsset, video: Bool)
    /// A text read by its format (`fileTextFormat`): its text, for Copy and the Markdown source, and what is drawn of it.
    case text(String, cut: Bool, format: FileTextFormat, FileTextBody, URL)
    /// A CSV or TSV file's rows: no file kept, as the rows read are not the file (cut at the cells the Mac reads, its
    /// delimiter and empty rows not kept), so Share and Save to Files are not offered.
    case table(FileTable)
    /// A workbook, or a document or presentation the Mac did not print, in Quick Look (item 4246): the bounded copy it
    /// opens, kept as a file on the phone, so Share and Save to Files take it and its removal follows the other copies'.
    case quickLook(URL)
    /// The facts alone, and why nothing more shows.
    case facts(String, original: URL? = nil)

    var exportURL: URL? {
        switch self {
        case .image(_, let url), .pdf(_, let url), .text(_, _, _, _, let url), .quickLook(let url): url
        case .facts(_, let original): original
        case .table, .media: nil
        }
    }

    /// Keep confirmed original bytes even when we decline to display the bitmap.
    static func picture(
        _ bytes: Data, named name: String, display: UIImage?,
        keep: (Data, String) throws(DaemonRequestError) -> URL = keptFile(_:named:)
    ) throws(DaemonRequestError) -> Self {
        guard !Task.isCancelled else { throw .transport(path: name, underlying: URLError(.cancelled)) }
        let original = try keep(bytes, name)
        if let display { return .image(display, original) }
        return .facts(String(localized: "The phone cannot draw this image.", comment: "File preview: an image of a kind iOS does not draw"), original: original)
    }

    /// The daemon supplies rendered pages, not an original PDF for an arbitrary path. Keep every raster pixel,
    /// or decline the copy. A thumbnail or a PDF missing even one page must never become a shareable document.
    /// `nil` says that the PDF is over what the phone draws; a page that is broken is thrown, with its number.
    /// `shown` is given the document after each page, to draw what has come (item 4356); only the returned copy is one
    /// to share.
    @MainActor static func originalPages(
        _ pages: [FilePageSize], named name: String, shown: @MainActor (PDFDocument) -> Void,
        load: @escaping @MainActor (Int) async throws(DaemonRequestError) -> Data
    ) async throws(DaemonRequestError) -> Self? {
        guard pages.count <= phonePdfPages else { return nil }
        guard !pages.isEmpty else { throw .undecodable(path: name, detail: "the PDF has no page") }
        let document = PDFDocument()
        let ahead = PdfPagesAhead(count: pages.count, load: load)
        defer { ahead.cancel() }
        for (index, size) in pages.enumerated() {
            guard size.width.isFinite, size.height.isFinite, min(size.width, size.height) > 0 else {
                throw .undecodable(path: name, detail: "page \(index + 1) of the PDF has no size")
            }
            let png = try await ahead.page(index + 1)
            if let pixels = ImageSizing.pixels(png), !ImageSizing.fits(width: pixels.width, height: pixels.height, pixels: pagePixels) { return nil }
            // Drawn once to know that the page is whole and within the limit, then let go: the document keeps the page as
            // it arrived and draws it when it is on screen, so a long PDF never holds all its pages drawn.
            guard await ImageSizing.preparedMediaPreview(png, longest: nil, pixelLimit: pagePixels) != nil,
                let image = UIImage(data: png),
                let page = PDFPage(image: image, options: [.mediaBox: CGRect(x: 0, y: 0, width: size.width, height: size.height), .upscaleIfSmaller: true])
            else {
                guard !Task.isCancelled else { throw .transport(path: name, underlying: URLError(.cancelled)) }
                throw .undecodable(path: name, detail: "page \(index + 1) of the PDF cannot be drawn")
            }
            document.insert(page, at: index)
            // A sheet that let go of this load has another one's state now.
            guard !Task.isCancelled else { throw .transport(path: name, underlying: URLError(.cancelled)) }
            shown(document)
        }
        guard !Task.isCancelled else { throw .transport(path: name, underlying: URLError(.cancelled)) }
        guard document.pageCount == pages.count, let bytes = document.dataRepresentation() else {
            throw .undecodable(path: name, detail: "the pages could not be put together as a PDF")
        }
        return .pdf(document, try keptFile(bytes, named: name))
    }
}

enum PreviewState {
    case loading
    /// A PDF whose later pages still come: there is nothing to share or save yet.
    case arriving(ShownFile, PDFDocument)
    case failed(String)
    case ready(ShownFile, FileContent)

    @MainActor func publishIfCurrent(_ publish: (Self) -> Void) {
        guard Task.isCancelled else { publish(self); return }
        removeCopy()
    }

    /// Removes the copy Share and Save to Files take from: every export URL is a private copy in a temporary folder of
    /// its own, never the source on the Mac.
    func removeCopy() {
        if case .ready(_, let content) = self, let copy = content.exportURL { removeFileCopy(copy) }
    }
}

/// A file's preview in a sheet (backlog LF1): an image zoomable, a PDF's pages, a video or a sound playing with the
/// system's controls (item 2671), a text by its format (Markdown drawn as
/// the chat draws an answer with its source a tap away, JSON laid out, code coloured and never wrapped, plain text
/// selectable), a CSV or TSV file as a grid; a file too large or of a kind the phone does not show, its facts. Its name
/// stands at the top with Share and the ⋯ of everything else, so nothing floats over what is read (item 4143); a video or
/// a sound keeps its own bar of actions at the bottom. A swipe down closes it.
struct FilePreviewSheet: View {
    let path: String
    let close: () -> Void
    /// The id of a file a message carried, whose place on the Mac the preview asks for first (`path` is then only its name
    /// until the Mac says): the owner's document, a sound or a video opens in this sheet as a path an answer names does.
    var attachment: String? = nil
    /// The chat the file was named in, when known: a bare name first matches where its runs wrote or read it (item 3307).
    @Environment(\.fileThread) private var thread: String?
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: PreviewState = .loading
    @State private var saving: URL?
    @State private var mediaExport = MediaExport()
    @State private var previewAttempt = 0
    @State private var notice: (tone: NoticeTone, words: String)?
    @State private var opening: Bool = false
    @State private var showsSource: Bool = false
    /// Whether a source file's long lines wrap, as plain text that can be selected, in place of the numbered code that
    /// scrolls sideways.
    @State private var wraps: Bool = false

    var body: some View {
        NavigationStack {
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Tone.sheet)
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(role: .close, action: close) { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                    }
                    if case .ready(let file, let shown) = state { actions(file, shown) }
                }
                .safeAreaInset(edge: .top) {
                    if notice != nil || mediaExport.notice != nil {
                        VStack(spacing: Space.xs) {
                            if let notice {
                                Notice(tone: notice.tone, message: notice.words, dismiss: { self.notice = nil })
                            }
                            if let notice = mediaExport.notice {
                                Notice(tone: notice.tone, message: notice.words, dismiss: mediaExport.dismissNotice)
                                if let remedy = notice.remedy { MediaExportRemedyButton(export: mediaExport, remedy: remedy) }
                            }
                        }
                        .padding(.horizontal, Space.gutter).padding(.vertical, Space.xs)
                    }
                }
                .safeAreaInset(edge: .bottom) {
                    if case .ready(let file, .media(_, let video)) = state {
                        MediaExportBar(export: mediaExport, video: video, openOnMac: file.opens ? { openOnMac(file) } : nil, opening: opening, copy: { await model.keptMedia(file, thread: thread) })
                    }
                }
        }
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .tint(Tone.text)
        .task(id: "\(attachment ?? path)\n\(previewAttempt)") {
            state.removeCopy()
            state = .loading
            let loaded = await model.filePreview(path, attachment: attachment, thread: thread) { state = $0 }
            loaded.publishIfCurrent { state = $0 }
        }
        .onDisappear {
            // The copy stops and leaves no file: nobody is left to save it.
            mediaExport.close()
            state.removeCopy()
        }
        .sheet(item: Binding(get: { saving.map { OpenedFile(path: $0.path) } }, set: { if $0 == nil { saving = nil } })) { _ in
            if let saving { SaveToFiles(url: saving).ignoresSafeArea() }
        }
        .mediaExportSheet(mediaExport)
    }

    private var title: String {
        switch state {
        case .arriving(let file, _), .ready(let file, _): file.name
        case .loading, .failed: (path as NSString).lastPathComponent
        }
    }

    @ViewBuilder private var content: some View {
        switch state {
        case .loading:
            ProgressView().controlSize(.regular).accessibilityLabel(String(localized: "Loading the file", comment: "VoiceOver: a file preview is being fetched"))
        case .failed(let words):
            VStack(spacing: Space.s) {
                EmptyState(title: String(localized: "The file cannot be shown", comment: "File preview: the Mac did not give the file"), systemImage: "doc.questionmark", detail: words, actionTitle: nil, action: {})
                Button(String(localized: "Try again", comment: "Under a refused message: sends it again")) { previewAttempt += 1 }
                    .buttonStyle(PrimaryButtonStyle()).accessibilityIdentifier("file.preview.retry")
                    .padding(.bottom, Space.gutter)
            }
        case .ready(let file, .image(let image, _)):
            ZoomableImage(image: image, label: file.name, pulledDown: nil).ignoresSafeArea(edges: .bottom)
        // One branch for both, so that the reader keeps their place as the last page arrives.
        case .arriving(_, let document), .ready(_, .pdf(let document, _)):
            PDFPages(document: document)
                .ignoresSafeArea(edges: .bottom)
                .overlay(alignment: .top) {
                    if case .arriving = state {
                        ProgressView().controlSize(.regular).padding(Space.s)
                            .accessibilityLabel(String(localized: "Loading the file", comment: "VoiceOver: a file preview is being fetched"))
                    }
                }
        case .ready(let file, .media(let asset, let video)):
            MediaPlaybackView(asset: asset, kind: video ? .video : .audio, label: file.name, identifier: video ? "file.video" : "file.audio", reload: { await model.freshFileAsset(file, thread: thread) })
                .background(video ? Color.black : Tone.sheet).clipped()
        case .ready(_, .text(let text, let cut, let format, let body, _)):
            VStack(spacing: 0) {
                textBody(text, format: format, body: body)
                if cut {
                    Text(String(localized: "Only the start of the file shows here; open it on the Mac for the rest.", comment: "File preview: the text was cut"))
                        .textRole(.footnote).foregroundStyle(Tone.tertiary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, Space.gutter).padding(.vertical, Space.xs)
                }
            }
            .contentMargins(.bottom, Space.xl, for: .scrollContent)
        case .ready(_, .quickLook(let url)):
            GalleryQuickLook(file: url).ignoresSafeArea(edges: .bottom)
        case .ready(_, .table(let table)):
            FileTableView(table: table)
                .contentMargins(.bottom, Space.xl, for: .scrollContent)
        case .ready(let file, .facts(let why, _)):
            ScrollView {
                VStack(alignment: .leading, spacing: Space.l) {
                    InspectorSection(header: nil, footer: why.isEmpty ? nil : why) {
                        FactRow(title: String(localized: "Size", comment: "File preview row: the file's size"), value: fileSize(file.size))
                        FactRow(
                            title: String(localized: "Changed", comment: "File preview row: when the file last changed"),
                            value: Date(timeIntervalSince1970: file.modified).formatted(date: .abbreviated, time: .shortened))
                        FactRow(title: String(localized: "Where", comment: "File preview row: the file's folder on the Mac"), value: (file.path as NSString).deletingLastPathComponent)
                    }
                    if file.opens {
                        Button {
                            openOnMac(file)
                        } label: {
                            AppLabel(String(localized: "Open on Mac", comment: "File preview: opens the file in its application on the Mac"), systemImage: "desktopcomputer", textStyle: .body)
                                .frame(maxWidth: .infinity, minHeight: Metric.hit)
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(opening)
                    }
                    Button {
                        revealOnMac(file)
                    } label: {
                        AppLabel(String(localized: "Show in Finder", comment: "File preview: shows the file selected in the Finder on the Mac"), systemImage: "magnifyingglass", textStyle: .body)
                            .frame(maxWidth: .infinity, minHeight: Metric.hit)
                    }
                    .buttonStyle(.bordered)
                    .disabled(opening)
                    .accessibilityIdentifier("file.reveal")
                }
                .padding(Space.gutter)
                .readableColumn()
            }
            .contentMargins(.bottom, Space.xl, for: .scrollContent)
            .accessibilityIdentifier("file.facts")
        }
    }

    /// A text's body by its format; a Markdown file's source, when asked for, as its lines of code.
    @ViewBuilder private func textBody(_ text: String, format: FileTextFormat, body: FileTextBody) -> some View {
        switch body {
        case .markdown(let blocks) where !showsSource:
            MarkdownDocument(blocks: blocks)
        case .markdown where wraps:
            PlainTextDocument(pieces: textPieces(text, lines: 60), monospaced: true)
        case .markdown:
            CodeLinesView(lines: codeLines(text: text, language: .markdown))
        case .code where wraps:
            PlainTextDocument(pieces: textPieces(format == .json ? (prettyJSON(text) ?? text) : text, lines: 60), monospaced: true)
        case .code(let lines):
            CodeLinesView(lines: lines)
        case .plain(let pieces):
            PlainTextDocument(pieces: pieces)
        }
    }

    /// What the viewer gives of a file besides its look (the owner's shots of 2026-12-07): its path and its text copied, a
    /// Markdown file's source, long lines wrapped, the file kept in Files, shown in the Finder and opened on the Mac.
    @ViewBuilder private func moreMenu(_ file: ShownFile, _ shown: FileContent) -> some View {
        Menu {
            FileMenuItems(
                file: file,
                saveToFiles: saveToFiles(file, shown),
                saveDisabled: mediaExport.isBusy, reveal: { revealOnMac(file) }, openOnMac: file.opens ? { openOnMac(file) } : nil
            ) {
                if let text: String = copiedText(shown) {
                    Button {
                        UIPasteboard.general.string = text
                    } label: { AppMenuLabel(String(localized: "Copy contents", comment: "File preview menu: copies the text of the file"), systemImage: "doc.on.doc") }
                }
                if case .text(_, _, .markdown, _, _) = shown {
                    Toggle(isOn: $showsSource) { AppMenuLabel(String(localized: "Show source", comment: "File preview menu: shows a Markdown file as it is written, with its marks"), systemImage: "chevron.left.forwardslash.chevron.right") }
                }
                if canWrap(shown) {
                    Toggle(isOn: $wraps) { AppMenuLabel(String(localized: "Wrap long lines", comment: "File preview menu: wraps the long lines of a source file"), systemImage: "text.alignleft") }
                }
            }
        } label: {
            Image(systemName: "ellipsis.circle")
        }
        .accessibilityLabel(String(localized: "File actions", comment: "VoiceOver: the menu of a file preview's actions"))
        .accessibilityIdentifier("file.more")
    }

    /// Keeps a copy of the file in Files: a video or a sound is fetched for it, any other file is on the phone already;
    /// nil for what no copy stands for.
    private func saveToFiles(_ file: ShownFile, _ shown: FileContent) -> (() -> Void)? {
        if isMedia(shown) { return { mediaExport.start(.files) { await model.keptMedia(file, thread: thread) } } }
        return shown.exportURL.map { local in { saving = local } }
    }

    /// The text a copy of the file takes: a text's own, a table's rows set apart by tabs; nil for any other kind.
    private func copiedText(_ shown: FileContent) -> String? {
        switch shown {
        case .text(let text, _, _, _, _): text
        case .table(let table): table.rows.map { $0.joined(separator: "\t") }.joined(separator: "\n")
        case .image, .pdf, .media, .quickLook, .facts: nil
        }
    }

    /// Whether the text shown is code, or a Markdown file's source, whose lines can wrap.
    private func canWrap(_ shown: FileContent) -> Bool {
        guard case .text(_, _, let format, _, _) = shown else { return false }
        switch format {
        case .markdown: return showsSource
        case .json, .code: return true
        case .plain: return false
        }
    }

    private func revealOnMac(_ file: ShownFile) {
        opening = true
        Task {
            notice = await model.revealNotice(file.path, thread: thread)
            opening = false
        }
    }

    @ToolbarContentBuilder private func actions(_ file: ShownFile, _ shown: FileContent) -> some ToolbarContent {
        if let local: URL = shown.exportURL {
            ToolbarItem(placement: .topBarTrailing) {
                ShareLink(item: local) {
                    AppLabel(String(localized: "Share", comment: "Long press on a link or a file preview: the share sheet"), systemImage: "square.and.arrow.up", textStyle: .body)
                }
                .accessibilityIdentifier("file.share")
            }
        }
        ToolbarItem(placement: .topBarTrailing) { moreMenu(file, shown) }
    }

    private func isMedia(_ shown: FileContent) -> Bool {
        if case .media = shown { return true }
        return false
    }

    private func openOnMac(_ file: ShownFile) {
        opening = true
        Task {
            notice = await model.openNotice(file.path, thread: thread)
            opening = false
        }
    }
}

/// What the ⋯ of a file offers, in the preview sheet and under a chat's card (item 4056): the whole path as its title,
/// the path copied whole or from the chat's folder, the file kept in Files, shown in the Finder and opened on the Mac;
/// `more`, what the sheet alone has, stands after the paths.
struct FileMenuItems<More: View>: View {
    let file: ShownFile
    let saveToFiles: (() -> Void)?
    let saveDisabled: Bool
    let reveal: () -> Void
    let openOnMac: (() -> Void)?
    @ViewBuilder let more: More

    var body: some View {
        Section(file.path) {
            Button {
                UIPasteboard.general.string = file.path
            } label: { AppMenuLabel(String(localized: "Copy full path", comment: "File menu: copies the file's whole path on the Mac"), systemImage: "link") }
            if let relative: String = file.relative {
                Button {
                    UIPasteboard.general.string = relative
                } label: { AppMenuLabel(String(localized: "Copy relative path", comment: "File menu: copies the file's path inside the chat's folder on the Mac"), systemImage: "doc.on.clipboard") }
            }
            more
            if let saveToFiles {
                Button(action: saveToFiles) { AppMenuLabel(String(localized: "Save to Files", comment: "File preview: saves a copy in the Files app"), systemImage: "folder") }
                    .disabled(saveDisabled)
                    .accessibilityIdentifier("file.media.saveFiles")
            }
            Button(action: reveal) { AppMenuLabel(String(localized: "Show in Finder", comment: "File preview: shows the file selected in the Finder on the Mac"), systemImage: "magnifyingglass") }
            if let openOnMac {
                Button(action: openOnMac) { AppMenuLabel(String(localized: "Open on Mac", comment: "File preview: opens the file in its application on the Mac"), systemImage: "desktopcomputer") }
            }
        }
    }
}

/// A PDF's pages in PDFKit's own view: zoomable, one under another.
struct PDFPages: UIViewRepresentable {
    let document: PDFDocument
    /// A document still arriving gains pages: the count makes SwiftUI update the view, which lays them out.
    private let count: Int

    init(document: PDFDocument) {
        self.document = document
        count = document.pageCount
    }

    func makeUIView(context: Context) -> PDFView {
        let view: PDFView = PDFView()
        view.document = document
        view.autoScales = true
        view.displayMode = .singlePageContinuous
        view.backgroundColor = .secondarySystemBackground
        view.accessibilityIdentifier = "file.pdf"
        return view
    }

    func updateUIView(_ view: PDFView, context: Context) { view.layoutDocumentView() }
}

/// The system's "Save to Files" for a copy of a file.
struct SaveToFiles: UIViewControllerRepresentable {
    let url: URL

    func makeUIViewController(context: Context) -> UIDocumentPickerViewController {
        UIDocumentPickerViewController(forExporting: [url], asCopy: true)
    }

    func updateUIViewController(_ controller: UIDocumentPickerViewController, context: Context) {}
}

// MARK: Reading the Mac's files

/// The Mac's facts of the files the sheets showed, for a minute, so a sheet opened again asks once.
@MainActor private var heldFacts: [String: (at: Date, file: ShownFile)] = [:]

extension AppModel {
    /// What the preview sheet shows of the file at `path`, or of the file a message carried (`attachment`, whose place on
    /// the Mac is asked for first): its content fetched and kept as a file on the phone.
    /// `arriving` is told of a PDF's pages as they come, before the whole is returned.
    func filePreview(
        _ path: String, attachment: String? = nil, thread: String? = nil, arriving: @MainActor (PreviewState) -> Void
    ) async -> PreviewState {
        let file: ShownFile
        switch await shownFile(path, attachment: attachment, thread: thread) {
        case .success(let shown): file = shown
        case .failure(let words): return .failed(words.words)
        }
        guard let api: DaemonAPI = settingsAPI else { return .failed(fileFailureWords(.transport(path: path, underlying: URLError(.notConnectedToInternet)))) }
        do throws(DaemonRequestError) {
            switch file.preview {
            case .image:
                guard (0...phoneImageBytes).contains(file.size) else { return .ready(file, .facts(tooLargeWords)) }
                let data: Data = try await api.fileImage(path: file.path, thread: thread, limit: file.size)
                guard data.count == file.size else {
                    heldFacts[(thread ?? "") + "\n" + path] = nil
                    return .failed(fileFailureWords(.undecodable(path: file.path, detail: "file size changed since preview")))
                }
                let display = await ImageSizing.preparedMediaPreview(data, longest: ImageSizing.display)
                return .ready(file, try .picture(data, named: file.name, display: display))
            case .pdf(let pages, let widths):
                guard let width = phonePageWidth(widths) else { return .ready(file, .facts(tooLargeWords)) }
                let complete = try await FileContent.originalPages(
                    pages, named: file.name, shown: { arriving(.arriving(file, $0)) }
                ) { number throws(DaemonRequestError) in
                    try await api.filePage(path: file.path, number: number, width: width, thread: thread)
                }
                return .ready(file, complete ?? .facts(tooLargeWords))
            case .text(let text, let cut):
                let format: FileTextFormat = fileTextFormat(name: file.name)
                let body: FileTextBody = await Task.detached(priority: .userInitiated) { fileTextBody(text, format: format) }.value
                return .ready(file, .text(text, cut: cut, format: format, body, try keptFile(Data(text.utf8), named: file.name)))
            case .table(let table):
                return .ready(file, .table(table))
            case .video:
                return .ready(file, .media(try await mediaAsset(api, file.path, thread), video: true))
            case .audio:
                return .ready(file, .media(try await mediaAsset(api, file.path, thread), video: false))
            case .other:
                return .ready(file, .facts(String(localized: "Files of this kind are not shown here.", comment: "File preview: a file of a kind neither the Mac nor the phone shows")))
            case .drawn:
                return await drawnPreview(api, file, thread: thread)
            case .unshown(let reason):
                return .ready(file, .facts(reason))
            }
        } catch {
            if case .image = file.preview { heldFacts[(thread ?? "") + "\n" + path] = nil }
            answersLogger.warning("a file could not be shown path=\(path, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return .failed(fileFailureWords(error))
        }
    }

    /// Opens the file at `path` on the Mac and says how that went.
    func openNotice(_ path: String, thread: String?) async -> (tone: NoticeTone, words: String) {
        if let failure: String = await openOnMac(path, thread: thread) { return (.failure, failure) }
        return (.info, String(localized: "Opened on your Mac.", comment: "File preview: the file opened in its application on the Mac"))
    }

    /// Shows the file at `path` in the Finder on the Mac and says how that went.
    func revealNotice(_ path: String, thread: String?) async -> (tone: NoticeTone, words: String) {
        if let failure: String = await revealOnMac(path, thread: thread) { return (.failure, failure) }
        return (.info, String(localized: "Shown in the Finder on your Mac.", comment: "File preview: the file was shown in the Finder on the Mac"))
    }

    /// Opens the file at `path` in its application on the Mac: nil when it opened, else why not.
    func openOnMac(_ path: String, thread: String? = nil) async -> String? {
        guard let api: DaemonAPI = settingsAPI else { return fileFailureWords(.transport(path: path, underlying: URLError(.notConnectedToInternet))) }
        do throws(DaemonRequestError) {
            try await api.openFileOnMac(path: path, thread: thread)
            return nil
        } catch {
            answersLogger.warning("a file did not open on the Mac path=\(path, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return fileFailureWords(error)
        }
    }

    /// Lets go of the facts held of `path`, so the next look asks the Mac again.
    func forgetFacts(_ path: String, thread: String) {
        heldFacts[thread + "\n" + path] = nil
    }

    /// The Mac's facts of the file at `path`, or of the file a message carried (`attachment`).
    func shownFile(_ path: String, attachment: String?, thread: String?) async -> Result<ShownFile, FileFailure> {
        if attachment == nil, let held = heldFacts[(thread ?? "") + "\n" + path], held.at.timeIntervalSinceNow > -60 { return .success(held.file) }
        guard let api: DaemonAPI = settingsAPI else { return .failure(FileFailure(words: fileFailureWords(.transport(path: path, underlying: URLError(.notConnectedToInternet))))) }
        do throws(DaemonRequestError) {
            if let attachment {
                return .success(try await api.shownAttachment(id: attachment))
            }
            let file: ShownFile = try await api.shownFile(path: path, thread: thread)
            heldFacts[(thread ?? "") + "\n" + path] = (Date(), file)
            return .success(file)
        } catch {
            answersLogger.info("a file's facts were not read path=\(path, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return .failure(FileFailure(words: fileFailureWords(error)))
        }
    }

    /// Shows the file at `path` in the Finder on the Mac: nil when it did, else why not.
    func revealOnMac(_ path: String, thread: String? = nil) async -> String? {
        guard let api: DaemonAPI = settingsAPI else { return fileFailureWords(.transport(path: path, underlying: URLError(.notConnectedToInternet))) }
        do throws(DaemonRequestError) {
            try await api.revealFileOnMac(path: path, thread: thread)
            return nil
        } catch {
            answersLogger.warning("a file was not shown in the Finder path=\(path, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return fileFailureWords(error)
        }
    }

    /// A copy of a video or a sound of the Mac kept as a file on the phone, for export: the player streams it and
    /// keeps none. It is written to disk as it arrives, at most `phoneMediaSaveBytes`, and stopped when the task that asks
    /// is cancelled; a copy that fails, is cancelled or is too long leaves no file behind (item 2849).
    func keptMedia(_ file: ShownFile, thread: String?) async -> Result<URL, FileFailure> {
        guard file.size <= phoneMediaSaveBytes else { return .failure(FileFailure(words: tooLargeWords)) }
        guard let api: DaemonAPI = settingsAPI else { return .failure(FileFailure(words: fileFailureWords(.transport(path: file.path, underlying: URLError(.notConnectedToInternet))))) }
        let destination: URL = keptFileDestination(named: file.name)
        do throws(MediaSaveFailure) {
            try await api.saveFileMedia(path: file.path, thread: thread, to: destination, limit: phoneMediaSaveBytes)
            return .success(destination)
        } catch {
            // The file is gone already; its folder of its own goes too.
            try? FileManager.default.removeItem(at: destination.deletingLastPathComponent())
            switch error {
            case .cancelled:
                return .failure(FileFailure(words: "", cancelled: true))
            case .tooLarge:
                return .failure(FileFailure(words: tooLargeWords))
            case .request(let request):
                answersLogger.warning("a file could not be kept path=\(file.path, privacy: .public) error=\(String(describing: request), privacy: .public)")
                return .failure(FileFailure(words: fileFailureWords(request)))
            }
        }
    }

    /// What the sheet shows of a document, workbook or presentation: the pages the Mac prints of it (item 4271), else
    /// Quick Look (item 4246) over the same bounded copy a Gallery file opens in, kept where the other copies stand, so
    /// Share and Save to Files take it and `removeCopy` removes it when the sheet closes or the load is let go. A name Quick Look does not read, and a
    /// file too large for the copy, keep the facts page and say why; a copy that fails or is cancelled leaves no
    /// file behind, as `keptMedia`'s does.
    private func drawnPreview(_ api: DaemonAPI, _ file: ShownFile, thread: String?) async -> PreviewState {
        guard opensInQuickLook(file.name) else {
            return .ready(file, .facts(String(localized: "The phone shows this kind of file by its facts; open it on the Mac to read it.", comment: "File preview: an Office file")))
        }
        guard file.size <= phoneMediaSaveBytes else { return .ready(file, .facts(tooLargeWords)) }
        let destination: URL = keptFileDestination(named: file.name)
        do throws(MediaSaveFailure) {
            // Share and Save to Files take the document itself, whoever draws it.
            try await api.saveDrawnFile(path: file.path, thread: thread, to: destination, limit: phoneMediaSaveBytes)
            let pages = await printedPages(of: file.name) { () async throws(DaemonRequestError) in try await api.printedFile(path: file.path, thread: thread) }
            return .ready(file, pages.map { .pdf($0, destination) } ?? .quickLook(destination))
        } catch {
            // The file is gone already; its folder of its own goes too.
            try? FileManager.default.removeItem(at: destination.deletingLastPathComponent())
            switch error {
            case .cancelled:
                return .ready(file, .facts(""))
            case .tooLarge:
                return .ready(file, .facts(tooLargeWords))
            case .request(let request):
                answersLogger.warning("a file could not be kept path=\(file.path, privacy: .public) error=\(String(describing: request), privacy: .public)")
                // Refused, by a Dot older than this route too: the facts stay with the Mac's words, and Open on Mac.
                let words: String = fileFailureWords(request)
                return request.statusCode == 422 ? .ready(file, .facts(words)) : .failed(words)
            }
        }
    }

    /// Retry after a player failure: ask the current connection for a new authenticated asset.
    func freshFileAsset(_ file: ShownFile, thread: String?) async -> Result<AVURLAsset, FileFailure> {
        guard let api = settingsAPI else { return .failure(FileFailure(words: fileFailureWords(.transport(path: file.path, underlying: URLError(.notConnectedToInternet))))) }
        do throws(DaemonRequestError) { return .success(try await mediaAsset(api, file.path, thread)) }
        catch { return .failure(FileFailure(words: fileFailureWords(error))) }
    }

    /// The asset a video or a sound of the Mac plays from, streamed in ranges with the phone's key.
    private func mediaAsset(_ api: DaemonAPI, _ path: String, _ thread: String?) async throws(DaemonRequestError) -> AVURLAsset {
        let media: (url: URL, headers: [String: String]) = try await api.fileMedia(path: path, thread: thread)
        // The key AVFoundation reads for the headers of its requests: a player has no other way to carry a bearer token.
        return AVURLAsset(url: media.url, options: ["AVURLAssetHTTPHeaderFieldsKey": media.headers])
    }

    var tooLargeWords: String {
        String(localized: "The file is too large for the phone; open it on the Mac.", comment: "File preview: an image or a PDF too large to show")
    }
}

struct FileFailure: Error {
    let words: String
    /// The task that asked was cancelled (a sheet closed): nothing to say.
    var cancelled: Bool = false
}

/// Why a file is not shown, in the phone's words: no such file on the Mac, a place the Mac does not show, or the
/// connection's words.
func fileFailureWords(_ error: DaemonRequestError) -> String {
    switch error.statusCode {
    case 404: String(localized: "Not on your Mac", comment: "File chip: the file the answer names is not on the Mac")
    case 422: error.detail.isEmpty ? String(localized: "Not shown from this place", comment: "File chip: the Mac does not show files of this folder") : error.detail
    default: failureWords(settingsFailure(error))
    }
}

/// Where the copies for Share and Save to Files stand, each in a folder of its own: the phone's temporary files.
let fileCopies: URL = URL.temporaryDirectory.appending(path: "DotFiles", directoryHint: .isDirectory)

/// Where a file named `name` is kept for Share and Save to Files.
private func keptFileDestination(named name: String) -> URL {
    fileCopies.appending(path: UUID().uuidString, directoryHint: .isDirectory).appending(path: name.isEmpty ? "file" : name)
}

/// Removes a copy of `fileCopies` with the folder it stands in.
func removeFileCopy(_ copy: URL) {
    do {
        try FileManager.default.removeItem(at: copy.deletingLastPathComponent())
    } catch {
        answersLogger.warning("a copy of a file could not be removed error=\(String(describing: error), privacy: .public)")
    }
}

/// Removes the copies of `folder` made before `start` (item 3694): an app that was closed over an open file left its copy
/// behind, and iOS clears temporary files only when the phone is short of space.
func removeFileCopies(madeBefore start: Date, in folder: URL) {
    let files: FileManager = FileManager.default
    guard files.fileExists(atPath: folder.path) else { return }
    do {
        for copy in try files.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.creationDateKey])
        where try copy.resourceValues(forKeys: [.creationDateKey]).creationDate ?? .distantPast < start {
            try files.removeItem(at: copy)
        }
    } catch {
        answersLogger.warning("old copies of files could not be removed error=\(String(describing: error), privacy: .public)")
    }
}

/// `data` kept as a file named `name` in a folder of its own in the phone's temporary files, for Share and Save to
/// Files.
private func keptFile(_ data: Data, named name: String) throws(DaemonRequestError) -> URL {
    let file: URL = keptFileDestination(named: name)
    do {
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: file, options: .atomic)
    } catch {
        throw .undecodable(path: file.path, detail: "the phone could not keep the file: \(error)")
    }
    return file
}
