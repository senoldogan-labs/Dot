import XCTest

@testable import DotEngine

final class RepairTests: XCTestCase {
    func testReadsTheBookAndKeepsLookErrorsSeparate() async throws {
        let daemon = FakeDaemon(version: "0.2.0")
        let api = daemon.api()
        let book = try await api.repair()
        XCTAssertEqual(book.time, "off")
        XCTAssertEqual(book.leastSeen, 3)
        XCTAssertNil(book.lookedAt)
        XCTAssertEqual(book.problems.map(\.id), ["prb_open", "prb_settled"])
        XCTAssertEqual(book.problems.map(\.open), [true, false])
        let first = try XCTUnwrap(book.problems.first)
        XCTAssertEqual(first.kind, "daemon")
        XCTAssertEqual(first.title, "Dot paused")
        XCTAssertEqual(first.evidence, ["Synthetic log entry"])
        XCTAssertEqual(first.count, 3)
        XCTAssertEqual(first.firstAt, 1700000000.5)
        XCTAssertEqual(first.lastAt, 1700000001.5)
        XCTAssertEqual(first.note, "")
        let checked = try await api.lookAtProblems()
        XCTAssertEqual(checked.lookedAt, 1700000002.5)

        for (code, message) in [(409, "this daemon schedules nothing, so it makes no look at its record"),
                                (409, "the emergency stop is engaged: release it, then look again"),
                                (500, "the look at Dot's record failed: the daemon's log says why")] {
            daemon.failNext("POST", path: "/api/repair/look", status: code, body: #"{"message":"\#(message)","context":{}}"#)
            do throws(DaemonRequestError) {
                _ = try await api.lookAtProblems()
                XCTFail("An unsuccessful look is not a new problem book")
            } catch {
                XCTAssertEqual(error.statusCode, code)
                XCTAssertEqual(error.detail, message)
            }
        }
        XCTAssertEqual(daemon.count("POST", "/api/repair/look"), 4)
    }
}
