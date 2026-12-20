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

/// `GET /api/files/preview`: a file named by its path, where it is (its links followed), its name, its size in bytes,
/// when it changed (seconds since the epoch), whether it may open in its application on the Mac, and what is shown of it.
public struct ShownFile: Decodable, Sendable, Hashable {
    public let path: String
    public let name: String
    public let size: Int
    public let modified: Double
    public let opens: Bool
    public let preview: FilePreview

    public init(path: String, name: String, size: Int, modified: Double, opens: Bool, preview: FilePreview) {
        self.path = path
        self.name = name
        self.size = size
        self.modified = modified
        self.opens = opens
        self.preview = preview
    }
}

private struct OpenFileBody: Encodable { let path: String; let thread: String? }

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

    /// The bytes of the image at `path`.
    public func fileImage(path: String, thread: String? = nil) async throws(DaemonRequestError) -> Data {
        try await bytes("/api/files/image", query: fileQuery(path, thread))
    }

    /// Page `number` (from 1) of the PDF at `path` as a PNG `width` pixels wide, one of the preview's `widths`.
    public func filePage(path: String, number: Int, width: Int, thread: String? = nil) async throws(DaemonRequestError) -> Data {
        try await bytes(
            "/api/files/page",
            query: fileQuery(path, thread) + [URLQueryItem(name: "number", value: String(number)), URLQueryItem(name: "width", value: String(width))])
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
        try await bytes("/api/attachments/\(id)/download", query: [], timeout: 120)
    }

    /// Copies a video or a sound attached to a message to `destination`, streamed and stopped at `limit` as
    /// ``saveFileMedia(path:thread:to:limit:)`` is (item 3535).
    public func saveAttachmentMedia(id: String, to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        try await saveFileTransfer(route: "/api/attachments/\(id)/download", query: [], to: destination, limit: limit)
    }

    /// Copies the video or the sound at `path` to the file `destination` on the phone, for a copy kept for Save to Files
    /// (the player's own range reads keep none), item 2849: written to disk as it arrives in pieces of 64 KiB, never held
    /// whole in memory, and stopped at `limit` bytes whatever the Mac says its length is (a header may be absent or wrong).
    /// Cancelling the task that calls it stops the transfer. Whatever stops it, a failure or a cancel or the ceiling, the
    /// partial file is removed before it throws.
    public func saveFileMedia(path: String, thread: String? = nil, to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        try await saveFileTransfer(
            route: "/api/files/media", query: fileQuery(path, thread), to: destination, limit: limit)
    }

    func saveFileTransfer(route: String, query: [URLQueryItem], to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        do {
            try await proveDaemon()
        } catch {
            throw .request(error)
        }
        var built: URLRequest = request(method: "GET", path: route, query: query, body: nil)
        built.setValue("*/*", forHTTPHeaderField: "Accept")
        built.timeoutInterval = 300
        let bytes: URLSession.AsyncBytes
        let response: URLResponse
        Traffic.shared.requested(sending: 0)
        do {
            (bytes, response) = try await streamSession.bytes(for: built)
        } catch let error as URLError {
            if error.code == .cancelled { throw .cancelled }
            throw .request(await lost(error, path: route))
        } catch {
            throw .request(await lost(URLError(.unknown), path: route))
        }
        guard let http: HTTPURLResponse = response as? HTTPURLResponse else {
            throw .request(.transport(path: route, underlying: URLError(.badServerResponse)))
        }
        guard (200..<300).contains(http.statusCode) else {
            var body: [UInt8] = []
            do {
                for try await byte in bytes where body.count < 2000 { body.append(byte) }
            } catch {
                Self.logger.warning("the refused media's body broke off path=\(route, privacy: .public)")
            }
            throw .request(.status(path: route, code: http.statusCode, body: String(decoding: body, as: UTF8.self)))
        }
        // The length the Mac says is a promise to refuse early, not the ceiling: that is counted below.
        if http.expectedContentLength > Int64(limit) { throw .tooLarge(limit: limit) }
        let written: Int = try await Self.stream(bytes, to: destination, limit: limit, route: route)
        Traffic.shared.received(written)
    }

    /// Writes `bytes` to `destination` in pieces, and removes the file when it stops short of the end.
    private static func stream(_ bytes: URLSession.AsyncBytes, to destination: URL, limit: Int, route: String) async throws(MediaSaveFailure) -> Int {
        let pieceBytes: Int = 64 * 1024
        let handle: FileHandle
        do {
            try FileManager.default.createDirectory(at: destination.deletingLastPathComponent(), withIntermediateDirectories: true)
            guard FileManager.default.createFile(atPath: destination.path, contents: nil) else { throw CocoaError(.fileWriteUnknown) }
            handle = try FileHandle(forWritingTo: destination)
        } catch {
            throw .request(.undecodable(path: destination.path, detail: "the phone could not keep the file: \(error)"))
        }
        var piece: [UInt8] = []
        piece.reserveCapacity(pieceBytes)
        var total: Int = 0
        do {
            for try await byte in bytes {
                total += 1
                if total > limit { throw MediaSaveFailure.tooLarge(limit: limit) }
                piece.append(byte)
                if piece.count == pieceBytes {
                    try handle.write(contentsOf: piece)
                    piece.removeAll(keepingCapacity: true)
                    if Task.isCancelled { throw MediaSaveFailure.cancelled }
                }
            }
            if Task.isCancelled { throw MediaSaveFailure.cancelled }
            try handle.write(contentsOf: piece)
            try handle.close()
            return total
        } catch {
            try? handle.close()
            try? FileManager.default.removeItem(at: destination)
            if let failure: MediaSaveFailure = error as? MediaSaveFailure { throw failure }
            if error is CancellationError { throw .cancelled }
            if let transport: URLError = error as? URLError {
                throw transport.code == .cancelled ? MediaSaveFailure.cancelled : MediaSaveFailure.request(.transport(path: route, underlying: transport))
            }
            throw .request(.undecodable(path: destination.path, detail: "the phone could not keep the file: \(error)"))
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

    private func bytes(_ path: String, query: [URLQueryItem], timeout: TimeInterval = 30) async throws(DaemonRequestError) -> Data {
        var built: URLRequest = request(method: "GET", path: path, query: query, body: nil)
        built.setValue("*/*", forHTTPHeaderField: "Accept")
        built.timeoutInterval = timeout
        return try await data(built, path: path)
    }
}
