import Foundation
import XCTest

@testable import DotEngine

/// The helpers are no rows among the chat's messages (item 2677, the owner's shot of 2026-12-05: "Message from Research Desk",
/// "Message from Copy Editor" and "2 helpers · 2 done · 3m 54s" stood in the transcript). Those at work stand
/// under it (`HandOverTests`, item 4407), and the Helpers sheet lists them all; a work order's report, Dot's note to the
/// run, still stands.
final class HelpersOutOfTranscriptTests: XCTestCase {
    private func helper(_ run: String, agent: String?) -> HelperView {
        HelperView(
            runId: run, parentRunId: "run_lead", threadId: "thr_\(run)", agentId: agent, title: "Part", status: "done", startedAt: 1,
            finishedAt: 5, provider: "dot", model: "m", effort: nil, step: nil, blocking: true, stop: "/api/runs/\(run)/cancel")
    }

    private func ended(_ run: String, id: Int, at: Double, result: String) -> RunTimeline {
        RunTimeline().adding(EventRecord(id: id, runId: run, ts: at, kind: "run_finished", data: ["status": .string("done"), "result": .string(result)]))!
    }

    private var chat: ChatProjection {
        let lead: RunRecord = RunRecord(
            id: "run_lead", threadId: "thr_1", goal: "Write the launch post", mode: "task", model: "m", status: "done", createdAt: 1,
            finishedAt: 40, result: "Here is the post.", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil,
            approvals: nil, followsReaction: nil)
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Launch", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [lead], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [],
            helpers: [helper("run_research", agent: "agt_research"), helper("run_copy", agent: "agt_copy")], background: [], reactions: [],
            drafts: [], shownEvents: nil)
        let report: [String: JSONValue] = [
            "text": .string("[Note from Dot: work order wo_1 ...]"), "files": .array([]), "vouches": .bool(false), "tainted": .bool(true),
            "reaction": .string("note"), "of_dot": .bool(true), "source": .string("work_report"), "order_id": .string("wo_1"),
            "order_title": .string("Market numbers"), "agent": .string("Research Desk"), "ended_as": .string("done"),
            "report": .string("Three sources agree."), "attempt_run_id": .string("run_research"),
        ]
        chat.runs = [
            "run_lead": RunTimeline().adding(EventRecord(id: 30, runId: "run_lead", ts: 30, kind: "steer", data: report))!.adding(
                EventRecord(id: 40, runId: "run_lead", ts: 40, kind: "run_finished", data: ["status": .string("done"), "result": .string("Here is the post.")]))!,
            "run_research": ended("run_research", id: 20, at: 20, result: "Three sources agree."),
            "run_copy": ended("run_copy", id: 21, at: 21, result: "Tightened the intro."),
        ]
        chat.freshness = .live
        return chat
    }

    func testNoBotsMessageAndNoHelpersRowInAnyWayOfShowingTheWork() {
        let shown: [[TranscriptItem]] =
            ToolCallMode.allCases.map { transcript(of: chat, pending: [], mode: $0, streaming: true, context: .none) }
            + [conversation(of: chat, pending: [], streaming: true, context: .none)]
        for items in shown {
            XCTAssertEqual(items.map(\.id), ["u:run_lead", "n:30", "r:run_lead"], "the owner's words, the work order's report and the answer")
            XCTAssertTrue(items.contains { if case .workReport = $0 { true } else { false } }, "the work order's report stands")
        }
    }
}
