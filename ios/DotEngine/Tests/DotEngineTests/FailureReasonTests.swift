import Foundation
import XCTest

@testable import DotEngine

final class FailureReasonTests: XCTestCase {
    func testListChatAndActivityReadTheSameLineAndAcceptAnOlderMac() throws {
        let line = "Refused: [sample](example.test) · two  spaces."
        let fields: [Any?] = [line, NSNull(), nil]
        for field in fields {
            var run: [String: Any] = [
                "id": "r", "thread_id": "t", "goal": "Check", "status": "failed", "mode": "task",
                "model": "m", "created_at": 1, "source": "phone", "result": "other detail",
            ]
            var activity: [String: Any] = [
                "id": "r", "kind": "run", "section": "recent", "title": "Check", "detail": "", "status": "failed",
                "since": 1, "href": "#/runs/r", "run_id": "r",
            ]
            run["failure_reason"] = field
            activity["failure_reason"] = field
            let reason = field as? String
            let thread: [String: Any] = [
                "revision": 1, "thread": ["id": "t", "title": "Chat", "source": "phone", "created_at": 1, "updated_at": 1],
                "runs": [run], "older": false, "newest": ["run": run, "title": "Chat", "active": false, "held": false],
                "newest_events": [], "newest_events_cut": false, "queue": ["held": false, "messages": []],
                "asks": [], "helpers": [], "background": [], "reactions": [], "drafts": [],
            ]
            let decoder = JSONDecoder()
            let list = try decoder.decode([RunRecord].self, from: JSONSerialization.data(withJSONObject: [run]))
            let view = try decoder.decode(ThreadView.self, from: JSONSerialization.data(withJSONObject: thread))
            let row = try decoder.decode(ActivityRow.self, from: JSONSerialization.data(withJSONObject: activity))
            XCTAssertEqual(try XCTUnwrap(list.first).failureReason, reason)
            XCTAssertEqual(try XCTUnwrap(view.runs.first).failureReason, reason)
            XCTAssertEqual(try XCTUnwrap(view.newest).run.failureReason, reason)
            XCTAssertEqual(row.failureReason, reason)
        }
    }
}
