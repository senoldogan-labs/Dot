import Foundation
import XCTest

@testable import DotEngine

final class StreamAdmissionTests: XCTestCase {
    private func event(_ id: Int, _ run: String, _ kind: String, step: Int?) -> EventRecord {
        EventRecord(id: id, runId: run, ts: Double(id), kind: kind, data: step.map { ["step": .int($0)] } ?? [:])
    }

    private func delta(_ run: String, _ kind: String, step: Int?) -> EventRecord {
        var data: [String: JSONValue] = ["kind": .string(kind), "text": .string("x")]
        if let step { data["step"] = .int(step) }
        return EventRecord(id: 0, runId: run, ts: 1, kind: "delta", data: data)
    }

    /// The original decision, intentionally independent of the stored summary.
    private func scanning(_ events: [EventRecord], step: Int?) -> Bool {
        !events.contains { $0.kind == "run_finished" }
            && !events.contains { event in
                guard event.kind == "assistant", let step else { return false }
                return (event.data["step"]?.int ?? -1) >= step
            }
    }

    func testOpenStepReadsOneRunSummaryPerDeltaWithFiveThousandStoredEvents() {
        var chat = ChatProjection(threadId: "thread")
        for id in 1...5000 {
            let run = id <= 1000 ? "active" : "older-\(id % 19)"
            let kind = id.isMultiple(of: 61) ? "assistant" : "tool_result"
            let record = event(id, run, kind, step: kind == "assistant" ? 3 : nil)
            let held = chat.runs[run] ?? RunTimeline()
            chat.runs[run] = held.adding(record)
        }
        XCTAssertEqual(chat.runs.count, 20)
        XCTAssertEqual(chat.runs["active"]?.events.count, 1000)
        let history = chat.runs["active"]?.events ?? []
        var lookups = 0
        for i in 0..<128 {
            let step = i.isMultiple(of: 4) ? 3 : 4
            let frame = delta("active", i.isMultiple(of: 2) ? "text" : "thinking", step: step)
            let allowed = ChatReducer.isOpen(frame) { run in
                lookups += 1
                return chat.runs[run]?.replyBounds
            }
            XCTAssertEqual(allowed, scanning(history, step: step))
            chat = ChatReducer.frame(chat, .delta(frame), connection: chat.marks.connection).0
        }
        XCTAssertEqual(lookups, 128, "one bounded lookup for each decision, not a walk through the run")
        XCTAssertEqual(chat.writing["active"], String(repeating: "x", count: 32))
        XCTAssertEqual(chat.thinking["active"]?.text, String(repeating: "x", count: 64))
        chat = ChatReducer.frame(chat, .delta(delta("active", "reset", step: 3)), connection: chat.marks.connection).0
        XCTAssertNil(chat.writing["active"], "reset is allowed even for a stored step")
        XCTAssertNil(chat.thinking["active"])
    }

    func testLateDuplicateSkippedAndCachedEventsKeepTheOriginalDecision() throws {
        struct OldTimeline: Codable { let events: [EventRecord]; let ids: Set<Int> }
        let ordered = [event(80, "a", "assistant", step: 2), event(40, "a", "assistant", step: 7),
            event(60, "a", "assistant", step: nil)]
        var held = RunTimeline().skipping(30)
        for record in ordered { held = try XCTUnwrap(held.adding(record)) }
        XCTAssertNil(held.adding(event(80, "a", "run_finished", step: nil)))
        XCTAssertNil(held.adding(event(30, "a", "run_finished", step: nil)))
        let oldBytes = try JSONEncoder().encode(OldTimeline(events: held.events, ids: held.ids))
        let restored = try JSONDecoder().decode(RunTimeline.self, from: oldBytes)
        XCTAssertEqual(held, restored)
        let bytes = try JSONEncoder().encode(restored)
        let object = try JSONDecoder().decode([String: JSONValue].self, from: bytes)
        XCTAssertEqual(Set(object.keys), ["events", "ids"], "the derived bounds do not change the cache format")
        let finished = try XCTUnwrap(restored.adding(event(10, "a", "run_finished", step: nil)))
        let lone = try XCTUnwrap(RunTimeline().adding(event(1, "a", "assistant", step: nil)))
        let steps: [Int?] = [nil, -2, -1, 0, 2, 6, 7, 8]
        for timeline in [RunTimeline(), lone, held, restored, finished] {
            for step in steps {
                XCTAssertEqual(ChatReducer.isOpen(delta("a", "text", step: step)) { _ in timeline.replyBounds },
                    scanning(timeline.events, step: step), "step \(String(describing: step))")
            }
        }
    }

    func testRewindingTheViewDropsTheRemovedRunsBounds() throws {
        let keeper = RunRecord(id: "keep", threadId: "thread", goal: "", mode: "", model: "", status: "done",
            createdAt: 1, finishedAt: nil, result: "", parentRunId: nil, source: "", effort: nil,
            inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        let view = ThreadView(revision: 1,
            thread: ThreadRecord(id: "thread", title: "", source: "", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [keeper], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [],
            helpers: [], background: [], reactions: [], drafts: [])
        var chat = ChatProjection(threadId: "thread")
        chat.runs["removed"] = try XCTUnwrap(RunTimeline().adding(event(30, "removed", "run_finished", step: nil)))
        let words = delta("removed", "text", step: 1)
        chat = ChatReducer.frame(chat, .delta(words), connection: chat.marks.connection).0
        XCTAssertNil(chat.writing["removed"])
        chat = ChatReducer.viewLoaded(chat, view: view, connection: chat.marks.connection).0
        XCTAssertNil(chat.runs["removed"])
        chat = ChatReducer.frame(chat, .delta(words), connection: chat.marks.connection).0
        XCTAssertEqual(chat.writing["removed"], "x", "a removed run leaves no stale bounds behind")
    }
}
