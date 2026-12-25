import XCTest

@testable import DotEngine

/// A chat's tasks as rows of the chat they were asked in (item 4045).
final class ChatTaskRowsTests: XCTestCase {
    private func run(
        _ id: String, in thread: String = "thr_1", _ goal: String, at: Double, ended: Double?, status: String = "done", says: String = "", source: String = "ui"
    ) -> RunRecord {
        RunRecord(
            id: id, threadId: thread, goal: goal, mode: "task", model: "m", status: ended == nil ? "running" : status, createdAt: at, finishedAt: ended,
            result: says, parentRunId: nil, source: source, effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func event(_ id: Int, _ run: String, at: Double, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: run, ts: at, kind: kind, data: data)
    }

    private func ended(_ id: Int, _ run: RunRecord) -> EventRecord {
        event(id, run.id, at: run.finishedAt ?? 0, "run_finished", ["status": .string(run.status), "result": .string(run.result)])
    }

    private func task(_ thread: String, _ title: String, run: String, state: String = "ended", unread: Bool = false, own: Bool = false) -> ChatTaskView {
        ChatTaskView(threadId: thread, title: title, runId: run, status: "done", state: state, own: own, unread: unread, agentId: nil, agentName: nil)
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
        var made: ChatProjection = chat(view([working], lanes: [lane], tasks: [task("thr_t", "Something else", run: "run_t", state: "working")]))
        made.runs["run_a"] = [event(3, "run_a", at: 9, "assistant", ["text": .string("Half way."), "step": .int(1)])]
            .reduce(RunTimeline()) { $0.adding($1) ?? $0 }
        XCTAssertEqual(rows(made), ["u:run_a", "a:3", "u:run_t", "task:run_t"])
        XCTAssertTrue(made.taskWorks)
    }

    func testWordsSentOnToATaskStandAtTheirTimeAndTheLineNamesTheTask() throws {
        let first: RunRecord = run("run_t", in: "thr_t", "Book a table", at: 5, ended: 8, says: "For how many?")
        let second: RunRecord = run("run_u", in: "thr_t", "For four", at: 20, ended: nil)
        let steer: EventRecord = event(70, "run_u", at: 22, "steer", ["text": .string("By the window"), "sent_as": .string("key_2")])
        let made: ChatProjection = chat(
            view([], lanes: [first, second], shown: [ended(60, first), steer], tasks: [task("thr_t", "Book a table", run: "run_u", state: "waits")]))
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
