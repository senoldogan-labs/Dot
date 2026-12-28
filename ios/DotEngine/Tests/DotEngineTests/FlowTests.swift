import XCTest

@testable import DotEngine

/// Developer mode's telling of a chat (item 4096): the run's one line, what it holds once the run ended, the stretches it
/// keeps whole and the compaction's line.
final class FlowTests: XCTestCase {
    private func event(_ id: Int, _ kind: String, _ data: [String: JSONValue], run: String = "run_a") -> EventRecord {
        EventRecord(id: id, runId: run, ts: Double(id), kind: kind, data: data)
    }

    private func run(_ id: String, status: String, at: Double) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal of \(id)", mode: "task", model: "m", status: status, createdAt: at, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func chat(_ runs: [RunRecord], _ events: [EventRecord]) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: runs, older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [])
        for event in events {
            chat.runs[event.runId] = (chat.runs[event.runId] ?? RunTimeline()).adding(event) ?? chat.runs[event.runId]
        }
        chat.freshness = .live
        return chat
    }

    private func call(_ id: Int, _ call: String, _ tool: String, run: String = "run_a") -> EventRecord {
        event(id, "tool_call", ["call_id": .string(call), "tool": .string(tool), "args": .object(["path": .string("/tmp/\(call)")])], run: run)
    }

    private func result(_ id: Int, _ call: String, ok: Bool, run: String = "run_a") -> EventRecord {
        event(id, "tool_result", ["call_id": .string(call), "ok": .bool(ok), "text": .string("out")], run: run)
    }

    private func words(_ id: Int, _ text: String, run: String = "run_a") -> EventRecord {
        event(id, "assistant", ["text": .string(text), "step": .int(id)], run: run)
    }

    private func flowed(_ chat: ChatProjection, _ mode: ToolCallMode) -> [TranscriptItem] {
        flow(of: chat, pending: [], mode: mode, streaming: true, context: .none, lines: .asShipped, memo: TranscriptMemo())
    }

    private func lines(_ items: [TranscriptItem]) -> [RunLine] {
        items.compactMap { if case .runLine(let line) = $0 { line } else { nil } }
    }

    func testARunAtWorkHasItsLineUnderTheOwnersMessageAndShowsItsSteps() {
        let working: ChatProjection = chat(
            [run("run_a", status: "running", at: 1)], [call(3, "r1", "read_file"), result(4, "r1", ok: true), call(5, "c1", "shell")])
        let items: [TranscriptItem] = flowed(working, .showAll)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "rl:run_a:0", "t:r1", "t:c1"])
        XCTAssertEqual(lines(items).first?.span, .working(since: 1))
        XCTAssertEqual(lines(items).first?.items, [], "nothing folds while the run works")
        XCTAssertEqual(flowed(working, .hideAll).map(\.id), ["u:run_a", "rl:run_a:0"], "Hide all draws no steps, only the line")
    }

    func testAnEndedRunHoldsItsStepsAndWordsAndKeepsTheRestUnderItsLine() {
        let done: ChatProjection = chat(
            [run("run_a", status: "done", at: 1)],
            [
                call(3, "r1", "read_file"), result(4, "r1", ok: false), words(5, "Looking further."),
                event(6, "model_switched", ["from": .string("a:1"), "to": .string("a:2")]), call(7, "c1", "shell"), result(8, "c1", ok: true),
                event(81, "run_finished", ["status": .string("done"), "result": .string("All done")]),
            ])
        let items: [TranscriptItem] = flowed(done, .showAll)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "rl:run_a:0", "ms:6", "r:run_a"])
        let line: RunLine? = lines(items).first
        XCTAssertEqual(line?.span, .worked(seconds: 80))
        XCTAssertEqual(line?.parts.map { $0.map(\.id) }, [["t:r1", "a:5"], ["t:c1"]], "the change of model ends a stretch")
        XCTAssertEqual(line?.startsOpen, false)
        XCTAssertEqual(flowed(done, .hideAll), items, "Hide all has no other place to open the steps from")
        let failures: RunLine? = lines(flowed(done, .hideSuccessful)).first
        XCTAssertEqual(failures?.items.map(\.id), ["t:r1", "a:5"])
        XCTAssertEqual(failures?.startsOpen, true, "Hide successful is picked for the step that failed")
    }

    func testAStoppedRunStaysOpenUntilTheNextRunStarts() {
        let events: [EventRecord] = [
            call(3, "c1", "shell"), result(4, "c1", ok: true), event(81, "run_finished", ["status": .string("cancelled")]),
        ]
        let alone: ChatProjection = chat([run("run_a", status: "cancelled", at: 1)], events)
        XCTAssertEqual(lines(flowed(alone, .showAll)).first?.span, .stopped(seconds: 80))
        XCTAssertEqual(lines(flowed(alone, .showAll)).first?.startsOpen, true)
        XCTAssertEqual(lines(flowed(alone, .hideAll)).first?.startsOpen, false)
        XCTAssertEqual(flowed(alone, .showAll).last, .stopped(id: "e:run_a", detail: ""), "the line says the stop, the end row only what is left to say")
        let shutDown: [EventRecord] = events.dropLast() + [
            event(81, "run_finished", ["status": .string("cancelled"), "end_reason": .string("daemon_shutdown")]),
        ]
        let cutOff: [TranscriptItem] = flowed(chat([run("run_a", status: "cancelled", at: 1)], shutDown), .showAll)
        XCTAssertEqual(lines(cutOff).first?.span, .worked(seconds: 80), "the owner did not stop it")
        XCTAssertEqual(cutOff.last, .ended(id: "e:run_a", status: "cancelled", detail: ""), "its end row says what did")
        let afterAMessage: [EventRecord] = events.dropLast() + [
            event(31, "steer", ["text": .string("Also the tests")]), event(32, "steer_seen", [:]), events[events.count - 1],
        ]
        let quiet: [TranscriptItem] = flowed(chat([run("run_a", status: "cancelled", at: 1)], afterAMessage), .showAll)
        XCTAssertEqual(lines(quiet).map(\.span), [.worked(seconds: 31)], "the work ended with the message, and the stop came with no step after it")
        XCTAssertEqual(quiet.last, .ended(id: "e:run_a", status: "cancelled", detail: ""))
        let followed: ChatProjection = chat(
            [run("run_a", status: "cancelled", at: 1), run("run_b", status: "running", at: 90)],
            events + [call(91, "c2", "shell", run: "run_b")])
        XCTAssertEqual(lines(flowed(followed, .showAll)).first?.startsOpen, false)
    }

    func testAMessageTheRunReadCutsItsWorkIntoTwoLines() {
        let steered: (String, [EventRecord]) -> ChatProjection = { status, tail in
            self.chat(
                [self.run("run_a", status: status, at: 1)],
                [
                    self.call(3, "c1", "shell"), self.event(6, "steer", ["text": .string("Also the tests")]), self.result(30, "c1", ok: true),
                    self.event(31, "steer_seen", [:]),
                    self.call(33, "c2", "shell"), self.result(34, "c2", ok: true),
                ] + tail)
        }
        let done: [TranscriptItem] = flowed(steered("done", [event(71, "run_finished", ["status": .string("done")])]), .showAll)
        XCTAssertEqual(done.map(\.id), ["u:run_a", "rl:run_a:0", "s:6", "rl:run_a:1"])
        XCTAssertEqual(lines(done).map(\.span), [.worked(seconds: 30), .continued(seconds: 40)], "cut where the run read it, not where it was sent")
        let working: [TranscriptItem] = flowed(steered("running", []), .showAll)
        XCTAssertEqual(lines(working).map(\.span), [.worked(seconds: 30), .working(since: 31)])
    }

    func testAMessageNotReadYetStandsAfterTheStretch() {
        let working: ChatProjection = chat(
            [run("run_a", status: "running", at: 1)],
            [
                call(3, "c1", "shell"), event(4, "steer", ["text": .string("Also the tests")]), result(5, "c1", ok: true),
                call(6, "c2", "shell"),
            ])
        XCTAssertEqual(flowed(working, .showAll).map(\.id), ["u:run_a", "rl:run_a:0", "t:c1", "t:c2", "s:4"])
    }

    func testACompactionIsALineOfItsOwnAndAnEndedRunKeepsTheNewestInSight() {
        let compaction: (Int) -> EventRecord = {
            self.event($0, "compacted", ["method": .string("model"), "tokens_before": .int(182_000), "tokens_after": .int(24_000)])
        }
        let done: ChatProjection = chat(
            [run("run_a", status: "done", at: 1)],
            [
                call(3, "c1", "shell"), result(4, "c1", ok: true), compaction(5), call(6, "c2", "shell"), result(7, "c2", ok: true),
                compaction(8), call(9, "c3", "shell"), result(10, "c3", ok: true),
                event(11, "run_finished", ["status": .string("done"), "result": .string("All done")]),
            ])
        let items: [TranscriptItem] = flowed(done, .showAll)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "rl:run_a:0", "cp:8", "r:run_a"])
        XCTAssertEqual(lines(items).first?.items.map(\.id), ["t:c1", "cp:5", "t:c2", "t:c3"])
        XCTAssertEqual(items[2], .compacted(id: "cp:8", before: 182_000, after: 24_000))
        let ids: [String] = transcript(of: done, pending: [], mode: .showAll, streaming: true, context: .none).map(\.id)
        XCTAssertFalse(ids.contains { $0.hasPrefix("cp:") }, "the other tellings say nothing of a clean summary")
        let timed: [TranscriptItem] = transcript(
            of: done, pending: [], mode: .hideAll, streaming: true, context: .none,
            lines: TranscriptLines(autoLines: false, workTime: true, foldSteps: true), memo: TranscriptMemo())
        XCTAssertEqual(timed.map(\.id), ["u:run_a", "f:t:c1", "r:run_a"], "a summary does not cut the working time in two")
    }

    /// Item 4375: the owner reads a step as the run ends. Its steps stay where they stood, under a line that says how long it
    /// took, and fold only once they are let go.
    func testTheStepsOfARunThatEndsUnderTheReaderStayWhereTheyStood() {
        let steps: [EventRecord] = [call(3, "c1", "shell"), result(4, "c1", ok: true), call(6, "c2", "shell"), result(7, "c2", ok: true)]
        let working: ChatProjection = chat([run("run_a", status: "running", at: 1)], steps)
        let done: ChatProjection = chat(
            [run("run_a", status: "done", at: 1)], steps + [event(11, "run_finished", ["status": .string("done"), "result": .string("All done")])])
        var held: TranscriptLines = .asShipped
        held.unfolded = "run_a"
        func told(_ chat: ChatProjection, _ lines: TranscriptLines) -> [String] {
            flow(of: chat, pending: [], mode: .showAll, streaming: true, context: .none, lines: lines, memo: TranscriptMemo()).map(\.id)
        }
        let before: [String] = told(working, .asShipped)
        XCTAssertEqual(before, ["u:run_a", "rl:run_a:0", "t:c1", "t:c2"])
        XCTAssertEqual(told(done, held), before + ["r:run_a"])
        XCTAssertEqual(told(done, .asShipped), ["u:run_a", "rl:run_a:0", "r:run_a"])
        let shown: [String] = transcript(of: done, pending: [], mode: .showAll, streaming: true, context: .none, lines: held).map(\.id)
        XCTAssertEqual(shown, ["u:run_a", "t:c1", "t:c2", "r:run_a"], "the other telling holds them too")
    }

    func testTheThoughtBeingWrittenAndAWaitAtWorkAreTheLinesToSay() {
        var working: ChatProjection = chat(
            [run("run_a", status: "running", at: 1)], [call(3, "c1", "shell"), result(4, "c1", ok: true), call(5, "w1", "wait_until")])
        working = working.thinking("Weighing the two", step: 2, run: "run_a")
        XCTAssertEqual(flowed(working, .showAll).map(\.id), ["u:run_a", "rl:run_a:0", "t:c1"])
    }
}
