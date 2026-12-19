import XCTest

@testable import DotEngine

final class BackupsTests: XCTestCase {
    func testReadsEveryBackupStateWithoutGuessingMissingDatesOrCounts() async throws {
        let daemon = FakeDaemon(version: "1")
        let api = daemon.api()
        let path = "/api/system/backups"

        let empty = try await api.backups()
        XCTAssertEqual(empty.state, .noneYet)
        XCTAssertEqual(empty.kept, 0)
        XCTAssertNil(empty.lastMadeAt)
        XCTAssertTrue(empty.copies.isEmpty)
        XCTAssertNil(empty.problem)
        XCTAssertEqual(empty.recovery, "Restore on the Mac.")

        daemon.failNext("GET", path: path, status: 200, body: """
            {"state":"ok","last_made_at":100,"kept":12,"copies":[
              {"name":"later","made_at":101,"size":4294967296},{"name":"earlier","made_at":100,"size":1}
            ],"recovery":"Directions from this Mac.","problem":null}
            """)
        let available = try await api.backups()
        XCTAssertEqual(available.state, .ok)
        XCTAssertEqual(available.lastMadeAt, 100)
        XCTAssertEqual(available.kept, 12)
        XCTAssertEqual(available.copies.map(\.name), ["later", "earlier"])
        XCTAssertEqual(available.copies.first?.size, 4_294_967_296)
        XCTAssertEqual(available.copies.first?.madeAt, 101)
        XCTAssertEqual(available.recovery, "Directions from this Mac.")

        daemon.failNext("GET", path: path, status: 200, body: """
            {"state":"ok","last_made_at":null,"kept":1,"copies":[{"name":"ahead","made_at":102,"size":4}],"recovery":"On Mac.","problem":null}
            """)
        let ahead = try await api.backups()
        XCTAssertEqual(ahead.state, .ok)
        XCTAssertNil(ahead.lastMadeAt)
        XCTAssertEqual(ahead.kept, 1)

        daemon.failNext("GET", path: path, status: 200, body: """
            {"state":"unreadable","last_made_at":null,"kept":null,"copies":[],"recovery":"On Mac.","problem":"the backup folder cannot be read (PermissionError)"}
            """)
        let unreadable = try await api.backups()
        XCTAssertEqual(unreadable.state, .unreadable)
        XCTAssertNil(unreadable.lastMadeAt)
        XCTAssertNil(unreadable.kept)
        XCTAssertEqual(unreadable.problem, "the backup folder cannot be read (PermissionError)")
        XCTAssertEqual(unreadable.recovery, "On Mac.")
    }
}
