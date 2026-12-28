import XCTest

@testable import DotEngine
@testable import DotNext

/// The step of a call that handed work to a helper, as the chat draws it (item 4407).
final class HandOverRowTests: XCTestCase {
    /// A step that handed work over says who has it and how that stands, never Dot's note to the model, and a
    /// helper that stands under the chat is not drawn a second time as its step.
    func testAHandOversRowSaysItsHelpersStateAndStandsOnce() {
        func delegated(_ helper: String?, _ output: String) -> [TranscriptBlock] {
            let run: RunRecord = RunRecord(
                id: "run_a", threadId: "thr_1", goal: "Book the dentist", mode: "task", model: "m", status: "running", createdAt: 1, finishedAt: nil,
                result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
            let view: ThreadView = ThreadView(
                revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
                summary: nil, runs: [run], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
                queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [],
                helpers: helper.map { status in
                    [HelperView(
                        runId: "run_h", parentRunId: "run_a", threadId: "thr_h", agentId: nil, title: "Check the slots", status: status, startedAt: 2,
                        finishedAt: nil, provider: "p", model: "m", effort: nil, step: nil, blocking: false, stop: "")]
                } ?? [], background: [], reactions: [], drafts: [])
            let events: [EventRecord] = [
                EventRecord(id: 1, runId: "run_a", ts: 2, kind: "tool_call", data: [
                    "call_id": .string("c"), "tool": .string("delegate"), "args": .object(["goal": .string("Check the slots")])]),
                EventRecord(id: 2, runId: "run_a", ts: 3, kind: "tool_result", data: ["call_id": .string("c"), "ok": .bool(true), "text": .string(output)]),
            ]
            let chat: ChatProjection = ChatProjection.drawn(view: view, events: events, freshness: .live)
            return TranscriptBlock.of(transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none))
        }
        func step(_ blocks: [TranscriptBlock]) -> ToolEntry? {
            guard case .steps(let rows)? = blocks.last, case .tool(let entry)? = rows.first else { return nil }
            return entry
        }
        let note: String = "Delegated run run_h on claude_code:opus keeps working in the background.\nYou asked for no wait."
        let working: [TranscriptBlock] = delegated("running", note)
        XCTAssertEqual(step(working).map(toolLine), "Check the slots, " + HelperPhase.working.word)
        XCTAssertEqual(step(working).map(stepOutput), "")
        XCTAssertEqual(working.map { $0.standsUnderChat(["run_h"]) }, [false, true])
        XCTAssertEqual(working.map { $0.standsUnderChat([]) }, [false, false], "one of many has no row under the chat: its step says it works")
        let line: String? = step(delegated(nil, note)).map(toolLine)
        XCTAssertFalse(line?.contains(HelperPhase.done.word) ?? true, "the phone does not know how it ended: \(line ?? "")")
        let report: String = "Delegated run run_h on claude_code:opus ended as done after 3 steps.\nTuesday at **14:00** is free.\nSo is Friday."
        let done: ToolEntry? = step(delegated(nil, report))
        XCTAssertEqual(done.map(toolLine), ["Check the slots", HelperPhase.done.word, "Tuesday at 14:00 is free."].joined(separator: ", "))
        XCTAssertEqual(done.map(stepOutput), "Tuesday at **14:00** is free.\nSo is Friday.")
    }
}
