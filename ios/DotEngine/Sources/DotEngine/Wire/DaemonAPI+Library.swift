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
    public let unavailable: Bool
    public let saved: Bool
    public let savedId: String?
    public let pinned: Bool

    enum CodingKeys: String, CodingKey {
        case id, kind, name, size, at, source, shelf, missing, unavailable, saved, pinned
        case runId = "run_id"
        case messageId = "message_id"
        case sourceRef = "source_ref"
        case thumbnailURL = "thumbnail_url"
        case downloadURL = "download_url"
        case threadId = "thread_id"
        case savedId = "saved_id"
    }

    /// The same gallery item Chat and Gallery already open, by this row's canonical id.
    public var galleryItem: GalleryItem {
        GalleryItem(
            id: id, kind: kind, name: name, size: size, at: at, runId: runId, messageId: messageId, source: source,
            sourceRef: sourceRef, thumbnailURL: thumbnailURL, downloadURL: downloadURL)
    }
}

/// Where a Library row came from: the origin chat and the canonical item in it.
public struct LibraryOrigin: Equatable, Sendable {
    public let threadId: String
    public let itemId: String
    public let galleryItem: GalleryItem
}

/// The origin chat and item a Library row opens. Pure.
public func libraryOrigin(_ item: OwnerLibraryItem) -> LibraryOrigin {
    LibraryOrigin(threadId: item.threadId, itemId: item.id, galleryItem: item.galleryItem)
}

public struct LibraryPage: Decodable, Sendable {
    public let items: [OwnerLibraryItem]
    public let nextBefore: String?

    enum CodingKeys: String, CodingKey {
        case items
        case nextBefore = "next_before"
    }
}

/// Keeps the daemon's order and drops a repeated id or cursor.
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

/// Only the newest Library search, filter, sort or page may land.
public struct LibraryLoad: Sendable {
    public private(set) var listing = LibraryListing()
    private var asked: Int = 0

    public init() {}

    public mutating func begin(shelf: String, query: String, sort: String) -> Int {
        asked += 1
        _ = (shelf, query, sort)
        return asked
    }

    public func accepts(_ read: Int) -> Bool { read == asked }

    public mutating func apply(_ read: Int, page: LibraryPage, refresh: Bool) {
        guard accepts(read) else { return }
        if refresh { listing = LibraryListing() }
        listing.append(page)
    }
}

extension DaemonAPI {
    public func library(shelf: String, query: String, before: String?, sort: String) async throws(DaemonRequestError)
        -> LibraryPage
    {
        var items: [URLQueryItem] = [
            URLQueryItem(name: "shelf", value: shelf), URLQueryItem(name: "sort", value: sort),
        ]
        if !query.isEmpty { items.append(URLQueryItem(name: "q", value: query)) }
        if let before { items.append(URLQueryItem(name: "before", value: before)) }
        return try await get("/api/library", query: items)
    }
}
