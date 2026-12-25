import XCTest

@testable import DotEngine

/// A chat's tasks as rows of the chat they were asked in (item 4045).
final class ChatTaskRowsTests: XCTestCase {
    private func run(
        _ id: String, in thread: String = "thr_1", _ goal: String, at: Double, ended: Double?, status: String? = nil, says: String = "", source: String = "ui"
    ) -> RunRecord {
        RunRecord(
            id: id, threadId: thread, goal: goal, mode: "task", model: "m", status: status ?? (ended == nil ? "running" : "done"), createdAt: at, finishedAt: ended,
            result: says, parentRunId: nil, source: source, effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func event(_ id: Int, _ run: String, at: Double, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: run, ts: at, kind: kind, data: data)
    }

    private func ended(_ id: Int, _ run: RunRecord) -> EventRecord {
        event(id, run.id, at: run.finishedAt ?? 0, "run_finished", ["status": .string(run.status), "result": .string(run.result)])
    }

    private func task(
        _ thread: String, _ title: String, run: String, state: String = "ended", status: String = "done", unread: Bool = false, own: Bool = false
    ) -> ChatTaskView {
        ChatTaskView(threadId: thread, title: title, runId: run, status: status, state: state, own: own, unread: unread, agentId: nil, agentName: nil)
    }

    private func view(
        _ runs: [RunRecord], lanes: [RunRecord]?, shown: [EventRecord] = [], tasks: [ChatTaskView] = [], queue: [QueuedMessageView] = [],
        ownQueue: [QueuedMessageView] = [], older: Bool = false
    ) -> ThreadView {
        var view: ThreadView = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil), summary: nil,
            runs: runs, older: older, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: ownQueue, besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [], reactions: [],
            drafts: [], shownEvents: shown)
        view.laneRuns = lanes
        view.laneQueue = lanes == nil ? nil : queue
        view.tasks = TasksView(chatId: "thr_1", chatTitle: "Chat", cap: 3, tasks: tasks)
        return view
    }

    private func chat(_ view: ThreadView) -> ChatProjection { ChatProjection.drawn(view: view, events: [], freshness: .live) }

    private func rows(_ chat: ChatProjection, pending: [PendingMessage] = []) -> [String] {
        conversation(of: chat, pending: pending, streaming: false, context: .none).map(\.id)
    }

    private func line(_ run: String, in chat: ChatProjection) throws -> ChatTaskLine {
        let row: TranscriptItem? = conversation(of: chat, pending: [], streaming: false, context: .none).first { $0.id == "task:\(run)" }
        guard case .task(_, let line) = try XCTUnwrap(row, "no line for \(run)") else { throw CocoaError(.coderInvalidValue) }
        return line
    }

    func testSameNamedFilesInParentAndTaskRowsKeepTheirOwningRuns() throws {
        let own = run("run_a", "Draw the card", at: 1, ended: 3, says: "See notes.md")
        let lane = run("run_t", in: "thr_t", "Draw the other card", at: 2, ended: 5, says: "See notes.md")
        func picture(_ id: Int, _ run: RunRecord) -> EventRecord {
            event(id, run.id, at: run.createdAt, "tool_result", [
                "call_id": .string("c"), "tool": .string("generate_image"), "ok": .bool(true), "images": .array([.string("card.png")]),
            ])
        }
        func call(_ id: Int, _ run: RunRecord) -> EventRecord {
            event(id, run.id, at: run.createdAt, "tool_call", ["tool": .string("generate_image"), "call_id": .string("c"), "args": .object([:])])
        }
        let steer = event(11, lane.id, at: 4, "steer", ["text": .string("Read notes.md")])
        let made = ChatProjection.drawn(
            view: view([own], lanes: [lane], shown: [picture(10, lane), steer, ended(12, lane)]),
            events: [call(1, own), picture(2, own), ended(3, own)], freshness: .live)
        let memo = TranscriptMemo()
        let rows = conversation(of: made, pending: [], streaming: true, context: .none, memo: memo)
        for run in [own, lane] {
            for id in ["u:", "r:", "img:"].map({ $0 + run.id }) {
                XCTAssertTrue(rows.contains { $0.id == id })
                let source = try XCTUnwrap(memo.fileSources[id])
                XCTAssertEqual(source.thread, run.threadId, id)
                XCTAssertEqual(source.run, run.id, id)
            }
        }
        XCTAssertEqual(memo.fileSources["s:11"]?.thread, lane.threadId, "an event-keyed row also keeps the task")
        let steps = transcript(of: made, pending: [], mode: .showAll, streaming: false, context: .none, memo: memo)
        XCTAssertEqual(memo.fileSources["img:run_t"]?.run, lane.id, "Show steps keeps the same task origin")
        let parentFold = try XCTUnwrap(steps.first { if case .work = $0 { true } else { false } })
        XCTAssertEqual(memo.fileSources[parentFold.id]?.run, own.id)
        _ = conversation(of: chat(view([own], lanes: nil)), pending: [], streaming: true, context: .none, memo: memo)
        XCTAssertNil(memo.fileSources["img:run_t"], "the next build retains no old source")
    }

    func testATaskStandsWhereItWasAskedAndItsAnswerWhenItCame() throws {
        let first: RunRecord = run("run_a", "Hello", at: 1, ended: 2, says: "Hi")
        let lane: RunRecord = run("run_t", in: "thr_t", "Book a table", at: 5, ended: 30, says: "Booked for four.")
        let later: RunRecord = run("run_b", "What is the weather?", at: 10, ended: 12, says: "Sunny.")
        let file: JSONValue = .object(["id": .string("att_1"), "name": .string("menu.pdf"), "kind": .string("file"), "size": .int(9)])
        let shown: [EventRecord] = [event(50, "run_t", at: 5, "attachments", ["files": .array([file])]), ended(60, lane)]
        let made: ChatProjection = chat(view([first, later], lanes: [lane], shown: shown, tasks: [task("thr_t", "Book a table", run: "run_t")]))

        XCTAssertEqual(rows(made), ["u:run_a", "r:run_a", "u:run_t", "task:run_t", "u:run_b", "r:run_b", "r:run_t"])
        guard case .owner(_, "Book a table", nil, let files) = conversation(of: made, pending: [], streaming: false, context: .none)[2] else {
            return XCTFail("the message with its file")
        }
        XCTAssertEqual(files.map(\.name), ["menu.pdf"])
        XCTAssertEqual(try line("run_t", in: made), ChatTaskLine(run: "run_t", thread: "thr_t", title: nil, phase: .done), "the title only repeats the message")
        XCTAssertEqual(messageTime(of: "u:run_t", in: made), 5)
        XCTAssertEqual(messageTime(of: "r:run_t", in: made), 30)
        XCTAssertEqual(messageTicks(of: "u:run_t", delivery: nil, in: made), .seen)
        XCTAssertTrue(isTaskRow("r:run_t", in: made))
        XCTAssertFalse(isTaskRow("r:run_a", in: made))
    }

    func testTheLegacyTasksMenuMarksOtherTasksThatWaitOnTheOwnerButNotOrdinaryWork() {
        func marked(_ state: String, _ status: String, unread: Bool?, own: Bool = false, open: String = "chat") -> Bool {
            let lane: ChatTaskView = ChatTaskView(
                threadId: own ? "chat" : "lane", title: "Task", runId: "run", status: status, state: state,
                own: own, unread: unread, agentId: nil, agentName: nil)
            return tasksMarkMenu(TasksView(chatId: "chat", chatTitle: "Chat", cap: 2, tasks: [lane]), open: open)
        }
        XCTAssertTrue(marked("waits", "done", unread: false), "a question still waits even after it was read")
        XCTAssertTrue(marked("working", "blocked", unread: nil), "an open approval on a working task")
        XCTAssertTrue(marked("ended", "done", unread: true))
        XCTAssertFalse(marked("working", "running", unread: false))
        XCTAssertFalse(marked("ended", "done", unread: false))
        XCTAssertFalse(marked("waits", "done", unread: true, own: true, open: "lane"), "not the chat's own task")
        XCTAssertFalse(marked("working", "blocked", unread: false, open: "lane"), "not a sibling of the open lane")
        XCTAssertFalse(tasksMarkMenu(nil, open: "chat"))
    }

    func testTheQueueInTheMenuCountsOnlyRowsThatTheOpenedSheetShows() {
        let own: QueuedMessageView = QueuedMessageView(id: "q1", threadId: "thr_1", position: 1, text: "First", createdAt: 1, source: "ui")
        let lane: QueuedMessageView = QueuedMessageView(id: "q2", threadId: "thr_t", position: 1, text: "Second", createdAt: 2, source: "ui")
        let held: ThreadView = view([], lanes: [], queue: [lane], ownQueue: [own])
        let first: OutboxItem = OutboxItem(id: "o1", action: .removeQueued(thread: own.threadId, message: own.id), createdAt: 3)
        let second: OutboxItem = OutboxItem(id: "o2", action: .removeQueued(thread: lane.threadId, message: lane.id), createdAt: 4)
        XCTAssertEqual(shownQueue(in: held, leaving: [], outbox: [second]).map(\.id), ["q1"], "a removal is still on its way")
        XCTAssertTrue(shownQueue(in: held, leaving: [], outbox: [first, second]).isEmpty, "no menu line for an empty sheet")
        XCTAssertEqual(shownQueue(in: held, leaving: [], outbox: []).map(\.id), ["q1", "q2"], "a refused removal returns")
        XCTAssertTrue(shownQueue(in: held, leaving: [own.id], outbox: [second]).isEmpty, "the open sheet also hides its local removal")
    }

    func testWordsWaitingForATaskSayWhenItsQueueIsHeldAndTheChatsQueueHoldsThem() {
        let lane: RunRecord = run("run_t", in: "thr_t", "Book a table", at: 5, ended: 30)
        let words: [QueuedMessageView] = [
            QueuedMessageView(id: "que_1", threadId: "thr_t", position: 1, text: "For four", createdAt: 6, source: "ui"),
            QueuedMessageView(id: "que_2", threadId: "thr_t", position: 2, text: "By the window", createdAt: 7, source: "ui"),
        ]
        var held: ThreadView = view([], lanes: [lane], queue: words)
        XCTAssertEqual(queuedPlace(of: "que_2", in: chat(held)), .queued(position: 2))
        XCTAssertEqual(heldQueues(held), [])
        held.laneQueueHeld = ["thr_t"]
        XCTAssertEqual(queuedPlace(of: "que_2", in: chat(held)), .held(position: 2))
        XCTAssertEqual(heldQueues(held), ["thr_t"], "what the chat's Resume lets go on")
        XCTAssertEqual(chatQueue(held).map(\.id), ["que_1", "que_2"])
    }

    func testTheChatTellsWhatWasRefusedOfItsTasksAndATaskItsOwnAlone() {
        let family: ThreadView = view([], lanes: [], tasks: [task("thr_1", "Chat", run: "run_a", own: true), task("thr_t", "Book a table", run: "run_t")])
        XCTAssertEqual(toldOf("thr_1", family), ["thr_1", "thr_t"], "also once no message waits for the task")
        XCTAssertEqual(toldOf("thr_t", family), ["thr_t"], "a task's view names the whole family")
        XCTAssertEqual(toldOf("thr_1", nil), ["thr_1"])
    }

    func testARunOfTheChatStaysWholeAboveATaskAskedWhileItWorks() {
        let working: RunRecord = run("run_a", "A long job", at: 1, ended: nil)
        let lane: RunRecord = run("run_t", in: "thr_t", "Something else", at: 5, ended: nil)
        var made: ChatProjection = chat(view([working], lanes: [lane], tasks: [task("thr_t", "Something else", run: "run_t", state: "working", status: "running")]))
        made.runs["run_a"] = [event(3, "run_a", at: 9, "assistant", ["text": .string("Half way."), "step": .int(1)])]
            .reduce(RunTimeline()) { $0.adding($1) ?? $0 }
        XCTAssertEqual(rows(made), ["u:run_a", "a:3", "u:run_t", "task:run_t"])
        XCTAssertTrue(made.taskWorks)
    }

    func testWordsSentOnToATaskStandAtTheirTimeAndTheLineNamesTheTask() throws {
        let first: RunRecord = run("run_t", in: "thr_t", "Book a table", at: 5, ended: 8, says: "For how many?")
        let second: RunRecord = run("run_u", in: "thr_t", "For four", at: 20, ended: nil)
        let steer: EventRecord = event(70, "run_u", at: 22, "steer", ["text": .string("By the window"), "sent_as": .string("key_2")])
        let lane = task("thr_t", "Book a table", run: "run_u", state: "waits", status: "running")
        let made: ChatProjection = chat(view([], lanes: [first, second], shown: [ended(60, first), steer], tasks: [lane]))
        XCTAssertEqual(rows(made), ["u:run_t", "task:run_t", "r:run_t", "u:run_u", "task:run_u", "s:70"])
        XCTAssertEqual(try line("run_u", in: made), ChatTaskLine(run: "run_u", thread: "thr_t", title: "Book a table", phase: .waits))
        XCTAssertEqual(try line("run_t", in: made).phase, .done)
    }

    func testARunThatGoesOnIsToldByTheLineOfItsMessage() throws {
        let cut: RunRecord = run("run_t", in: "thr_t", "Book a table", at: 5, ended: 8, status: "failed")
        let resumed: RunRecord = run("run_u", in: "thr_t", "Book a table", at: 9, ended: 12, says: "Booked.", source: "resume")
        let made: ChatProjection = chat(view([], lanes: [cut, resumed], shown: [ended(60, cut), ended(61, resumed)]))
        XCTAssertEqual(rows(made), ["u:run_t", "task:run_t", "r:run_u"])
        XCTAssertEqual(try line("run_t", in: made), ChatTaskLine(run: "run_u", thread: "thr_t", title: nil, phase: .done))
    }

    func testAMessageSentToATaskShowsOnceInTheChatItWasTypedIn() {
        let item: OutboxItem = OutboxItem(
            id: "key_1", action: .message(thread: "thr_1", text: "Book it", images: [], uploaded: [], picks: .none), createdAt: 1)
        func sent(_ kind: String, run: String?, message: String?) -> AcceptedMessage? {
            var queue: QueueView = QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil)
            queue.routed = RoutedMessage(kind: kind, threadId: "thr_t", runId: run, messageId: message)
            return accepted(from: .delivered(item, queue: queue), at: 5, runsBefore: [], newestEventBefore: 0, drawsTasks: true)
        }
        let before: ChatProjection = chat(view([], lanes: []))
        let started: AcceptedMessage? = sent("new", run: "run_t", message: nil)
        XCTAssertEqual(started?.thread, "thr_1", "it stays where it was typed")
        XCTAssertEqual(started.flatMap { delivery(of: $0, in: before) }, .delivered)
        let lane: RunRecord = run("run_t", in: "thr_t", "Book it", at: 5, ended: nil)
        XCTAssertNil(started.flatMap { delivery(of: $0, in: chat(view([], lanes: [lane]))) }, "the task's own bubble takes its place")

        let waiting: QueuedMessageView = QueuedMessageView(id: "que_9", threadId: "thr_t", position: 4, text: "Book it", createdAt: 5, source: "ui")
        let queued: AcceptedMessage? = sent("queued", run: nil, message: "que_9")
        XCTAssertEqual(queued.flatMap { delivery(of: $0, in: chat(view([], lanes: [lane], queue: [waiting]))) }, .queued(position: 1))

        let steered: AcceptedMessage? = sent("steered", run: "run_t", message: nil)
        XCTAssertEqual(steered.flatMap { delivery(of: $0, in: chat(view([], lanes: [lane]))) }, .sentToRun)
        let steer: EventRecord = event(70, "run_t", at: 6, "steer", ["text": .string("Book it"), "sent_as": .string("key_1")])
        XCTAssertNil(steered.flatMap { delivery(of: $0, in: chat(view([], lanes: [lane], shown: [steer]))) })
    }

    func testWordsWaitingForATaskFromAnotherScreenAreDrawn() {
        let waiting: QueuedMessageView = QueuedMessageView(id: "que_9", threadId: "thr_t", position: 1, text: "Book it", createdAt: 5, source: "ui")
        var snapshot: EngineSnapshot = .empty
        snapshot.chats["thr_1"] = chat(view([], lanes: [], queue: [waiting]))
        XCTAssertEqual(
            snapshot.pending(in: "thr_1"),
            [PendingMessage(key: "que_9", text: "Book it", kind: .queue, at: 5, delivery: .queued(position: 1))])
        snapshot.accepted["key_1"] = AcceptedMessage(
            key: "key_1", thread: "thr_1", text: "Book it", kind: .queue, queuedId: "que_9", runId: nil, at: 5, runsBefore: [], newestEventBefore: 0)
        XCTAssertEqual(snapshot.pending(in: "thr_1").map(\.key), ["key_1"], "sent from this phone, it stands once")
    }

    func testAnEarlierPageBringsItsTasksAndARunOnBothPagesStandsOnce() {
        let long: RunRecord = run("run_t", in: "thr_t", "A long task", at: 3, ended: 20, says: "Done at last.")
        let old: RunRecord = run("run_s", in: "thr_s", "An old task", at: 4, ended: 6, says: "Old.")
        let newest: ThreadView = view([run("run_b", "Second", at: 10, ended: 11, says: "2")], lanes: [long], shown: [ended(60, long)], older: true)
        var made: ChatProjection = chat(newest)
        XCTAssertEqual(rows(made), ["u:run_b", "r:run_b", "r:run_t"], "what came before the oldest run held waits for its page")
        let page: ThreadView = view([run("run_a", "First", at: 1, ended: 2, says: "1")], lanes: [long, old], shown: [ended(59, old), ended(60, long)])
        made = ChatReducer.earlierLoaded(made, page: page, before: "run_b", connection: made.marks.connection)
        XCTAssertEqual(
            rows(made), ["u:run_a", "r:run_a", "u:run_t", "task:run_t", "u:run_s", "task:run_s", "r:run_s", "u:run_b", "r:run_b", "r:run_t"])
        // The window moves on: the runs that slid out of it stay, a task's too.
        let moved: ThreadView = view([run("run_c", "Third", at: 40, ended: 41, says: "3")], lanes: [], older: true)
        made = ChatReducer.viewLoaded(made, view: moved, connection: made.marks.connection).0
        XCTAssertEqual(rows(made).filter { $0.hasSuffix("run_t") }, ["u:run_t", "task:run_t", "r:run_t"])
    }

    func testATasksRunOfAnEarlierPageStaysUntilARewindTakesIt() {
        let second: RunRecord = run("run_b", "Second", at: 10, ended: 11)
        let old: RunRecord = run("run_s", in: "thr_s", "An old task", at: 4, ended: 6, says: "Old.")
        var made: ChatProjection = chat(view([second], lanes: [], older: true))
        // The page holds a run of a task and none of the chat's own.
        made = ChatReducer.earlierLoaded(
            made, page: view([], lanes: [old], shown: [ended(59, old)]), before: "run_b", connection: made.marks.connection)
        XCTAssertEqual(rows(made), ["u:run_s", "task:run_s", "r:run_s", "u:run_b"])
        XCTAssertFalse(made.hasEarlier)
        let third: RunRecord = run("run_c", "Third", at: 40, ended: 41)
        made = ChatReducer.viewLoaded(made, view: view([third], lanes: [], older: true), connection: made.marks.connection).0
        XCTAssertEqual(rows(made), ["u:run_s", "task:run_s", "r:run_s", "u:run_b", "u:run_c"], "what slid out of the window stands between them")
        XCTAssertFalse(made.hasEarlier, "what the page said is kept")
        // The owner went back in the chat: the window is all that is left of it.
        made = ChatReducer.viewLoaded(made, view: view([second], lanes: [], older: false), connection: made.marks.connection).0
        XCTAssertEqual(rows(made), ["u:run_b"])
    }

    func testAWaitingTasksArrivalOpensItsQuestionButWorkAndFinishedTasksStayInTheChat() throws {
        let cases: [(String, String, Bool?, Double?, TaskPhase, Bool)] = [
            ("blocked", "working", nil, nil, .waits, true), // Older Mac.
            ("running", "working", true, nil, .waits, true), // Newer Mac, card committed first.
            ("running", "working", false, nil, .working, false),
            ("done", "waits", nil, 10, .waits, false), // A question in the final answer is answered in the chat.
            ("done", "ended", nil, 10, .done, false),
            ("cancelled", "ended", nil, 10, .stopped, false),
            ("failed", "ended", nil, 10, .failed, false),
        ]
        for (status, state, flag, ended, phase, opens) in cases {
            let lane = run("run_t", in: "thr_t", "Write the invitation", at: 5, ended: ended, status: status)
            var summary = task("thr_t", "Write the invitation", run: "run_t", state: state, status: status)
            summary.waitingForOwner = flag
            let other = run("run_s", in: "thr_s", "Pick the date", at: 7, ended: nil, status: "blocked")
            let sibling = task("thr_s", "Pick the date", run: "run_s", state: "working", status: "blocked")
            let made = chat(view([], lanes: [lane, other], tasks: [summary, sibling]))
            let items = conversation(of: made, pending: [], streaming: false, context: .none)
            let active = Set(made.taskRunIdsAtWork)
            XCTAssertEqual(try line(lane.id, in: made).phase, phase, "\(status)/\(state)")
            XCTAssertEqual(
                arrivalPlace(TaskArrival(thread: lane.threadId, run: lane.id), in: items, atWork: active),
                ArrivalPlace(row: "task:run_t", opensSheet: opens), "\(status)/\(state)")
        }
    }

    func testAWorkingSiblingWaitingForTheOwnerMarksTheParentWithoutAddingAnAskToItsDock() {
        let own = run("run_own", "Read notes", at: 1, ended: 2)
        let cases: [(String, Bool?)] = [("blocked", nil), ("running", true)]
        for (status, flag) in cases {
            let lane = run("run_t", in: "thr_t", "Pick a colour", at: 5, ended: nil, status: status)
            var summary = task(lane.threadId, lane.goal, run: lane.id, state: "working", status: status)
            summary.waitingForOwner = flag
            for lanes: [RunRecord]? in [nil, [], [lane]] {
                let held = view([own], lanes: lanes, tasks: [summary])
                XCTAssertEqual(chatPhase(of: held), .waitingOnYou, "the parent's header tells the task's wait")
                XCTAssertEqual(held.asks.count, 0, "the actual card belongs to the task sheet")
                XCTAssertEqual(chat(held).taskRunIdsAtWork, [lane.id], "Stop remains available even when the current window has no lane line")
                XCTAssertEqual(capsuleTaskCount(held.tasks), 1)
                XCTAssertTrue(tasksMarkMenu(held.tasks, open: "thr_1"))
            }
        }
        let ordinary = task("thr_t", "Count pages", run: "run_t", state: "working", status: "running")
        XCTAssertEqual(chatPhase(of: view([own], lanes: nil, tasks: [ordinary])), .done, "plain sibling work is not an owner wait")
        let finished = task("thr_t", "Pick a colour", run: "run_t", state: "waits", status: "done")
        XCTAssertEqual(chatPhase(of: view([own], lanes: [], tasks: [finished])), .done, "the finished answer stands in the chat")
        let stale = run("run_old", in: "thr_t", "Earlier work", at: 3, ended: nil, status: "running")
        XCTAssertTrue(chat(view([own], lanes: [stale], tasks: [finished])).taskRunIdsAtWork.isEmpty,
                      "an older working line must not override its task's current finished summary")
    }

    func testAMessageIsGoneBackToOnlyWhereNoWorkingTaskGoesOutWithIt() {
        let asked = run("run_own", "Read notes", at: 10, ended: 12)
        let cases: [(Double, Double?, Bool)] = [(5, nil, false), (11, nil, true), (11, 13, false)]
        for (began, ended, waits) in cases {
            let status = ended == nil ? "running" : "done"
            let lane = run("run_t", in: "thr_t", "Count pages", at: began, ended: ended, status: status)
            let summary = task("thr_t", "Count pages", run: "run_t", state: ended == nil ? "working" : "ended", status: status)
            XCTAssertEqual(chat(view([asked], lanes: [lane], tasks: [summary])).rewindWaits(for: asked), waits, "\(began) \(status)")
        }
        let working = run("run_two", "Go on", at: 14, ended: nil)
        XCTAssertTrue(chat(view([asked, working], lanes: [], tasks: [])).rewindWaits(for: asked))
    }

    func testAStaleWaitDoesNotChangeThePhaseOfAFinishedRunOrItsSuccessor() {
        let waiting = task("thr_t", "Write the invitation", run: "run_old", state: "working", status: "blocked")
        let tasks = TasksView(chatId: "thr_1", chatTitle: "Chat", cap: 3, tasks: [waiting])
        let finished = run("run_old", in: "thr_t", "Write the invitation", at: 5, ended: 10)
        let next = run("run_next", in: "thr_t", "Send me a copy", at: 12, ended: nil)
        XCTAssertEqual(taskPhase(of: finished, in: tasks), .done)
        XCTAssertEqual(taskPhase(of: next, in: tasks), .working)
    }

    func testAnArrivalStandsAtTheTasksLineWithItsSheetOnlyWhileItWaits() {
        let items: [TranscriptItem] = [
            .task(id: "task:run_t", line: ChatTaskLine(run: "run_t", thread: "thr_t", title: nil, phase: .done)),
            .task(id: "task:run_w", line: ChatTaskLine(run: "run_w2", thread: "thr_w", title: nil, phase: .waits)),
        ]
        let working: Set<String> = ["run_w2"]
        XCTAssertEqual(
            arrivalPlace(TaskArrival(thread: "thr_t", run: "run_t"), in: items, atWork: working), ArrivalPlace(row: "task:run_t", opensSheet: false))
        XCTAssertEqual(
            arrivalPlace(TaskArrival(thread: "thr_w", run: "run_w"), in: items, atWork: working), ArrivalPlace(row: "task:run_w", opensSheet: true),
            "a run that went on as another one still stands at the line of its message")
        XCTAssertEqual(
            arrivalPlace(TaskArrival(thread: "thr_w", run: "run_w2"), in: items, atWork: []), ArrivalPlace(row: "task:run_w", opensSheet: false),
            "a task that ended with a question asks in the chat, where it is answered")
        let twice: [TranscriptItem] = [
            .task(id: "task:run_1", line: ChatTaskLine(run: "run_2", thread: "thr_t", title: nil, phase: .done)),
            .task(id: "task:run_3", line: ChatTaskLine(run: "run_3", thread: "thr_t", title: nil, phase: .done)),
        ]
        XCTAssertEqual(
            arrivalPlace(TaskArrival(thread: "thr_t", run: "run_1"), in: twice, atWork: []), ArrivalPlace(row: "task:run_1", opensSheet: false),
            "and not at the task's next message")
        XCTAssertEqual(
            arrivalPlace(TaskArrival(thread: "thr_t", run: "run_0"), in: twice, atWork: []), ArrivalPlace(row: "task:run_3", opensSheet: true),
            "a run that no line held tells is read in the task's own screen")
        XCTAssertEqual(
            arrivalPlace(TaskArrival(thread: "thr_old", run: "run_o"), in: items, atWork: working), ArrivalPlace(row: nil, opensSheet: true),
            "a chat that draws no line of the task shows its own screen")
    }

    func testSplitAndHoldHistoryIsTheSameLiveReopenedAndOverlapping() {
        let own: RunRecord = run("run_a", "Find a table", at: 1, ended: nil)
        let split: EventRecord = event(2, own.id, at: 2, "started_beside", [
            "thread_id": .string("thr_child"), "run_id": .string("not_the_thread"), "text": .string("Do not show this payload")])
        let held: EventRecord = event(3, own.id, at: 3, "reaction_hold", ["step": .int(1)])
        let resumed: EventRecord = event(5, own.id, at: 5, "reaction_hold_ended", ["reason": .string("message")])
        let events: [EventRecord] = [
            split, held, event(4, own.id, at: 4, "reaction_hold", [:]), resumed,
            event(6, own.id, at: 6, "reaction_hold_ended", ["reason": .string("released")]),
            event(7, own.id, at: 7, "reaction_hold", [:]), event(8, own.id, at: 8, "reaction_hold_ended", ["reason": .string("released")]),
            event(9, own.id, at: 9, "reaction_hold", [:]), event(10, own.id, at: 10, "reaction_hold_ended", ["reason": .string("lapsed")]),
            event(11, own.id, at: 11, "started_beside", ["run_id": .string("not_a_chat")])]
        let reopened: ThreadView = view([own], lanes: [], shown: events + [split])
        var live: ChatProjection = chat(view([own], lanes: []))
        for record in events.reversed() {
            live = ChatReducer.frame(live, .event(record), connection: live.marks.connection).0
        }
        let overlap: ChatProjection = ChatReducer.viewLoaded(live, view: reopened, connection: live.marks.connection).0
        for projection in [live, chat(reopened), overlap] {
            let ids: [String] = ["u:run_a", "beside:2", "hold:3", "hold:5", "hold:7", "hold:8", "hold:9"]
            XCTAssertEqual(rows(projection), ids)
            for mode in ToolCallMode.allCases {
                let items: [TranscriptItem] = transcript(of: projection, pending: [], mode: mode, streaming: false, context: .none)
                XCTAssertEqual(items.map(\.id), ids, "\(mode)")
                XCTAssertTrue(items.contains(.startedBeside(id: "beside:2", thread: "thr_child")))
                XCTAssertTrue(items.contains(.taskHold(id: "hold:3", held: true)))
                XCTAssertTrue(items.contains(.taskHold(id: "hold:5", held: false)))
            }
        }
        XCTAssertEqual(chat(reopened).runs[own.id]?.cursor ?? 0, 0, "sparse history is not a replay cursor")
    }

    // The single-note forms of reaction_words.steer_note and RELEASE_NOTE, with the wire fields from steer_event.
    private let holdNote: String = "[system note] The owner reacted ✋ to your message «Checking trains»: hold on. Do nothing more until they write to you. A reaction is no approval of a step: whatever needs their yes still asks."
    private let releaseNote: String = "[system note] The owner took back their ✋ on your message «Checking trains»: go on with what you were doing. A reaction is no approval of a step: whatever needs their yes still asks."
    private let queuedRelease: String = "[system note] The owner wrote in this chat; their message waits in its queue for after this run. Go on with what you were doing."
    private let mixedNote: String = "[system note] The owner reacted to several of your messages:\n- 👎 on «The late train»: that is not right. Reconsider it and change course; ask them if you cannot tell what is wrong.\n- ✋ on «Checking trains»: hold on. Do nothing more until they write to you.\nA reaction is no approval of a step: whatever needs their yes still asks."

    private func reactionSteer(_ id: Int, run: String, reaction: String, text: String) -> EventRecord {
        event(id, run, at: Double(id), "steer", ["reaction": .string(reaction), "vouches": .bool(false), "tainted": .bool(false),
            "text": .string(text), "files": .array([])])
    }

    func testTypedHoldHistoryReplacesOnlyItsStandaloneReactionNotesInEitherOrder() {
        let own = run("run_a", "Find a table", at: 1, ended: nil)
        for typedFirst in [false, true] {
            for release in [releaseNote, queuedRelease] {
                let held = event(typedFirst ? 2 : 4, own.id, at: 4, "reaction_hold", ["step": .int(1)])
                let released = event(typedFirst ? 8 : 10, own.id, at: 10, "reaction_hold_ended", ["reason": .string("released")])
                let history: [EventRecord] = [held, released]
                let steers = [reactionSteer(typedFirst ? 4 : 2, run: own.id, reaction: "hold", text: holdNote),
                              reactionSteer(typedFirst ? 10 : 8, run: own.id, reaction: "release", text: release)]
                let extras = [event(3, own.id, at: 3, "reaction_added", [:]), event(9, own.id, at: 9, "reaction_removed", [:])]
                let reopened = chat(view([own], lanes: [], shown: history))
                let live = ChatProjection.drawn(view: view([own], lanes: []), events: history + steers + extras, freshness: .live)
                XCTAssertEqual(rows(live), rows(reopened), "either producer ordering, with standalone notes")
                XCTAssertEqual(rows(live), ["u:run_a", "hold:\(held.id)", "hold:\(released.id)"])
                let overlap = ChatProjection.drawn(view: view([own], lanes: [], shown: history), events: steers + extras, freshness: .live)
                for mode in ToolCallMode.allCases {
                    XCTAssertEqual(transcript(of: overlap, pending: [], mode: mode, streaming: false, context: .none).map(\.id), rows(reopened))
                }
            }
        }
    }

    func testAnUnmatchedOrMixedReactionNoteAndTheOwnersOwnWordsRemain() {
        let own = run("run_a", "Find a table", at: 1, ended: nil)
        let unmatched = reactionSteer(2, run: own.id, reaction: "hold", text: holdNote)
        let quiet = reactionSteer(3, run: own.id, reaction: "quiet", text: "The owner liked this.")
        let mixed = reactionSteer(4, run: own.id, reaction: "hold", text: mixedNote)
        let held = event(5, own.id, at: 5, "reaction_hold", [:])
        let message = event(6, own.id, at: 6, "steer", ["text": .string("Morning, please"), "files": .array([])])
        let released = event(7, own.id, at: 7, "reaction_hold_ended", ["reason": .string("message")])
        let noHold = ChatProjection.drawn(view: view([own], lanes: []), events: [unmatched], freshness: .live)
        XCTAssertEqual(rows(noHold), ["u:run_a", "n:2"], "a model without an actual hold still keeps its original reaction note")
        let live = ChatProjection.drawn(view: view([own], lanes: []), events: [unmatched, quiet, mixed, held, message, released], freshness: .live)
        XCTAssertEqual(rows(live), ["u:run_a", "n:2", "n:3", "n:4", "hold:5", "s:6", "hold:7"])
        let shown = conversation(of: live, pending: [], streaming: false, context: .none)
        XCTAssertTrue(shown.contains(.note(id: "n:4", text: mixedNote)), "the other reaction's words are not the hold's to hide")

        let queuedWords = event(4, own.id, at: 4, "steer", ["reaction": .string("hold"), "vouches": .bool(false),
            "owner_text": .string("My own words"), "text": .string(holdNote), "files": .array([])])
        let otherSource = event(4, own.id, at: 4, "steer", ["reaction": .string("hold"), "vouches": .bool(false),
            "source": .string("other"), "text": .string(holdNote), "files": .array([])])
        for record in [queuedWords, otherSource] {
            let protected = ChatProjection.drawn(view: view([own], lanes: []), events: [record, held], freshness: .live)
            XCTAssertEqual(rows(protected), ["u:run_a", "n:4", "hold:5"], "other text or another source is not a standalone companion")
        }
    }

    func testSparseTaskHistoryRecoversARecordSkippedAsADefectiveFrame() {
        let own = run("run_a", "Find a table", at: 1, ended: nil)
        let held = event(11, own.id, at: 2, "reaction_hold", [:])
        let released = event(12, own.id, at: 3, "reaction_hold_ended", ["reason": .string("message")])
        var made = chat(view([own], lanes: []))
        made = ChatReducer.frame(made, .defect(id: held.id, kind: held.kind), connection: made.marks.connection).0
        made = ChatReducer.frame(made, .event(released), connection: made.marks.connection).0
        XCTAssertTrue(made.runs[own.id]?.ids.contains(held.id) == true)
        XCTAssertNil(made.runs[own.id]?.event(id: held.id))
        XCTAssertEqual(rows(made), ["u:run_a"], "the release alone is not a pair")
        let viewWithHistory = view([own], lanes: [], shown: [held, released])
        made = ChatReducer.viewLoaded(made, view: viewWithHistory, connection: made.marks.connection).0
        XCTAssertEqual(rows(made), ["u:run_a", "hold:11", "hold:12"])
        XCTAssertNil(made.runs[own.id]?.event(id: held.id), "sparse recovery never edits the stream timeline")
        XCTAssertEqual(made.runs[own.id]?.cursor, released.id)
    }

    func testHoldStateIsPerRunAndOnlyAnInlineLinkCanReplaceASplitLink() {
        let first = run("run_a", "First", at: 1, ended: nil)
        let lane = run("run_t", in: "thr_t", "Second", at: 5, ended: nil)
        let events = [
            event(10, first.id, at: 2, "reaction_hold", [:]),
            event(11, first.id, at: 5, "started_beside", ["thread_id": .string("thr_t")]),
            event(12, lane.id, at: 6, "reaction_hold_ended", ["reason": .string("released")]),
            event(13, lane.id, at: 7, "reaction_hold", [:])]
        let tasks = [task("thr_t", "Second", run: lane.id)]
        XCTAssertEqual(rows(chat(view([first], lanes: [lane], shown: events, tasks: tasks))),
                       ["u:run_a", "hold:10", "u:run_t", "task:run_t", "hold:13"])
        XCTAssertEqual(rows(chat(view([first], lanes: [], shown: events, tasks: tasks))),
                       ["u:run_a", "hold:10", "beside:11"], "a summary without a drawn task line is not a link in the chat")
    }

    func testTheChatOnScreenMarksItsTasksSeenAndHidesTheNoteOfTheirEnd() {
        let lane: RunRecord = run("run_t", in: "thr_t", "Book a table", at: 5, ended: 8, says: "Booked.")
        let reader: RunRecord = run("run_a", "Next", at: 9, ended: 10, says: "Yes.")
        let note: [String: JSONValue] = [
            "text": .string("[system note] ..."), "of_dot": .bool(true), "source": .string(taskResultSource), "shown": .string("“Book a table” with Dot"),
            "task_thread_id": .string("thr_t"),
        ]
        let tasks: [ChatTaskView] = [task("thr_1", "Chat", run: "run_a", own: true), task("thr_t", "Book a table", run: "run_t", unread: true)]
        func drawn(_ lanes: [RunRecord]?) -> ChatProjection {
            var made: ChatProjection = chat(view([reader], lanes: lanes, shown: [ended(60, lane)], tasks: tasks))
            made.runs["run_a"] = [event(80, "run_a", at: 9, "steer", note), ended(81, reader)].reduce(RunTimeline()) { $0.adding($1) ?? $0 }
            return made
        }
        XCTAssertEqual(rows(drawn([lane])), ["u:run_t", "task:run_t", "r:run_t", "u:run_a", "r:run_a"])
        XCTAssertEqual(rows(drawn(nil)), ["u:run_a", "n:80", "r:run_a"], "an older Mac tells no runs of the tasks: as before")
        XCTAssertEqual(drawn([lane]).view.map(lanesToMarkSeen), ["thr_t"])
        XCTAssertEqual(drawn(nil).view.map(lanesToMarkSeen), [])
    }
}
