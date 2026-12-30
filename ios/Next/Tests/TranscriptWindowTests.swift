import XCTest

@testable import DotEngine
@testable import DotNext

/// Item 2633: the stretch of a long chat the transcript draws (`TranscriptWindow`).
final class TranscriptWindowTests: XCTestCase {
    private func blocks(_ count: Int) -> [TranscriptBlock] {
        (0..<count).map { index in
            index % 5 == 4
                ? .steps([.thought(id: "th:\(index)", text: "thinking", live: false), .thought(id: "th:\(index)b", text: "more", live: false)])
                : .item(.note(id: "n:\(index)", text: "note \(index)"))
        }
    }

    func testALongChatDrawsItsNewestBlocksAndAShortOneAll() {
        let long: [TranscriptBlock] = blocks(200)
        XCTAssertEqual(TranscriptWindow.newest.drawn(long).map(\.id), long.suffix(TranscriptWindow.first).map(\.id))
        XCTAssertEqual(TranscriptWindow.newest.drawn(blocks(TranscriptWindow.whole)).count, TranscriptWindow.whole, "a chat of a few dozen turns is drawn whole")
        XCTAssertEqual(TranscriptWindow.all.drawn(long).count, 200)
    }

    func testAWindowFromABlockKeepsItWhileBlocksStreamInAtTheEnd() {
        let start: String = blocks(200)[170].id
        let window: TranscriptWindow = .from(start)
        XCTAssertEqual(window.drawn(blocks(200)).first?.id, start)
        XCTAssertEqual(window.drawn(blocks(230)).first?.id, start, "new blocks join the window; none leaves its top")
        XCTAssertEqual(window.drawn(blocks(230)).count, 60)
        XCTAssertEqual(TranscriptWindow.from("gone").drawn(blocks(200)).count, TranscriptWindow.first, "a start no longer held draws the newest")
    }

    /// Item 4445: the reader of a long task's newest steps stays where they read while the older ones come.
    func testAChatOpenedAtItsEndKeepsItsFirstStepWhenTheOlderOnesCame() throws {
        func note(_ id: Int) -> TranscriptBlock { .item(.note(id: "n:\(id)", text: "note")) }
        let message: TranscriptBlock = .item(.owner(id: "u:run_a", text: "Read it all", delivery: nil, files: []))
        let window: TranscriptWindow = try XCTUnwrap(.opening([message] + (60...100).map(note), run: "run_a"))
        XCTAssertEqual(window, .from("n:60"), "the older steps go between the message and this one")
        XCTAssertEqual(window.drawn([message] + (1...100).map(note)).map(\.id), (60...100).map { "n:\($0)" })

        let steps: [TranscriptItem] = (1...70).map { .thought(id: "th:\($0)", text: "step", live: false) }
        XCTAssertEqual(
            TranscriptBlock.of(steps, sources: [:], seam: "th:60").map(\.id), ["steps:th:1", "steps:th:60"],
            "steps that came later do not join the block being read")
        XCTAssertEqual(TranscriptWindow.opening(blocks(200), run: nil), .from(blocks(200)[170].id), "any other chat opens as ever")
        XCTAssertEqual(TranscriptWindow.opening([message], run: "run_a"), .from("u:run_a"))
        XCTAssertNil(TranscriptWindow.opening([], run: nil))
    }

    func testOnlyAReaderBelowTheOlderStepsIsPutBack() {
        let drawn: [String] = ["u:old", "u:run_a", "a:1", "a:2", "a:60", "a:61"]
        XCTAssertEqual(anchorWhenOlderStepsCome(visible: ["a:61", "a:60"], drawn: drawn, message: "u:run_a"), "a:60")
        XCTAssertNil(anchorWhenOlderStepsCome(visible: ["u:run_a", "a:60"], drawn: drawn, message: "u:run_a"), "the message stays in sight")
        XCTAssertNil(anchorWhenOlderStepsCome(visible: ["a:60"], drawn: ["a:60", "a:61"], message: "u:run_a"), "nothing came into the window")
    }

    /// The chat as the screen builds it: opened at its newest steps, then with the older ones.
    @MainActor func testTheBlockBeingReadIsTheSameOnceTheOlderStepsCame() throws {
        func call(_ id: Int) -> EventRecord {
            EventRecord(
                id: id, runId: "run_a", ts: Double(id), kind: "tool_call",
                data: ["call_id": .string("c\(id)"), "tool": .string("shell"), "step": .int(id)])
        }
        let run: RunRecord = RunRecord(
            id: "run_a", threadId: "thr", goal: "Read it all", mode: "task", model: "m", status: "running", createdAt: 1, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        let view: ThreadView = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run], older: false, newest: RunDetail(run: run, title: "Chat", active: true, held: false, choices: nil),
            newestEvents: (6...9).map(call), newestEventsCut: true,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [])
        let shown: ChatShown = ChatShown()
        func blocks(_ chat: ChatProjection, version: Int) -> [TranscriptBlock] {
            let key: ShownKey = ShownKey(
                version: version, pending: [], telling: .steps(.showAll), streaming: true, context: .none,
                lines: TranscriptLines(autoLines: true, workTime: false, foldSteps: false))
            return shown.drawn(of: chat, key: key).blocks
        }
        var chat: ChatProjection = ChatReducer.opening(ChatProjection(threadId: "thr"), connection: 1).0
        chat = ChatReducer.viewLoaded(ChatReducer.opened(chat, connection: 1), view: view, connection: 1).0
        chat = ChatReducer.frame(chat, .historySent(HistorySent(runId: "run_a", sentTo: 0)), connection: 1).0
        let first: [TranscriptBlock] = blocks(chat, version: 1)
        let window: TranscriptWindow = try XCTUnwrap(.opening(first, run: chat.runOpenedAtItsEnd))
        let read: [String] = window.drawn(first).map(\.id)
        for id in 1...5 { chat = ChatReducer.frame(chat, .event(call(id)), connection: 1).0 }
        XCTAssertEqual(window.drawn(blocks(chat, version: 2)).map(\.id), read)
        chat = ChatReducer.frame(chat, .historySent(HistorySent(runId: "run_a", sentTo: nil)), connection: 1).0
        let whole: [TranscriptBlock] = blocks(chat, version: 3)
        XCTAssertEqual(window.drawn(whole).map(\.id), read)
        XCTAssertGreaterThan(whole.count, first.count, "the older steps stand before the window")
    }

    func testEarlierAddsAStepOfOlderBlocksThenAll() {
        let held: [TranscriptBlock] = blocks(200)
        var window: TranscriptWindow = TranscriptWindow.newest.earlier(held)
        XCTAssertEqual(window.drawn(held).count, TranscriptWindow.first + TranscriptWindow.step)
        for _ in 0..<3 { window = window.earlier(held) }
        XCTAssertEqual(window.drawn(held).count, 190)
        XCTAssertEqual(window.earlier(held), .all, "fewer than a step left: every block")
    }

    /// Item 4038: the last rows are never lazy, and a row moves to the lazy stack only far above the screen.
    func testTheTailStartsAtTheHeldBlockWhileBlocksComeAtTheEnd() {
        let ids: [String] = blocks(200).map(\.id)
        let tail: Int = TranscriptWindow.tail
        XCTAssertEqual(TranscriptWindow.tailStart(ids, held: nil, following: true), 200 - tail)
        XCTAssertEqual(TranscriptWindow.tailStart(Array(ids.prefix(5)), held: nil, following: true), 0, "a short chat is all tail")
        let held: String = ids[100]
        XCTAssertEqual(TranscriptWindow.tailStart(Array(ids.prefix(100 + 3 * tail)), held: held, following: true), 100)
        XCTAssertEqual(TranscriptWindow.tailStart(Array(ids.prefix(101 + 3 * tail)), held: held, following: true), 101 + 2 * tail)
        XCTAssertEqual(TranscriptWindow.tailStart(ids, held: held, following: false), 100, "the owner reads up there: nothing moves")
        XCTAssertEqual(TranscriptWindow.tailStart(ids, held: "gone", following: false), 200 - tail)
    }

    func testReachingASavedMessageDrawsItsBlockWithOneAbove() {
        let held: [TranscriptBlock] = blocks(200)
        XCTAssertEqual(TranscriptWindow.newest.reaching("n:20", in: held), .from("steps:th:19"))
        XCTAssertEqual(TranscriptWindow.newest.reaching("th:24b", in: held), .from("n:23"), "a step among a block's rows")
        XCTAssertEqual(TranscriptWindow.newest.reaching("n:195", in: held), .newest, "drawn already")
        XCTAssertEqual(TranscriptWindow.newest.reaching("n:1", in: held), .all)
        XCTAssertEqual(TranscriptWindow.newest.reaching("u:older", in: held), .newest, "not held: a page of older runs decides")
    }
}
