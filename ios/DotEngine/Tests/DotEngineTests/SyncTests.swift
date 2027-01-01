import Foundation
import XCTest

@testable import DotEngine

/// The engine against the fake daemon of the new contract: one test per gap of R-e (§3: #1, #3, #4, #5, #10) and per path
/// of plan §9, with the supervisor's numbers (R-f §4 #3). The clock is moved by hand; nothing sleeps.
final class SyncTests: XCTestCase {
    private var folder: URL!
    private var daemon: FakeDaemon!
    private var rig: Rig!

    override func setUp() async throws {
        folder = scratchFolder()
        daemon = FakeDaemon(version: "1.0")
        daemon.addChat("thr_1", title: "Book the dentist")
        daemon.addRun("run_1", thread: "thr_1", goal: "Book the dentist", status: "running", parent: nil)
        rig = Rig(daemon: daemon, folder: folder)
    }

    override func tearDown() async throws {
        await rig.supervisor.stop()
        try? FileManager.default.removeItem(at: folder)
    }

    /// Starts the engine and opens `thr_1` until it is live and both streams can be broken.
    private func openLive() async throws -> EngineSnapshot {
        await rig.supervisor.start()
        await rig.supervisor.openChat("thr_1")
        let live: EngineSnapshot = try await snapshot(of: rig.store, "the chat is live") {
            $0.chats["thr_1"]?.freshness == .live && $0.list.freshness == .live
        }
        try await bothStreamsRegistered()
        return live
    }

    /// The fake may deliver HTTP headers before it registers the stream that `dropStreams` and `pushRaw` use, so a chat
    /// is live a moment before its stream can be broken.
    private func bothStreamsRegistered() async throws {
        try await daemonState(daemon, "both streams registered") {
            $0.openStreams(of: "/api/threads/stream") == 1 && $0.openStreams(of: "/api/threads/thr_1/stream") == 1
        }
    }

    /// Item 4255: a compressed stream reaches the phone in many small pieces, so one burst of the Mac's frames (a link
    /// that stalled) is hundreds of them: a reader that is behind still gets every one.
    func testABurstOfManySmallPiecesDoesNotEndTheStream() async throws {
        let stream: AsyncThrowingStream<ThreadWireChunk, any Error> = daemon.api().openStream(path: "/api/threads/stream", query: [], headers: [:])
        var chunks: AsyncThrowingStream<ThreadWireChunk, any Error>.Iterator = stream.makeAsyncIterator()
        _ = try await chunks.next()
        try await daemonState(daemon, "the stream is registered") { $0.openStreams == 1 }
        // Written apart, so that URLSession hands each over on its own; nothing is read until all are written.
        for _ in 0..<600 {
            daemon.pushRaw(": keepalive\n\n", thread: nil)
            try await Task.sleep(for: .milliseconds(1))
        }
        var bytes: Int = 0
        while bytes < 600 * 13, case .data(let data)? = try await chunks.next() { bytes += data.count }
        XCTAssertEqual(bytes, 600 * 13)
    }

    /// Item 4456: the older steps of a long task come after its newest ones and are shown once all are there. Each of them
    /// drew the whole chat again though nothing on it changed; now the store tells of them once.
    func testTheOlderStepsOfALongTaskAreToldTogether() async throws {
        actor Told {
            private(set) var count: Int = 0
            private(set) var last: EngineSnapshot?
            func took(_ next: EngineSnapshot) { (count, last) = (count + 1, next) }
        }
        let store: SyncStore = rig.store
        await store.chatOpened("thr_1")
        let told: Told = Told()
        let reading: Task<Void, Never> = Task { for await next in await store.updates() { await told.took(next) } }
        defer { reading.cancel() }
        var connection: Int = 0
        func connect() async {
            connection = await store.chatOpening("thr_1").0
            await store.chatOpened("thr_1", connection: connection)
        }
        func sent(to id: Int?) async { _ = await store.chatFrame("thr_1", .historySent(HistorySent(runId: "run_1", sentTo: id)), connection: connection) }
        func steps(_ ids: ClosedRange<Int>) async {
            for id in ids {
                let event: EventRecord = EventRecord(id: id, runId: "run_1", ts: Double(id), kind: "assistant", data: ["step": .int(id)])
                _ = await store.chatFrame("thr_1", .event(event), connection: connection)
                await settle()
            }
        }
        /// How often the screens were told so far.
        func tellings() async -> Int {
            await settle()
            return await told.count
        }
        await connect()
        await sent(to: 0)
        await steps(101...105)
        let opened: Int = await tellings()
        await steps(1...50)
        await sent(to: 50)
        let half: Int = await tellings()
        XCTAssertEqual(half, opened, "nothing on the chat changed")
        // Cut there, the stream says again how far it came and sends the newest steps again.
        await connect()
        let again: Int = await tellings()
        await sent(to: 50)
        await steps(101...105)
        await steps(51...100)
        let filled: Int = await tellings()
        XCTAssertEqual(filled, again, "nor for steps the phone holds")
        await steps(106...106)
        let news: Int = await tellings()
        XCTAssertEqual(news, again + 1, "a new step is told at once")
        await sent(to: nil)
        let whole: Int = await tellings()
        XCTAssertEqual(whole, again + 2, "and the older ones once none is missing")
        let last: EngineSnapshot? = await told.last
        XCTAssertEqual(last?.chats["thr_1"]?.runs["run_1"]?.events.map(\.id), Array(1...106))
    }

    /// Item 1849: the chat a new chat's first message started is kept by its outbox key for the session, and its words
    /// stay the chat's overlay even when the list already holds its row as the daemon's answer comes (that dropped them,
    /// and the chat opened on "Syncing…" until its picture was read).
    func testANewChatsThreadAndWordsAreKeptWhenTheListHasItsRowFirst() async throws {
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "the list is live") { $0.list.freshness == .live && $0.list.rows.contains { $0.summary.id == "thr_1" } }
        let item: OutboxItem = OutboxItem(id: "key_new", action: .newChat(text: "Book the dentist", images: [], uploaded: [], start: nil, agent: nil), createdAt: 1)
        let run: RunRecord = RunRecord(
            id: "run_1", threadId: "thr_1", goal: "Book the dentist", mode: "task", model: "m", status: "running", createdAt: 1, finishedAt: nil,
            result: "", parentRunId: nil, source: "phone", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        await rig.store.outcome(.started(item, run: run))
        let kept: EngineSnapshot = try await snapshot(of: rig.store, "the started chat is named") { $0.startedChats["key_new"] != nil }
        XCTAssertEqual(kept.startedChats["key_new"], "thr_1")
        XCTAssertEqual(kept.pending(in: "thr_1").map(\.text), ["Book the dentist"], "the owner's words stay until the chat shows them")
    }

    // MARK: Live words

    /// The owner's report of 2026-11-25: a step's thinking and its words stream as they are written, each delta drawn on
    /// its own (no burst at the end), and the capsule's word follows what the run does. 25 thinking deltas, then 25 of
    /// words, each awaited in the transcript before the next is sent.
    func testFiftyDeltasRenderOneByOneThinkingThenWords() async throws {
        _ = try await openLive()
        let draw: @Sendable (EngineSnapshot) -> [TranscriptItem] = { snap in
            transcript(of: snap.chats["thr_1"]!, pending: [], mode: .showAll, streaming: true, context: .none)
        }
        for index in 1...25 {
            daemon.thinking("run_1", "t\(index) ", step: 1)
            let snap: EngineSnapshot = try await snapshot(of: rig.store, "thinking delta \(index) drawn") { snap in
                draw(snap).contains { if case .thought(_, let text, true) = $0 { text.hasSuffix("t\(index) ") } else { false } }
            }
            XCTAssertEqual(activity(of: snap.chats["thr_1"]!, run: "run_1"), .thinking)
            XCTAssertTrue(transcript(of: snap.chats["thr_1"]!, pending: [], mode: .zen, streaming: true, context: .none).allSatisfy {
                if case .thought = $0 { false } else { true }
            }, "Zen draws no thinking")
        }
        for index in 1...25 {
            daemon.delta("run_1", "w\(index) ", step: 1)
            let snap: EngineSnapshot = try await snapshot(of: rig.store, "word delta \(index) drawn") { snap in
                draw(snap).contains { if case .answer(_, let text, true, nil) = $0 { text.hasSuffix("w\(index) ") } else { false } }
            }
            XCTAssertEqual(activity(of: snap.chats["thr_1"]!, run: "run_1"), .writing)
            XCTAssertTrue(transcript(of: snap.chats["thr_1"]!, pending: [], mode: .zen, streaming: true, context: .none).contains {
                if case .answer(_, _, true, _) = $0 { true } else { false }
            }, "Zen streams the words too")
        }
        // The step is stored: the live rows give way to the stored thought and words, under the same thought id.
        daemon.say("run_1", "assistant", ["step": .int(1), "text": .string("Booked."), "thinking": .string("stored thought"), "tool_calls": .array([])])
        let stored: EngineSnapshot = try await snapshot(of: rig.store, "the step stored") { $0.chats["thr_1"]?.writing.isEmpty == true && $0.chats["thr_1"]?.thinking.isEmpty == true }
        XCTAssertEqual(draw(stored).compactMap { if case .thought(let id, let text, let live) = $0 { "\(id) \(text) \(live)" } else { nil } }, ["th:run_1:1 stored thought false"])
        XCTAssertNil(activity(of: stored.chats["thr_1"]!, run: "run_1"))
    }

    // MARK: R-e gaps

    /// R-e #3: the stream breaks, the queue changes meanwhile with no word on any stream; the stream comes back and the
    /// queue is read again, not left stale.
    func testAQueueChangedWhileTheStreamWasBrokenIsReadAgainWhenItComesBack() async throws {
        daemon.setQueueSilently("thr_1", texts: ["m1"])
        let first: EngineSnapshot = try await openLive()
        XCTAssertEqual(first.chats["thr_1"]?.view?.queue.messages.map(\.text), ["m1"])
        let views: Int = daemon.count("GET", "/api/threads/thr_1/view")
        let sleeps: Int = rig.clock.askedCount
        daemon.dropStreams()
        _ = try await snapshot(of: rig.store, "not live after the break") { $0.chats["thr_1"]?.freshness == .cached }
        daemon.setQueueSilently("thr_1", texts: [])
        try await rig.clock.advancePastSleep(of: 0.5, count: 2, since: sleeps)
        let back: EngineSnapshot = try await snapshot(of: rig.store, "live again with the queue read") {
            $0.chats["thr_1"]?.freshness == .live && $0.chats["thr_1"]?.view?.queue.messages.isEmpty == true
        }
        XCTAssertEqual(back.chats["thr_1"]?.view?.queue.messages, [])
        XCTAssertGreaterThan(daemon.count("GET", "/api/threads/thr_1/view"), views, "the view was read again")
    }

    /// R-e #4: the list's stream fell behind (`resync`): the list is read again; and a chat's stream that lost events
    /// tells the chat's revision (`thread_changed`), which reads the chat's view again.
    func testAResyncReadsTheListAgainAndALostChangeOfAChatReadsItsView() async throws {
        _ = try await openLive()
        let lists: Int = daemon.count("GET", "/api/threads/view")
        daemon.pushRaw("event: resync\ndata: {}\n\n", thread: nil)
        try await daemonState(daemon, "the list read again") { $0.count("GET", "/api/threads/view") > lists }
        daemon.setQueueSilently("thr_1", texts: ["queued while the bus dropped events"])
        daemon.bump("thr_1", tell: true)
        let after: EngineSnapshot = try await snapshot(of: rig.store, "the queue read again") {
            $0.chats["thr_1"]?.view?.queue.messages.first?.text == "queued while the bus dropped events" && $0.chats["thr_1"]?.freshness == .live
        }
        XCTAssertEqual(after.chats["thr_1"]?.view?.queue.messages.count, 1)
    }

    /// Item 3666: the list read asked before "Show more" and answered after it does not shrink the list again.
    func testAnOlderSmallerListReadDoesNotTakeTheNewChatsAway() async throws {
        _ = try await openLive()
        for number: Int in 2...5 { _ = daemon.addChat("thr_\(number)", title: "Chat \(number)") }
        let lists: Int = daemon.count("GET", "/api/threads/view")
        daemon.parkRequests(endingIn: ["/api/threads/view"])
        await rig.supervisor.showMoreChats(limit: 2)
        for _ in 0..<500 where daemon.parkedCount != 1 { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(daemon.parkedCount, 1, "the smaller read waits for its answer")
        daemon.parkRequests(endingIn: [])
        await rig.supervisor.showMoreChats(limit: 4)
        _ = try await snapshot(of: rig.store, "the larger list shows") { $0.list.rows.count == 4 }
        daemon.releaseParked()
        try await daemonState(daemon, "the smaller read is answered") { $0.count("GET", "/api/threads/view") == lists + 2 }
        try await Task.sleep(for: .milliseconds(200))
        let after: EngineSnapshot = await rig.store.snapshot
        XCTAssertEqual(after.list.rows.count, 4, "the older read changes nothing")
        XCTAssertEqual(after.list.freshness, .live)
    }

    /// Item 3709: a chat that changed between the list's read and the stream's start is told on no stream. The stream's
    /// first word names the newest revision, and a list read at an older one is read again on the same connection.
    func testAChangeBetweenTheListsReadAndItsStreamShowsWithoutAReconnect() async throws {
        _ = try await openLive()
        let opens: Int = daemon.count("GET", "/api/threads/stream")
        let lists: Int = daemon.count("GET", "/api/threads/view")
        daemon.synchronizeList()
        daemon.rename("thr_1", to: "Renamed in the gap", tell: false)
        daemon.synchronizeList()
        _ = try await snapshot(of: rig.store, "the new title shows on a live list") {
            $0.list.rows.first?.summary.title == "Renamed in the gap" && $0.list.freshness == .live
        }
        XCTAssertEqual(daemon.count("GET", "/api/threads/stream"), opens, "on the same stream")
        XCTAssertEqual(daemon.count("GET", "/api/threads/view"), lists + 1, "a list that is not behind is not read again")
    }

    /// Item 3709: a list read that ends behind the stream's first word is read again, once, and is live only then.
    func testAListReadThatEndsBehindTheStreamsFirstWordIsReadAgain() {
        var (list, _) = ListReducer.opening(ListProjection(), connection: 1)
        let connection: Int = list.marks.connection
        list = ListReducer.opened(ListReducer.asked(list), connection: connection)
        let word: StreamFrame = .synchronized(Synchronized(revision: 7, runs: [:]))
        var effects: [ListEffect]
        (list, effects) = ListReducer.frame(list, word, connection: connection)
        XCTAssertEqual(effects, [], "the read on its way tells")
        (list, effects) = ListReducer.loaded(list, view: ThreadsView(revision: 6, threads: []), connection: connection)
        XCTAssertEqual(effects, [.readList])
        XCTAssertNotEqual(list.freshness, .live)
        (list, effects) = ListReducer.loaded(ListReducer.asked(list), view: ThreadsView(revision: 7, threads: []), connection: connection)
        XCTAssertEqual(effects, [.wakeOutbox])
        XCTAssertEqual(list.freshness, .live)
    }

    /// Item 3709: a list read that fails while its stream stays open is tried again; no stream would ask for it.
    func testAListReadThatFailsOnAnOpenStreamIsTriedAgain() async throws {
        _ = try await openLive()
        let opens: Int = daemon.count("GET", "/api/threads/stream")
        let sleeps: Int = rig.clock.askedCount
        daemon.failNext("GET", path: "/api/threads/view", status: 500, body: "{}")
        daemon.rename("thr_1", to: "Renamed", tell: true)
        try await rig.clock.advancePastSleep(of: 0.5, count: 1, since: sleeps)
        _ = try await snapshot(of: rig.store, "the new title shows") { $0.list.rows.first?.summary.title == "Renamed" }
        XCTAssertEqual(daemon.count("GET", "/api/threads/stream"), opens, "on the same stream")
    }

    /// Item 3843: a key refused while the retry of an earlier failure waits is not asked again when that wait ends; the
    /// next change asks as before.
    func testARefusedKeyStopsTheRetryThatAnEarlierFailureStarted() async throws {
        _ = try await openLive()
        for status in [401, 403] {
            let sleeps: Int = rig.clock.askedCount
            daemon.failNext("GET", path: "/api/threads/view", status: 500, body: "{}")
            daemon.rename("thr_1", to: "First \(status)", tell: true)
            try await rig.clock.waitForSleep(of: 0.5, count: 1, since: sleeps)
            let lists: Int = daemon.count("GET", "/api/threads/view")
            daemon.failNext("GET", path: "/api/threads/view", status: status, body: "{}")
            daemon.rename("thr_1", to: "Second \(status)", tell: true)
            try await daemonState(daemon, "the list is asked with the refused key") { $0.count("GET", "/api/threads/view") == lists + 1 }
            _ = try await snapshot(of: rig.store, "the refusal is read") { !$0.list.marks.viewInFlight }
            rig.clock.advance(0.5)
            // The wait ends on the engine's own actors: a request it would send is on the wire well within this.
            try await Task.sleep(for: .milliseconds(200))
            XCTAssertEqual(daemon.count("GET", "/api/threads/view"), lists + 1, "no clock asks again after \(status)")
            daemon.rename("thr_1", to: "Third \(status)", tell: true)
            _ = try await snapshot(of: rig.store, "the next change is read") { $0.list.rows.first?.summary.title == "Third \(status)" }
            XCTAssertEqual(daemon.count("GET", "/api/threads/view"), lists + 2)
        }
    }

    private func change(at revision: Int) -> StreamFrame {
        .threadChanged(ThreadChanged(threadId: "thr_1", revision: revision, deleted: false))
    }

    /// Item 3843: a change the stream's first word already covers asks for no second read while the list is being read.
    func testAChangeTheStreamsFirstWordCoversIsReadOnce() {
        var (list, _) = ListReducer.opening(ListProjection(), connection: 1)
        let connection: Int = list.marks.connection
        list = ListReducer.opened(ListReducer.asked(list), connection: connection)
        (list, _) = ListReducer.frame(list, .synchronized(Synchronized(revision: 7, runs: [:])), connection: connection)
        var effects: [ListEffect]
        (list, effects) = ListReducer.frame(list, change(at: 7), connection: connection)
        XCTAssertEqual(effects, [])
        (list, effects) = ListReducer.loaded(list, view: ThreadsView(revision: 7, threads: []), connection: connection)
        XCTAssertEqual(effects, [.wakeOutbox], "one read covers both")
        (list, _) = ListReducer.frame(ListReducer.asked(list), change(at: 8), connection: connection)
        (list, effects) = ListReducer.loaded(list, view: ThreadsView(revision: 7, threads: []), connection: connection)
        XCTAssertEqual(effects, [.readList], "a newer one still asks")
    }

    // MARK: Answers of an earlier connection (item 3968)

    private func epochRow(_ id: String, revision: Int) -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: id, title: id, source: "ui", createdAt: 1, updatedAt: 1, pinnedAt: nil, runCount: 1, latestRunId: "r",
                latestStatus: "done", latestCreatedAt: 1, unread: false, actorId: nil, lastMessage: "", lastRole: "user"),
            revision: revision, asks: 0, helpers: 0, background: [])
    }

    private func epochRun(_ id: String, at: Double) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal of \(id)", mode: "task", model: "m", status: "done", createdAt: at, finishedAt: at + 1,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func epochView(revision: Int) -> ThreadView {
        ThreadView(
            revision: revision, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [epochRun("r5", at: 5)], older: true, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [])
    }

    /// Item 3968: the list reconnects while a read is out and another is owed. The new connection reads at once, and
    /// the old read's answer — newer revision and all — and its failure change nothing of the new connection.
    func testAListAnswerOfAnEarlierConnectionChangesNothingOfTheNewOne() {
        var (list, effects): (ListProjection, [ListEffect]) = ListReducer.opening(ListProjection(), connection: 1)
        let first: Int = list.marks.connection
        list = ListReducer.asked(list)
        (list, effects) = ListReducer.frame(list, .resync, connection: first)
        XCTAssertEqual(effects, [])
        XCTAssertTrue(list.marks.viewOwed, "a read is owed once the one out ends")
        (list, effects) = ListReducer.opening(list, connection: first + 1)
        let second: Int = list.marks.connection
        XCTAssertEqual(effects, [.readList], "the new connection reads at once, not behind the old read")
        XCTAssertFalse(list.marks.viewOwed)
        list = ListReducer.opened(ListReducer.asked(list), connection: second)
        (list, _) = ListReducer.loaded(list, view: ThreadsView(revision: 7, threads: [epochRow("thr_a", revision: 7)]), connection: second)
        XCTAssertEqual(list.freshness, .live)
        list = ListReducer.asked(list)
        let (stale, none): (ListProjection, [ListEffect]) = ListReducer.loaded(
            list, view: ThreadsView(revision: 8, threads: [epochRow("thr_b", revision: 8)]), connection: first)
        XCTAssertEqual(stale, list, "the old answer's rows and revision are not taken")
        XCTAssertEqual(none, [])
        XCTAssertEqual(ListReducer.failed(list, connection: first), list, "the old failure ends no read of the new connection")
        XCTAssertTrue(list.marks.viewInFlight)
    }

    /// Item 3968: a chat reconnects while its view read is out and another is owed. The new connection reads at
    /// once, and the old read's answer and its 404 change nothing of the new connection.
    func testAChatAnswerOfAnEarlierConnectionChangesNothingOfTheNewOne() {
        var (chat, effects): (ChatProjection, [SyncEffect]) = ChatReducer.opening(ChatProjection(threadId: "thr_1"), connection: 1)
        let first: Int = chat.marks.connection
        XCTAssertEqual(effects, [.readView(thread: "thr_1")])
        chat = ChatReducer.viewAsked(chat, connection: first)
        (chat, effects) = ChatReducer.frame(chat, .resync, connection: first)
        XCTAssertEqual(effects, [])
        XCTAssertTrue(chat.marks.viewOwed, "a read is owed once the one out ends")
        (chat, effects) = ChatReducer.opening(chat, connection: first + 1)
        let second: Int = chat.marks.connection
        XCTAssertEqual(effects, [.readView(thread: "thr_1")], "the new connection reads at once, not behind the old read")
        XCTAssertFalse(chat.marks.viewOwed)
        chat = ChatReducer.opened(ChatReducer.viewAsked(chat, connection: second), connection: second)
        (chat, _) = ChatReducer.viewLoaded(chat, view: epochView(revision: 7), connection: second)
        (chat, _) = ChatReducer.frame(chat, .synchronized(Synchronized(revision: 7, runs: [:])), connection: second)
        XCTAssertEqual(chat.freshness, .live)
        chat = ChatReducer.viewAsked(chat, connection: second)
        let (stale, none): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(chat, view: epochView(revision: 8), connection: first)
        XCTAssertEqual(stale, chat, "the old answer's view is not taken")
        XCTAssertEqual(none, [])
        let (failed, noClose): (ChatProjection, [SyncEffect]) = ChatReducer.viewFailed(chat, missing: true, connection: first)
        XCTAssertEqual(failed, chat, "the old read's 404 deletes nothing and closes no stream")
        XCTAssertEqual(noClose, [])
        XCTAssertTrue(failed.marks.viewInFlight, "the new connection's read is still out")
    }

    /// Item 3968: a page of earlier runs asked on a connection the chat has left is dropped; the same page asked on
    /// the present connection is taken, and a deleted chat takes no page at all.
    func testAnEarlierPageOfAnEarlierConnectionIsDropped() {
        var (chat, _): (ChatProjection, [SyncEffect]) = ChatReducer.opening(ChatProjection(threadId: "thr_1"), connection: 1)
        let first: Int = chat.marks.connection
        chat = ChatReducer.viewLoaded(chat, view: epochView(revision: 7), connection: first).0
        (chat, _) = ChatReducer.opening(chat, connection: first + 1)
        let second: Int = chat.marks.connection
        let dropped: ChatProjection = ChatReducer.earlierLoaded(chat, runs: [epochRun("r4", at: 4)], left: false, before: "r5", connection: first)
        XCTAssertEqual(dropped, chat, "the page was read from what the old connection held")
        XCTAssertTrue(dropped.earlier.isEmpty)
        XCTAssertNil(dropped.earlierLeft)
        let applied: ChatProjection = ChatReducer.earlierLoaded(chat, runs: [epochRun("r4", at: 4)], left: false, before: "r5", connection: second)
        XCTAssertEqual(applied.earlier.map(\.id), ["r4"])
        XCTAssertEqual(applied.earlierLeft, false)
        let (gone, _): (ChatProjection, [SyncEffect]) = ChatReducer.frame(
            applied, .threadChanged(ThreadChanged(threadId: "thr_1", revision: 9, deleted: true)), connection: second)
        XCTAssertEqual(ChatReducer.earlierLoaded(gone, runs: [epochRun("r3", at: 3)], left: false, before: "r4", connection: second), gone)
    }

    /// Item 3968: a daemon change replaces the list's and the chats' pictures with fresh ones, but no connection
    /// number is issued again: a read asked before the change cannot land on the connection after it, nor be cached
    /// under the daemon heard since, and its 404 closes nothing.
    func testAConnectionNumberIsNeverIssuedAgainAcrossADaemonChange() async {
        let store: SyncStore = SyncStore(
            cache: SyncCache(folder: folder.appending(path: "epoch-daemon-cache"), beforeWrite: nil), clock: rig.clock)
        await store.daemon(DaemonIdentity(version: "1.0", store: "store_a"))
        await store.chatOpened("thr_1")
        let (listFirst, _): (Int, [ListEffect]) = await store.listOpening()
        let (chatFirst, _, _): (Int, String, [SyncEffect]) = await store.chatOpening("thr_1")
        await store.daemon(DaemonIdentity(version: "1.0", store: "store_b"))
        let (listSecond, _): (Int, [ListEffect]) = await store.listOpening()
        let (chatSecond, _, _): (Int, String, [SyncEffect]) = await store.chatOpening("thr_1")
        XCTAssertGreaterThan(listSecond, listFirst, "the fresh list does not start its numbers again")
        XCTAssertGreaterThan(chatSecond, chatFirst, "the fresh chat does not start its numbers again")
        let staleList: [ListEffect]? = await store.listLoaded(
            ThreadsView(revision: 8, threads: [epochRow("thr_a", revision: 8)]), connection: listFirst)
        XCTAssertNil(staleList, "the old daemon's answer is dropped whole")
        let staleChat: [SyncEffect]? = await store.chatViewLoaded("thr_1", view: epochView(revision: 8), connection: chatFirst)
        XCTAssertNil(staleChat, "the old daemon's view is dropped whole")
        let staleMissing: [SyncEffect]? = await store.chatViewFailed("thr_1", missing: true, connection: chatFirst)
        XCTAssertNil(staleMissing, "the old daemon's 404 deletes nothing and closes no stream")
    }

    /// Item 3968: a chat closed and reopened from its cached copy gets no connection number it had before, so a view,
    /// a 404 or a page of earlier runs asked before the closing cannot land on the reopened chat.
    func testAConnectionNumberIsNeverIssuedAgainAcrossAChatClosingAndReopening() async {
        let store: SyncStore = SyncStore(
            cache: SyncCache(folder: folder.appending(path: "epoch-chat-cache"), beforeWrite: nil), clock: rig.clock)
        await store.daemon(DaemonIdentity(version: "1.0", store: "store_a"))
        await store.chatOpened("thr_1")
        let (first, _, _): (Int, String, [SyncEffect]) = await store.chatOpening("thr_1")
        _ = await store.chatViewLoaded("thr_1", view: epochView(revision: 7), connection: first)
        await store.chatClosed("thr_1")
        await store.chatOpened("thr_1")
        let (second, _, _): (Int, String, [SyncEffect]) = await store.chatOpening("thr_1")
        XCTAssertGreaterThan(second, first, "the restored chat does not start its numbers again")
        let staleView: [SyncEffect]? = await store.chatViewLoaded("thr_1", view: epochView(revision: 8), connection: first)
        XCTAssertNil(staleView, "the view asked before the closing is dropped whole")
        let staleMissing: [SyncEffect]? = await store.chatViewFailed("thr_1", missing: true, connection: first)
        XCTAssertNil(staleMissing, "the 404 asked before the closing deletes nothing and closes no stream")
        let stalePage: Bool = await store.chatEarlierLoaded("thr_1", runs: [epochRun("r4", at: 4)], left: false, before: "r5", connection: first)
        XCTAssertFalse(stalePage, "and is asked for again")
        let reopened: ChatProjection? = await store.chat("thr_1")
        XCTAssertEqual(reopened?.earlier.map(\.id), [], "the page asked before the closing is dropped")
        XCTAssertEqual(reopened?.freshness, .syncing, "the reopened chat is still catching up, not deleted")
    }

    /// Item 4254: with live words off a chat's stream says so; the owner's switch opens the open one again with the new
    /// choice, and the list's stream, which carries no words, stays.
    func testAChatsStreamSaysWhatIsDrawnAndASwitchOpensItAgain() async throws {
        await rig.supervisor.drawWords(false)
        _ = try await openLive()
        let chat: String = "/api/threads/thr_1/stream"
        XCTAssertEqual(daemon.requests.filter { $0.path == chat }.map(\.liveWords), ["off"])
        XCTAssertEqual(daemon.requests.filter { $0.path == chat }.map(\.newestFirst), ["on"], "a long task's newest steps come first")
        await rig.supervisor.drawWords(true)
        try await daemonState(daemon, "the chat's stream is opened again") {
            $0.requests.filter { $0.path == chat }.map(\.liveWords) == ["off", nil] && $0.openStreams(of: chat) == 1
        }
        XCTAssertEqual(daemon.count("GET", "/api/threads/stream"), 1, "the list's stream stays")
    }

    /// Item 3709: a chat left, or the app put away, while the chat is being opened leaves no stream running.
    func testAChatLeftWhileItIsOpeningLeavesNoStream() async throws {
        _ = try await openLive()
        let supervisor: Supervisor = rig.supervisor
        await supervisor.closeChat("thr_1")
        for _ in 0..<50 {
            async let opening: Void = supervisor.openChat("thr_1")
            async let closing: Void = supervisor.closeChat("thr_1")
            _ = await (opening, closing)
            await supervisor.closeChat("thr_1")
        }
        try await daemonState(daemon, "no chat's stream is left") { $0.openStreams(of: "/api/threads/thr_1/stream") == 0 }
        for _ in 0..<50 {
            async let opening: Void = supervisor.openChat("thr_1")
            async let leaving: Void = supervisor.enterBackground()
            _ = await (opening, leaving)
            try await daemonState(daemon, "nothing streams in the background") { $0.openStreams == 0 }
            await supervisor.enterForeground()
            await supervisor.closeChat("thr_1")
        }
    }

    /// R-e #5 and item 1926: in the background nothing streams. Every stream ends at once (the daemon sees its connection
    /// close), what the Mac does meanwhile is not read, and back in front each stream is opened again from its cursors and
    /// the chat's view is read once, so what changed meanwhile shows.
    func testInTheBackgroundEveryStreamEndsAndBackInFrontEachIsOpenedAgainFromItsCursors() async throws {
        _ = try await openLive()
        let opens: Int = daemon.count("GET", "/api/threads/thr_1/stream")
        let views: Int = daemon.count("GET", "/api/threads/thr_1/view")
        await rig.supervisor.enterBackground()
        try await daemonState(daemon, "every stream closed") { $0.openStreams == 0 }
        daemon.setQueueSilently("thr_1", texts: ["sent from the Mac meanwhile"])
        daemon.say("run_1", "tool_call", ["call_id": .string("c9"), "tool": .string("shell")])
        rig.clock.advance(3)
        await rig.supervisor.enterForeground()
        let back: EngineSnapshot = try await snapshot(of: rig.store, "caught up") {
            $0.chats["thr_1"]?.view?.queue.messages.first?.text == "sent from the Mac meanwhile" && $0.chats["thr_1"]?.freshness == .live
                && $0.chats["thr_1"]?.runs["run_1"]?.events.contains { $0.kind == "tool_call" } == true
        }
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/stream"), opens + 1, "the stream was opened again, once")
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/view"), views + 1, "the view was read once")
        let reopened: FakeDaemon.Seen? = daemon.requests.last { $0.path == "/api/threads/thr_1/stream" }
        XCTAssertTrue(reopened?.query["cursors"]?.hasPrefix("run_1:") == true, "from the cursors held")
        XCTAssertEqual(back.chats["thr_1"]?.runs["run_1"]?.events.filter { $0.kind == "tool_call" }.count, 1)
        try await daemonState(daemon, "the list's stream and the chat's open again") { $0.openStreams == 2 }
    }

    /// A chat left while the app was in the background is not opened again when it comes back.
    func testAChatClosedInTheBackgroundStaysClosed() async throws {
        _ = try await openLive()
        await rig.supervisor.enterBackground()
        await rig.supervisor.closeChat("thr_1")
        try await daemonState(daemon, "every stream closed") { $0.openStreams == 0 }
        let opens: Int = daemon.count("GET", "/api/threads/thr_1/stream")
        await rig.supervisor.enterForeground()
        try await daemonState(daemon, "the list's stream open again") { $0.openStreams(of: "/api/threads/stream") == 1 }
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/stream"), opens, "the closed chat's stream stays closed")
    }

    /// R-e #10: a chat renamed on the Mac shows its new name in the list and in the open chat; a chat deleted on the Mac
    /// leaves the list, says "deleted" (not "unreachable") and its stream is not opened again.
    func testARenameAndADeleteOnTheMacReachTheListAndTheOpenChat() async throws {
        _ = try await openLive()
        daemon.rename("thr_1", to: "Dentist, Thursday", tell: true)
        let renamed: EngineSnapshot = try await snapshot(of: rig.store, "renamed") {
            $0.list.rows.first { $0.summary.id == "thr_1" }?.summary.title == "Dentist, Thursday"
                && $0.chats["thr_1"]?.view?.thread.title == "Dentist, Thursday"
        }
        XCTAssertEqual(renamed.chats["thr_1"]?.freshness, .live)
        let opens: Int = daemon.count("GET", "/api/threads/thr_1/stream")
        daemon.deleteChat("thr_1")
        let gone: EngineSnapshot = try await snapshot(of: rig.store, "deleted") {
            $0.chats["thr_1"]?.freshness == .deleted && !$0.list.rows.contains { $0.summary.id == "thr_1" }
        }
        XCTAssertEqual(gone.transport, .up, "a deleted chat is not a broken link")
        rig.clock.advance(30)
        await settle()
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/stream"), opens, "a deleted chat's stream is not opened again")
    }

    /// Item 1964: chats deleted together go in one request and leave the list at once, before the Mac answers.
    func testChatsDeletedTogetherGoInOneRequestAndLeaveTheListAtOnce() async throws {
        for number in 2...20 { daemon.addChat("thr_\(number)", title: "Chat \(number)") }
        _ = try await openLive()
        let all: [String] = (1...20).map { "thr_\($0)" }
        rig.link.report(.down)
        try await rig.engine.perform(.deleteChats(threads: all))
        let hidden: EngineSnapshot = try await snapshot(of: rig.store, "hidden while the link is down") { $0.shownList.rows.isEmpty }
        XCTAssertEqual(hidden.list.rows.count, 20, "nothing reached the Mac yet")
        XCTAssertEqual(hidden.goneChats, Set(all))
        rig.link.report(.up)
        let daemon: FakeDaemon = daemon
        _ = try await snapshot(of: rig.store, "the Mac deleted them") { $0.list.rows.isEmpty && $0.outbox.isEmpty && daemon.count("DELETE", "/api/threads") == 1 }
        XCTAssertEqual(daemon.count("DELETE", "/api/threads"), 1, "one request for twenty chats")
    }

    /// Item 1964: a delete the Mac refuses shows every chat again, each with the Mac's words.
    func testChatsWhoseDeleteTheMacRefusesShowAgain() async throws {
        daemon.addChat("thr_2", title: "Chat 2")
        _ = try await openLive()
        daemon.failNext("DELETE", path: "/api/threads", status: 409, body: #"{"message":"a run of the chat is at work"}"#)
        try await rig.engine.perform(.deleteChats(threads: ["thr_1", "thr_2"]))
        let back: EngineSnapshot = try await snapshot(of: rig.store, "shown again") {
            $0.refusedDeletes.count == 2 && $0.shownList.rows.count == 2
        }
        XCTAssertTrue(back.goneChats.isEmpty)
    }

    /// R-e #1: the owner's message steered into a run whose tool is open shows as delivered, read after this step, until
    /// the step ends.
    func testASteerIntoARunWhoseToolIsOpenShowsDeliveredAndReadAfterThisStep() async throws {
        _ = try await openLive()
        daemon.say("run_1", "tool_call", ["call_id": .string("w1"), "tool": .string("wait_until")])
        _ = try await rig.engine.steer("Also check the logs", run: "run_1", thread: "thr_1", photos: [])
        let delivered: EngineSnapshot = try await snapshot(of: rig.store, "the steer came back on the stream") {
            $0.chats["thr_1"]?.runs["run_1"]?.events.contains { $0.kind == "steer" } == true && $0.accepted.isEmpty
        }
        let items: [TranscriptItem] = transcript(
            of: delivered.chats["thr_1"]!, pending: delivered.pending(in: "thr_1"), mode: .showAll, streaming: true, context: .none)
        XCTAssertTrue(items.contains { if case .owner(_, "Also check the logs", .readsAfterStep, _) = $0 { true } else { false } })
        daemon.say("run_1", "tool_result", ["call_id": .string("w1"), "ok": .bool(true)])
        let read: EngineSnapshot = try await snapshot(of: rig.store, "the step ended") {
            $0.chats["thr_1"]?.runs["run_1"]?.events.contains { $0.kind == "tool_result" } == true
        }
        let after: [TranscriptItem] = transcript(of: read.chats["thr_1"]!, pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertTrue(after.contains { if case .owner(_, "Also check the logs", nil, _) = $0 { true } else { false } })
    }

    // MARK: Plan §9 paths

    func testAStreamSilentForTwelveSecondsIsTakenForDeadAndOpenedAgain() async throws {
        _ = try await openLive()
        let opens: Int = daemon.count("GET", "/api/threads/thr_1/stream")
        rig.clock.advance(11)
        await settle()
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/stream"), opens, "11 s of silence is still alive")
        let sleeps: Int = rig.clock.askedCount
        rig.clock.advance(2)
        _ = try await snapshot(of: rig.store, "not live once it is taken for dead") { $0.chats["thr_1"]?.freshness != .live }
        try await rig.clock.advancePastSleep(of: 0.5, count: 2, since: sleeps)
        try await daemonState(daemon, "opened again") { $0.count("GET", "/api/threads/thr_1/stream") > opens }
        _ = try await snapshot(of: rig.store, "live again") { $0.chats["thr_1"]?.freshness == .live }
    }

    /// Item 4258: a Mac that restarted is back within seconds. While tries open nothing the wait is 2 s at most, and two
    /// minutes later it is 15 s again. A link whose stream opens and then dies waits longer each time, as before.
    func testAMacNotReachedIsTriedEveryTwoSecondsForTwoMinutesAndNoLonger() async throws {
        await rig.supervisor.start()
        for wait in [0.5, 1, 2, 4] {
            _ = try await snapshot(of: rig.store, "up") { $0.transport == .up }
            try await daemonState(daemon, "its stream registered") { $0.openStreams(of: "/api/threads/stream") == 1 }
            let sleeps: Int = rig.clock.askedCount
            daemon.dropStreams()
            try await rig.clock.advancePastSleep(of: wait, count: 1, since: sleeps)
        }
        _ = try await snapshot(of: rig.store, "up") { $0.transport == .up }
        try await daemonState(daemon, "its stream registered") { $0.openStreams(of: "/api/threads/stream") == 1 }
        let sleeps: Int = rig.clock.askedCount
        daemon.offline = true
        daemon.dropStreams()
        try await rig.clock.advancePastSleep(of: 8, count: 1, since: sleeps)
        try await rig.clock.waitForSleep(of: 2, count: 1, since: sleeps)
        rig.clock.advance(120)
        try await rig.clock.waitForSleep(of: 15, count: 1, since: sleeps)
    }

    /// Item 4258: the tries made while the Mac was away leave reads of the chat waiting; none of them reads it again after
    /// the return, which the new stream has done.
    func testAChatIsReadOnceAfterTheMacIsBackFromManyTries() async throws {
        _ = try await openLive()
        let views: Int = daemon.count("GET", "/api/threads/thr_1/view")
        daemon.offline = true
        daemon.dropStreams()
        // The clock moves until the list has counted eight tries: none of these reaches the daemon past the proof.
        for _ in 0..<500 {
            if case .reconnecting(let attempt) = await rig.store.snapshot.transport, attempt >= 8 { break }
            rig.clock.advance(2)
            try await Task.sleep(for: .milliseconds(10))
        }
        daemon.offline = false
        for _ in 0..<500 {
            let now: EngineSnapshot = await rig.store.snapshot
            if now.transport == .up, now.chats["thr_1"]?.freshness == .live { break }
            rig.clock.advance(2)
            try await Task.sleep(for: .milliseconds(10))
        }
        try await bothStreamsRegistered()
        // Under the silence limit, so the streams stay; past the end of the reads that wait.
        rig.clock.advance(9)
        // A read they would make ends on the engine's own actors: it is on the wire well within this.
        try await Task.sleep(for: .milliseconds(200))
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/view"), views + 1)
    }

    func testTheBackoffStartsAgainOnlyAfterAConnectionStayedUpThirtySeconds() async throws {
        func waitForBothStreams() async throws {
            _ = try await snapshot(of: rig.store, "both streams live") {
                $0.transport == .up && $0.list.freshness == .live && $0.chats["thr_1"]?.freshness == .live
            }
            try await bothStreamsRegistered()
        }

        _ = try await openLive()
        try await waitForBothStreams()
        // Two quick breaks: the second wait is longer than the first.
        var sleeps: Int = rig.clock.askedCount
        daemon.dropStreams()
        _ = try await snapshot(of: rig.store, "broken") { $0.transport == .reconnecting(attempt: 1) }
        try await rig.clock.advancePastSleep(of: 0.5, count: 2, since: sleeps)
        try await waitForBothStreams()
        sleeps = rig.clock.askedCount
        daemon.dropStreams()
        _ = try await snapshot(of: rig.store, "broken again soon after") { $0.transport == .reconnecting(attempt: 2) }
        try await rig.clock.advancePastSleep(of: 1, count: 2, since: sleeps)
        try await waitForBothStreams()
        let listOpens: Int = daemon.count("GET", "/api/threads/stream")
        let chatOpens: Int = daemon.count("GET", "/api/threads/thr_1/stream")
        // A visible frame after each keepalive proves both readers actually received bytes before time advances.
        for index in 0..<6 {
            let heard: Int = await rig.store.snapshot.heard
            let words: String = "Beat \(index). "
            daemon.pushRaw(
                ": keepalive\n\ndata: " + #"{"id":1,"run_id":"run_1","ts":1,"kind":"run_started","data":{}}"# + "\n\n",
                thread: nil
            )
            daemon.pushRaw(": keepalive\n\n", thread: "thr_1")
            daemon.delta("run_1", words, step: 1)
            _ = try await snapshot(of: rig.store, "both keepalives reached their readers") {
                $0.heard > heard && $0.chats["thr_1"]?.writing["run_1"]?.hasSuffix(words) == true
            }
            rig.clock.advance(5)
        }
        XCTAssertEqual(daemon.count("GET", "/api/threads/stream"), listOpens, "the same list stream stayed up for 30 s")
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/stream"), chatOpens, "the same chat stream stayed up for 30 s")
        daemon.dropStreams()
        _ = try await snapshot(of: rig.store, "the count started again") { $0.transport == .reconnecting(attempt: 1) }
    }

    func testAChangeOfInterfaceOpensEveryStreamAgainAndALostLinkLeavesThePictureNotLive() async throws {
        _ = try await openLive()
        let opens: Int = daemon.count("GET", "/api/threads/thr_1/stream")
        rig.link.report(LinkState(online: true, interface: "cellular"))
        try await daemonState(daemon, "opened again on the new interface") { $0.count("GET", "/api/threads/thr_1/stream") > opens }
        _ = try await snapshot(of: rig.store, "live") { $0.chats["thr_1"]?.freshness == .live }
        rig.link.report(.down)
        let offline: EngineSnapshot = try await snapshot(of: rig.store, "offline") { $0.transport == .offline && $0.chats["thr_1"]?.freshness == .cached }
        XCTAssertNotNil(offline.chats["thr_1"]?.view, "the content is never cleared")
        rig.link.report(.up)
        _ = try await snapshot(of: rig.store, "back") { $0.transport == .up && $0.chats["thr_1"]?.freshness == .live }
    }

    /// Item 4231: the link goes while the list's stream is opening, with the Mac's status still on the wire. The answer
    /// that comes after it opens no stream that says "connected".
    func testALinkLostWhileTheListsStreamOpensLeavesNoStreamUp() async throws {
        // No chat is open: the list's stream is the only one that waits.
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "the list is live") { $0.transport == .up && $0.list.freshness == .live }
        try await daemonState(daemon, "its stream registered") { $0.openStreams(of: "/api/threads/stream") == 1 }
        daemon.parkRequests(endingIn: ["/api/status"])
        rig.link.report(LinkState(online: true, interface: "cellular"))
        for _ in 0..<500 where daemon.parkedCount != 1 { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(daemon.parkedCount, 1, "the list asks the status before it opens again")
        rig.link.report(.down)
        _ = try await snapshot(of: rig.store, "offline") { $0.transport == .offline }
        let sleeps: Int = rig.clock.askedCount
        daemon.releaseParked()
        // The stream that was opening ends and waits to try again; one that stayed up would wait for nothing.
        try await rig.clock.waitForSleep(of: 0.5, count: 1, since: sleeps)
        let after: EngineSnapshot = await rig.store.snapshot
        XCTAssertEqual(after.transport, .offline)
        XCTAssertNotEqual(after.list.freshness, .live)
        rig.link.report(.up)
        _ = try await snapshot(of: rig.store, "back") { $0.transport == .up && $0.list.freshness == .live }
    }

    /// R-f §4 #4: the view is read beside the stream's opening, not after it caught up (one round trip on a cold open).
    func testTheViewIsReadBesideTheStreamNotAfterItCaughtUp() async throws {
        daemon.holdStreamStarts = true
        await rig.supervisor.start()
        await rig.supervisor.openChat("thr_1")
        try await daemonState(daemon, "the view asked while the stream has said nothing") { $0.count("GET", "/api/threads/thr_1/view") >= 1 }
        let held: EngineSnapshot = await rig.store.snapshot
        XCTAssertNotEqual(held.chats["thr_1"]?.freshness, .live, "not live before synchronized")
        daemon.releaseStreamStarts()
        _ = try await snapshot(of: rig.store, "live") { $0.chats["thr_1"]?.freshness == .live }
    }

    func testAnUndecodableFrameReadsTheViewAgain() async throws {
        _ = try await openLive()
        let views: Int = daemon.count("GET", "/api/threads/thr_1/view")
        daemon.pushRaw("id: 99999\nevent: tool_call\ndata: {broken\n\n", thread: "thr_1")
        _ = try await snapshot(of: rig.store, "counted and live again") { $0.chats["thr_1"]?.unreadable == 1 && $0.chats["thr_1"]?.freshness == .live }
        XCTAssertGreaterThan(daemon.count("GET", "/api/threads/thr_1/view"), views, "the view was read again")
    }

    func testHelpersOfTheChatAreInItsViewAndTheirStepsComeLiveOnItsStream() async throws {
        daemon.addHelper("run_h1", parentRun: "run_1", parentThread: "thr_1", title: "Find a free afternoon slot")
        let first: EngineSnapshot = try await openLive()
        XCTAssertEqual(first.chats["thr_1"]?.view?.helpers.map(\.title), ["Find a free afternoon slot"])
        daemon.say("run_h1", "tool_call", ["call_id": .string("h1"), "tool": .string("browser_open"), "args": .object(["url": .string("https://clinic.example")])])
        let stepped: EngineSnapshot = try await snapshot(of: rig.store, "the helper's step") {
            $0.chats["thr_1"]?.view?.helpers.first?.step?.tool == "browser_open"
        }
        XCTAssertEqual(stepped.chats["thr_1"]?.view?.helpers.first?.step?.target, "https://clinic.example")
    }

    func testADaemonFromBeforeTheSyncCallsSaysUpdateDotNotUnreachable() async throws {
        daemon.old = true
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "too old") { $0.transport == .daemonTooOld }
    }

    func testAnAddressThatProvesAnotherKeyIsSentNoKeyAndSaysItDidNotProve() async throws {
        // A phone removed on the Mac gets a proof under a random secret, as an address that moved does (item 2957).
        daemon.provedKey = "phone.ffffffffffff." + String(repeating: "R", count: 43)
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "not proven") { $0.transport == .notYourDot }
        XCTAssertTrue(daemon.requests.allSatisfy { $0.authorization == nil }, "no request carried the key")
    }

    func testAnUnprovenAddressIsAskedAgainAndTheAppGoesOnByItselfOnceItProves() async throws {
        daemon.provedKey = "phone.ffffffffffff." + String(repeating: "R", count: 43)
        let sleeps: Int = rig.clock.askedCount
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "not proven") { $0.transport == .notYourDot }
        daemon.provedKey = FakeDaemon.key
        try await rig.clock.advancePastSleep(of: reconnectWait(attempt: 1, jitter: 0), count: 1, since: sleeps)
        _ = try await snapshot(of: rig.store, "up again, with no Pair again") { $0.transport == .up && $0.list.freshness == .live }
    }

    /// The app suspended may come back where the name leads elsewhere: the address proves itself again first.
    func testBackInFrontTheAddressProvesItselfAgain() async throws {
        _ = try await openLive()
        let proofs: Int = daemon.count("GET", "/api/proof")
        await rig.supervisor.enterBackground()
        try await daemonState(daemon, "every stream closed") { $0.openStreams == 0 }
        await rig.supervisor.enterForeground()
        try await daemonState(daemon, "the streams open again") { $0.openStreams == 2 }
        XCTAssertEqual(daemon.count("GET", "/api/proof"), proofs + 1, "proved again, once, before the key went out")
    }

    /// A request of the return that comes before the streams open again (the push registration, the asks) does not go
    /// out on the proof from before the app left the screen.
    func testARequestBeforeTheStreamsOpenAgainProvesTheAddressAgain() async throws {
        _ = try await openLive()
        let proofs: Int = daemon.count("GET", "/api/proof")
        await rig.supervisor.enterBackground()
        _ = try await rig.engine.api.status()
        XCTAssertEqual(daemon.count("GET", "/api/proof"), proofs + 1, "the proof from before the suspend was dropped")
    }

    func testADaemonWithNoProofSaysUpdateDot() async throws {
        daemon.failNext("GET", path: "/api/proof", status: 404, body: #"{"detail":"Not Found"}"#)
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "too old") { $0.transport == .daemonTooOld }
        XCTAssertTrue(daemon.requests.allSatisfy { $0.authorization == nil }, "no request carried the key")
    }

    /// Item 3640: after the Mac's Dot is updated the app needs no relaunch, and a chat opened meanwhile gets its stream.
    func testAMacThatWasTooOldIsAskedAgainOnForegroundAndTheOpenChatFollows() async throws {
        daemon.failNext("GET", path: "/api/status", status: 404, body: #"{"detail":"Not Found"}"#)
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "too old") { $0.transport == .daemonTooOld }
        await rig.supervisor.openChat("thr_1")
        await settle()
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/stream"), 0, "nothing streams while halted")
        await rig.supervisor.enterBackground()
        await rig.supervisor.enterForeground()
        _ = try await snapshot(of: rig.store, "up again") { $0.transport == .up && $0.chats["thr_1"]?.freshness == .live }
    }

    func testAMacTooOldIsAskedAgainWhileTheAppStaysOnTheScreen() async throws {
        _ = try await openLive()
        daemon.failNext("GET", path: "/api/status", status: 404, body: #"{"detail":"Not Found"}"#)
        let sleeps: Int = rig.clock.askedCount
        daemon.dropStreams()
        try await rig.clock.advancePastSleep(of: reconnectWait(attempt: 1, jitter: 0), count: 2, since: sleeps)
        _ = try await snapshot(of: rig.store, "too old") { $0.transport == .daemonTooOld }
        try await rig.clock.advancePastSleep(of: 60, count: 1, since: sleeps)
        _ = try await snapshot(of: rig.store, "up again") { $0.transport == .up && $0.chats["thr_1"]?.freshness == .live }
    }

    /// Without it the screen stays "offline" on a phone that is back online, since `.offline` replaced the halt's words.
    func testAHaltedAppIsAskedAgainOnceTheLinkIsBack() async throws {
        daemon.failNext("GET", path: "/api/status", status: 404, body: #"{"detail":"Not Found"}"#)
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "too old") { $0.transport == .daemonTooOld }
        rig.link.report(.down)
        _ = try await snapshot(of: rig.store, "offline") { $0.transport == .offline }
        rig.link.report(.up)
        _ = try await snapshot(of: rig.store, "up again") { $0.transport == .up }
    }

    func testARefusedKeyIsAskedOnceEachTimeTheAppComesToTheFrontAndNeverByAClock() async throws {
        daemon.failNext("/api/status", status: 401, body: #"{"detail":"unknown token"}"#)
        daemon.failNext("/api/status", status: 401, body: #"{"detail":"unknown token"}"#)
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "key refused") { $0.transport == .keyRefused }
        await rig.supervisor.openChat("thr_1")
        await rig.supervisor.enterBackground()
        await rig.supervisor.enterForeground()
        try await daemonState(daemon, "asked once more") { $0.count("GET", "/api/status") == 2 }
        await settle()
        rig.clock.advance(600)
        await settle()
        XCTAssertEqual(daemon.count("GET", "/api/status"), 2)
        XCTAssertEqual(daemon.count("GET", "/api/threads/thr_1/stream"), 0, "no chat asks with a refused key")
    }

    /// Item 4483: a launch's first screen is drawn from what the phone holds, before a reader of `updates()` has had a turn.
    func testAStoreBeginsWithTheListAndTheChatALaunchOpensAt() async throws {
        _ = try await openLive()
        await rig.supervisor.enterBackground()
        let next: SyncStore = SyncStore(
            cache: SyncCache(folder: folder.appending(path: "cache"), beforeWrite: nil), clock: rig.clock, opening: "thr_1")
        let beginning: EngineSnapshot = try XCTUnwrap(next.takeBeginning()).picture
        XCTAssertFalse(beginning.list.rows.isEmpty)
        XCTAssertEqual(beginning.chats["thr_1"]?.freshness, .cached)
        let told: EngineSnapshot = await next.snapshot
        XCTAssertEqual(told, beginning, "what the store tells next takes nothing of it back")
        XCTAssertNil(next.takeBeginning(), "nothing holds the old picture on")
    }

    /// Item 4485: a start has its bots and groups with the list they go with, and lets go of them with it.
    func testAStoreBeginsWithTheBotsAndTheGroupsTheMacLastToldOf() async throws {
        _ = try await openLive()
        let cache: SyncCache = SyncCache(folder: folder.appending(path: "cache"), beforeWrite: nil)
        func beginning() throws -> KeptBots { try XCTUnwrap(SyncStore(cache: cache, clock: rig.clock).takeBeginning()).bots }
        let bot: AgentSummary = AgentSummary(
            record: AgentRecord(
                id: "agt_1", name: "Kaya", role: "", instructions: "Orders", effort: nil, approvals: nil, tools: [], createdAt: 1, updatedAt: 1, look: nil,
                pausedAt: nil, refuses: nil),
            home: nil, load: nil)
        let group: TeamSummary = TeamSummary(record: NamedRecord(id: "team_1", name: "Garden", role: nil, purpose: nil), members: [], home: nil, main: .none)
        await rig.store.keep(agents: [bot])
        await rig.store.keep(teams: [group])
        XCTAssertEqual(try beginning(), .none, "nothing is written before the list is")
        await rig.supervisor.enterBackground()
        XCTAssertEqual(try beginning(), KeptBots(agents: [bot], teams: [group]))

        // They are written anew with the list, whether the Mac told of them in this life of the app or not.
        rig.clock.advance(11 * 3600)
        await rig.supervisor.enterForeground()
        await rig.supervisor.enterBackground()
        rig.clock.advance(2 * 3600)
        XCTAssertEqual(try beginning().agents.map(\.record.name), ["Kaya"])
        XCTAssertNotNil(cache.loadBots(now: rig.clock.now()))
        // An updated Mac's answer may have come before its version is heard, which drops the copies on the disk.
        let known: DaemonIdentity = try XCTUnwrap(cache.loadDaemon())
        await rig.store.daemon(DaemonIdentity(version: "9.0", store: known.store))
        XCTAssertNil(cache.loadBots(now: rig.clock.now()))
        await rig.store.persistAll()
        XCTAssertEqual(cache.loadBots(now: rig.clock.now())?.content.agents.map(\.record.name), ["Kaya"])
        await rig.store.daemon(DaemonIdentity(version: "9.0", store: "another"))
        await rig.store.persistAll()
        XCTAssertNil(cache.loadBots(now: rig.clock.now()), "another database's bots are not this one's")
    }

    // MARK: The outbox in the picture

    func testAnUnreachableMacKeepsItsLastContactAndReceivesTheWaitingMessageOnce() async throws {
        let live: EngineSnapshot = try await openLive()
        rig.clock.advance(10)
        let lastContact: Double = rig.clock.now()
        daemon.pushRaw(
            ": keepalive\n\ndata: " + #"{"id":1,"run_id":"run_1","ts":1,"kind":"run_started","data":{}}"# + "\n\n",
            thread: nil
        )
        _ = try await snapshot(of: rig.store, "the stream delivered its frame") { $0.heard > live.heard }
        rig.clock.advance(10)
        daemon.offline = true
        daemon.dropStreams()
        let down: EngineSnapshot = try await snapshot(of: rig.store, "the Mac cannot be reached") {
            $0.transport == .reconnecting(attempt: 1)
        }
        XCTAssertTrue(down.online, "the phone's network is still up")
        XCTAssertEqual(down.lastContact, lastContact, "the last heartbeat, not the break or a retry")
        let restored: SyncStore = SyncStore(cache: SyncCache(folder: folder.appending(path: "cache"), beforeWrite: nil), clock: rig.clock)
        let restoredContact: Double? = await restored.snapshot.lastContact
        XCTAssertEqual(restoredContact, lastContact)

        let sleeps: Int = rig.clock.askedCount
        let key: String = try await rig.engine.send("Send when the Mac is back", thread: "thr_1", photos: [], picks: .none)
        _ = try await snapshot(of: rig.store, "the message is kept") { $0.outbox.contains { $0.id == key } }
        try await rig.clock.waitForSleep(of: 0.5, count: 1, since: sleeps)
        XCTAssertEqual(daemon.acceptedTexts, [])

        daemon.offline = false
        rig.clock.advance(0.6)
        let back: EngineSnapshot = try await snapshot(of: rig.store, "the Mac is back and took the message") {
            $0.transport == .up && $0.outbox.isEmpty
        }
        XCTAssertEqual(daemon.acceptedTexts, ["Send when the Mac is back"])
        XCTAssertGreaterThan(try XCTUnwrap(back.lastContact), lastContact)
    }

    func testAMessageSentOfflineWaitsShowsOfflineAndGoesOnceTheLinkIsBack() async throws {
        _ = try await openLive()
        rig.link.report(.down)
        daemon.offline = true
        _ = try await snapshot(of: rig.store, "offline") { $0.transport == .offline }
        // The daemon could still be reached (a link the system calls down may yet carry a request): nothing goes until the
        // link says up.
        daemon.offline = false
        let sleeps: Int = rig.clock.askedCount
        let key: String = try await rig.engine.send("Thursday afternoon please", thread: "thr_1", photos: [], picks: .none)
        let waiting: EngineSnapshot = try await snapshot(of: rig.store, "in the outbox") { !$0.outbox.isEmpty }
        XCTAssertEqual(waiting.pending(in: "thr_1").map(\.delivery), [.offline])
        // The outbox waits for the link (30 s at most, or until it comes back) instead of sending.
        try await rig.clock.waitForSleep(of: 30, count: 1, since: sleeps)
        XCTAssertEqual(daemon.count("POST", "/queue"), 0, "nothing was asked of a network that is not there")
        XCTAssertEqual(daemon.acceptedTexts, [])
        rig.link.report(.up)
        let queued: EngineSnapshot = try await snapshot(of: rig.store, "queued behind the run") {
            $0.outbox.isEmpty && $0.pending(in: "thr_1").first?.delivery == .queued(position: 1)
        }
        XCTAssertEqual(queued.pending(in: "thr_1").map(\.key), [key], "the overlay is keyed by the client's id")
        XCTAssertEqual(daemon.acceptedTexts, ["Thursday afternoon please"])
    }

    /// Item 2441: a steer is routed first, so one made while the link was down for a run that then ended is queued, under
    /// its own key, and starts as the chat's next run: the owner's words are not refused.
    func testARoutedSteerWhoseRunEndedStartsAsTheNextRun() async throws {
        _ = try await openLive()
        rig.link.report(.down)
        _ = try await rig.engine.steer("Use the second clinic", run: "run_1", thread: "thr_1", photos: [])
        daemon.say("run_1", "run_finished", ["status": .string("done"), "result": .string("Booked")])
        rig.link.report(.up)
        try await daemonState(daemon, "taken once") { $0.acceptedTexts == ["Use the second clinic"] }
        _ = try await snapshot(of: rig.store, "sent") { $0.outbox.isEmpty }
        XCTAssertEqual(daemon.count("POST", "/api/runs/run_1/steer"), 0, "routed, never straight to the run")
        XCTAssertTrue(daemon.steers("run_1").isEmpty)
    }

    /// Item 2441: an unrelated steer starts a task of its own, said as a routed message is; a related one goes into the run
    /// at work and shows as a steer of it.
    func testAnUnrelatedSteerStartsATaskOfItsOwnAndARelatedOneSteers() async throws {
        _ = try await openLive()
        let outcomes: Collected = Collected()
        let stream: AsyncStream<OutboxOutcome> = await rig.engine.outbox.outcomes()
        outcomes.task = Task { for await outcome in stream { outcomes.add(outcome) } }
        daemon.routeSteersApart(true)
        _ = try await rig.engine.steer("Book a table for Friday", run: "run_1", thread: "thr_1", photos: [])
        try await daemonState(daemon, "the new task") { $0.acceptedTexts == ["Book a table for Friday"] }
        daemon.routeSteersApart(false)
        _ = try await rig.engine.steer("Also check the logs", run: "run_1", thread: "thr_1", photos: [])
        _ = try await snapshot(of: rig.store, "the steer came back on the stream") {
            $0.outbox.isEmpty && $0.chats["thr_1"]?.runs["run_1"]?.events.contains { $0.kind == "steer" } == true
        }
        XCTAssertEqual(daemon.steers("run_1"), ["Also check the logs"], "the unrelated request was not given to the run")
        // The store can show the steer before the collector has read the second outcome off the stream (item 3497).
        try await outcomes.wait { $0.count == 2 }
        let seen: [OutboxOutcome] = outcomes.all
        guard seen.count == 2, case .delivered(_, let queue) = seen[0], case .steered(let item) = seen[1] else {
            return XCTFail("a routed start, then a steer: \(seen)")
        }
        XCTAssertEqual(queue.routed?.kind, "new")
        XCTAssertEqual(queue.routed?.threadId.hasPrefix("thr_t"), true)
        XCTAssertEqual(item.text, "Also check the logs")
    }

    /// The owner's report of 2026-12-04: a message the chat's router started as a task of its own (a lane) stayed in the
    /// chat it was sent to as "Sent" with "Starting…" under it, minutes after its task had answered: its overlay waited
    /// there for a run that only ever was the lane's. It is drawn in the lane now, and leaves once the lane's picture
    /// holds its run, though the phone heard none of that run's events (the lane was not open while it ran). The first
    /// answer is lost, so the overlay comes from the answer to the message sent again.
    func testAMessageRoutedToATaskOfItsOwnLeavesTheChatItWasSentToAndItsTaskOnceItsRunShows() async throws {
        _ = try await openLive()
        daemon.routeMessagesApart(true)
        daemon.loseNextAnswers(1)
        let sends: Int = rig.clock.askedCount
        _ = try await rig.engine.send("Book the garage for Friday", thread: "thr_1", photos: [], picks: .none)
        try await rig.clock.advancePastSleep(of: 0.5, count: 1, since: sends)
        let sent: EngineSnapshot = try await snapshot(of: rig.store, "taken, its answer heard the second time") {
            $0.outbox.isEmpty && $0.accepted.values.contains { $0.text == "Book the garage for Friday" }
        }
        XCTAssertEqual(daemon.acceptedTexts, ["Book the garage for Friday"], "taken once")
        let lane: String = try XCTUnwrap(sent.accepted.values.first?.thread)
        let laneRun: String = try XCTUnwrap(sent.accepted.values.first?.runId)
        XCTAssertNotEqual(lane, "thr_1")
        XCTAssertEqual(sent.pending(in: "thr_1"), [], "the chat it was sent to never shows it: no Starting… there")
        XCTAssertEqual(sent.pending(in: lane).map(\.delivery), [.delivered], "its task shows it until its run does")
        // The chat's own run ends, and the task's too, before the phone opens the task: it heard none of its events.
        daemon.say("run_1", "run_finished", ["status": .string("done"), "result": .string("Booked")])
        daemon.say(laneRun, "run_finished", ["status": .string("done"), "result": .string("Friday at nine")])
        let ended: EngineSnapshot = try await snapshot(of: rig.store, "the chat's run ended") {
            $0.chats["thr_1"]?.runs["run_1"]?.events.contains { $0.kind == "run_finished" } == true
        }
        XCTAssertEqual(ended.pending(in: "thr_1"), [])
        await rig.supervisor.openChat(lane)
        let shown: EngineSnapshot = try await snapshot(of: rig.store, "the task's ended run is in its picture and the overlay gone") {
            $0.chats[lane]?.view?.runs.contains { $0.id == laneRun && $0.status == "done" } == true && $0.accepted.isEmpty
        }
        XCTAssertEqual(shown.pending(in: lane), [])
    }

    /// A new chat's first message whose run started and ended while the phone heard none of its events (the app was in the
    /// background): the chat's picture holds the ended run, so the overlay and its "Starting…" leave.
    func testANewChatsFirstMessageLeavesItsOverlayWhenOnlyTheEndedRunIsSeen() async throws {
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "the list is live") { $0.list.freshness == .live }
        let key: String = try await rig.engine.startChat("Plan the trip to Oulu", photos: [], start: .daemons, agent: nil)
        let started: EngineSnapshot = try await snapshot(of: rig.store, "the chat is named") { $0.outbox.isEmpty && $0.startedChats[key] != nil }
        let thread: String = try XCTUnwrap(started.startedChats[key])
        XCTAssertEqual(started.pending(in: thread).map(\.delivery), [.delivered], "Starting… until its run shows")
        let run: String = try XCTUnwrap(started.accepted[key]?.runId)
        daemon.say(run, "run_finished", ["status": .string("done"), "result": .string("Booked")])
        await rig.supervisor.openChat(thread)
        let shown: EngineSnapshot = try await snapshot(of: rig.store, "the ended run is in the picture and the overlay gone") {
            $0.chats[thread]?.view?.runs.contains { $0.id == run && $0.status == "done" } == true && $0.accepted.isEmpty
        }
        XCTAssertEqual(shown.pending(in: thread), [])
    }

    func testAMessageThatStartedARunLeavesTheOverlayOnceTheRunIsInThePicture() async throws {
        daemon.say("run_1", "run_finished", ["status": .string("done"), "result": .string("Booked")])
        _ = try await openLive()
        _ = try await rig.engine.send("And add it to my calendar", thread: "thr_1", photos: [], picks: .none)
        let shown: EngineSnapshot = try await snapshot(of: rig.store, "the new run is in the view and the overlay gone") {
            $0.outbox.isEmpty && $0.accepted.isEmpty && $0.chats["thr_1"]?.view?.runs.contains { $0.goal == "And add it to my calendar" } == true
        }
        let items: [TranscriptItem] = transcript(of: shown.chats["thr_1"]!, pending: shown.pending(in: "thr_1"), mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(items.filter { if case .owner(_, "And add it to my calendar", _, _) = $0 { true } else { false } }.count, 1, "shown once")
    }

    /// The owner's report of 2026-11-28: a message queued while the run worked and then sent on into that run from the
    /// queue's sheet stood under the run's answer as "Sent" with a "Starting…" line after the run ended, since its
    /// overlay waited for a run of its own words that never came. Its steer is its place: the overlay goes.
    func testAQueuedMessageSteeredIntoTheRunAtWorkLeavesNoOverlayOnceTheRunEnds() async throws {
        _ = try await openLive()
        _ = try await rig.engine.send("I will type the password here", thread: "thr_1", photos: [], picks: .none)
        let queued: EngineSnapshot = try await snapshot(of: rig.store, "the message waits in the chat's queue") {
            $0.outbox.isEmpty && $0.pending(in: "thr_1").map(\.delivery) == [.queued(position: 1)]
        }
        let id: String = try XCTUnwrap(queued.chats["thr_1"]?.view?.queue.messages.first?.id)
        _ = try await rig.engine.perform(.steerQueued(thread: "thr_1", message: id))
        _ = try await snapshot(of: rig.store, "the steer is in the run") { $0.outbox.isEmpty && $0.chats["thr_1"]?.runs["run_1"]?.events.contains { $0.kind == "steer" } == true }
        daemon.say("run_1", "run_finished", ["status": .string("done"), "result": .string("Booked")])
        // The picture as the phone holds it once the Mac's view says the queue is empty and the run's end has come.
        let ended: EngineSnapshot = try await snapshot(of: rig.store, "the queue is read empty and the run ended") {
            $0.chats["thr_1"]?.view?.queue.messages.isEmpty == true
                && $0.chats["thr_1"]?.runs["run_1"]?.events.contains { $0.kind == "run_finished" } == true
        }
        XCTAssertEqual(ended.pending(in: "thr_1"), [], "nothing of the message stands under the answer, and no Starting… line")
        XCTAssertTrue(ended.accepted.isEmpty)
    }

    func testAQueuedSteerRefusedAfterTheRunEndsLeavesTheMessageQueued() async throws {
        daemon.setQueueSilently("thr_1", texts: ["Add a follow-up"])
        let api: DaemonAPI = rig.engine.api
        let before: ThreadView = try await api.threadView("thr_1", tail: 1)
        let message: QueuedMessageView = try XCTUnwrap(before.queue.messages.first)
        daemon.say("run_1", "run_finished", ["status": .string("done")])
        do throws(DaemonRequestError) {
            _ = try await api.steerQueued(message.id)
            XCTFail("the task already ended")
        } catch {
            XCTAssertEqual(error.statusCode, 409)
        }
        let after: ThreadView = try await api.threadView("thr_1", tail: 1)
        XCTAssertEqual(after.queue.messages.map(\.id), [message.id])
        XCTAssertEqual(daemon.count("POST", "/api/queue/\(message.id)/steer"), 1)
    }

    /// Item 2107: a queued message taken out of the queue from this phone starts nothing and is steered nowhere; its overlay
    /// goes once the Mac took the removal, rather than standing as "Sent" with a "Starting…" line for good.
    func testAQueuedMessageRemovedFromThisPhoneLeavesNoOverlay() async throws {
        _ = try await openLive()
        _ = try await rig.engine.send("Never mind this one", thread: "thr_1", photos: [], picks: .none)
        let queued: EngineSnapshot = try await snapshot(of: rig.store, "the message waits in the chat's queue") {
            $0.outbox.isEmpty && $0.pending(in: "thr_1").map(\.delivery) == [.queued(position: 1)]
        }
        let id: String = try XCTUnwrap(queued.chats["thr_1"]?.view?.queue.messages.first?.id)
        _ = try await rig.engine.perform(.removeQueued(thread: "thr_1", message: id))
        let gone: EngineSnapshot = try await snapshot(of: rig.store, "the removal went and the queue is read empty") {
            $0.outbox.isEmpty && $0.chats["thr_1"]?.view?.queue.messages.isEmpty == true
        }
        XCTAssertEqual(gone.pending(in: "thr_1"), [])
        XCTAssertTrue(gone.accepted.isEmpty)
    }

    /// Item 2106: Send now on a queued message stops the run at work and starts the message as a run of its own; the overlay
    /// says Sent until that run is in the picture, then goes.
    func testAQueuedMessageSentNowStartsItsOwnRunAndTheOverlayGoesOnceItShows() async throws {
        _ = try await openLive()
        _ = try await rig.engine.send("Use the short form", thread: "thr_1", photos: [], picks: .none)
        let queued: EngineSnapshot = try await snapshot(of: rig.store, "the message waits in the chat's queue") {
            $0.outbox.isEmpty && $0.pending(in: "thr_1").map(\.delivery) == [.queued(position: 1)]
        }
        let id: String = try XCTUnwrap(queued.chats["thr_1"]?.view?.queue.messages.first?.id)
        _ = try await rig.engine.perform(.sendQueuedNow(thread: "thr_1", message: id))
        let shown: EngineSnapshot = try await snapshot(of: rig.store, "the new run is in the picture and the overlay gone") {
            $0.outbox.isEmpty && $0.accepted.isEmpty && $0.chats["thr_1"]?.view?.runs.contains { $0.goal == "Use the short form" } == true
        }
        XCTAssertEqual(shown.chats["thr_1"]?.view?.runs.first { $0.id == "run_1" }?.status, "cancelled", "the run at work was stopped")
        XCTAssertEqual(shown.chats["thr_1"]?.view?.queue.messages, [])
        XCTAssertEqual(daemon.steers("run_1"), [], "sent now, not steered")
    }

    // MARK: The cache

    func testTheCacheShowsTheChatAtOnceAfterAKillAndAnotherDaemonVersionDropsIt() async throws {
        _ = try await openLive()
        await rig.supervisor.enterBackground()
        await rig.supervisor.stop()
        let second: Rig = Rig(daemon: daemon, folder: folder)
        // Keep this restart offline: a live link may already have moved the restored picture to .syncing.
        second.link.report(.down)
        await second.supervisor.openChat("thr_1")
        let cached: EngineSnapshot = await second.store.snapshot
        XCTAssertEqual(cached.chats["thr_1"]?.freshness, .cached, "drawn from the cache before any network")
        XCTAssertNotNil(cached.workingAt["thr_1"], "a run was at work: the app says when it was")
        XCTAssertEqual(cached.chats["thr_1"]?.view?.thread.title, "Book the dentist")
        await second.supervisor.stop()
        let newer: FakeDaemon = FakeDaemon(version: "2.0")
        newer.addChat("thr_1", title: "Book the dentist")
        let third: Rig = Rig(daemon: newer, folder: folder)
        await third.supervisor.openChat("thr_1")
        await third.supervisor.start()
        _ = try await snapshot(of: third.store, "the copy of another version is dropped") { $0.chats["thr_1"]?.runs.isEmpty == true }
        await third.supervisor.stop()
    }

    /// L1's report of 2026-11-25: the Mac's Dot was reset (a new, empty home) at the same address and version. Its
    /// revisions start again below the copies', so the kept list never went live ("Syncing…" for ever) and a new chat,
    /// sent only on a live list, stayed "Sending…". The copies of the old daemon are dropped, its outbox doings too, the
    /// words of an unsent message kept for the owner, a new chat goes to the new daemon, and the owner is told once.
    func testAResetDotAtTheSameVersionDropsTheOldCopiesAndOutboxAndKeepsTheUnsentWords() async throws {
        for number in 2...12 { daemon.addChat("thr_\(number)", title: "Chat \(number)") }
        _ = try await openLive()
        await rig.supervisor.closeChat("thr_1")
        rig.link.report(.down)
        _ = try await rig.engine.send("Thursday afternoon please", thread: "thr_1", photos: [Data("a photo".utf8)], picks: .none)
        _ = try await rig.engine.perform(.pin(thread: "thr_2", pinned: true))
        _ = try await rig.engine.startChat("Plan the trip to Oulu", photos: [], start: .daemons, agent: nil)
        await rig.supervisor.enterBackground()
        await rig.supervisor.stop()

        let reset: FakeDaemon = FakeDaemon(version: daemon.version)
        reset.addChat("thr_new", title: "Hello")
        let after: Rig = Rig(daemon: reset, folder: folder)
        let before: EngineSnapshot = await after.store.snapshot
        XCTAssertEqual(before.list.freshness, .cached, "the old list is drawn until the Mac is heard")
        // The Mac is slow to answer at first: a doing the owner makes on the old picture meanwhile is not sent either.
        reset.failNext("/api/status", status: 503, body: "busy")
        let sleeps: Int = after.clock.askedCount
        await after.supervisor.start()
        try await after.engine.perform(.stop(run: "run_1", thread: "thr_1"))
        // Both waits are asked before anything is read: the outbox's hold (its own task) and the supervisor's reconnect
        // wait, which comes only after the refused status was asked. Waiting on the hold alone raced the status read.
        let retry: Double = reconnectWait(attempt: 1, jitter: 0)
        try await after.clock.waitForSleep(of: 5, count: 1, since: sleeps)
        try await after.clock.waitForSleep(of: retry, count: 1, since: sleeps)
        XCTAssertEqual(reset.requests.map(\.path), ["/api/proof", "/api/status"], "nothing with the key is sent before the daemon is heard and proved")
        after.clock.advance(retry)
        let live: EngineSnapshot = try await snapshot(of: after.store, "the reset daemon's list is live and the new chat sent") {
            $0.list.freshness == .live && $0.outbox.isEmpty && $0.reset != nil
        }
        XCTAssertTrue(live.list.rows.contains { $0.summary.id == "thr_new" })
        XCTAssertFalse(live.list.rows.contains { $0.summary.id == "thr_1" || $0.summary.id == "thr_2" }, "no old chat is left")
        XCTAssertEqual(live.reset?.words, ["Thursday afternoon please"], "the unsent words are kept for the owner")
        XCTAssertEqual(live.reset?.photosLeft, true, "the notice can say its photo was not kept")
        XCTAssertEqual(reset.acceptedTexts, ["Plan the trip to Oulu"], "the new chat went to the new daemon")
        XCTAssertEqual(reset.count("POST", "/api/threads/thr_1/queue"), 0, "nothing of the old daemon's chats is sent")
        XCTAssertEqual(reset.count("PATCH", "/api/threads/thr_2"), 0)
        XCTAssertEqual(reset.count("POST", "/api/runs/run_1/cancel"), 0)
        XCTAssertEqual(reset.count("PUT", "/api/attachments/stream"), 0, "the old message's photo is not sent")

        await after.store.resetTaken()
        await after.supervisor.stop()
        let again: Rig = Rig(daemon: reset, folder: folder)
        let reopened: EngineSnapshot = await again.store.snapshot
        XCTAssertEqual(reopened.reset?.taken, true, "the words are handed once, the notice kept")
        XCTAssertEqual(reopened.reset?.words, [])
        XCTAssertEqual(reopened.reset?.photosLeft, true)
        await again.store.resetSeen()
        await again.supervisor.start()
        _ = try await snapshot(of: again.store, "live again") { $0.list.freshness == .live }
        let told: EngineSnapshot = await again.store.snapshot
        XCTAssertNil(told.reset, "told once: the same daemon heard again is no reset")
        await again.supervisor.stop()
    }

    /// A restart or an update of the same database is no reset: the outbox is kept and nobody is told.
    func testTheSameDatabaseHeardAgainUnderAnotherVersionIsNoReset() {
        let old: DaemonIdentity = DaemonIdentity(version: "1.0", store: "store_a")
        XCTAssertEqual(DaemonRules.change(from: nil, to: old), .same)
        XCTAssertEqual(DaemonRules.change(from: old, to: old), .same)
        XCTAssertEqual(DaemonRules.change(from: old, to: DaemonIdentity(version: "1.1", store: "store_a")), .updated)
        XCTAssertEqual(DaemonRules.change(from: DaemonIdentity(version: "1.0", store: nil), to: old), .same, "an id first heard")
        XCTAssertEqual(DaemonRules.change(from: old, to: DaemonIdentity(version: "1.0", store: "store_b")), .reset)
        XCTAssertEqual(DaemonRules.draft(keeping: "Half a thought", adding: ["Thursday please", "  "]), "Half a thought\n\nThursday please")
        XCTAssertEqual(DaemonRules.draft(keeping: "", adding: ["Thursday please"]), "Thursday please")
        let first: UnsentWords = UnsentWords(key: "k1", text: "Thursday please", photos: 0)
        let second: UnsentWords = UnsentWords(key: "k2", text: "", photos: 1)
        XCTAssertEqual(DaemonRules.merged([first], [first, second]), [first, second], "a reset found again tells each message once")
    }
}

/// Item 1905: a chat the owner opens is marked seen on the Mac, as the web's sidebar does (`PATCH {seen: true}`), so its
/// row loses "unread" in the list; and one whose run ends while it is open is marked again. Before, the phone never sent
/// it and the chat stayed unread for good.
final class SeenTests: XCTestCase {
    private var folder: URL!
    private var daemon: FakeDaemon!
    private var rig: Rig!

    override func setUp() async throws {
        folder = scratchFolder()
        daemon = FakeDaemon(version: "1.0")
        daemon.addChat("thr_1", title: "Book the dentist")
        daemon.addRun("run_1", thread: "thr_1", goal: "Book the dentist", status: "done", parent: nil)
        daemon.markUnread("thr_1")
        rig = Rig(daemon: daemon, folder: folder)
    }

    override func tearDown() async throws {
        await rig.supervisor.stop()
        try? FileManager.default.removeItem(at: folder)
    }

    func testAnOpenedChatIsMarkedSeenAndItsRowSaysSo() async throws {
        await rig.supervisor.start()
        _ = try await snapshot(of: rig.store, "the list shows the chat unread") { seenRow($0)?.summary.unread == true }
        XCTAssertEqual(daemon.count("PATCH", "/api/threads/thr_1"), 0, "nothing is marked before the chat is opened")
        await rig.supervisor.openChat("thr_1")
        _ = try await snapshot(of: rig.store, "the row is read again") { seenRow($0)?.summary.unread == false }
        XCTAssertFalse(daemon.isUnread("thr_1"))
        let seen: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: try XCTUnwrap(daemon.bodies("PATCH", "/api/threads/thr_1").first))
        XCTAssertEqual(seen["seen"]?.bool, true)
    }

    /// Item 3901: what the owner sent goes out with the streams still open after the phone is locked.
    func testAChatThatGetsAnAnswerAfterThePhoneIsLockedStaysUnread() async throws {
        await rig.supervisor.start()
        await rig.supervisor.openChat("thr_1")
        _ = try await snapshot(of: rig.store, "the row is read") { seenRow($0)?.summary.unread == false }
        let before: Int = daemon.count("PATCH", "/api/threads/thr_1")
        await rig.supervisor.leaveScreen()
        daemon.markUnread("thr_1")
        _ = try await snapshot(of: rig.store, "the list still comes in and says unread") { seenRow($0)?.summary.unread == true }
        XCTAssertEqual(daemon.count("PATCH", "/api/threads/thr_1"), before, "nobody saw the answer")
        await rig.supervisor.enterForeground()
        _ = try await snapshot(of: rig.store, "back in front it is seen") { seenRow($0)?.summary.unread == false }
    }

    func testMenuMarkUpdatesTheListAndAnOpenChatStaysUnreadUntilOpenedAgain() async throws {
        await rig.supervisor.start()
        await rig.supervisor.openChat("thr_1")
        _ = try await snapshot(of: rig.store, "opening read the chat") { seenRow($0)?.summary.unread == false }
        let path = "/api/threads/thr_1"
        try await rig.supervisor.applyChatReadMark(.unread("thr_1"))
        let unread = await rig.store.snapshot
        XCTAssertEqual(seenRow(unread)?.summary.hasUnread, true)
        let body = try XCTUnwrap(daemon.bodies("PATCH", path).last)
        XCTAssertEqual(try JSONDecoder().decode([String: Bool].self, from: body), ["seen": false])
        await rig.supervisor.closeChat("thr_1")
        await rig.supervisor.openChat("thr_1")
        _ = try await snapshot(of: rig.store, "reopening reads the chat normally") { seenRow($0)?.summary.unread == false }
        let reopened = try XCTUnwrap(daemon.bodies("PATCH", path).last)
        XCTAssertEqual(try JSONDecoder().decode([String: Bool].self, from: reopened), ["seen": true])
    }

    func testMenuMarksOnlyTheUnreadThreadsOnTheChosenRow() async throws {
        daemon.addChat("thr_lane", title: "Its task")
        try await rig.supervisor.applyChatReadMark(.read(["thr_lane", "thr_1"]))
        for id in ["thr_lane", "thr_1"] {
            let writes = daemon.bodies("PATCH", "/api/threads/\(id)")
            XCTAssertEqual(writes.count, 1)
            let body = try XCTUnwrap(writes.first)
            XCTAssertEqual(try JSONDecoder().decode([String: Bool].self, from: body), ["seen": true])
        }
    }

    func testARunThatEndsWhileTheChatIsOpenIsSeenToo() async throws {
        await rig.supervisor.start()
        await rig.supervisor.openChat("thr_1")
        _ = try await snapshot(of: rig.store, "the row is read") { seenRow($0)?.summary.unread == false }
        let before: Int = daemon.count("PATCH", "/api/threads/thr_1")
        daemon.markUnread("thr_1")
        let daemon: FakeDaemon = daemon
        _ = try await snapshot(of: rig.store, "read again after the run ended") { _ in daemon.count("PATCH", "/api/threads/thr_1") > before }
        _ = try await snapshot(of: rig.store, "the row is read") { seenRow($0)?.summary.unread == false }
    }

    /// A switch back to a chat before its old screen went (item 1913): the old screen's close, arriving after the new
    /// one's open, must not close the chat the owner is reading; it is still marked seen when its run ends.
    func testAChatShownTwiceStaysOpenUntilBothLeave() async throws {
        await rig.supervisor.start()
        await rig.supervisor.openChat("thr_1")
        await rig.supervisor.openChat("thr_1")
        _ = try await snapshot(of: rig.store, "the row is read") { seenRow($0)?.summary.unread == false }
        await rig.supervisor.closeChat("thr_1")
        let before: Int = daemon.count("PATCH", "/api/threads/thr_1")
        daemon.markUnread("thr_1")
        let daemon: FakeDaemon = daemon
        _ = try await snapshot(of: rig.store, "the chat still on screen is read again") { _ in daemon.count("PATCH", "/api/threads/thr_1") > before }
        await rig.supervisor.closeChat("thr_1")
        let after: Int = daemon.count("PATCH", "/api/threads/thr_1")
        daemon.markUnread("thr_1")
        _ = try await snapshot(of: rig.store, "once both left it keeps its unread") { seenRow($0)?.summary.unread == true }
        XCTAssertEqual(daemon.count("PATCH", "/api/threads/thr_1"), after)
    }

    func testAClosedChatIsNotMarkedSeen() async throws {
        await rig.supervisor.start()
        await rig.supervisor.openChat("thr_1")
        _ = try await snapshot(of: rig.store, "the row is read") { seenRow($0)?.summary.unread == false }
        await rig.supervisor.closeChat("thr_1")
        let before: Int = daemon.count("PATCH", "/api/threads/thr_1")
        daemon.markUnread("thr_1")
        _ = try await snapshot(of: rig.store, "the list shows it unread") { seenRow($0)?.summary.unread == true }
        XCTAssertEqual(daemon.count("PATCH", "/api/threads/thr_1"), before, "a chat not on screen keeps its unread")
    }
}

private func seenRow(_ snapshot: EngineSnapshot) -> ThreadRow? { snapshot.list.rows.first { $0.summary.id == "thr_1" } }
