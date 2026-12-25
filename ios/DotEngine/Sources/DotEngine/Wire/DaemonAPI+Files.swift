import Foundation

// The files an answer names, as the web's file panel shows them (`routes_files.py`, filepanel.js): what the Mac shows of
// a file, its pictures and pages, and a document opened in its application on the Mac (backlog LF1).

/// The size of a PDF's page in points, turned as the page says.
public struct FilePageSize: Codable, Sendable, Hashable {
    public let width: Double
    public let height: Double

    public init(width: Double, height: Double) {
        self.width = width
        self.height = height
    }
}

/// What the Mac shows of a file (`ShownFile.preview`): a PDF's pages, an image, a video or a sound played from
/// `/api/files/media` (item 2671), a text of at most 512 KB, a CSV or TSV table, a kind the phone shows by its facts alone
/// (an Office file), a file of a kind the Mac shows by its facts alone, and a file it does not show, with why.
public enum FilePreview: Sendable, Hashable, Decodable {
    /// The pages' sizes and the widths in pixels a page is drawn at (`/api/files/page`).
    case pdf(pages: [FilePageSize], widths: [Int])
    case image
    case video
    case audio
    /// `cut` when the file holds more than the text.
    case text(String, cut: Bool)
    /// A CSV or TSV file's rows, the first its header.
    case table(FileTable)
    /// A kind the Mac draws for its own panel (`document`, `workbook`, `presentation`).
    case drawn(kind: String)
    /// A file of a kind the Mac shows by its facts alone: the phone says so in its own words.
    case other
    case unshown(reason: String)

    private enum Keys: String, CodingKey {
        case kind
        case pages
        case widths
        case text
        case cut
        case reason
        case sheet
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: Keys.self)
        let kind: String = try container.decode(String.self, forKey: .kind)
        switch kind {
        case "pdf":
            self = .pdf(pages: try container.decode([FilePageSize].self, forKey: .pages), widths: try container.decode([Int].self, forKey: .widths))
        case "image":
            self = .image
        case "video":
            self = .video
        case "audio":
            self = .audio
        case "other":
            self = .other
        case "text":
            self = .text(try container.decode(String.self, forKey: .text), cut: try container.decode(Bool.self, forKey: .cut))
        case "table":
            let sheet: FileSheet = try container.decode(FileSheet.self, forKey: .sheet)
            self = .table(FileTable(rows: fileTableRows(sheet.cells), cutAtRow: sheet.cutAtRow))
        case "unshown":
            self = .unshown(reason: try container.decode(String.self, forKey: .reason))
        default:
            self = .drawn(kind: kind)
        }
    }
}

/// `GET /api/files/preview`: a file named by its path, where it is (its links followed), its place inside the chat's
/// own folder (nil when it is not in it, and from a Mac from before item 4056), its name, its size in bytes, when it
/// changed (seconds since the epoch), whether it may open in its application on the Mac, and what is shown of it.
public struct ShownFile: Decodable, Sendable, Hashable {
    public let path: String
    public let relative: String?
    public let name: String
    public let size: Int
    public let modified: Double
    public let opens: Bool
    public let preview: FilePreview

    public init(path: String, relative: String?, name: String, size: Int, modified: Double, opens: Bool, preview: FilePreview) {
        self.path = path
        self.relative = relative
        self.name = name
        self.size = size
        self.modified = modified
        self.opens = opens
        self.preview = preview
    }
}

private struct OpenFileBody: Encodable { let path: String; let thread: String? }
private struct OpenableBody: Encodable { let paths: [String]; let thread: String }
private struct OpenableAnswer: Decodable { let openable: [Bool] }

/// Why a copy of a video or a sound was not kept (`DaemonAPI.saveFileMedia`).
public enum MediaSaveFailure: Error, Equatable, Sendable {
    /// The file is longer than the ceiling, by the Mac's word or by the bytes that came.
    case tooLarge(limit: Int)
    /// The Mac did not answer well, or the phone could not write the file.
    case request(DaemonRequestError)
    /// The task that asked for it was cancelled (the sheet was closed).
    case cancelled
}

/// The width a PDF page is fetched at for the phone: the widest the Mac draws up to 1200 pixels (a phone's screen at 3x
/// is about 1200 wide), the narrowest when none is that small (pure).
public func phonePageWidth(_ widths: [Int]) -> Int? {
    widths.filter { $0 <= 1200 }.max() ?? widths.min()
}

extension DaemonAPI {
    /// What the Mac shows of the file at `path`: absolute, under `~/`, or relative to the workspace. 404 when there is
    /// no such file; 422 when it is outside the places the panel shows.
    public func shownFile(path: String, thread: String? = nil) async throws(DaemonRequestError) -> ShownFile {
        try await get("/api/files/preview", query: fileQuery(path, thread))
    }

    /// Which of `paths` (at most `openableNamesPerAsk`), named in the chat `thread`, the Mac can show, in their order;
    /// `nil` for a Mac from before item 4037, which has no route to ask.
    public func openableFiles(paths: [String], thread: String) async throws(DaemonRequestError) -> [Bool]? {
        let route: String = "/api/files/openable"
        do throws(DaemonRequestError) {
            let answer: OpenableAnswer = try await send("POST", route, body: Self.json(OpenableBody(paths: paths, thread: thread)))
            return answer.openable
        } catch {
            if case .status(let asked, 404, _) = error, asked == route, error.detail == "Not Found" { return nil }
            throw error
        }
    }

    /// The bytes of the image at `path`.
    public func fileImage(path: String, thread: String? = nil, limit: Int = BoundedMedia.pictureBytes) async throws(DaemonRequestError) -> Data {
        try await boundedFileBytes("/api/files/image", query: fileQuery(path, thread), limit: min(limit, BoundedMedia.pictureBytes), timeout: 30)
    }

    /// Page `number` (from 1) of the PDF at `path` as a PNG `width` pixels wide, one of the preview's `widths`.
    public func filePage(path: String, number: Int, width: Int, thread: String? = nil) async throws(DaemonRequestError) -> Data {
        try await boundedFileBytes(
            "/api/files/page",
            query: fileQuery(path, thread) + [URLQueryItem(name: "number", value: String(number)), URLQueryItem(name: "width", value: String(width))],
            limit: BoundedMedia.pictureBytes, timeout: 30)
    }

    /// Where a player streams the video or the sound at `path` from, in ranges, and the headers its requests carry: a
    /// player has no other way to carry the phone's key (item 2671).
    public func fileMedia(path: String, thread: String? = nil) async throws(DaemonRequestError) -> (url: URL, headers: [String: String]) {
        try await proveDaemon()
        let built: URLRequest = request(method: "GET", path: "/api/files/media", query: fileQuery(path, thread), body: nil)
        var headers: [String: String] = built.allHTTPHeaderFields ?? [:]
        headers["Accept"] = nil
        return (built.url ?? host.url(path: "/api/files/media"), headers)
    }

    /// What the Mac shows of a file attached to a message (`GET /api/attachments/{id}/preview`): the facts of a path's,
    /// whose `path` is where the Mac keeps it, so the preview fetches the rest by it.
    public func shownAttachment(id: String) async throws(DaemonRequestError) -> ShownFile {
        try await get("/api/attachments/\(id)/preview", query: [])
    }

    /// The bytes of a file attached to a message as the Mac kept it (`GET /api/attachments/{id}/download`, item 3535):
    /// Edit from here and a Retry left in the box put the message's files back in the composer, and a document had no
    /// route that gave its bytes. A video or a sound goes by ``saveAttachmentMedia(id:to:limit:)``, never held whole.
    public func attachmentBytes(_ id: String) async throws(DaemonRequestError) -> Data {
        try await boundedFileBytes("/api/attachments/\(id)/download", query: [], limit: OutgoingAttachment.maximumBytes, timeout: 120)
    }

    /// Copies a video or a sound attached to a message to `destination`, streamed and stopped at `limit` as
    /// ``saveFileMedia(path:thread:to:limit:)`` is (item 3535).
    public func saveAttachmentMedia(id: String, to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        try await saveFileTransfer(route: "/api/attachments/\(id)/download", query: [], to: destination, limit: limit)
    }

    /// Copies the video or the sound at `path` to the file `destination` on the phone, for a copy kept for Save to Files
    /// (the player's own range reads keep none), item 2849: written to disk as the network delivers chunks, never held
    /// whole in memory, and stopped at `limit` bytes whatever the Mac says its length is (a header may be absent or wrong).
    /// Cancelling the task that calls it stops the transfer. Whatever stops it, a failure or a cancel or the ceiling, the
    /// partial file is removed before it throws.
    public func saveFileMedia(path: String, thread: String? = nil, to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        try await saveFileTransfer(
            route: "/api/files/media", query: fileQuery(path, thread), to: destination, limit: limit)
    }

    /// Copies the document, workbook or presentation at `path` to the file `destination` on the phone (item 4246),
    /// streamed and stopped at `limit` as ``saveFileMedia(path:thread:to:limit:)`` is: Quick Look opens the copy, as
    /// it opens a Gallery file's. The Mac refuses any other kind.
    public func saveDrawnFile(path: String, thread: String? = nil, to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        try await saveFileTransfer(
            route: "/api/files/download", query: fileQuery(path, thread), to: destination, limit: limit)
    }

    /// The Word document or the presentation at `path` as the PDF it prints as (item 4271). 422 when the Mac cannot make
    /// one. The Mac takes seconds to start the program that draws it, and draws one document at a time.
    public func printedFile(path: String, thread: String?) async throws(DaemonRequestError) -> Data {
        try await printedPages(fileQuery(path, thread))
    }

    func printedPages(_ query: [URLQueryItem]) async throws(DaemonRequestError) -> Data {
        try await boundedFileBytes("/api/files/printed", query: query, limit: BoundedMedia.pictureBytes, timeout: 120)
    }

    func saveFileTransfer(route: String, query: [URLQueryItem], to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        _ = try await transfer(route, query: query, to: destination, limit: limit, timeout: 300, on: streamSession)
    }

    private func transfer(
        _ route: String, query: [URLQueryItem], to destination: URL?, limit: Int, timeout: TimeInterval, on carrier: URLSession
    ) async throws(MediaSaveFailure) -> BoundedMedia.Output {
        do { try await proveDaemon() } catch { throw .request(error) }
        var built = request(method: "GET", path: route, query: query, body: nil)
        built.setValue("*/*", forHTTPHeaderField: "Accept")
        built.timeoutInterval = timeout
        Traffic.shared.requested(sending: 0)
        do {
            let output = try await BoundedMedia.transfer(built, on: carrier, to: destination, limit: limit)
            Traffic.shared.received(output.count)
            return output
        } catch {
            if case .request(.transport(_, let cause)) = error { throw .request(await lost(cause, path: route)) }
            throw error
        }
    }

    /// Shows the file at `path` selected in the Finder on the Mac, whatever its kind (item 2781).
    public func revealFileOnMac(path: String, thread: String? = nil) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/files/reveal", body: Self.json(OpenFileBody(path: path, thread: thread)))
    }

    /// Opens the document at `path` in its application on the Mac; 422 for a file that opens in none.
    public func openFileOnMac(path: String, thread: String? = nil) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/files/open", body: Self.json(OpenFileBody(path: path, thread: thread)))
    }

    /// A file route's query: the path, and the chat that named it when known, so a bare name first matches where
    /// that chat's runs wrote or read it (item 3307); no chat, the workspace search as before.
    private func fileQuery(_ path: String, _ thread: String?) -> [URLQueryItem] {
        [URLQueryItem(name: "path", value: path)] + (thread.map { [URLQueryItem(name: "thread", value: $0)] } ?? [])
    }

    func boundedFileBytes(
        _ path: String, query: [URLQueryItem], limit: Int, timeout: TimeInterval
    ) async throws(DaemonRequestError) -> Data {
        do {
            return try await transfer(path, query: query, to: nil, limit: limit, timeout: timeout, on: session).bytes
        } catch {
            switch error {
            case .request(let cause): throw cause
            case .cancelled: throw .transport(path: path, underlying: URLError(.cancelled))
            case .tooLarge(let limit): throw .undecodable(path: path, detail: "file exceeds the \(limit)-byte limit")
            }
        }
    }
}
