import DotEngine
import XCTest

@testable import DotNext

final class QueuedSteerTests: XCTestCase {
    func testSteerRequiresAnOwnRunAtWorkAndALiveConnection() throws {
        let working: ChatProjection = try picture()
        XCTAssertTrue(canSteerFromQueue(working, online: true, transport: .up))
        XCTAssertTrue(canSteerFromQueue(try picture(status: "blocked"), online: true, transport: .up))
        for status in ["queued", "ending", "done", "cancelled"] {
            XCTAssertFalse(canSteerFromQueue(try picture(status: status), online: true, transport: .up), status)
        }
        XCTAssertFalse(canSteerFromQueue(try picture(active: false), online: true, transport: .up), "a foreign run cannot take a steer")
        XCTAssertFalse(canSteerFromQueue(try picture(runThread: "other"), online: true, transport: .up))
        XCTAssertFalse(canSteerFromQueue(try picture(ended: true), online: true, transport: .up), "an end on the stream wins over the stale detail")
        XCTAssertFalse(canSteerFromQueue(nil, online: true, transport: .up))
        XCTAssertFalse(canSteerFromQueue(working, online: false, transport: .up))
        XCTAssertFalse(canSteerFromQueue(working, online: true, transport: .reconnecting(attempt: 1)))
        XCTAssertFalse(canSteerFromQueue(try picture(freshness: .cached), online: true, transport: .up))
    }

    func testARefusalAndAMissingAnswerSayDifferentThings() {
        let path: String = "/api/queue/fixture/steer"
        let ended: String = #"{"message":"no run works on the chat to steer"}"#
        let starting: String = "the message is starting as its chat's next run"
        XCTAssertEqual(queuedSteerFailureWords(.status(path: path, code: 409, body: ended)), failureWords(.runEnded(detail: "")))
        XCTAssertEqual(
            queuedSteerFailureWords(.status(path: path, code: 409, body: #"{"message":"\#(starting)"}"#)),
            failureWords(.refused(code: 409, detail: starting)))
        XCTAssertEqual(queuedSteerFailureWords(.transport(path: path, underlying: URLError(.timedOut))), failureWords(.deliveryUnconfirmed))
        XCTAssertEqual(queuedSteerFailureWords(.undecodable(path: path, detail: "")), failureWords(.deliveryUnconfirmed))
    }

    private func picture(
        status: String = "running", active: Bool = true, runThread: String = "thread", ended: Bool = false, freshness: Freshness = .live
    ) throws -> ChatProjection {
        let run: String = """
            {"id":"run","thread_id":"\(runThread)","goal":"Test","mode":"task","model":"m","status":"\(status)","created_at":1,"result":"","source":"phone"}
            """
        let json: String = """
            {"revision":1,"thread":{"id":"thread","title":"Test","source":"phone","created_at":1,"updated_at":1},
             "runs":[\(run)],"older":false,"newest":{"run":\(run),"title":"Test","active":\(active),"held":false},
             "queue":{"held":false,"messages":[]},"newest_events":[],"newest_events_cut":false,
             "asks":[],"helpers":[],"background":[],"reactions":[],"drafts":[]}
            """
        let view: ThreadView = try JSONDecoder().decode(ThreadView.self, from: Data(json.utf8))
        let events: [EventRecord] = ended ? [EventRecord(id: 1, runId: "run", ts: 2, kind: "run_finished", data: [:])] : []
        return ChatProjection.drawn(view: view, events: events, freshness: freshness)
    }
}
