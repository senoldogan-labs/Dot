import XCTest

@testable import DotEngine

/// A Claude Code session renewal has no row in the chat (the owner's ask of 2026-12-08, after issue 1864): it is Dot's own
/// housekeeping, a long session replaced by a fresh one mid-run, and means nothing to the owner. The daemon still writes
/// the `claude_code_session_renewed` event, with `at_step` or without one, so a failure can be diagnosed from the run's
/// details; the chat draws nothing for it, as the web's `timeline.js` does.
final class SessionRenewalTests: XCTestCase {
    private func chat(_ events: [EventRecord], status: String = "running") -> ChatProjection {
        let run: RunRecord = RunRecord(
            id: "run_a", threadId: "thr_1", goal: "Ship the release", mode: "task", model: "claude_code:opus", status: status,
            createdAt: 1, finishedAt: nil, result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil,
            outputTokens: nil, approvals: nil, followsReaction: nil)
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [])
        for event in events {
            chat.runs[event.runId] = (chat.runs[event.runId] ?? RunTimeline()).adding(event) ?? chat.runs[event.runId]
        }
        chat.freshness = .live
        return chat
    }

    /// A `claude_code_session_renewed` event as `renew.py` writes one, with `at_step` only when the test gives it.
    private func renewal(_ id: Int, at_step: JSONValue? = nil, at ts: Double = 2) -> EventRecord {
        var data: [String: JSONValue] = ["tokens": .int(251_000), "note": .string("written"), "renew_tokens": .int(150_000)]
        if let at_step { data["at_step"] = at_step }
        return EventRecord(id: id, runId: "run_a", ts: ts, kind: "claude_code_session_renewed", data: data)
    }

    func testARenewalWithNoStepIsNoRowEither() {
        // A renewal as a run starts writes `at_step: null` (`renew.py`); an event of before `at_step` has no key.
        let items: [TranscriptItem] = transcript(
            of: chat([renewal(2, at_step: .null), renewal(3, at: 3)]), pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(items.map(\.id), ["u:run_a"])
    }

    func testNoWayOfShowingTheWorkDrawsIt() {
        let renewed: ChatProjection = chat([renewal(2, at_step: .int(7))])
        for mode in [ToolCallMode.showAll, .hideSuccessful, .hideAll, .zen] {
            let items: [TranscriptItem] = transcript(of: renewed, pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertEqual(items.map(\.id), ["u:run_a"], "\(mode)")
        }
    }
}
