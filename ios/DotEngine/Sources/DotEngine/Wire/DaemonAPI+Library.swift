import Foundation

/// The Library's filters. A row stands on one of the last three; `all` only asks.
public enum LibraryShelf: String, Decodable, CaseIterable, Sendable {
    case all, media, links, files
}

/// The Library's orders; a Mac that knows none of them lists the newest first.
public enum LibraryOrder: String, CaseIterable, Sendable {
    case newest, oldest, name
}

/// One Library row: a gallery item and the chat it came from. The Mac sends the two as one flat object.
public struct OwnerLibraryItem: Decodable, Hashable, Identifiable, Sendable {
    public let item: GalleryItem
    public let threadId: String
    public let threadTitle: String
    public let shelf: LibraryShelf
    public let pinned: Bool
    public var id: String { item.id }

    enum CodingKeys: String, CodingKey {
        case shelf, pinned
        case threadId = "thread_id"
        case threadTitle = "thread_title"
    }

    public init(from decoder: any Decoder) throws {
        item = try GalleryItem(from: decoder)
        let values: KeyedDecodingContainer<CodingKeys> = try decoder.container(keyedBy: CodingKeys.self)
        threadId = try values.decode(String.self, forKey: .threadId)
        threadTitle = try values.decode(String.self, forKey: .threadTitle)
        shelf = try values.decode(LibraryShelf.self, forKey: .shelf)
        pinned = try values.decode(Bool.self, forKey: .pinned)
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

/// Keeps the Mac's order and drops a repeated id or cursor.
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
    public func library(shelf: LibraryShelf, query: String, order: LibraryOrder, before: String?) async throws(DaemonRequestError)
        -> LibraryPage
    {
        var items: [URLQueryItem] = [URLQueryItem(name: "shelf", value: shelf.rawValue), URLQueryItem(name: "sort", value: order.rawValue)]
        if !query.isEmpty { items.append(URLQueryItem(name: "q", value: query)) }
        if let before { items.append(URLQueryItem(name: "before", value: before)) }
        return try await get("/api/library", query: items)
    }
}
