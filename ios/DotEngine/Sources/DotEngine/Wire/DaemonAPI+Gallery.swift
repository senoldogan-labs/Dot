import Foundation

/// A photo, video, document or shown page in one chat.
public struct GalleryItem: Decodable, Hashable, Identifiable, Sendable {
    public enum Source: String, Codable, Hashable, Sendable { case attachment, path, page }
    public let id: String
    public let kind: String
    public let name: String
    public let size: Int
    public let at: Double
    public let runId: String
    public let messageId: String
    public let source: Source
    public let sourceRef: String
    public let thumbnailURL: String?
    public let downloadURL: String?
    public var isPhoto: Bool { kind == "image" }

    enum CodingKeys: String, CodingKey {
        case id, kind, name, size, at, source
        case runId = "run_id"
        case messageId = "message_id"
        case sourceRef = "source_ref"
        case thumbnailURL = "thumbnail_url"
        case downloadURL = "download_url"
    }

    /// The phone's transcript identifies steers and pages by event, and generated pictures by run.
    public var transcriptAnchors: [String] {
        let event: String? = messageId.hasPrefix("e:") ? String(messageId.dropFirst(2)) : nil
        if let event, source == .attachment { return ["s:\(event)", "u:\(runId)"] }
        if let event, source == .page { return ["page:\(event)", "r:\(runId)", "u:\(runId)"] }
        if isPhoto, source == .path { return ["img:\(runId)", "r:\(runId)", "u:\(runId)"] }
        return [messageId, "r:\(runId)", "u:\(runId)"]
    }
}

public struct ChatGalleryPage: Decodable, Sendable {
    public let items: [GalleryItem]
    public let nextBefore: String?

    enum CodingKeys: String, CodingKey {
        case items
        case nextBefore = "next_before"
    }
}

/// Keeps the daemon's newest-first order within each tab. Duplicate rows or a repeated cursor cannot extend the list
/// forever when a file changes while paging.
public struct GalleryListing: Sendable {
    public private(set) var items: [GalleryItem] = []
    public private(set) var nextBefore: String?
    private var seenCursors: Set<String> = []
    private var seenItems: Set<String> = []
    public private(set) var photos: [GalleryItem] = []
    public private(set) var files: [GalleryItem] = []

    public init() {}

    public mutating func append(_ page: ChatGalleryPage) {
        for item in page.items where seenItems.insert(item.id).inserted {
            items.append(item)
            if item.isPhoto { photos.append(item) } else { files.append(item) }
        }
        nextBefore = page.nextBefore.flatMap { seenCursors.insert($0).inserted ? $0 : nil }
    }
}

/// Only the most recently viewed galleries are retained. The app owns this cache, not the sheet.
public struct GalleryCache: Sendable {
    private let capacity: Int
    private var chats: [String: GalleryListing] = [:]
    private var recent: [String] = []

    public init(capacity: Int = 8) { self.capacity = max(1, capacity) }

    public subscript(thread: String) -> GalleryListing? { chats[thread] }

    public mutating func record(_ page: ChatGalleryPage, for thread: String, after cursor: String?) {
        guard cursor == nil || chats[thread]?.nextBefore == cursor else { return }
        var listing = cursor == nil ? GalleryListing() : chats[thread] ?? GalleryListing()
        listing.append(page)
        chats[thread] = listing
        touch(thread)
        if recent.count > capacity { chats.removeValue(forKey: recent.removeFirst()) }
    }

    public mutating func touch(_ thread: String) {
        guard chats[thread] != nil else { return }
        recent.removeAll { $0 == thread }
        recent.append(thread)
    }

    public mutating func remove(_ thread: String) {
        chats.removeValue(forKey: thread)
        recent.removeAll { $0 == thread }
    }
}

private struct GalleryReference: Encodable {
    let source: GalleryItem.Source
    let sourceRef: String
    let runId: String?
    enum CodingKeys: String, CodingKey {
        case source
        case sourceRef = "source_ref"
        case runId = "run_id"
    }
}

extension DaemonAPI {
    public func gallery(thread: String, before: String?) async throws(DaemonRequestError) -> ChatGalleryPage {
        let query = before.map { [URLQueryItem(name: "before", value: $0)] } ?? []
        return try await get("/api/threads/\(thread)/gallery", query: query)
    }

    public func saveGalleryItem(thread: String, id: String) async throws(DaemonRequestError) -> SavedOutput {
        try await send("POST", "/api/threads/\(thread)/gallery/\(id)/save", body: nil)
    }

    public func saveGalleryReference(thread: String, source: GalleryItem.Source, ref: String, run: String?) async throws(DaemonRequestError) -> SavedOutput {
        try await send(
            "POST", "/api/threads/\(thread)/gallery/save",
            body: Self.json(GalleryReference(source: source, sourceRef: ref, runId: run)))
    }

    public func downloadSavedFile(id: String, to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        try await saveFileTransfer(route: "/api/saved/\(id)/file", query: [], to: destination, limit: limit)
    }

    /// Rebuild the address on the paired daemon, never send a credential to a URL named by a chat or a file.
    public func downloadGalleryFile(_ url: String, to destination: URL, limit: Int) async throws(MediaSaveFailure) {
        guard let parts = galleryDownloadAddress(url) else {
            throw .request(.undecodable(path: "/api/threads/gallery", detail: "invalid gallery file address"))
        }
        try await saveFileTransfer(route: parts.path, query: parts.queryItems ?? [], to: destination, limit: limit)
    }

    /// The gallery file that is downloaded from `url` as the PDF it prints as (`printedFile`, item 4271).
    public func printedGalleryFile(_ url: String) async throws(DaemonRequestError) -> Data {
        guard let query = printedAddress(ofDownload: url) else {
            throw .undecodable(path: "/api/threads/gallery", detail: "invalid gallery file address")
        }
        return try await printedPages(query)
    }
}

/// What names the file of the download address `value` to the route that prints it; `nil` for any other address.
func printedAddress(ofDownload value: String) -> [URLQueryItem]? {
    guard let parts = galleryDownloadAddress(value), parts.path == "/api/files/download" else { return nil }
    return parts.queryItems
}

func galleryDownloadAddress(_ value: String) -> URLComponents? {
    guard let parts = URLComponents(string: value), parts.scheme == nil, parts.host == nil, parts.fragment == nil,
        parts.path.hasPrefix("/api/"), !parts.path.split(separator: "/").contains(where: { $0 == "." || $0 == ".." })
    else { return nil }
    return parts
}
