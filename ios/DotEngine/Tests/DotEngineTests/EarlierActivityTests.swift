import XCTest

@testable import DotEngine

/// "Load earlier activity": the pages of runs read before the view's window go before it, once each, and a run that
/// slides out of the window as newer ones come stays between the pages and the window.
final class EarlierActivityTests: XCTestCase {
    private func record(_ id: String, at: Double) -> RunRecord {
        record(id, at: at, parent: nil)
    }

    private func record(_ id: String, at: Double, parent: String?) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal of \(id)", mode: "task", model: "m", status: "done", createdAt: at, finishedAt: at + 1,
            result: "answer of \(id)", parentRunId: parent, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil,
            followsReaction: nil)
    }

    private func view(revision: Int, runs: [RunRecord], older: Bool) -> ThreadView {
        ThreadView(
            revision: revision, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: runs, older: older, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil),
            asks: [], helpers: [], background: [], reactions: [], drafts: [])
    }

    private func loaded(_ view: ThreadView, into chat: ChatProjection) -> ChatProjection {
        ChatReducer.viewLoaded(chat, view: view, connection: chat.marks.connection).0
    }

    /// The chat once the stream told `run`'s start, as the daemon stores it: with a `parent_run_id`, null or not.
    private func told(_ run: String, at: Double, id: Int, parent: String?, into chat: ChatProjection) -> ChatProjection {
        let data: [String: JSONValue] = ["goal": .string("goal of \(run)"), "parent_run_id": parent.map(JSONValue.string) ?? .null]
        let event: EventRecord = EventRecord(id: id, runId: run, ts: at, kind: "run_queued", data: data)
        return ChatReducer.frame(chat, .event(event), connection: chat.marks.connection).0
    }

    func testOnlyTheNewestRunsThatLeftTheWindowStayInThePhonesCopy() {
        // Item 4261: the phone held every run it had watched, wrote them all at each view, and drew them again.
        let kept: Int = ChatReducer.watchedKept
        func name(_ n: Int) -> String { String(format: "r%03d", n) }
        var chat: ChatProjection = loaded(
            view(revision: 1, runs: [record(name(1), at: 1)], older: false), into: ChatProjection(threadId: "thr_1"))
        for n in 1...(kept + 3) { chat = told(name(n), at: Double(n), id: n, parent: nil, into: chat) }
        chat = told("helper of the first", at: 1.5, id: 900, parent: name(1), into: chat)
        chat = told("helper of the last", at: Double(kept) + 0.5, id: 901, parent: name(kept), into: chat)
        let old: ChatProjection = chat
        chat = loaded(view(revision: 2, runs: [record(name(kept + 3), at: Double(kept + 3))], older: true), into: chat)
        // The window's own, the newest that left it, and the helper of one that stays: r001 and r002 went.
        XCTAssertEqual(chat.runs.keys.sorted(), ["helper of the last"] + (3...(kept + 3)).map(name))
        // A copy written before this, large already, loses them as it is read.
        var copy: ChatProjection = old
        copy.view = chat.view
        XCTAssertEqual(ChatReducer.restored(copy).runs.keys.sorted(), chat.runs.keys.sorted())
    }

    func testWhatTheChatStillDrawsKeepsItsEvents() {
        var chat: ChatProjection = loaded(
            view(revision: 1, runs: [record("r2", at: 2), record("r3", at: 3)], older: true), into: ChatProjection(threadId: "thr_1"))
        // A page is held, so r2 joins it as it leaves the window.
        chat = ChatReducer.earlierLoaded(chat, runs: [record("r1", at: 1)], left: false, before: "r2", connection: chat.marks.connection)
        chat = told("r2", at: 2, id: 1, parent: nil, into: chat)
        chat = told("helper", at: 3.5, id: 2, parent: "r3", into: chat)
        // The stream told of r5 before a view listed it.
        chat = told("r5", at: 5, id: 3, parent: nil, into: chat)
        chat = loaded(view(revision: 2, runs: [record("r3", at: 3), record("r4", at: 4)], older: true), into: chat)
        XCTAssertEqual(chat.runs.keys.sorted(), ["helper", "r2", "r5"])
        // A chat opened again from its copy still has the helper's steps and the run no view listed yet.
        let reopened: ChatProjection = ChatReducer.restored(chat)
        XCTAssertNotNil(reopened.runs["helper"])
        XCTAssertNotNil(reopened.runs["r5"])
    }

    func testAPageGoesBeforeTheWindowOnceAndSaysWhetherMoreAreLeft() {
        let window: [RunRecord] = [record("r5", at: 5), record("r6", at: 6)]
        var chat: ChatProjection = loaded(view(revision: 1, runs: window, older: true), into: ChatProjection(threadId: "thr_1"))
        XCTAssertTrue(chat.hasEarlier, "the view says older runs are left")
        XCTAssertEqual(chat.oldestHeld, 5)
        // The page comes newest first, and holds a run the window holds (two reads crossed): it is held once.
        chat = ChatReducer.earlierLoaded(chat, runs: [record("r5", at: 5), record("r4", at: 4), record("r3", at: 3)], left: true, before: "r5", connection: chat.marks.connection)
        XCTAssertEqual(chat.heldRuns.map(\.id), ["r3", "r4", "r5", "r6"])
        XCTAssertEqual(chat.oldestHeld, 3)
        XCTAssertTrue(chat.hasEarlier)
        chat = ChatReducer.earlierLoaded(chat, runs: [record("r2", at: 2), record("r1", at: 1)], left: false, before: "r3", connection: chat.marks.connection)
        XCTAssertEqual(chat.heldRuns.map(\.id), ["r1", "r2", "r3", "r4", "r5", "r6"])
        XCTAssertFalse(chat.hasEarlier, "a page that was not full leaves none")
        let goals: [String] = transcript(of: chat, pending: [], mode: .showAll, streaming: false, context: .none).compactMap { item in
            if case .owner(_, let text, _, _) = item { text } else { nil }
        }
        XCTAssertEqual(goals, ["goal of r1", "goal of r2", "goal of r3", "goal of r4", "goal of r5", "goal of r6"])
    }

    func testAHelpersRunAtTheEdgeOfAPageIsNoMessageOfTheOwners() {
        var chat: ChatProjection = loaded(
            view(revision: 1, runs: [record("r5", at: 5)], older: true), into: ChatProjection(threadId: "thr_1"))
        // The oldest run of the page is a helper's, whose parent r2 is on the page before, not read yet.
        chat = ChatReducer.earlierLoaded(chat, runs: [record("r4", at: 4), record("h3", at: 3, parent: "r2")], left: true, before: "r5", connection: chat.marks.connection)
        let goals: [String] = transcript(of: chat, pending: [], mode: .showAll, streaming: false, context: .none).compactMap { item in
            if case .owner(_, let text, _, _) = item { text } else { nil }
        }
        XCTAssertEqual(goals, ["goal of r4", "goal of r5"])
        XCTAssertEqual(chat.oldestHeld, 3, "the next page is read from before the helper's run")
    }

    func testARunThatSlidesOutOfTheWindowStaysBetweenThePagesAndTheWindow() {
        var chat: ChatProjection = loaded(
            view(revision: 1, runs: [record("r3", at: 3), record("r4", at: 4)], older: true), into: ChatProjection(threadId: "thr_1"))
        chat = ChatReducer.earlierLoaded(chat, runs: [record("r2", at: 2), record("r1", at: 1)], left: false, before: "r3", connection: chat.marks.connection)
        // A new run came: the window of two now starts at r4, and r3 went out of it.
        chat = loaded(view(revision: 2, runs: [record("r4", at: 4), record("r5", at: 5)], older: true), into: chat)
        XCTAssertEqual(chat.heldRuns.map(\.id), ["r1", "r2", "r3", "r4", "r5"])
        XCTAssertFalse(chat.hasEarlier, "what the pages said is kept")
    }

    func testAChatWithNoPageReadKeepsNoneAsTheWindowMoves() {
        var chat: ChatProjection = loaded(
            view(revision: 1, runs: [record("r3", at: 3), record("r4", at: 4)], older: true), into: ChatProjection(threadId: "thr_1"))
        chat = loaded(view(revision: 2, runs: [record("r4", at: 4), record("r5", at: 5)], older: true), into: chat)
        XCTAssertEqual(chat.heldRuns.map(\.id), ["r4", "r5"], "the pill reads the slid run back with the page before r4")
        XCTAssertEqual(chat.oldestHeld, 4)
    }

    func testWhatARewindTookOutOfAnEarlierPageLeavesThePhoneToo() {
        var chat: ChatProjection = loaded(
            view(revision: 1, runs: [record("r5", at: 5), record("r6", at: 6)], older: true), into: ChatProjection(threadId: "thr_1"))
        let page: [RunRecord] = [record("r4", at: 4), record("r3", at: 3), record("r2", at: 2), record("r1", at: 1)]
        chat = ChatReducer.earlierLoaded(chat, runs: page, left: false, before: "r5", connection: chat.marks.connection)
        // The owner went back to r4: the two newest of what is left are the window, and r1 stays before them.
        chat = loaded(view(revision: 2, runs: [record("r2", at: 2), record("r3", at: 3)], older: true), into: chat)
        XCTAssertEqual(chat.heldRuns.map(\.id), ["r1", "r2", "r3"])
        XCTAssertFalse(chat.hasEarlier)
        // And to r2: the window is the whole chat.
        chat = loaded(view(revision: 3, runs: [record("r1", at: 1)], older: false), into: chat)
        XCTAssertEqual(chat.heldRuns.map(\.id), ["r1"])
        // It grows past the window again: with no page held, the view says whether older runs are left.
        chat = loaded(view(revision: 4, runs: [record("r8", at: 8), record("r9", at: 9)], older: true), into: chat)
        XCTAssertEqual(chat.heldRuns.map(\.id), ["r8", "r9"])
        XCTAssertTrue(chat.hasEarlier)
    }

    func testAPageIsTakenOnlyWhileTheRunItWasReadBeforeIsTheOldestHeld() {
        let asked: ChatProjection = loaded(
            view(revision: 1, runs: [record("r5", at: 5), record("r6", at: 6)], older: true), into: ChatProjection(threadId: "thr_1"))
        let page: [RunRecord] = [record("r4", at: 4), record("r3", at: 3), record("r2", at: 2), record("r1", at: 1)]
        // The owner went back to r3 while the page was read: it still tells r3 and r4.
        let rewound: ChatProjection = loaded(view(revision: 2, runs: [record("r1", at: 1), record("r2", at: 2)], older: false), into: asked)
        XCTAssertEqual(
            ChatReducer.earlierLoaded(rewound, runs: page, left: false, before: "r5", connection: rewound.marks.connection), rewound)
        // A new run came: r5 went out of the window, and the page ends before it.
        let moved: ChatProjection = loaded(view(revision: 2, runs: [record("r6", at: 6), record("r7", at: 7)], older: true), into: asked)
        XCTAssertEqual(ChatReducer.earlierLoaded(moved, runs: page, left: false, before: "r5", connection: moved.marks.connection), moved)
    }

    func testRunsBegunAtTheSameInstantKeepTheOrderTheyWereMadeIn() {
        // Item 3636: the page comes newest first; runs begun at one instant must not come back turned round, and the
        // next page is read from the oldest of them, by the opaque token the daemon gave it, sent back as given.
        var oldest: RunRecord = record("r1", at: 5)
        oldest.cursor = "c1.daemons-token"
        var chat: ChatProjection = loaded(
            view(revision: 1, runs: [record("r4", at: 5)], older: true), into: ChatProjection(threadId: "thr_1"))
        chat = ChatReducer.earlierLoaded(chat, runs: [record("r3", at: 5), record("r2", at: 5), oldest], left: false, before: "r4", connection: chat.marks.connection)
        XCTAssertEqual(chat.heldRuns.map(\.id), ["r1", "r2", "r3", "r4"])
        XCTAssertEqual(chat.oldestHeldRun?.id, "r1")
        XCTAssertEqual(chat.oldestHeldRun?.cursor, "c1.daemons-token")
        XCTAssertEqual(chat.oldestHeld, 5)
    }

    func testARunCarriesTheDaemonsCursorAndAnOlderDaemonGivesNone() throws {
        // Item 3636: the token is read off the run as the daemon sent it; a run from before it has none, and the
        // page before it is then read by the time alone.
        let sent: String = """
            {"id":"r1","thread_id":"thr_1","goal":"g","mode":"task","model":"m","status":"done","created_at":5,
             "finished_at":6,"result":"","parent_run_id":null,"source":"ui","effort":null,"cursor":"c1.daemons-token"}
            """
        let run: RunRecord = try JSONDecoder().decode(RunRecord.self, from: Data(sent.utf8))
        XCTAssertEqual(run.cursor, "c1.daemons-token")
        let older: RunRecord = try JSONDecoder().decode(
            RunRecord.self, from: Data(sent.replacingOccurrences(of: ",\"cursor\":\"c1.daemons-token\"", with: "").utf8))
        XCTAssertNil(older.cursor)
    }

    func testThePagesAreNeverCached() throws {
        var chat: ChatProjection = loaded(
            view(revision: 1, runs: [record("r3", at: 3)], older: true), into: ChatProjection(threadId: "thr_1"))
        chat = ChatReducer.earlierLoaded(chat, runs: [record("r2", at: 2)], left: false, before: "r3", connection: chat.marks.connection)
        let copy: ChatProjection = try JSONDecoder().decode(ChatProjection.self, from: try JSONEncoder().encode(chat))
        XCTAssertEqual(copy.heldRuns.map(\.id), ["r3"], "a chat opens again with its newest page")
        XCTAssertTrue(copy.hasEarlier)
    }
}
