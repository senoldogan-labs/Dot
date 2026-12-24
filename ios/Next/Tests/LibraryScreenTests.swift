import DotEngine
import XCTest

@testable import DotNext

final class LibraryScreenTests: XCTestCase {
    func testDateGroupsKeepNewestDayFirstAndEachItemOnce() throws {
        let items = try [
            item("a", at: 1_800_000_000),
            item("b", at: 1_800_000_100),
            item("c", at: 1_799_000_000),
        ]
        let groups = libraryDateGroups(items, locale: Locale(identifier: "en_US"))
        XCTAssertEqual(groups.flatMap(\.1).map(\.id), ["a", "b", "c"])
        XCTAssertEqual(groups.count, 2)
    }

    func testMissingAndUnavailableRowsUseDifferentWords() throws {
        let missing = try item("gone", at: 1, missing: true, unavailable: false)
        let blocked = try item("locked", at: 1, missing: false, unavailable: true)
        XCTAssertEqual(libraryRowMeta(missing), String(localized: "This file is no longer available.", comment: "Library: a file the Mac proved is gone"))
        XCTAssertEqual(libraryRowMeta(blocked), String(localized: "This file could not be read just now.", comment: "Library: a file the Mac could not read, without proving it gone"))
        XCTAssertNotEqual(libraryRowMeta(missing), libraryRowMeta(blocked))
    }

    func testSortChoicesAreNewestOldestAndName() {
        XCTAssertEqual(LibrarySort.allCases.map(\.rawValue), ["newest", "oldest", "name"])
    }

    func testOpeningARowKeepsTheOriginChatAndCanonicalItem() throws {
        let row = try item("run_a.cccccccccccccccccccccccc", at: 1, missing: false, unavailable: false, thread: "thr_origin")
        let origin = libraryOrigin(row)
        XCTAssertEqual(origin.threadId, "thr_origin")
        XCTAssertEqual(origin.itemId, row.id)
        XCTAssertEqual(origin.galleryItem.id, row.id)
        XCTAssertEqual(origin.galleryItem.runId, row.runId)
    }

    private func item(
        _ id: String, at: Double, missing: Bool = false, unavailable: Bool = false, thread: String = "thr"
    ) throws -> OwnerLibraryItem {
        let json = """
            {"id":"\(id)","kind":"file","name":"\(id).txt","size":4,"at":\(at),"run_id":"run_a","message_id":"r:run_a","source":"path","source_ref":"\(id)","thumbnail_url":null,"download_url":"/x","thread_id":"\(thread)","shelf":"files","missing":\(missing),"unavailable":\(unavailable),"saved":false,"saved_id":null,"pinned":false}
            """
        return try JSONDecoder().decode(OwnerLibraryItem.self, from: Data(json.utf8))
    }
}
