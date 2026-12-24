import DotEngine
import XCTest

@testable import DotNext

final class LibraryScreenTests: XCTestCase {
    private let calendar: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!
        return calendar
    }()

    func testDaysKeepTheNewestFirstAndEachItemOnce() throws {
        let items = try [
            row("a", at: 1_800_000_100, source: "path", kind: "file", shelf: "files"),
            row("b", at: 1_800_000_000, source: "path", kind: "file", shelf: "files"),
            row("c", at: 1_799_000_000, source: "path", kind: "file", shelf: "files"),
        ]
        let days = libraryDays(items, calendar: calendar)
        XCTAssertEqual(days.map { $0.items.map(\.id) }, [["a", "b"], ["c"]])
    }

    func testADayIsTodayYesterdayOrItsDateInTheAppsLanguage() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let english = Locale(identifier: "en_US")
        func title(_ daysAgo: Double) -> String {
            let day = calendar.startOfDay(for: now.addingTimeInterval(-daysAgo * 86_400))
            return libraryDayTitle(day, now: now, locale: english, calendar: calendar)
        }
        XCTAssertNotEqual(title(0), title(1))
        XCTAssertEqual(title(9), "Jan 6, 2027")
    }

    func testARowsKindComesFromWhereItCameFromAndItsShelf() throws {
        func kind(source: String, kind: String, shelf: String) throws -> LibraryKind {
            libraryKind(try row("a", at: 1, source: source, kind: kind, shelf: shelf))
        }
        XCTAssertEqual(try kind(source: "page", kind: "file", shelf: "links"), .page)
        XCTAssertEqual(try kind(source: "attachment", kind: "image", shelf: "media"), .picture)
        XCTAssertEqual(try kind(source: "attachment", kind: "video", shelf: "media"), .video)
        XCTAssertEqual(try kind(source: "attachment", kind: "file", shelf: "media"), .sound)
        XCTAssertEqual(try kind(source: "path", kind: "file", shelf: "files"), .file)
    }

    private func row(_ id: String, at: Double, source: String, kind: String, shelf: String) throws -> OwnerLibraryItem {
        let json = """
            {"id":"\(id)","kind":"\(kind)","name":"\(id).txt","size":4,"at":\(at),"run_id":"run_a","message_id":"r:run_a","source":"\(source)","source_ref":"\(id)","thumbnail_url":null,"download_url":"/x","thread_id":"thr","thread_title":"Harbour","shelf":"\(shelf)","pinned":false}
            """
        return try JSONDecoder().decode(OwnerLibraryItem.self, from: Data(json.utf8))
    }
}
