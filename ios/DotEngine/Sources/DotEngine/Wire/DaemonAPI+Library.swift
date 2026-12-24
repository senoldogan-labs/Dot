import Foundation

/// One Library row: a gallery item of one chat, with the shelf the Library filters by.
public struct OwnerLibraryItem: Decodable, Hashable, Identifiable, Sendable {
    public let id: String
    public let kind: String
    public let name: String
    public let size: Int
    public let at: Double
    public let runId: String
    public let messageId: String
    public let source: GalleryItem.Source
    public let sourceRef: String
    public let thumbnailURL: String?
    public let downloadURL: String?
    public let threadId: String
    public let shelf: String
    public let missing: Bool
    public let pinned: Bool

    enum CodingKeys: String, CodingKey {
        case id, kind, name, size, at, source, shelf, missing, pinned
        case runId = "run_id"
        case messageId = "message_id"
        case sourceRef = "source_ref"
        case thumbnailURL = "thumbnail_url"
        case downloadURL = "download_url"
        case threadId = "thread_id"
    }
}

public struct LibraryPage: Decodable, Sendable {
    public let items: [OwnerLibraryItem]
    public let nextBefore: String?

    enum CodingKeys: String, CodingKey {
        case items
        case nextBefore = "next_before"
    }
}

/// Keeps newest-first order and drops a repeated id or cursor.
public struct LibraryListing: Sendable {
    public private(set) var items: [OwnerLibraryItem] = []
    public private(set) var nextBefore: String?
    private var seenCursors: Set<String> = []
    private var seenItems: Set<String> = []

    public init() {}

    public mutating func append(_ page: LibraryPage) {
        for item in page.items where seenItems.insert(item.id).inserted {
            items.append(item)
        }
        nextBefore = page.nextBefore.flatMap { seenCursors.insert($0).inserted ? $0 : nil }
    }
}

extension DaemonAPI {
    public func library(shelf: String, query: String, before: String?) async throws(DaemonRequestError) -> LibraryPage {
        var items: [URLQueryItem] = [URLQueryItem(name: "shelf", value: shelf)]
        if !query.isEmpty { items.append(URLQueryItem(name: "q", value: query)) }
        if let before { items.append(URLQueryItem(name: "before", value: before)) }
        return try await get("/api/library", query: items)
    }
}
