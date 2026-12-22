import XCTest

@testable import DotEngine

/// Item 3890: a message's time from the tap on Send to the first words of its answer drawn.
final class SendTimingTests: XCTestCase {
    private func sent(runsBefore: Set<String>) -> SendTimings {
        SendTimings().sent("key", thread: "thr_1", at: 100, runsBefore: runsBefore)
    }

    func testTheFirstAnswerOfANewRunIsTimedOnceAndTheLineBeforeItApart() {
        var timings: SendTimings = sent(runsBefore: ["run_old"])
        timings = timings.drew(.answer, run: "run_old", thread: "thr_1", at: 100.1)
        timings = timings.drew(.answer, run: "run_new", thread: "thr_2", at: 100.2)
        XCTAssertTrue(timings.isEmpty, "an older run's words, or another chat's, answer nothing")
        timings = timings.drew(.earlyLine, run: "run_new", thread: "thr_1", at: 100.3)
        timings = timings.drew(.earlyLine, run: "run_new", thread: "thr_1", at: 100.9)
        timings = timings.drew(.answer, run: "run_new", thread: "thr_1", at: 102.5)
        timings = timings.drew(.answer, run: "run_new", thread: "thr_1", at: 109)
        XCTAssertEqual(timings.earlyLineMs, [300])
        XCTAssertEqual(timings.answerMs, [2500])
        XCTAssertEqual(timings.untimed, 0)
        XCTAssertFalse(timings.isWaiting)
    }

    func testWhatTheOwnerDidNotSeeHasNoTimeAndIsCounted() {
        let waiting: SendTimings = sent(runsBefore: [])
        let ends: [SendTimings] = [
            waiting.drew(.noAnswer, run: "run_new", thread: "thr_1", at: 101),
            waiting.missed(run: "run_new", thread: "thr_1"),
            waiting.left("thr_1"),
            waiting.dropped("key"),
            waiting.leftAll(),
            waiting.sent("next", thread: "thr_1", at: 101, runsBefore: []).left("thr_1"),
        ]
        XCTAssertEqual(ends.map(\.untimed), [1, 1, 1, 1, 1, 2])
        XCTAssertTrue(ends.allSatisfy { $0.answerMs.isEmpty && !$0.isWaiting })
        XCTAssertEqual(waiting.skipped().untimed, 1)
        XCTAssertTrue(waiting.left("thr_2").isWaiting)
        XCTAssertEqual(waiting.dropped("other"), waiting)
    }

    func testAMessageSentWithTheChatsEndOutOfSightHasNoTimeWheneverTheAnswerIsDrawn() {
        let away: SendTimings = SendTimings().left("thr_1").told()
        let sentThere: SendTimings = away.sent("key", thread: "thr_1", at: 100, runsBefore: []).cameBack("thr_1")
            .drew(.answer, run: "run_new", thread: "thr_1", at: 160)
        XCTAssertEqual(sentThere.answerMs, [])
        XCTAssertEqual(sentThere.untimed, 1)
        let back: SendTimings = sentThere.sent("next", thread: "thr_1", at: 170, runsBefore: ["run_new"])
            .drew(.answer, run: "run_next", thread: "thr_1", at: 172)
        XCTAssertEqual(back.answerMs, [2000])
        XCTAssertEqual(away.sent("other", thread: "thr_2", at: 1, runsBefore: []).untimed, 0)
    }

    func testANewChatIsTimedUnderTheNameTheMacGivesIt() {
        let timings: SendTimings = SendTimings().sent("key", thread: "key", at: 1, runsBefore: []).renamed("key", to: "thr_9")
            .drew(.answer, run: "run_1", thread: "thr_9", at: 4)
        XCTAssertEqual(timings.answerMs, [3000])
    }

    func testToldNumbersAreGoneAndWaitingMessagesStay() {
        let timings: SendTimings = sent(runsBefore: []).skipped().told()
        XCTAssertTrue(timings.isEmpty)
        XCTAssertTrue(timings.isWaiting)
    }

    func testASendTheMacPutElsewhereIsNotTimed() {
        let item: OutboxItem = OutboxItem(id: "key", action: .message(thread: "thr_1", text: "t", images: [], uploaded: [], picks: .none), createdAt: 1)
        func answer(beside: String?, queued: [QueuedMessageView]) -> Bool {
            goesElsewhere(item, QueueView(held: false, messages: queued, besideRunId: nil, besideThreadId: beside))
        }
        XCTAssertFalse(answer(beside: nil, queued: []), "started at once, where it was typed")
        XCTAssertFalse(answer(beside: "thr_1", queued: []))
        XCTAssertTrue(answer(beside: "thr_2", queued: []), "a chat of its own")
    }

    private func run(_ id: String, status: String) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal", mode: "chat", model: "m", status: status, createdAt: 1, finishedAt: nil, result: "",
            parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func chat(runs: [RunRecord], queued: [QueuedMessageView], events: [EventRecord], freshness: Freshness) -> ChatProjection {
        ChatProjection.drawn(
            view: ThreadView(
                revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
                summary: nil, runs: runs, older: false, newest: nil, newestEvents: [], newestEventsCut: false,
                queue: QueueView(held: false, messages: queued, besideRunId: nil, besideThreadId: nil),
                asks: [], helpers: [], background: [], reactions: [], drafts: []),
            events: events, freshness: freshness)
    }

    func testOnlyAMessageIntoACurrentChatAtRestIsTimed() {
        let rest: ChatProjection = chat(runs: [run("r1", status: "done")], queued: [], events: [], freshness: .live)
        XCTAssertTrue(timesAnswer(in: rest, steerInto: nil, unsent: [], online: true))
        XCTAssertFalse(timesAnswer(in: rest, steerInto: nil, unsent: [], online: false), "no link")
        XCTAssertFalse(timesAnswer(in: rest, steerInto: "r1", unsent: [], online: true), "into a run at work")
        func unsent(_ delivery: Delivery) -> [PendingMessage] {
            [PendingMessage(key: "k", text: "t", kind: .queue, at: 1, delivery: delivery)]
        }
        XCTAssertFalse(timesAnswer(in: rest, steerInto: nil, unsent: unsent(.sending), online: true), "behind a message on its way")
        XCTAssertTrue(timesAnswer(in: rest, steerInto: nil, unsent: unsent(.rejected(.tooOld)), online: true), "a refused one holds nothing")
        XCTAssertFalse(timesAnswer(in: nil, steerInto: nil, unsent: [], online: true))
        let working: ChatProjection = chat(runs: [run("r1", status: "running")], queued: [], events: [], freshness: .live)
        XCTAssertFalse(timesAnswer(in: working, steerInto: nil, unsent: [], online: true), "behind a run at work")
        let stale: ChatProjection = chat(runs: [run("r1", status: "done")], queued: [], events: [], freshness: .cached)
        XCTAssertFalse(timesAnswer(in: stale, steerInto: nil, unsent: [], online: true), "an old answer may still arrive")
    }

    func testRowsSayWhatTheyShowAndOfWhichRun() {
        let events: [EventRecord] = [
            EventRecord(id: 5, runId: "r1", ts: 1, kind: "assistant", data: ["text": .string("Hello")]),
            EventRecord(id: 6, runId: "r1", ts: 2, kind: "approval_requested", data: ["approval_id": .string("apr_1")]),
        ]
        let held: ChatProjection = chat(runs: [run("r1", status: "running")], queued: [], events: events, freshness: .live)
        func seen(_ item: TranscriptItem) -> String? { seenRow(of: item, in: held).map { "\($0.row) \($0.run)" } }
        XCTAssertEqual(seen(.answer(id: "w:r2", text: "Hi", writing: true, endedAt: nil)), "answer r2")
        XCTAssertEqual(seen(.answer(id: "r:r2", text: "Hi", writing: false, endedAt: 3)), "answer r2")
        XCTAssertEqual(seen(.answer(id: "a:5", text: "Hello", writing: false, endedAt: nil)), "answer r1")
        XCTAssertNil(seen(.answer(id: "a:99", text: "Gone", writing: false, endedAt: nil)))
        XCTAssertEqual(seen(.firstWords(id: "fw:r2", text: "")), "earlyLine r2")
        XCTAssertEqual(seen(.ended(id: "e:r2", status: "failed", detail: "x")), "noAnswer r2")
        XCTAssertEqual(seen(.limit(id: "e:r2", resetsAt: nil)), "noAnswer r2")
        XCTAssertNil(seen(.owner(id: "u:r2", text: "t", delivery: nil, files: [])))
    }

    func testTimesGoInARequestOfTheirOwn() {
        func report(_ at: Double) -> PhoneReport {
            PhoneReport(source: .app, beginsAt: at, endsAt: at, appVersion: "1", osVersion: "iOS 26.1")
        }
        var timed: PhoneReport = report(2)
        timed.answerMs = [1200]
        timed.untimedMessages = 1
        let (first, rest): ([PhoneReport], [PhoneReport]) = reportsToSend([report(1), timed, report(3)])
        XCTAssertEqual(first, [report(1)], "an older daemon refuses the whole request that holds a time")
        XCTAssertEqual(reportsToSend(rest).send, [timed])
        XCTAssertEqual(reportsToSend(reportsToSend(rest).keep).send, [report(3)])
    }
}
