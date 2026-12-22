import XCTest

@testable import DotEngine

/// The owner's report of 2026-11-28 on DotNext: a queued message says whether it may run as a task of its own (item
/// 2131), a message that goes puts the keyboard away (item 2133), and a removed message leaves the queue sheet (item 2134).
final class ChatOwnerReportTests: XCTestCase {
    func testAQueuedMessageSaysWhetherItMayRunSeparatelyAndAnOlderMacSaysItMayNot() throws {
        let decoder: JSONDecoder = JSONDecoder()
        let now: QueuedMessageView = try decoder.decode(
            QueuedMessageView.self,
            from: Data(#"{"id":"que_1","thread_id":"thr_1","position":1,"text":"Plan the trip","created_at":1,"source":"ui","separate":true}"#.utf8))
        XCTAssertTrue(now.separate, "a plain message of a chat that may run several tasks")
        let older: QueuedMessageView = try decoder.decode(
            QueuedMessageView.self,
            from: Data(#"{"id":"que_1","thread_id":"thr_1","position":1,"text":"Plan the trip","created_at":1,"source":"ui"}"#.utf8))
        XCTAssertFalse(older.separate, "a Mac before item 2131 offers no Run separately")
    }

    func testAMessageThatGoesPutsTheKeyboardAwayAndAStopOrTheRecorderDoesNot() {
        for action: ComposerAction in [.send, .queue, .steer, .confirmEdit] {
            XCTAssertTrue(putsKeyboardAway(action, recording: false), "\(action) sends the owner's words")
            XCTAssertFalse(putsKeyboardAway(action, recording: true), "\(action) while the recorder is up: its words are not in the field yet")
        }
        XCTAssertFalse(putsKeyboardAway(.stop, recording: false), "a Stop sends nothing")
    }

    func testTheQueueSheetHidesARemovedMessageUntilTheMacDropsItAndShowsARefusedOne() {
        let first: QueuedMessageView = QueuedMessageView(id: "q1", threadId: "thr_1", position: 1, text: "First", createdAt: 1, source: "phone")
        let second: QueuedMessageView = QueuedMessageView(id: "q2", threadId: "thr_1", position: 2, text: "Second", createdAt: 2, source: "phone")
        let removal: OutboxItem = OutboxItem(id: "o1", action: .removeQueued(thread: "thr_1", message: "q1"), createdAt: 3)
        XCTAssertEqual(shownQueue([first, second], leaving: ["q1"], outbox: [removal]).map(\.id), ["q2"], "hidden while the removal is on its way")
        XCTAssertEqual(shownQueue([first, second], leaving: [], outbox: [removal]).map(\.id), ["q2"], "in a sheet opened again too")
        XCTAssertEqual(shownQueue([first, second], leaving: ["q1"], outbox: []).map(\.id), ["q2"], "hidden until the Mac's queue drops it")
        XCTAssertEqual(shownQueue([first, second], leaving: [], outbox: []).map(\.id), ["q1", "q2"], "the Mac refused it: it shows again")
    }

    /// Item 3639: with no link, a second tap put the same reaction on once more instead of taking it off.
    func testAReactionOnItsWayCountsForTheNextTap() {
        let held: [ReactionRecord] = [ReactionRecord(runId: "run_1", message: "answer", reaction: "heart")]
        let tap: (String, String, Bool) -> OutboxItem = { id, reaction, on in
            OutboxItem(id: id, action: .react(run: "run_1", thread: "thr_1", message: "answer", reaction: reaction, on: on), createdAt: 1)
        }
        XCTAssertEqual(reactionsOn(held, run: "run_1", message: "answer", outbox: [tap("1", "like", true)]), ["heart", "like"])
        XCTAssertEqual(reactionsOn(held, run: "run_1", message: "answer", outbox: [tap("1", "like", true), tap("2", "like", false)]), ["heart"])
        XCTAssertEqual(reactionsOn(held, run: "run_1", message: "answer", outbox: [tap("1", "heart", false)]), [])
        XCTAssertEqual(reactionsOn(held, run: "run_2", message: "answer", outbox: [tap("1", "like", true)]), [], "another run's message has its own")
    }
}
