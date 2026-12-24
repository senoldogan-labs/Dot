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

    private func item(_ id: String, at: Double) throws -> OwnerLibraryItem {
        let json = """
            {"id":"\(id)","kind":"file","name":"\(id).txt","size":4,"at":\(at),"run_id":"run_a","message_id":"r:run_a","source":"path","source_ref":"\(id)","thumbnail_url":null,"download_url":"/x","thread_id":"thr","shelf":"files","missing":false,"pinned":false}
            """
        return try JSONDecoder().decode(OwnerLibraryItem.self, from: Data(json.utf8))
    }
}
