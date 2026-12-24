import XCTest

@testable import DotEngine

/// The result of a task the owner handled beside a chat's run, handed to that chat (item 2759): its `steer` event is
/// one line with the task's title, read out of the daemon's `shown`, never its result, the owner's message nor the
/// note's words to the model (item 4042).
final class TaskResultTests: XCTestCase {
    private func chat(_ events: [EventRecord]) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        let run: RunRecord = RunRecord(
            id: "run_a", threadId: "thr_1", goal: "Write the report", mode: "task", model: "m", status: "running", createdAt: 1, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "AI-Video-Creator", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [], shownEvents: nil)
        for event in events {
            chat.runs[event.runId] = (chat.runs[event.runId] ?? RunTimeline()).adding(event) ?? chat.runs[event.runId]
        }
        chat.freshness = .live
        return chat
    }

    /// The note the run's model reads, as `task_results.py` writes it, and the line the daemon gives the pages.
    private let note: String = """
        [system note] While this chat's run worked, the owner handled “Find a dentist” in another chat with Dot; its result follows. It is the owner's side work, not a new request: take it into account in your own work, and read_chat thr_2 reads that chat whole.
        <task_result nonce="0a1b2c3d4e5f6071" chat="thr_2">
        Dr. Mehta's clinic is open on Saturday from 9 to 13.
        </task_result nonce="0a1b2c3d4e5f6071">
        """
    /// A line stored before item 4042, with the start of the result's Markdown after it.
    private let shown: String = "“Find a dentist” with Dot: ## Dr. Mehta **clinic** is open on Saturday\n...[698 more chars]"

    func testATasksResultIsOneLineWithItsTitle() {
        let steer: EventRecord = EventRecord(
            id: 501, runId: "run_a", ts: 501, kind: "steer",
            data: [
                "text": .string(note), "files": .array([]), "vouches": .bool(false), "tainted": .bool(false), "reaction": .string("note"),
                "of_dot": .bool(true), "source": .string(taskResultSource), "task_run_id": .string("run_b"), "task_thread_id": .string("thr_2"),
                "shown": .string(shown),
            ])
        let expected: TranscriptItem = .taskResult(id: "n:501", title: "Find a dentist", thread: "thr_2")
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: chat([steer]), pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertTrue(items.contains(expected), "\(mode): \(items.map(\.id))")
            XCTAssertFalse(items.contains { if case .note = $0 { true } else { false } }, "\(mode): drawn once, not as the note's words")
            XCTAssertFalse(items.contains { if case .owner(let id, _, _, _) = $0 { id == "s:501" } else { false } }, "\(mode): not the owner's message")
        }
        let told: [TranscriptItem] = conversation(of: chat([steer]), pending: [], streaming: true, context: .none)
        XCTAssertTrue(told.contains(expected), "\(told.map(\.id))")
    }

    func testTheTitleIsReadOutOfEveryStoredForm() {
        XCTAssertEqual(taskResultTitle("“Find a dentist” with Dot"), "Find a dentist")
        XCTAssertEqual(taskResultTitle(shown), "Find a dentist")
        XCTAssertEqual(taskResultTitle("“Read “Dune” again” with Scout: it says ” with no end"), "Read “Dune” again")
        XCTAssertEqual(taskResultTitle("“**Dentist** `list`” with Dot"), "Dentist list")
        XCTAssertEqual(taskResultTitle("“A very long title\n...[12 more chars]"), "A very long title")
    }
}
