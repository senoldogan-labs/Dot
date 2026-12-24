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

    private func page(_ ids: [String], before: String?) throws -> LibraryPage {
        let items: [[String: Any]] = ids.map { id in
            [
                "id": id, "kind": "file", "name": "\(id).txt", "size": 4, "at": 1, "run_id": "run_a",
                "message_id": "r:run_a", "source": "path", "source_ref": id, "thumbnail_url": NSNull(),
                "download_url": "/api/files/download", "thread_id": "thr", "shelf": "files", "missing": false, "pinned": false,
            ]
        }
        var data: [String: Any] = ["items": items]
        data["next_before"] = before
        return try JSONDecoder().decode(LibraryPage.self, from: JSONSerialization.data(withJSONObject: data))
    }
}
