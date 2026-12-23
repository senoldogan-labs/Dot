import XCTest

@testable import DotEngine

/// Item 2633: a transcript built with a memo is the transcript built without one, and a change in one run builds that
/// run again, not the others (the Engineering team's chat built 20 runs' 5,000 events on every streamed word).
final class TranscriptMemoTests: XCTestCase {
    private func event(_ id: Int, _ run: String, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: run, ts: Double(id), kind: kind, data: data)
    }

    private func run(_ id: String, status: String, at: Double) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal of \(id)", mode: "task", model: "m", status: status, createdAt: at, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func helper(_ id: String, parent: String) -> HelperView {
        HelperView(
            runId: id, parentRunId: parent, threadId: "thr_h", agentId: "agt_1", title: "Measure the encoder", status: "running", startedAt: 5,
            finishedAt: nil, provider: "claude_code", model: "sonnet", effort: "low", step: nil, blocking: true, stop: "/api/runs/\(id)/cancel")
    }

    /// One run's steps: a thought with words, a command that worked and one that failed, and its end when `ended`.
    private func steps(_ run: String, from id: Int, ended: Bool) -> [EventRecord] {
        var events: [EventRecord] = [
            event(id, run, "assistant", ["text": .string("Reading \(run)"), "thinking": .string("Which file?"), "step": .int(1)]),
            event(id + 1, run, "tool_call", ["call_id": .string("\(run)a"), "tool": .string("shell"), "args": .object(["command": .string("swift test")])]),
            event(id + 2, run, "tool_result", ["call_id": .string("\(run)a"), "ok": .bool(true), "text": .string("ok")]),
            event(id + 3, run, "tool_call", ["call_id": .string("\(run)b"), "tool": .string("read_file"), "args": .object(["path": .string("/tmp/x")])]),
            event(id + 4, run, "tool_result", ["call_id": .string("\(run)b"), "ok": .bool(false), "text": .string("no such file")]),
        ]
        if ended { events.append(event(id + 5, run, "run_finished", ["status": .string("done"), "result": .string("Done with \(run)")])) }
        return events
    }

    private func chat(_ events: [EventRecord]) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run("run_a", status: "done", at: 1), run("run_b", status: "done", at: 2), run("run_c", status: "running", at: 3)],
            older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [helper("run_h", parent: "run_b")],
            background: [], reactions: [], drafts: [])
        for event in events {
            chat.runs[event.runId] = (chat.runs[event.runId] ?? RunTimeline()).adding(event) ?? chat.runs[event.runId]
        }
        chat.freshness = .live
        return chat
    }

    private var held: [EventRecord] {
        steps("run_a", from: 10, ended: true) + steps("run_b", from: 20, ended: true) + steps("run_c", from: 30, ended: false)
            + [event(40, "run_h", "tool_call", ["call_id": .string("h1"), "tool": .string("shell"), "args": .object(["command": .string("ls")])])]
    }

    private func same(_ chat: ChatProjection, memo: TranscriptMemo, _ message: String) {
        for mode in ToolCallMode.allCases {
            XCTAssertEqual(
                transcript(of: chat, pending: [], mode: mode, streaming: true, context: .none, memo: memo),
                transcript(of: chat, pending: [], mode: mode, streaming: true, context: .none), "\(message): \(mode)")
        }
        XCTAssertEqual(
            conversation(of: chat, pending: [], streaming: true, context: .none, memo: memo),
            conversation(of: chat, pending: [], streaming: true, context: .none), "\(message): the conversation")
    }

    func testAMemoGivesTheSameTranscriptAndBuildsAgainOnlyTheRunThatChanged() throws {
        let memo: TranscriptMemo = TranscriptMemo()
        let first: ChatProjection = chat(held)
        same(first, memo: memo, "first build")
        let a: MemoRun = try XCTUnwrap(memo.runs["run_a"])
        let b: MemoRun = try XCTUnwrap(memo.runs["run_b"])
        let c: MemoRun = try XCTUnwrap(memo.runs["run_c"])

        // The working run streams words and calls a tool: it alone is built again.
        let streamed: ChatProjection = chat(held + [event(41, "run_c", "tool_call", ["call_id": .string("c9"), "tool": .string("shell"), "args": .object([:])])])
            .writing("Almost there", run: "run_c")
        same(streamed, memo: memo, "after a call and words of the working run")
        XCTAssertTrue(memo.runs["run_a"] === a, "a finished run is taken from the memo")
        XCTAssertTrue(memo.runs["run_b"] === b, "a finished run is taken from the memo")
        XCTAssertFalse(memo.runs["run_c"] === c, "the run that changed is built again")

        // Words, thinking and printed text come many times a second: none reads the run's events again (item 3644).
        let stored: StoredRows = try XCTUnwrap(memo.runs["run_c"]).stored
        same(streamed.writing("Almost there now", run: "run_c"), memo: memo, "after more words")
        same(streamed.printing("ok 1", call: "c9", run: "run_c"), memo: memo, "after a command printed")
        XCTAssertTrue(try XCTUnwrap(memo.runs["run_c"]).stored === stored, "live text alone reads no stored event")
        same(chat(held + [event(41, "run_c", "tool_call", ["call_id": .string("c9"), "tool": .string("shell"), "args": .object([:])]),
            event(43, "run_c", "tool_result", ["call_id": .string("c9"), "ok": .bool(true), "text": .string("ok")])]), memo: memo, "after its result")
        XCTAssertFalse(try XCTUnwrap(memo.runs["run_c"]).stored === stored, "a stored event is read")

        // The helper of run_b ends: run_b's rows hold the pictures of the runs it delegated to, so run_b is built again,
        // and run_a is not.
        let ended: ChatProjection = chat(
            held + [event(42, "run_h", "run_finished", ["status": .string("done"), "result": .string("The encoder takes 120 ms.")])])
        same(ended, memo: memo, "after a helper's end")
        XCTAssertTrue(memo.runs["run_a"] === a)
        XCTAssertFalse(memo.runs["run_b"] === b, "a run whose helper ended is built again")
        XCTAssertFalse(
            transcript(of: ended, pending: [], mode: .showAll, streaming: true, context: .none, memo: memo).contains { $0.id == "as:run_h" },
            "the bot's answer is no row of the transcript (item 2677)")

        // A run the window no longer holds leaves the memo.
        var shorter: ChatProjection = ended
        shorter.view = ended.view.map { view in
            ThreadView(
                revision: 2, thread: view.thread, summary: nil, runs: Array(view.runs.dropFirst()), older: true, newest: nil, newestEvents: [],
                newestEventsCut: false, queue: view.queue, asks: [], helpers: view.helpers, background: [], reactions: [], drafts: [])
        }
        shorter.runs["run_a"] = nil
        same(shorter, memo: memo, "after the window moved")
        XCTAssertNil(memo.runs["run_a"])
    }

    func testAnEventIsFoundByItsIdAlsoWhenItCameLate() {
        var timeline: RunTimeline = RunTimeline()
        for id in [3, 5, 9, 4] { timeline = timeline.adding(event(id, "run_a", "assistant", ["step": .int(id)])) ?? timeline }
        XCTAssertEqual(timeline.events.map(\.id), [3, 4, 5, 9])
        XCTAssertEqual(timeline.event(id: 4)?.data["step"]?.int, 4, "a late event with a lower id")
        XCTAssertEqual(timeline.event(id: 9)?.id, 9)
        XCTAssertNil(timeline.event(id: 7))
        XCTAssertNil(timeline.skipping(7).event(id: 7), "an id skipped is held but has no event")
    }
}
