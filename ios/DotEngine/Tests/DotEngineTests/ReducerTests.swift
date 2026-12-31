import XCTest

@testable import DotEngine

/// The pure rules of the sync (plan §9, R-b §8 #19): scripted frame sequences, no network, no clock.
final class ReducerTests: XCTestCase {
    private func event(_ id: Int, _ run: String, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: run, ts: Double(id), kind: kind, data: data)
    }

    private func record(_ id: String, status: String, at: Double) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal of \(id)", mode: "task", model: "m", status: status, createdAt: at, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func view(revision: Int, runs: [RunRecord], events: [EventRecord]) -> ThreadView {
        view(revision: revision, runs: runs, events: events, cut: false)
    }

    private func view(revision: Int, runs: [RunRecord], events: [EventRecord], cut: Bool) -> ThreadView {
        ThreadView(
            revision: revision, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: runs, older: false,
            newest: runs.last.map { RunDetail(run: $0, title: "Chat", active: $0.isActive, held: false, choices: nil) },
            newestEvents: events, newestEventsCut: cut, queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil),
            asks: [], helpers: [], background: [], reactions: [], drafts: [])
    }

    /// A chat whose stream is open on connection 1, with no view yet.
    private func opened() -> (ChatProjection, Int) {
        let (opening, effects): (ChatProjection, [SyncEffect]) = ChatReducer.opening(ChatProjection(threadId: "thr_1"), connection: 1)
        XCTAssertEqual(effects, [.readView(thread: "thr_1")], "the view is read beside the stream, not after it")
        let asked: ChatProjection = ChatReducer.viewAsked(opening, connection: opening.marks.connection)
        return (ChatReducer.opened(asked, connection: asked.marks.connection), asked.marks.connection)
    }

    private func live(revision: Int, runs: [RunRecord]) -> (ChatProjection, Int) {
        let (open, connection): (ChatProjection, Int) = opened()
        let (loaded, _): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(open, view: view(revision: revision, runs: runs, events: []), connection: connection)
        let (synced, _): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            loaded, .synchronized(Synchronized(revision: revision, runs: [:])), connection: connection)
        XCTAssertEqual(synced.freshness, .live)
        return (synced, connection)
    }

    // MARK: Events

    func testDuplicatesAndALateLowerIdAcrossTwoRunsAreEachKeptOnceInIdOrder() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [record("run_a", status: "running", at: 1)])
        let frames: [StreamFrame] = [
            .event(event(10, "run_a", "tool_call", ["call_id": .string("c1"), "tool": .string("shell")])),
            .event(event(12, "run_b", "tool_call", ["call_id": .string("c2"), "tool": .string("shell")])),
            .event(event(13, "run_a", "assistant", ["text": .string("a"), "step": .int(1)])),
            // The stream reads each run a little behind its cursor: the same event again.
            .event(event(10, "run_a", "tool_call", ["call_id": .string("c1"), "tool": .string("shell")])),
            // A `dotx` run relayed late: an id lower than one already sent, still new.
            .event(event(11, "run_a", "tool_result", ["call_id": .string("c1"), "ok": .bool(true)])),
            .event(event(12, "run_b", "tool_call", ["call_id": .string("c2"), "tool": .string("shell")])),
        ]
        for frame in frames { chat = ChatReducer.frame(chat, frame, connection: connection).0 }
        XCTAssertEqual(chat.runs["run_a"]?.events.map(\.id), [10, 11, 13], "11 came after 13 and is still taken, in id order")
        XCTAssertEqual(chat.runs["run_b"]?.events.map(\.id), [12])
        XCTAssertEqual(chat.cursors, ["run_a": 13, "run_b": 12])
        XCTAssertEqual(chat.cursorQuery, "run_a:13,run_b:12")
    }

    func testAViewThatBringsTheCallEndsTheSignOfItsWriting() {
        // Item 4008: the stream's own copy of the call comes after the view's, adds nothing, and so would end nothing.
        let running: RunRecord = record("run_a", status: "running", at: 1)
        let (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [running])
        let writing: ChatProjection = chat.preparing(step: 1, run: "run_a")
        XCTAssertEqual(workNow(of: writing, run: "run_a", stopping: false), .preparing)
        let call: EventRecord = event(5, "run_a", "tool_call", ["call_id": .string("c1"), "tool": .string("shell"), "args": .object(["command": .string("ls")])])
        let read: ChatProjection = ChatReducer.viewLoaded(writing, view: view(revision: 6, runs: [running], events: [call]), connection: connection).0
        guard case .tool? = workNow(of: read, run: "run_a", stopping: false) else { return XCTFail("the call is at work") }
    }

    func testWordsBeingWrittenGoOnlyOnTheOpenStepAndEndWithItsStoredReply() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [record("run_a", status: "running", at: 1)])
        let delta: (String, Int) -> StreamFrame = { text, step in
            .delta(EventRecord(id: 0, runId: "run_a", ts: 0, kind: "delta", data: ["kind": .string("text"), "text": .string(text), "step": .int(step)]))
        }
        chat = ChatReducer.frame(chat, delta("Hel", 1), connection: connection).0
        chat = ChatReducer.frame(chat, delta("lo", 1), connection: connection).0
        XCTAssertEqual(chat.writing["run_a"], "Hello")
        chat = ChatReducer.frame(chat, .event(event(20, "run_a", "assistant", ["text": .string("Hello"), "step": .int(1)])), connection: connection).0
        XCTAssertNil(chat.writing["run_a"], "the stored reply ends the words being written")
        chat = ChatReducer.frame(chat, delta("late", 1), connection: connection).0
        XCTAssertNil(chat.writing["run_a"], "words of a step already stored are not drawn twice")
        chat = ChatReducer.frame(chat, .event(event(21, "run_a", "run_finished", ["status": .string("done")])), connection: connection).0
        chat = ChatReducer.frame(chat, delta("after", 2), connection: connection).0
        XCTAssertNil(chat.writing["run_a"], "an ended run takes no words")
        let broken: ChatProjection = ChatReducer.broke(ChatReducer.frame(chat, delta("x", 3), connection: connection).0, connection: connection)
        XCTAssertTrue(broken.writing.isEmpty, "a break drops the live words: the stored event brings them back")
    }

    func testThinkingGoesOnlyOnTheOpenStepAndAResetDropsIt() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [record("run_a", status: "running", at: 1)])
        let delta: (String, String, Int) -> StreamFrame = { kind, text, step in
            .delta(EventRecord(id: 0, runId: "run_a", ts: 0, kind: "delta", data: ["kind": .string(kind), "text": .string(text), "step": .int(step)]))
        }
        chat = ChatReducer.frame(chat, delta("thinking", "Which ", 1), connection: connection).0
        chat = ChatReducer.frame(chat, delta("thinking", "day?", 1), connection: connection).0
        XCTAssertEqual(chat.thinking["run_a"], LiveThought(step: 1, text: "Which day?"))
        chat = ChatReducer.frame(chat, delta("reset", "", 1), connection: connection).0
        XCTAssertNil(chat.thinking["run_a"], "a step asked again starts its thinking again")
        chat = ChatReducer.frame(chat, delta("thinking", "Monday", 1), connection: connection).0
        chat = ChatReducer.frame(chat, .event(event(20, "run_a", "assistant", ["text": .string(""), "step": .int(1)])), connection: connection).0
        XCTAssertNil(chat.thinking["run_a"], "the stored reply ends the live thinking")
        chat = ChatReducer.frame(chat, delta("thinking", "late", 1), connection: connection).0
        XCTAssertNil(chat.thinking["run_a"], "thinking of a stored step is not drawn again")
        chat = ChatReducer.frame(chat, delta("thinking", "next", 2), connection: connection).0
        XCTAssertEqual(chat.thinking["run_a"]?.step, 2)
        XCTAssertTrue(ChatReducer.broke(chat, connection: connection).thinking.isEmpty, "a break drops the live thinking")
    }

    /// The pre-push review of item 1756: a view read that brings the step's stored reply before the stream does ends the
    /// live thinking and words, so the stored thought is not drawn beside a live one under the same id.
    func testAViewThatBringsTheStoredStepFirstEndsTheLiveThinking() {
        let running: RunRecord = record("run_a", status: "running", at: 1)
        var (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [running])
        let delta: (String) -> StreamFrame = { kind in
            .delta(EventRecord(id: 0, runId: "run_a", ts: 0, kind: "delta", data: ["kind": .string(kind), "text": .string("Which day"), "step": .int(1)]))
        }
        chat = ChatReducer.frame(chat, delta("thinking"), connection: connection).0
        chat = ChatReducer.frame(chat, delta("text"), connection: connection).0
        let stored: EventRecord = event(20, "run_a", "assistant", ["text": .string("Which day"), "thinking": .string("Which day"), "step": .int(1)])
        chat = ChatReducer.viewLoaded(chat, view: view(revision: 6, runs: [running], events: [stored]), connection: connection).0
        chat = ChatReducer.frame(chat, .event(stored), connection: connection).0
        XCTAssertNil(chat.thinking["run_a"])
        XCTAssertNil(chat.writing["run_a"])
        let ids: [String] = transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none).map(\.id)
        XCTAssertEqual(ids.filter { $0 == "th:run_a:1" }.count, 1, "one thought row: \(ids)")
    }

    // MARK: A Talk call's spoken line (item 2886)

    private func heard(_ text: String, final: Bool = false, run: String = "run_a") -> StreamFrame {
        .live(EventRecord(id: 0, runId: run, ts: 0, kind: "heard", data: ["text": .string(text), "final": .bool(final)]))
    }

    /// The Mac writes the owner's line down as they speak (`heard`, id 0): the chat shows it as the run's goal, growing,
    /// until the run ends; the work line says nothing while the line is not settled.
    func testTheOwnersSpokenLineGrowsInPlaceOfTheGoalAndEndsWithTheRun() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [record("run_a", status: "running", at: 1)])
        chat = ChatReducer.frame(chat, .event(event(10, "run_a", "run_queued", ["goal": .string("what is"), "parent_run_id": .null])), connection: connection).0
        chat = ChatReducer.frame(chat, .event(event(11, "run_a", "run_started", ["model": .string("m"), "parent_run_id": .null])), connection: connection).0
        chat = ChatReducer.frame(chat, heard("what is the"), connection: connection).0
        chat = ChatReducer.frame(chat, heard("what is the weather"), connection: connection).0
        XCTAssertEqual(chat.heard["run_a"], HeardLine(text: "what is the weather", settled: false))
        func ownerText() -> String? {
            transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none).compactMap { item -> String? in
                if case .owner(let id, let text, _, _) = item, id == "u:run_a" { text } else { nil }
            }.first
        }
        XCTAssertEqual(ownerText(), "what is the weather", "the line so far stands in the goal's place")
        XCTAssertNil(workNow(of: chat, run: "run_a", stopping: false), "nothing works on a line still being spoken")
        chat = ChatReducer.frame(chat, heard("what is the weather today", final: true), connection: connection).0
        XCTAssertEqual(chat.heard["run_a"]?.settled, true)
        XCTAssertEqual(ownerText(), "what is the weather today")
        XCTAssertEqual(workNow(of: chat, run: "run_a", stopping: false), .typing, "once the line is settled the run is Dot's turn")
        chat = ChatReducer.frame(chat, .event(event(12, "run_a", "run_finished", ["status": .string("done"), "result": .string("It is sunny.")])), connection: connection).0
        XCTAssertNil(chat.heard["run_a"], "the ended run says its goal, which the store holds")
        chat = ChatReducer.frame(chat, heard("late words"), connection: connection).0
        XCTAssertNil(chat.heard["run_a"], "a late event brings nothing back to an ended run")
    }

    /// Item 4248: a view brought the newest events of a long run, and the connection dropped before the stream sent what lies
    /// between. The next stream was asked for what comes after the newest, and the steps between never came.
    func testTheCursorWaitsForWhatAViewLeftOut() throws {
        func step(_ id: Int) -> EventRecord { event(id, "run_a", "assistant", ["text": .string("\(id)")]) }
        let run: RunRecord = record("run_a", status: "running", at: 1)
        var (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [run])
        for id in 1...3 { chat = ChatReducer.frame(chat, .event(step(id)), connection: connection).0 }
        chat = ChatReducer.viewLoaded(chat, view: view(revision: 6, runs: [run], events: [step(7), step(8)], cut: true), connection: connection).0
        XCTAssertEqual(chat.runs["run_a"]?.events.map(\.id), [1, 2, 3, 7, 8], "the newest are drawn at once")
        XCTAssertEqual(chat.cursors, ["run_a": 3], "4 to 6 have yet to come")

        chat = ChatReducer.frame(chat, .event(step(4)), connection: connection).0
        let kept: ChatProjection = try JSONDecoder().decode(ChatProjection.self, from: JSONEncoder().encode(chat))
        XCTAssertEqual(kept.cursors, ["run_a": 4], "a copy read back after a restart asks for them too")

        for id in 5...8 { chat = ChatReducer.frame(chat, .event(step(id)), connection: connection).0 }
        XCTAssertEqual(chat.cursors, ["run_a": 8], "the stream came to what the view had brought")
        chat = ChatReducer.viewLoaded(chat, view: view(revision: 7, runs: [run], events: [step(8), step(9)], cut: true), connection: connection).0
        XCTAssertEqual(chat.cursors, ["run_a": 9], "a view that joins what is held moves it, so nothing is sent twice")
    }

    /// The same for a chat opened for the first time: a task at work is asked for from its start, also once it has ended,
    /// and a long one that had ended before is not sent whole.
    func testAFirstViewOfALongTaskAsksForItsStartOnlyWhileItWorks() {
        func step(_ id: Int) -> EventRecord { event(id, "run_a", "assistant", ["text": .string("\(id)")]) }
        func first(_ status: String) -> (ChatProjection, Int) {
            let (open, connection): (ChatProjection, Int) = opened()
            let brought: ThreadView = view(revision: 5, runs: [record("run_a", status: status, at: 1)], events: [step(7), step(8)], cut: true)
            return (ChatReducer.viewLoaded(open, view: brought, connection: connection).0, connection)
        }
        var (late, open): (ChatProjection, Int) = first("done")
        XCTAssertEqual(late.cursors, ["run_a": 8])
        // Item 4252: it was at work when the stream opened, and had ended when the view was read.
        late = ChatReducer.frame(late, .event(step(1)), connection: open).0
        XCTAssertEqual(late.cursors, ["run_a": 1], "the stream does send it, so 2 to 6 have yet to come")
        for id in 2...8 { late = ChatReducer.frame(late, .event(step(id)), connection: open).0 }
        XCTAssertEqual(late.cursors, ["run_a": 8])
        var (chat, connection): (ChatProjection, Int) = first("running")
        XCTAssertEqual(chat.cursorQuery, "run_a:0", "the run is named, so the Mac sends it though it may have ended")
        let ended: ThreadView = view(revision: 6, runs: [record("run_a", status: "done", at: 1)], events: [step(12), step(13)], cut: true)
        chat = ChatReducer.viewLoaded(chat, view: ended, connection: connection).0
        XCTAssertEqual(chat.cursorQuery, "run_a:0", "9 to 11 are missing too")
    }

    /// Item 4445: the Mac sends a long task's newest steps, says `synchronized`, and sends the older ones after it. The
    /// place the next connection is asked from is the one the Mac tells, and an old step ends nothing of the open one.
    func testOlderStepsComeAfterTheNewestAndADropGoesOnWhereTheyStopped() throws {
        func step(_ id: Int) -> StreamFrame { .event(event(id, "run_a", "assistant", ["text": .string("\(id)"), "step": .int(id)])) }
        func sent(to id: String) -> StreamFrame {
            readFrame(SSEMessage(
                event: "history_sent",
                data: #"{"id":0,"run_id":"system","ts":1,"kind":"history_sent","data":{"run_id":"run_a","sent_to":\#(id)}}"#, id: nil))
        }
        let run: RunRecord = record("run_a", status: "running", at: 1)
        var (chat, connection): (ChatProjection, Int) = opened()
        func take(_ frames: [StreamFrame]) {
            for frame in frames { chat = ChatReducer.frame(chat, frame, connection: connection).0 }
        }
        take([sent(to: "0"), step(8), step(9), .synchronized(Synchronized(revision: 5, runs: ["run_a": 9]))])
        chat = ChatReducer.viewLoaded(
            chat, view: view(revision: 5, runs: [run], events: [event(9, "run_a", "assistant", ["step": .int(9)])], cut: true),
            connection: connection).0
        XCTAssertEqual(chat.freshness, .live, "the newest steps are here")
        XCTAssertFalse(chat.isWhole, "2 to 7 are not")

        let words: EventRecord = event(0, "run_a", "delta", ["kind": .string("text"), "step": .int(10), "text": .string("now")])
        take([.delta(words), step(1), step(2), sent(to: "2"), step(3)])
        XCTAssertEqual(chat.writing["run_a"], "now", "an older step does not take back the words being written")
        XCTAssertEqual(chat.cursors, ["run_a": 2])

        chat = ChatReducer.broke(chat, connection: connection)
        chat = try JSONDecoder().decode(ChatProjection.self, from: JSONEncoder().encode(chat))
        XCTAssertEqual(chat.cursors, ["run_a": 2], "a copy read back after a restart asks for the rest too")
        connection = 2
        chat = ChatReducer.opened(ChatReducer.opening(chat, connection: connection).0, connection: connection)
        take([sent(to: "2"), step(9), step(10), step(3), step(4), step(5), step(6), step(7), step(8), sent(to: "null")])
        XCTAssertEqual(chat.runs["run_a"]?.events.map(\.id), Array(1...10), "every step once, in order")
        XCTAssertEqual(chat.cursors, ["run_a": 10])
        chat = ChatReducer.viewLoaded(
            chat, view: view(revision: 5, runs: [run], events: [event(10, "run_a", "assistant", ["step": .int(10)])], cut: true),
            connection: connection).0
        take([.synchronized(Synchronized(revision: 5, runs: ["run_a": 10]))])
        XCTAssertTrue(chat.isWhole, "nothing is missing any more")
    }

    /// The same, cut at each frame of the opening and the filling, with a view that brings steps from past where the stream
    /// is: the next connection, asked from the place held then, brings all that is missing.
    func testAFillingCutAnywhereLosesNoStep() {
        func step(_ id: Int) -> EventRecord { event(id, "run_a", "assistant", ["step": .int(id)]) }
        func sent(_ to: Int?) -> StreamFrame { .historySent(HistorySent(runId: "run_a", sentTo: to)) }
        /// What the Mac sends from `cursor` on with `last` steps stored: the newest three first, the rest in twos.
        func stream(from cursor: Int, last: Int) -> [StreamFrame] {
            let synced: StreamFrame = .synchronized(Synchronized(revision: 5, runs: ["run_a": last]))
            guard last - cursor > 3 else { return (cursor..<last).map { .event(step($0 + 1)) } + [synced] }
            var frames: [StreamFrame] = [sent(cursor)] + ((last - 2)...last).map { .event(step($0)) } + [synced]
            for at in stride(from: cursor + 1, through: last - 3, by: 2) {
                let end: Int = min(at + 1, last - 3)
                frames += (at...end).map { .event(step($0)) } + [sent(end == last - 3 ? nil : end)]
            }
            return frames
        }
        let run: RunRecord = record("run_a", status: "running", at: 1)
        let first: [StreamFrame] = stream(from: 0, last: 12)
        for cut in 0...first.count {
            for viewAt in 0...first.count {
                var (chat, connection): (ChatProjection, Int) = opened()
                for at in 0...cut {
                    if at == viewAt {
                        // Steps 13 to 17 are on their way when the view, which holds the newest two only, is read.
                        let ahead: ThreadView = view(revision: 5, runs: [run], events: [step(18), step(19)], cut: true)
                        chat = ChatReducer.viewLoaded(chat, view: ahead, connection: connection).0
                    }
                    if at < cut { chat = ChatReducer.frame(chat, first[at], connection: connection).0 }
                }
                chat = ChatReducer.broke(chat, connection: connection)
                connection = 2
                chat = ChatReducer.opened(ChatReducer.opening(chat, connection: connection).0, connection: connection)
                for frame in stream(from: chat.cursors["run_a"] ?? 0, last: 19) {
                    chat = ChatReducer.frame(chat, frame, connection: connection).0
                }
                XCTAssertEqual(chat.runs["run_a"]?.events.map(\.id), Array(1...19), "cut after \(cut) frames, the view after \(viewAt)")
                XCTAssertEqual(chat.cursors, ["run_a": 19])
            }
        }
    }

    /// What the chat draws does not change while the older steps come, nor over a drop or a restart, and is whole at the end.
    func testTheOlderStepsWaitToBeReadUntilNoneIsMissing() throws {
        func step(_ id: Int) -> StreamFrame { .event(event(id, "run_a", "assistant", ["step": .int(id)])) }
        func sent(_ to: Int?) -> StreamFrame { .historySent(HistorySent(runId: "run_a", sentTo: to)) }
        let run: RunRecord = record("run_a", status: "running", at: 1)
        let brought: ThreadView = view(revision: 5, runs: [run], events: (7...10).map { event($0, "run_a", "assistant", ["step": .int($0)]) }, cut: true)
        for viewFirst in [true, false] {
            var (chat, connection): (ChatProjection, Int) = opened()
            func take(_ frames: [StreamFrame]) { for frame in frames { chat = ChatReducer.frame(chat, frame, connection: connection).0 } }
            func drawn() -> [Int] { chat.readable.runs["run_a"]?.events.map(\.id) ?? [] }
            if viewFirst { chat = ChatReducer.viewLoaded(chat, view: brought, connection: connection).0 }
            take([sent(0), step(9), step(10)])
            if !viewFirst { chat = ChatReducer.viewLoaded(chat, view: brought, connection: connection).0 }
            XCTAssertEqual(chat.runOpenedAtItsEnd, "run_a")
            for id in 1...3 {
                take([step(id)])
                XCTAssertEqual(drawn(), [7, 8, 9, 10])
            }
            take([sent(3), step(11)])
            XCTAssertEqual(drawn(), [7, 8, 9, 10, 11], "news is drawn at once")
            chat = ChatReducer.broke(chat, connection: connection)
            chat = ChatReducer.restored(try JSONDecoder().decode(ChatProjection.self, from: JSONEncoder().encode(chat)))
            XCTAssertEqual(drawn(), [7, 8, 9, 10, 11])
            connection = 2
            chat = ChatReducer.opened(ChatReducer.opening(chat, connection: connection).0, connection: connection)
            take([sent(3), step(10), step(11), step(4), step(5), step(6)])
            XCTAssertEqual(drawn(), [7, 8, 9, 10, 11])
            take([sent(nil)])
            XCTAssertNil(chat.runOpenedAtItsEnd)
            XCTAssertEqual(drawn(), Array(1...11))
        }
        // Back after a while, with steps held: they stay, and what lies between comes below them.
        var (chat, connection): (ChatProjection, Int) = live(revision: 4, runs: [run])
        for id in 1...3 { chat = ChatReducer.frame(chat, step(id), connection: connection).0 }
        connection = 2
        chat = ChatReducer.opened(ChatReducer.opening(chat, connection: connection).0, connection: connection)
        chat = ChatReducer.viewLoaded(chat, view: brought, connection: connection).0
        XCTAssertNil(chat.runOpenedAtItsEnd)
        XCTAssertEqual(chat.readable.runs["run_a"]?.events.map(\.id), [1, 2, 3, 7, 8, 9, 10])
    }

    /// The Mac was put back to one from before item 4445 while older steps were still to come.
    func testAMacThatSendsInOrderFinishesWhatOneThatSentTheNewestFirstBegan() {
        func step(_ id: Int) -> StreamFrame { .event(event(id, "run_a", "assistant", ["step": .int(id)])) }
        var (chat, connection): (ChatProjection, Int) = opened()
        chat = ChatReducer.frame(chat, .historySent(HistorySent(runId: "run_a", sentTo: 0)), connection: connection).0
        chat = ChatReducer.frame(chat, step(5), connection: connection).0
        connection = 2
        chat = ChatReducer.opened(ChatReducer.opening(chat, connection: connection).0, connection: connection)
        for id in 1...3 { chat = ChatReducer.frame(chat, step(id), connection: connection).0 }
        XCTAssertEqual(chat.cursors, ["run_a": 3])
        for id in 4...5 { chat = ChatReducer.frame(chat, step(id), connection: connection).0 }
        XCTAssertEqual(chat.cursors, ["run_a": 5])
    }

    func testAHeardEventWithNoWordsAndABreakLeaveNothingHeld() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [record("run_a", status: "running", at: 1)])
        chat = ChatReducer.frame(chat, heard("   "), connection: connection).0
        XCTAssertTrue(chat.heard.isEmpty)
        chat = ChatReducer.frame(chat, heard("hello"), connection: connection).0
        XCTAssertEqual(chat.heard["run_a"]?.text, "hello")
        XCTAssertTrue(ChatReducer.broke(chat, connection: connection).heard.isEmpty, "a break drops the live line: the view brings the goal")
    }

    func testAnUnknownKindMovesTheCursorAndDrawsNothing() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [record("run_a", status: "running", at: 1)])
        let message: SSEMessage = SSEMessage(
            event: "brand_new_kind", data: #"{"id":30,"run_id":"run_a","ts":1,"kind":"brand_new_kind","data":{"x":1}}"#, id: "30")
        let frame: StreamFrame = readFrame(message)
        guard case .event = frame else { return XCTFail("an unknown stored kind is an event, kept for its cursor") }
        let before: [TranscriptItem] = transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none)
        chat = ChatReducer.frame(chat, frame, connection: connection).0
        XCTAssertEqual(chat.runs["run_a"]?.cursor, 30)
        XCTAssertEqual(transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none), before, "nothing is drawn for it")
        let liveOnly: StreamFrame = readFrame(SSEMessage(event: "mystery", data: #"{"id":0,"run_id":"run_a","ts":1,"kind":"mystery","data":{}}"#, id: nil))
        XCTAssertEqual(ChatReducer.frame(chat, liveOnly, connection: connection).0, chat, "a live-only unknown kind changes nothing")
    }

    func testADecodeDefectReadsTheViewAgainAndCountsWhatCouldNotBeShown() {
        let (chat, connection): (ChatProjection, Int) = live(revision: 5, runs: [record("run_a", status: "running", at: 1)])
        let frame: StreamFrame = readFrame(SSEMessage(event: "tool_call", data: "{not json", id: "40"))
        XCTAssertEqual(frame, .defect(id: 40, kind: "tool_call"))
        let (next, effects): (ChatProjection, [SyncEffect]) = ChatReducer.frame(chat, frame, connection: connection)
        XCTAssertEqual(effects, [.readView(thread: "thr_1")])
        XCTAssertEqual(next.unreadable, 1)
        XCTAssertEqual(next.freshness, .syncing, "not live while it catches up")
        XCTAssertEqual(next.runs["run_a"]?.ids.contains(40), true, "the cursor goes past it, so it is not asked for forever")
    }

    // MARK: Freshness

    func testLiveOnlyOnceTheViewOfThisConnectionAndSynchronizedAgree() {
        let (open, connection): (ChatProjection, Int) = opened()
        XCTAssertEqual(open.freshness, .empty)
        // The view first: not live until the stream says it caught up.
        let (viewFirst, _): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(open, view: view(revision: 7, runs: [], events: []), connection: connection)
        XCTAssertNotEqual(viewFirst.freshness, .live, "a view alone is not live: the stream has not said synchronized")
        XCTAssertEqual(
            ChatReducer.frame(viewFirst, .synchronized(Synchronized(revision: 7, runs: [:])), connection: connection).0.freshness, .live)
        let (synced, early): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            open, .synchronized(Synchronized(revision: 7, runs: [:])), connection: connection)
        XCTAssertNotEqual(synced.freshness, .live, "synchronized alone is not live: the view has not come")
        XCTAssertEqual(early, [], "the read under way is not asked twice")
        // The view was read before a change the stream then told: its revision is older than synchronized's.
        let (stale, effects): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(
            synced, view: view(revision: 6, runs: [], events: []), connection: connection)
        XCTAssertEqual(stale.freshness, .syncing)
        XCTAssertEqual(effects, [.readView(thread: "thr_1")], "a view older than synchronized is read again")
        let again: ChatProjection = ChatReducer.viewAsked(stale, connection: connection)
        let (fresh, none): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(
            again, view: view(revision: 7, runs: [], events: []), connection: connection)
        XCTAssertEqual(fresh.freshness, .live)
        XCTAssertEqual(none, [])
    }

    func testAViewOfAnEarlierConnectionDoesNotMakeANewOneLive() {
        let (chat, first): (ChatProjection, Int) = live(revision: 3, runs: [])
        let broken: ChatProjection = ChatReducer.broke(chat, connection: first)
        XCTAssertEqual(broken.freshness, .cached, "what is held stays, marked as not live")
        let (reopened, effects): (ChatProjection, [SyncEffect]) = ChatReducer.opening(broken, connection: first + 1)
        XCTAssertEqual(effects, [.readView(thread: "thr_1")], "every break reads the view again")
        let open: ChatProjection = ChatReducer.opened(ChatReducer.viewAsked(reopened, connection: reopened.marks.connection), connection: reopened.marks.connection)
        let (synced, _): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            open, .synchronized(Synchronized(revision: 3, runs: [:])), connection: open.marks.connection)
        XCTAssertNotEqual(synced.freshness, .live, "the held view was read on the connection before")
        let late: (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            synced, .synchronized(Synchronized(revision: 3, runs: [:])), connection: first)
        XCTAssertEqual(late.0, synced, "a frame of the old connection is not taken")
    }

    /// Main's red ios run 47545942425: back in front the view is read beside the stream, and on a slow runner the stream's
    /// `synchronized` came while that read was out. The answer is checked against the revision told, so a read already
    /// out is not asked twice and its answer at that revision makes the chat live with no read after it, whether the
    /// frame came before the read went out or while it was out.
    func testSynchronizedWhileTheReadBesideTheStreamIsOutReadsTheViewOnce() {
        let (chat, first): (ChatProjection, Int) = live(revision: 3, runs: [])
        let (reopened, effects): (ChatProjection, [SyncEffect]) = ChatReducer.opening(
            ChatReducer.broke(chat, connection: first), connection: first + 1)
        XCTAssertEqual(effects, [.readView(thread: "thr_1")])
        let connection: Int = reopened.marks.connection
        let frameFirst: ChatProjection = ChatReducer.opened(reopened, connection: connection)
        let (beforeAsked, none): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            frameFirst, .synchronized(Synchronized(revision: 4, runs: [:])), connection: connection)
        XCTAssertEqual(none, [], "the read the opening asked for is out, though its task has not asked the store yet")
        let asked: ChatProjection = ChatReducer.opened(ChatReducer.viewAsked(reopened, connection: connection), connection: connection)
        let (whileOut, alsoNone): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            asked, .synchronized(Synchronized(revision: 4, runs: [:])), connection: connection)
        XCTAssertEqual(alsoNone, [], "the read under way is not asked twice")
        for synced in [ChatReducer.viewAsked(beforeAsked, connection: connection), whileOut] {
            let (loaded, after): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(
                synced, view: view(revision: 4, runs: [], events: []), connection: connection)
            XCTAssertEqual(loaded.freshness, .live)
            XCTAssertEqual(after, [], "an answer at the revision told is not read again")
        }
    }

    func testARevisionGapReadsTheViewOnceAndTheSameRevisionNothing() {
        let (chat, connection): (ChatProjection, Int) = live(revision: 9, runs: [])
        let (same, none): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            chat, .threadChanged(ThreadChanged(threadId: "thr_1", revision: 9, deleted: false)), connection: connection)
        XCTAssertEqual(none, [])
        XCTAssertEqual(same.freshness, .live)
        let (moved, effects): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            chat, .threadChanged(ThreadChanged(threadId: "thr_1", revision: 14, deleted: false)), connection: connection)
        XCTAssertEqual(effects, [.readView(thread: "thr_1")])
        XCTAssertEqual(moved.freshness, .syncing)
        let asked: ChatProjection = ChatReducer.viewAsked(moved, connection: connection)
        let (twice, owed): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            asked, .threadChanged(ThreadChanged(threadId: "thr_1", revision: 15, deleted: false)), connection: connection)
        XCTAssertEqual(owed, [], "one read at a time")
        let (after, next): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(
            twice, view: view(revision: 14, runs: [], events: []), connection: connection)
        XCTAssertEqual(next, [.readView(thread: "thr_1")], "the change told while it was out is read once it ended")
        XCTAssertEqual(after.freshness, .syncing)
    }

    func testADeletedChatClosesItsStreamAndTakesNothingMore() {
        let (chat, connection): (ChatProjection, Int) = live(revision: 2, runs: [])
        let (gone, effects): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            chat, .threadChanged(ThreadChanged(threadId: "thr_1", revision: 3, deleted: true)), connection: connection)
        XCTAssertEqual(gone.freshness, .deleted)
        XCTAssertEqual(effects, [.closeStream(thread: "thr_1")])
        XCTAssertEqual(ChatReducer.frame(gone, .resync, connection: connection).0, gone)
        XCTAssertEqual(ChatReducer.opening(gone, connection: connection + 1).1, [], "a deleted chat is not opened again")
        let (missing, closed): (ChatProjection, [SyncEffect]) = ChatReducer.viewFailed(chat, missing: true, connection: connection)
        XCTAssertEqual(missing.freshness, .deleted, "a 404 on the view says deleted, not unreachable")
        XCTAssertEqual(closed, [.closeStream(thread: "thr_1")])
    }

    func testARewoundRunLeavesThePictureWhenTheViewNoLongerHasIt() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 2, runs: [record("run_a", status: "done", at: 100), record("run_b", status: "done", at: 200)])
        chat = ChatReducer.frame(chat, .event(event(300, "run_b", "assistant", ["text": .string("b")])), connection: connection).0
        chat = ChatReducer.frame(chat, .event(event(299, "run_a", "assistant", ["text": .string("a")])), connection: connection).0
        let asked: ChatProjection = ChatReducer.viewAsked(chat, connection: connection)
        let (rewound, _): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(
            asked, view: view(revision: 3, runs: [record("run_a", status: "done", at: 100)], events: []), connection: connection)
        XCTAssertNil(rewound.runs["run_b"], "the rewound run's steps are gone")
        XCTAssertNotNil(rewound.runs["run_a"])
    }

    // MARK: The list

    func testTheListDropsADeletedChatAndAnOlderViewDoesNotBringItBack() {
        let row: (String, Int) -> ThreadRow = { id, revision in
            ThreadRow(
                summary: ThreadSummary(
                    id: id, title: id, source: "ui", createdAt: 1, updatedAt: 1, pinnedAt: nil, runCount: 1, latestRunId: "r",
                    latestStatus: "done", latestCreatedAt: 1, unread: false, actorId: nil, lastMessage: "", lastRole: "user"),
                revision: revision, asks: 0, helpers: 0, background: [])
        }
        var (list, _): (ListProjection, [ListEffect]) = ListReducer.opening(ListProjection(), connection: 1)
        let connection: Int = list.marks.connection
        list = ListReducer.opened(ListReducer.asked(list), connection: connection)
        list = ListReducer.loaded(list, view: ThreadsView(revision: 10, threads: [row("thr_a", 4), row("thr_b", 10)]), connection: connection).0
        XCTAssertEqual(list.freshness, .live)
        let (gone, none): (ListProjection, [ListEffect]) = ListReducer.frame(
            list, .threadChanged(ThreadChanged(threadId: "thr_a", revision: 11, deleted: true)), connection: connection)
        XCTAssertEqual(none, [.readList], "item 1965: a chat that went leaves room in the window for an older one, which a read brings")
        XCTAssertEqual(gone.rows.map(\.summary.id), ["thr_b"])
        let crossed: ListProjection = ListReducer.loaded(
            ListReducer.asked(gone), view: ThreadsView(revision: 11, threads: [row("thr_a", 4), row("thr_b", 10)]), connection: connection).0
        XCTAssertEqual(crossed.rows.map(\.summary.id), ["thr_b"], "a read that crossed the deletion does not bring the chat back")
        let (_, read): (ListProjection, [ListEffect]) = ListReducer.frame(
            gone, .threadChanged(ThreadChanged(threadId: "thr_b", revision: 12, deleted: false)), connection: connection)
        XCTAssertEqual(read, [.readList], "a renamed or moved chat reads the list again")
        XCTAssertEqual(ListReducer.frame(gone, .resync, connection: connection).1, [.readList])
    }

    // MARK: What the screens draw

    func testTimelineReadsItsFinishBeforeTheViewRefreshesAndAfterCacheDecode() throws {
        let open = try XCTUnwrap(RunTimeline().adding(event(12, "run_a", "assistant", ["step": .int(1)])))
        XCTAssertNil(open.finishedEvent)
        XCTAssertNil(open.skipping(13).finishedEvent, "a skipped ID does not say the run ended")
        let finished = event(11, "run_a", "run_finished", ["status": .string("done")])
        let ended = try XCTUnwrap(open.adding(finished))
        XCTAssertEqual(ended.finishedEvent, finished, "the terminal receipt can arrive out of ID order")
        XCTAssertNil(ended.adding(finished), "duplicate receipts do not make a new timeline")
        let restored = try JSONDecoder().decode(RunTimeline.self, from: JSONEncoder().encode(ended))
        XCTAssertEqual(restored.finishedEvent, finished, "the cached events rebuild the existing terminal bound")
        XCTAssertNil(open.finishedEvent, "the reader does not alter the earlier snapshot")
    }

    func testASteerWhileAToolIsOpenSaysDotReadsItAfterThisStep() {
        var timeline: RunTimeline = RunTimeline()
        let steer: EventRecord = event(52, "run_a", "steer", ["text": .string("Also check the logs")])
        for each in [event(50, "run_a", "tool_call", ["call_id": .string("w1"), "tool": .string("wait_until")]), steer] {
            timeline = timeline.adding(each) ?? timeline
        }
        XCTAssertTrue(readsAfterStep(steer: steer, in: timeline), "delivered, not read: the wait is still open (R-e #1)")
        timeline = timeline.adding(event(60, "run_a", "tool_result", ["call_id": .string("w1"), "ok": .bool(true)])) ?? timeline
        XCTAssertFalse(readsAfterStep(steer: steer, in: timeline), "the step ended: the message was read with it")
        var idle: RunTimeline = RunTimeline()
        idle = idle.adding(event(70, "run_a", "steer", ["text": .string("now")])) ?? idle
        XCTAssertFalse(readsAfterStep(steer: event(70, "run_a", "steer", ["text": .string("now")]), in: idle))
    }

    func testASteerIsSeenOnlyWhenTheRunSaidItReadItAndEachMessageKeepsItsOwnMark() {
        var timeline: RunTimeline = RunTimeline()
        let first: EventRecord = event(11, "run_a", "steer", ["text": .string("Also the logs")])
        let second: EventRecord = event(13, "run_a", "steer", ["text": .string("And the mail")])
        for each in [first, event(12, "run_a", "steer_seen", ["reaction": .string("👋")]), second] {
            timeline = timeline.adding(each) ?? timeline
        }
        XCTAssertTrue(seenByRun(steer: first, in: timeline), "its steer_seen follows it at once")
        XCTAssertFalse(seenByRun(steer: second, in: timeline), "the run has not said it read this one yet: the first one's mark is not its own")
        timeline = timeline.adding(event(14, "run_a", "steer_seen", ["reaction": .string("👋")])) ?? timeline
        XCTAssertTrue(seenByRun(steer: second, in: timeline))
        XCTAssertFalse(seenByRun(steer: event(20, "run_a", "steer", ["text": .string("later")]), in: timeline), "nothing follows it")
    }

    func testTheOwnersRowOfASteerTheRunReadSaysSeenLive() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 2, runs: [record("run_a", status: "running", at: 1)])
        for frame: StreamFrame in [
            .event(event(11, "run_a", "steer", ["text": .string("Also the logs")])),
            .event(event(13, "run_a", "steer", ["text": .string("And the mail")])),
        ] {
            chat = ChatReducer.frame(chat, frame, connection: connection).0
        }
        var items: [TranscriptItem] = transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(items.first { $0.id == "s:11" }, .owner(id: "s:11", text: "Also the logs", delivery: nil, files: []), "sent, not read yet")
        // The run reads the first message: its mark comes on the stream and stands on that row only.
        chat = ChatReducer.frame(chat, .event(event(12, "run_a", "steer_seen", ["reaction": .string("👋")])), connection: connection).0
        items = transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(items.first { $0.id == "s:11" }, .owner(id: "s:11", text: "Also the logs", delivery: .seen, files: []))
        XCTAssertEqual(items.first { $0.id == "s:13" }, .owner(id: "s:13", text: "And the mail", delivery: nil, files: []))
    }

    func testTheToolCallModesAndResponseStreamingFilterWithoutChangingThePicture() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 2, runs: [record("run_a", status: "running", at: 1)])
        let frames: [StreamFrame] = [
            .event(event(10, "run_a", "tool_call", ["call_id": .string("c1"), "tool": .string("shell"), "args": .object(["command": .string("ls")])])),
            .event(event(11, "run_a", "tool_result", ["call_id": .string("c1"), "ok": .bool(true)])),
            .event(event(12, "run_a", "assistant", ["text": .string("Looking"), "step": .int(1)])),
            .event(event(13, "run_a", "tool_call", ["call_id": .string("c2"), "tool": .string("shell")])),
            .event(event(14, "run_a", "tool_result", ["call_id": .string("c2"), "ok": .bool(false)])),
            .delta(EventRecord(id: 0, runId: "run_a", ts: 0, kind: "delta", data: ["kind": .string("text"), "text": .string("Almost"), "step": .int(3)])),
        ]
        for frame in frames { chat = ChatReducer.frame(chat, frame, connection: connection).0 }
        let ids: (ToolCallMode, Bool) -> [String] = { mode, streaming in
            transcript(of: chat, pending: [], mode: mode, streaming: streaming, context: .none).map(\.id)
        }
        XCTAssertEqual(ids(.showAll, true), ["u:run_a", "t:c1", "a:12", "t:c2", "w:run_a"])
        XCTAssertEqual(ids(.hideSuccessful, true), ["u:run_a", "a:12", "t:c2", "w:run_a"], "a failure always shows")
        XCTAssertEqual(ids(.hideAll, true), ["u:run_a", "a:12", "w:run_a"], "the live line replaces the tool rows")
        XCTAssertEqual(ids(.zen, true), ["u:run_a", "w:run_a"], "Zen keeps the last answer only")
        XCTAssertEqual(ids(.showAll, false), ["u:run_a", "t:c1", "a:12", "t:c2"], "streaming off: an answer shows once it is whole")
    }

    // MARK: Numbers

    func testTheReconnectWaitGrowsFromHalfASecondToFifteenWithAFifthAtRandom() {
        XCTAssertEqual(reconnectWait(attempt: 1, jitter: 0), 0.5)
        XCTAssertEqual(reconnectWait(attempt: 2, jitter: 0), 1)
        XCTAssertEqual(reconnectWait(attempt: 6, jitter: 0), 15)
        XCTAssertEqual(reconnectWait(attempt: 40, jitter: 1), 18, accuracy: 0.0001)
    }

    func testTheCacheIsShownUnderTwelveHoursAndResumedOnlyFromTheSameDaemon() {
        XCTAssertTrue(CacheRules.showable(schema: CacheRules.schema, savedAt: 1000, now: 1000 + 11 * 3600))
        XCTAssertFalse(CacheRules.showable(schema: CacheRules.schema, savedAt: 1000, now: 1000 + 12 * 3600))
        XCTAssertFalse(CacheRules.showable(schema: CacheRules.schema + 1, savedAt: 1000, now: 1001))
        XCTAssertTrue(CacheRules.resumable(schema: CacheRules.schema, savedAt: 1000, version: "1.2", daemonVersion: "1.2", now: 1001))
        XCTAssertFalse(CacheRules.resumable(schema: CacheRules.schema, savedAt: 1000, version: "1.2", daemonVersion: "1.3", now: 1001))
    }

    func testAPairingCodeIsEightLettersAndDigitsWhateverWasTypedAround() {
        XCTAssertEqual(normalizedPairingCode("ab12-cd34"), "AB12CD34")
        XCTAssertEqual(normalizedPairingCode(" AB12 CD34 "), "AB12CD34")
        XCTAssertNil(normalizedPairingCode("AB12CD3"))
        XCTAssertNil(normalizedPairingCode("AB12CD345"))
    }

    func testARunAHelpersReportStartedOpensWithDotsNoteNotTheOwnersWords() {
        let report: RunRecord = RunRecord(
            id: "run_r", threadId: "thr_1", goal: "A helper that worked in the background ended", mode: "task", model: "m", status: "done",
            createdAt: 2, finishedAt: 3, result: "", parentRunId: nil, source: "helper_report", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        let (chat, _): (ChatProjection, Int) = live(revision: 2, runs: [record("run_a", status: "done", at: 1), report])
        let items: [TranscriptItem] = transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none)
        // Dot's own row, folded (item 2329), never the owner's message.
        XCTAssertEqual(items.first { $0.id == "u:run_r" }, .helperReport(id: "u:run_r", report: HelperReport(note: "A helper that worked in the background ended")))
        XCTAssertEqual(items.first { $0.id == "u:run_a" }, .owner(id: "u:run_a", text: "goal of run_a", delivery: nil, files: []))
    }

    func testTheFilesAMessageCarriedStandOnItsOwnersRowAndOnTheRowOfEachSteerThatBroughtSome() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 2, runs: [record("run_a", status: "running", at: 1)])
        let video: JSONValue = .object(["id": .string("att_v"), "name": .string("Walk.mp4"), "kind": .string("video"), "size": .int(14_000_000)])
        let note: JSONValue = .object(["id": .string("att_n"), "name": .string("notes.txt"), "kind": .string("text"), "size": .int(10)])
        for frame: StreamFrame in [
            .event(event(10, "run_a", "attachments", ["files": .array([video])])),
            .event(event(11, "run_a", "steer", ["text": .string("And this"), "files": .array([note])])),
            .event(event(12, "run_a", "steer", ["text": .string("No files"), "files": .array([])])),
        ] {
            chat = ChatReducer.frame(chat, frame, connection: connection).0
        }
        let items: [TranscriptItem] = transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(
            items.first { $0.id == "u:run_a" },
            .owner(id: "u:run_a", text: "goal of run_a", delivery: nil, files: [AttachedFile(id: "att_v", name: "Walk.mp4", kind: "video", size: 14_000_000)]))
        XCTAssertEqual(
            items.first { $0.id == "s:11" },
            .owner(id: "s:11", text: "And this", delivery: nil, files: [AttachedFile(id: "att_n", name: "notes.txt", kind: "text", size: 10)]))
        XCTAssertEqual(items.first { $0.id == "s:12" }, .owner(id: "s:12", text: "No files", delivery: nil, files: []))
    }

    func testRepliesThatRestateTheAnswerAreShownOnceAsTheAnswer() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 2, runs: [record("run_a", status: "running", at: 1)])
        for frame: StreamFrame in [
            .event(event(10, "run_a", "assistant", ["text": .string("Booked"), "step": .int(1)])),
            .event(event(11, "run_a", "assistant", ["text": .string("Booked"), "step": .int(2)])),
            .event(event(12, "run_a", "run_finished", ["status": .string("done"), "result": .string("Booked")])),
        ] {
            chat = ChatReducer.frame(chat, frame, connection: connection).0
        }
        let answers: [TranscriptItem] = transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none).filter {
            if case .answer = $0 { true } else { false }
        }
        XCTAssertEqual(answers, [.answer(id: "r:run_a", text: "Booked", writing: false, endedAt: 12)])
    }

    func testAHelpersEndOnTheStreamEndsItInTheViewSoTheCapsuleStopsCountingIt() {
        var (chat, connection): (ChatProjection, Int) = live(revision: 2, runs: [record("run_a", status: "running", at: 1)])
        let helper: HelperView = HelperView(
            runId: "run_h", parentRunId: "run_a", threadId: "thr_h", agentId: nil, title: "t", status: "running", startedAt: 1, finishedAt: nil,
            provider: "p", model: "m", effort: nil, step: nil, blocking: false, stop: "/api/runs/run_h/cancel")
        chat.view = chat.view?.with(helpers: [helper])
        chat = ChatReducer.frame(chat, .event(event(30, "run_h", "run_finished", ["status": .string("done")])), connection: connection).0
        XCTAssertEqual(chat.view?.helpers.first?.status, "done")
        XCTAssertEqual(chat.view?.helpers.first?.finishedAt, 30)
    }
}
