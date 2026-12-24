import XCTest

@testable import DotEngine

/// Item 4117: with streaming off, a run's partial words stay out of the transcript; a whole assistant message stands.
final class QuietWritingTests: XCTestCase {
    private func event(_ id: Int, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: "run_a", ts: Double(id), kind: kind, data: data)
    }

    private func run(_ status: String) -> RunRecord {
        RunRecord(
            id: "run_a", threadId: "thr_1", goal: "goal", mode: "task", model: "m", status: status, createdAt: 1, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func chat(_ events: [EventRecord], writing: String?) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run("running")], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [])
        for event in events {
            chat.runs[event.runId] = (chat.runs[event.runId] ?? RunTimeline()).adding(event) ?? chat.runs[event.runId]
        }
        if let writing { chat.writing["run_a"] = writing }
        chat.freshness = .live
        return chat
    }

    func testPartialWordsStayOutUntilTheyAreWholeWhenStreamingIsOff() {
        let started: EventRecord = event(1, "run_started", [:])
        let writing: ChatProjection = chat([started], writing: "Looking at the calendar")
        let streamed: [TranscriptItem] = transcript(of: writing, pending: [], mode: .hideAll, streaming: true, context: .none)
        XCTAssertTrue(
            streamed.contains { if case .answer(_, let text, true, _) = $0 { text == "Looking at the calendar" } else { false } },
            "streaming on draws the partial words")
        let quiet: [TranscriptItem] = transcript(of: writing, pending: [], mode: .hideAll, streaming: false, context: .none)
        XCTAssertFalse(
            quiet.contains { if case .answer(_, let text, _, _) = $0 { text.contains("Looking at the calendar") } else { false } },
            "streaming off keeps partial words out")

        let whole: ChatProjection = chat(
            [started, event(2, "assistant", ["text": .string("Tuesday afternoon is free."), "step": .int(1)])], writing: nil)
        let told: [TranscriptItem] = transcript(of: whole, pending: [], mode: .hideAll, streaming: false, context: .none)
        XCTAssertTrue(
            told.contains { if case .answer(_, let text, false, _) = $0 { text == "Tuesday afternoon is free." } else { false } },
            "a whole message stands")
    }
}
