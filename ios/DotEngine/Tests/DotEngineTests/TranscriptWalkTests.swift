import XCTest

@testable import DotEngine

/// Item 4438: an event stored at the end of a run at work is read alone, and the rows are those of reading every event.
final class TranscriptWalkTests: XCTestCase {
    /// The same numbers on every machine and every run (SplitMix64).
    private struct Dice {
        var state: UInt64

        mutating func roll(_ sides: Int) -> Int {
            state &+= 0x9E37_79B9_7F4A_7C15
            var z: UInt64 = state
            z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
            z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
            return Int((z ^ (z >> 31)) % UInt64(sides))
        }
    }

    private func event(_ id: Int, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: "run_a", ts: Double(id), kind: kind, data: data)
    }

    private func chat(_ timeline: RunTimeline, status: String, helpers: [HelperView]) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        let run: RunRecord = RunRecord(
            id: "run_a", threadId: "thr_1", goal: "Measure it", mode: "task", model: "m", status: status, createdAt: 0, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil), summary: nil,
            runs: [run], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: helpers, background: [],
            reactions: [], drafts: [])
        chat.runs["run_a"] = timeline
        return chat
    }

    private func helper(_ id: Int) -> HelperView {
        HelperView(
            runId: "run_h\(id)", parentRunId: "run_a", threadId: "thr_h", agentId: nil, title: "Measure the encoder", status: "running",
            startedAt: Double(id), finishedAt: nil, provider: "claude_code", model: "sonnet", effort: "low", step: nil, blocking: true,
            stop: "/api/runs/run_h\(id)/cancel")
    }

    /// One event of any kind the walk reads; its call, ask and words are few, so that events meet each other's.
    private func anyEvent(_ id: Int, _ dice: inout Dice) -> EventRecord {
        let call: JSONValue = .string("c\(dice.roll(4))")
        let ask: JSONValue = .string("ap\(dice.roll(3))")
        let words: JSONValue = .string(["", "It takes 120 ms.", "Reading the notes", "**It takes** 120 ms."][dice.roll(4)])
        switch dice.roll(29) {
        case 0...3: return event(id, "assistant", ["text": words, "thinking": .string(dice.roll(3) == 0 ? "Which file?" : ""), "step": .int(id)])
        case 4...7:
            let tool: String = ["shell", "read_file", "finish", "finish", "delegate", "desktop_act", "ask_user"][dice.roll(7)]
            let args: [String: JSONValue] = [
                "command": .string("swift test"), "answer": .string("It takes \(dice.roll(2)) ms."), "goal": .string("Measure the encoder"),
            ]
            return event(id, "tool_call", ["call_id": call, "tool": .string(tool), "args": .object(args)])
        case 8...11:
            return event(id, "tool_result", ["call_id": call, "ok": .bool(dice.roll(4) > 0), "text": .string("ok"), "images": .array([.string("\(id).png")])])
        case 12: return event(id, "steer", ["text": .string("And the decoder"), "files": .array([])])
        case 13: return event(id, "steer_seen", [:])
        case 14:
            let note: String = "[system note] The owner reacted ✋ to your message «ok»"
            return event(id, "steer", ["text": .string(note), "vouches": .bool(false), "files": .array([]), "reaction": .string("hold")])
        case 15: return event(id, dice.roll(2) == 0 ? "reaction_hold" : "reaction_hold_ended", ["reason": .string("released")])
        case 16: return event(id, "approval_requested", ["approval_id": ask, "severity": .string("question"), "summary": .string("Send it?")])
        case 17: return event(id, "approval_decided", ["approval_id": ask, "status": .string("approved")])
        case 18: return event(id, "plan", ["steps": .array([.object(["text": .string("Step \(id)"), "status": .string("done")])])])
        case 19: return event(id, "first_words", ["text": .string("Looking \(id)")])
        case 20: return event(id, dice.roll(2) == 0 ? "desktop_waiting_away" : "desktop_away", ["until": .double(Double(id) + 9)])
        case 21: return event(id, "attachments", ["files": .array([.object(["id": .string("f\(id)"), "name": .string("a.png")])])])
        case 22: return event(id, "compacted", ["tokens_before": .int(9), "tokens_after": .int(3)])
        case 23: return event(id, "approval_auto", ["approval_id": ask, "status": .string(dice.roll(2) == 0 ? "approved" : "denied")])
        case 24:
            return event(id, "steer", ["text": .string("Yes"), "question_id": ask, "files": .array([.object(["id": .string("f"), "name": .string("b.png")])])])
        case 25: return event(id, "model_switched", ["from": .string("opus"), "to": .string("sonnet")])
        case 26: return event(id, "scope_added", ["program": .string("Dot"), "hosts": .array([.string("a.example")])])
        case 27: return event(id, "started_beside", ["thread_id": .string("thr_\(dice.roll(2))")])
        default: return event(id, "loop_state", [:])
        }
    }

    /// Every row before the ways of showing them hide some, then each way.
    private func same(_ chat: ChatProjection, memo: TranscriptMemo, _ message: String) {
        let whole: TranscriptMemo = TranscriptMemo()
        _ = conversation(of: chat, pending: [], streaming: true, context: .none, memo: whole)
        _ = conversation(of: chat, pending: [], streaming: true, context: .none, memo: memo)
        XCTAssertEqual(memo.runs["run_a"]?.built.rows, whole.runs["run_a"]?.built.rows, "\(message): every row")
        XCTAssertEqual(memo.runs["run_a"]?.built.times, whole.runs["run_a"]?.built.times, "\(message): its times")
        for mode in ToolCallMode.allCases {
            XCTAssertEqual(
                transcript(of: chat, pending: [], mode: mode, streaming: true, context: .none, memo: memo),
                transcript(of: chat, pending: [], mode: mode, streaming: true, context: .none), "\(message): \(mode)")
        }
        XCTAssertEqual(
            conversation(of: chat, pending: [], streaming: true, context: .none, memo: memo),
            conversation(of: chat, pending: [], streaming: true, context: .none), "\(message): the conversation")
        XCTAssertEqual(
            flow(of: chat, pending: [], mode: .showAll, streaming: true, context: .none, lines: .asShipped, memo: memo),
            flow(of: chat, pending: [], mode: .showAll, streaming: true, context: .none, lines: .asShipped, memo: TranscriptMemo()),
            "\(message): developer mode")
    }

    /// Runs of any events, fed as a stream feeds them: at the end, late, twice, several at once, read anew after a
    /// rewind or from the copy on disk, beside helpers and live words, and to the end of the run and past it.
    func testRowsReadEventByEventAreTheRowsOfTheWholeRun() throws {
        var alone: Int = 0
        for seed in 0..<100 {
            var dice: Dice = Dice(state: UInt64(seed))
            let memo: TranscriptMemo = TranscriptMemo()
            var timeline: RunTimeline = RunTimeline()
            var helpers: [HelperView] = []
            var status: String = "running"
            var id: Int = 0
            for turn in 0..<40 {
                var next: [EventRecord] = []
                switch dice.roll(20) {
                case 0: next = [anyEvent(max(1, id - 3), &dice)]  // late, or a duplicate of one held
                case 1: next = (1...4).map { anyEvent(id + $0 * 2, &dice) }
                case 2: timeline = timeline.events.dropLast(2).reduce(RunTimeline()) { $0.adding($1) ?? $0 }
                case 3: helpers = dice.roll(2) == 0 ? [] : helpers + [helper(id)]
                case 5: timeline = try JSONDecoder().decode(RunTimeline.self, from: JSONEncoder().encode(timeline))
                case 4 where turn > 25:
                    next = [event(id + 2, "run_finished", ["status": .string("done"), "result": .string("It takes 120 ms.")])]
                    if dice.roll(2) == 0 { status = "done" }
                default: next = [anyEvent(id + 2, &dice)]
                }
                // Behind the end only what makes a row of its own: the end takes rows away, and a result, a decision or a
                // plan would look for its row at a place that is no more.
                if timeline.replyBounds.finished { next = next.filter { ["assistant", "steer", "steer_seen", "compacted"].contains($0.kind) } }
                for one in next { timeline = timeline.adding(one) ?? timeline }
                id = max(id, timeline.newest)
                var now: ChatProjection = chat(timeline, status: status, helpers: helpers)
                if dice.roll(3) == 0 { now = now.writing("Almost there", run: "run_a") }
                same(now, memo: memo, "seed \(seed), turn \(turn)")
                if let read: Int = memo.runs["run_a"]?.stored.eventsRead, read < timeline.events.count { alone += 1 }
            }
        }
        XCTAssertGreaterThan(alone, 1_000, "most of these builds go on from the one before")
    }

    func testAnEventAtTheEndOfARunAtWorkIsReadAlone() throws {
        let memo: TranscriptMemo = TranscriptMemo()
        func read(_ timeline: RunTimeline) throws -> Int {
            same(chat(timeline, status: "running", helpers: []), memo: memo, "\(timeline.newest)")
            return try XCTUnwrap(memo.runs["run_a"]).stored.eventsRead
        }
        func call(_ id: Int) -> EventRecord { event(id, "tool_call", ["call_id": .string("c\(id)"), "tool": .string("shell"), "args": .object([:])]) }
        var timeline: RunTimeline = (1...500).reduce(RunTimeline()) { $0.adding(call($1 * 2)) ?? $0 }
        XCTAssertEqual(try read(timeline), 500)
        timeline = try XCTUnwrap(timeline.adding(event(1_002, "tool_result", ["call_id": .string("c1000"), "ok": .bool(true), "text": .string("ok")])))
        XCTAssertEqual(try read(timeline), 1)
        timeline = try XCTUnwrap(timeline.adding(call(7)))
        XCTAssertEqual(try read(timeline), 502, "a late event stands between rows that were made")
        timeline = try XCTUnwrap(timeline.adding(event(1_004, "steer", ["text": .string("And the decoder"), "files": .array([])])))
        XCTAssertEqual(try read(timeline), 503, "a message tells whether an earlier one was read")
        timeline = try XCTUnwrap(timeline.adding(event(1_006, "run_finished", ["status": .string("done"), "result": .string("Done")])))
        XCTAssertEqual(try read(timeline), 504, "the end changes the rows before it")
        XCTAssertNil(try XCTUnwrap(memo.runs["run_a"]).stored.walk, "a run that ended keeps nothing to go on from")
    }
}
