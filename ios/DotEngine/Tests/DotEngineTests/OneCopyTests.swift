import XCTest

@testable import DotEngine

/// Item 4044: a run that goes on from an earlier one with its goal (Continue, a secret saved on a left card, a kept
/// step answered without words) draws no message of the owner's, so the one that stands before it is not drawn twice.
final class OneCopyTests: XCTestCase {
    private let request: String = "Read the visits of my site"

    private func run(_ id: String, at: Int, source: String, goesOn: Bool?) throws -> RunRecord {
        let goesOnField: String = goesOn.map { ",\"goes_on\":\($0)" } ?? ""
        return try JSONDecoder().decode(
            RunRecord.self,
            from: Data(
                """
                {"id":"\(id)","thread_id":"thr_1","goal":"\(request)","mode":"task","model":"m","status":"done","created_at":\(at),
                 "finished_at":\(at + 1),"result":"Answer \(id)","parent_run_id":null,"source":"\(source)","effort":null,
                 "rewindable":true\(goesOnField)}
                """.utf8))
    }

    private func chat(_ runs: [RunRecord]) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: runs, older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [])
        chat.freshness = .live
        return chat
    }

    private func rows(_ chat: ChatProjection) -> [String] {
        transcript(of: chat, pending: [], mode: .hideAll, streaming: true, context: .none).map(\.id)
    }

    func testARunThatGoesOnDrawsNoSecondCopy() throws {
        let runs: [RunRecord] = [
            try run("run_a", at: 1, source: "ui", goesOn: false),
            // A secret saved on a left card, or a kept step answered without words: the owner's press names the source.
            try run("run_b", at: 3, source: "ui", goesOn: true),
            try run("run_c", at: 5, source: "resume", goesOn: true),
        ]
        XCTAssertEqual(rows(chat(runs)), ["u:run_a", "r:run_a", "r:run_b", "r:run_c"])
        XCTAssertFalse(ownerMessageOffer(run: runs[1], chatWorking: false).canRewind, "no message of the owner's to edit or retry")
    }

    func testAnOlderMacsResumedRunDrawsNoneAndItsOtherRunsDrawAsBefore() throws {
        let runs: [RunRecord] = [
            try run("run_a", at: 1, source: "ui", goesOn: nil),
            try run("run_b", at: 3, source: "ui", goesOn: nil),
            try run("run_c", at: 5, source: "resume", goesOn: nil),
        ]
        XCTAssertEqual(rows(chat(runs)), ["u:run_a", "r:run_a", "u:run_b", "r:run_b", "r:run_c"])
    }

    /// Item 4176: the row of a message changes its id as the Mac takes it (`p:` to the run's `u:`), and it is still the
    /// message that stood there, so it rises only once.
    func testTheRunsRowStandsForTheMessageThatWaitedUnderItsWords() throws {
        let waiting: PendingMessage = PendingMessage(key: "key_1", text: request, kind: .queue, at: 1, delivery: .sending)
        let before: [TranscriptItem] = transcript(of: chat([]), pending: [waiting], mode: .hideAll, streaming: true, context: .none)
        let waited: Set<String> = Set(before.compactMap(waitingWords))
        XCTAssertEqual(waited, [request])
        let after: [TranscriptItem] = transcript(
            of: chat([try run("run_a", at: 2, source: "ui", goesOn: false)]), pending: [], mode: .hideAll, streaming: true, context: .none)
        XCTAssertEqual(after.filter { standsForWaiting($0, waited: waited) }.map(\.id), ["u:run_a"], "the message's row, not its answer's")
        XCTAssertFalse(before.contains { standsForWaiting($0, waited: waited) }, "the waiting row itself rises")
        let steered: TranscriptItem = .owner(id: "s:12", text: request, delivery: nil, files: [])
        XCTAssertTrue(standsForWaiting(steered, waited: waited), "a message sent into the run at work")
        XCTAssertFalse(standsForWaiting(.owner(id: "u:run_b", text: "Another one", delivery: nil, files: []), waited: waited))
    }

    func testTheSameWordsSentTwiceStandTwice() throws {
        let runs: [RunRecord] = [try run("run_a", at: 1, source: "ui", goesOn: false), try run("run_b", at: 3, source: "ui", goesOn: false)]
        XCTAssertEqual(rows(chat(runs)), ["u:run_a", "r:run_a", "u:run_b", "r:run_b"])
    }

    func testARunHeardOnTheStreamDrawsNoneNorOnceItEnded() throws {
        var streamed: ChatProjection = chat([try run("run_a", at: 1, source: "ui", goesOn: false)])
        let queued: EventRecord = EventRecord(
            id: 10, runId: "run_b", ts: 3, kind: "run_queued",
            data: ["goal": .string(request), "parent_run_id": .null, "goes_on": .bool(true)])
        streamed.runs["run_b"] = RunTimeline().adding(queued)
        XCTAssertEqual(rows(streamed), ["u:run_a", "r:run_a"])
        let ended: RunRecord = try run("run_b", at: 3, source: "ui", goesOn: true).ended("done", result: "Answer", at: 4)
        XCTAssertEqual(ended.goesOn, true, "the run keeps it when the stream says it ended")
    }
}
