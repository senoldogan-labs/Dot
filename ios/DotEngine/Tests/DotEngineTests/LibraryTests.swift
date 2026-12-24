import Foundation
import XCTest

@testable import DotEngine

final class LibraryTests: XCTestCase {
    func testLibraryListingKeepsOrderAndDropsRepeatedIdsAndCursors() throws {
        var listing = LibraryListing()
        listing.append(try page(["one", "two"], before: "next"))
        listing.append(try page(["two", "three"], before: "next"))
        XCTAssertEqual(listing.items.map(\.id), ["one", "two", "three"])
        XCTAssertNil(listing.nextBefore)
    }

    func testADelayedSearchADoesNotOverwriteSearchB() throws {
        var load = LibraryLoad()
        let first = load.begin(shelf: "all", query: "alpha", sort: "newest")
        let second = load.begin(shelf: "all", query: "beta", sort: "newest")
        load.apply(second, page: try page(["beta"], before: nil), refresh: true)
        load.apply(first, page: try page(["alpha"], before: nil), refresh: true)
        XCTAssertEqual(load.listing.items.map(\.id), ["beta"], "search A finished after B and must not land")
    }

    func testADelayedOlderPageDoesNotOverwriteANewerRefresh() throws {
        var load = LibraryLoad()
        let first = load.begin(shelf: "all", query: "", sort: "newest")
        load.apply(first, page: try page(["one", "two"], before: "next"), refresh: true)
        let more = load.begin(shelf: "all", query: "", sort: "newest")
        let refresh = load.begin(shelf: "files", query: "", sort: "newest")
        load.apply(refresh, page: try page(["file"], before: nil), refresh: true)
        load.apply(more, page: try page(["two", "three"], before: nil), refresh: false)
        XCTAssertEqual(load.listing.items.map(\.id), ["file"], "an older page must not append after a newer filter")
    }

    func testSameNameRowsKeepDistinctCanonicalIdsAndSavedState() throws {
        let one = try item(id: "run_a.aaaaaaaaaaaaaaaaaaaaaaaa", name: "notes.txt", thread: "thr_one", saved: true, pinned: true)
        let two = try item(id: "run_a.bbbbbbbbbbbbbbbbbbbbbbbb", name: "notes.txt", thread: "thr_one", saved: false, pinned: false)
        XCTAssertEqual(one.name, two.name)
        XCTAssertNotEqual(one.id, two.id)
        XCTAssertTrue(one.saved && one.pinned)
        XCTAssertFalse(two.saved || two.pinned)
        XCTAssertEqual(libraryOrigin(one).threadId, "thr_one")
        XCTAssertEqual(libraryOrigin(one).itemId, one.id)
        XCTAssertEqual(libraryOrigin(two).threadId, "thr_one")
        XCTAssertEqual(libraryOrigin(two).itemId, two.id)
    }

    private func page(_ ids: [String], before: String?) throws -> LibraryPage {
        let items: [[String: Any]] = ids.map { id in
            [
                "id": id, "kind": "file", "name": "\(id).txt", "size": 4, "at": 1, "run_id": "run_a",
                "message_id": "r:run_a", "source": "path", "source_ref": id, "thumbnail_url": NSNull(),
                "download_url": "/api/files/download", "thread_id": "thr", "shelf": "files", "missing": false,
                "unavailable": false, "saved": false, "saved_id": NSNull(), "pinned": false,
            ]
        }
        var data: [String: Any] = ["items": items]
        data["next_before"] = before
        return try JSONDecoder().decode(LibraryPage.self, from: JSONSerialization.data(withJSONObject: data))
    }

    private func item(id: String, name: String, thread: String, saved: Bool, pinned: Bool) throws -> OwnerLibraryItem {
        let json: [String: Any] = [
            "id": id, "kind": "file", "name": name, "size": 4, "at": 1, "run_id": "run_a",
            "message_id": "r:run_a", "source": "path", "source_ref": id, "thumbnail_url": NSNull(),
            "download_url": "/api/files/download", "thread_id": thread, "shelf": "files",
            "missing": false, "unavailable": false, "saved": saved, "saved_id": saved ? "saved_1" : NSNull(),
            "pinned": pinned,
        ]
        return try JSONDecoder().decode(OwnerLibraryItem.self, from: JSONSerialization.data(withJSONObject: json))
    }
}
