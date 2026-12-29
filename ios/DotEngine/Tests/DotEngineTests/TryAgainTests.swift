import XCTest

@testable import DotEngine

final class TryAgainTests: XCTestCase {
    private func refused(_ action: OutboxItem.Action) throws -> RefusedDoing {
        let item: OutboxItem = OutboxItem(id: "k", action: action, createdAt: 0)
        return try XCTUnwrap(RefusedDoing(item, failure: .refused(code: 500, detail: "no")))
    }

    func testARefusedStopOfTheRunCanBeAskedAgain() throws {
        let stop: RefusedDoing = try refused(.stop(run: "r1", thread: "thr_1"))
        XCTAssertEqual(stopsRefused(of: ["r1", "r2"], by: [stop]), ["r1"])
        let helper: RefusedDoing = try refused(.stopHelper(path: "/api/runs/r2/cancel", run: "r2", thread: "thr_1"))
        XCTAssertEqual(stopsRefused(of: ["r1", "r2"], by: [helper]), ["r2"])
    }

    func testARefusedStopOfAnotherRunOrAnotherDoingTakesNothingBack() throws {
        let others: [RefusedDoing] = [
            try refused(.stop(run: "r0", thread: "thr_1")), try refused(.resumeQueue(thread: "thr_1")),
        ]
        XCTAssertEqual(stopsRefused(of: ["r1"], by: others), [])
        // Nothing refused: the Stop waits for the connection and stays asked.
        XCTAssertEqual(stopsRefused(of: ["r1"], by: []), [])
    }

    func testARefusedStopOfTheWholeChatTakesBackEveryRun() throws {
        let stop: RefusedDoing = try refused(.stopChat(thread: "thr_1"))
        XCTAssertEqual(stopsRefused(of: ["r1", "r2"], by: [stop]), ["r1", "r2"])
    }

    private func chat(older: Bool) -> ChatProjection {
        let run: RunRecord = RunRecord(
            id: "r5", threadId: "thr_1", goal: "goal", mode: "task", model: "m", status: "done", createdAt: 5, finishedAt: 6,
            result: "answer", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil,
            followsReaction: nil)
        let view: ThreadView = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run], older: older, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil),
            asks: [], helpers: [], background: [], reactions: [], drafts: [])
        let empty: ChatProjection = ChatProjection(threadId: "thr_1")
        return ChatReducer.viewLoaded(empty, view: view, connection: empty.marks.connection).0
    }

    func testAnEarlierPageThatDidNotComeIsNotAMessageThatIsGone() {
        XCTAssertTrue(messageUnread(run: "r1", in: chat(older: true)))
        XCTAssertTrue(messageUnread(run: "r1", in: nil))
    }

    func testAChatReadToItsStartOrHoldingTheRunSaysNothingIsUnread() {
        XCTAssertFalse(messageUnread(run: "r1", in: chat(older: false)))
        XCTAssertFalse(messageUnread(run: "r5", in: chat(older: true)))
    }
}
