import XCTest

@testable import DotEngine

/// What the ticks beside the owner's messages say (item 3801).
final class MessageTicksTests: XCTestCase {
    private func run(_ id: String, status: String) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "Book it", mode: "task", model: "m", status: status, createdAt: 100, finishedAt: nil,
            result: "", parentRunId: nil, source: "phone", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func chat(status: String) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "phone", createdAt: 100, updatedAt: 100, agentId: nil),
            summary: nil, runs: [run("run_a", status: status)], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [])
        return chat
    }

    func testAMessageOnThePhoneWaitsAndOneOnTheMacIsTaken() {
        let chat: ChatProjection = chat(status: "running")
        for waiting in [Delivery.offline, .sending] {
            XCTAssertEqual(messageTicks(of: "p:k", delivery: waiting, in: chat), .waiting)
        }
        for taken in [Delivery.delivered, .queued(position: 1), .held(position: 2)] {
            XCTAssertEqual(messageTicks(of: "p:k", delivery: taken, in: chat), .taken)
        }
        XCTAssertNil(messageTicks(of: "p:k", delivery: .rejected(.unreadable), in: chat), "a message that was not sent has no ticks")
    }

    func testAMessageSentIntoARunIsSeenOnlyOnceTheRunSaidSo() {
        let chat: ChatProjection = chat(status: "done")
        XCTAssertEqual(messageTicks(of: "p:k", delivery: .sentToRun, in: chat), .handed)
        XCTAssertEqual(messageTicks(of: "s:9", delivery: .readsAfterStep, in: chat), .handed)
        XCTAssertEqual(messageTicks(of: "s:9", delivery: nil, in: chat), .handed, "the run ended and never said it read it")
        XCTAssertEqual(messageTicks(of: "s:9", delivery: .seen, in: chat), .seen)
    }

    func testTheMessageARunBeganWithIsSeenOnceTheRunStarted() {
        XCTAssertEqual(messageTicks(of: "u:run_a", delivery: nil, in: chat(status: "queued")), .taken)
        for status in ["running", "blocked", "ending", "done", "failed"] {
            XCTAssertEqual(messageTicks(of: "u:run_a", delivery: nil, in: chat(status: status)), .seen, status)
        }
        var stopped: ChatProjection = chat(status: "cancelled")
        XCTAssertEqual(messageTicks(of: "u:run_a", delivery: nil, in: stopped), .taken, "it may have been stopped before it began")
        stopped.runs["run_a"] = RunTimeline().adding(EventRecord(id: 2, runId: "run_a", ts: 101, kind: "run_started", data: [:]))
        XCTAssertEqual(messageTicks(of: "u:run_a", delivery: nil, in: stopped), .seen)
        XCTAssertNil(messageTicks(of: "a:4", delivery: nil, in: stopped), "Dot's words have no ticks")
    }
}
