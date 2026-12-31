import Foundation
import XCTest

@testable import DotEngine

/// A question card's ends on the phone (item 2689), as the daemon keeps them (`agent/question_cards.py`): one pure read
/// of the state from a record's status and who decided, the engine's reading of that from an approval record and an
/// `approval_decided` event, and the dock's letting the card go at once whatever ended it.
final class QuestionCardsTests: XCTestCase {
    private func record(_ id: String, status: String = "left", decidedBy: String? = nil, severity: String = "question") -> ApprovalRecord {
        ApprovalRecord(
            id: id, runId: "run_a", createdAt: 1, status: status, tool: "ask_user", summary: "Which?", severity: severity,
            args: nil, note: nil, keptUntil: nil, decidedBy: decidedBy)
    }

    private func runRecord(_ id: String = "run_a", status: String = "running") -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal of \(id)", mode: "task", model: "m", status: status, createdAt: 1, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func threadView(
        _ asks: [ApprovalRecord], revision: Int = 7, status: String = "running", newestEvents: [EventRecord] = []
    ) -> ThreadView {
        ThreadView(
            revision: revision, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [runRecord(status: status)], older: false, newest: nil, newestEvents: newestEvents, newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: asks, helpers: [],
            background: [], reactions: [], drafts: [])
    }

    private func projection(_ asks: [ApprovalRecord]) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = threadView(asks)
        chat.freshness = .live
        chat.marks.connection = 3
        return chat
    }

    private func decided(_ id: String, at: Int, status: String, decidedBy: String? = nil, note: String = "") -> EventRecord {
        var data: [String: JSONValue] = [
            "approval_id": .string(id), "status": .string(status), "note": .string(note),
        ]
        if let decidedBy { data["decided_by"] = .string(decidedBy) }
        return EventRecord(id: at, runId: "run_a", ts: Double(at), kind: "approval_decided", data: data)
    }

    /// Each state a card can have, from its status and decider alone: open while it waits, answered,
    /// skipped, replaced and closed told apart by who decided, and expired for any other end. A status this phone does
    /// not know has no state, never a guessed one.
    func testEachEndIsReadFromTheStatusAndWhoDecided() {
        XCTAssertEqual(questionCardState(status: "pending", decidedBy: nil), .open)
        XCTAssertEqual(questionCardState(status: "left", decidedBy: nil), .open)
        XCTAssertEqual(questionCardState(status: "left", decidedBy: "chat"), .open, "only a decided card has an end")
        XCTAssertEqual(questionCardState(status: "approved", decidedBy: nil), .answered)
        XCTAssertEqual(questionCardState(status: "approved", decidedBy: QuestionCardDeciders.chat), .answered)
        XCTAssertEqual(questionCardState(status: "denied", decidedBy: nil), .skipped)
        XCTAssertEqual(questionCardState(status: "expired", decidedBy: QuestionCardDeciders.replaced), .replaced)
        XCTAssertEqual(questionCardState(status: "expired", decidedBy: QuestionCardDeciders.agent), .closed)
        XCTAssertEqual(questionCardState(status: "expired", decidedBy: nil), .expired)
        XCTAssertEqual(questionCardState(status: "expired", decidedBy: "timeout"), .expired, "any other expiry stays expired")
        XCTAssertNil(questionCardState(status: "something-new", decidedBy: nil))
        XCTAssertEqual([QuestionCardDeciders.chat, QuestionCardDeciders.replaced, QuestionCardDeciders.agent], ["chat", "replaced", "agent"])
    }

    /// An answered card shows its option with the letter filled, a message written in the chat with the card's own
    /// words, or another answer with its pencil; a message that is exactly an option's label is that option (the web's
    /// `answeredRow`).
    func testAnAnsweredCardShowsItsOptionTheChatOrItsOwnWords() {
        let choices: [AskOption] = [
            AskOption(label: "Jobs", detail: "", recommended: false),
            AskOption(label: "Gistsmith", detail: "", recommended: true),
        ]
        XCTAssertEqual(choiceCardAnswer(note: "Gistsmith", decidedBy: nil, choices: choices), .option(1))
        XCTAssertEqual(
            choiceCardAnswer(note: "Gistsmith", decidedBy: QuestionCardDeciders.chat, choices: choices), .option(1),
            "a message that is exactly an option's label is that option")
        XCTAssertEqual(
            choiceCardAnswer(note: " Gistsmith\n", decidedBy: QuestionCardDeciders.chat, choices: choices), .option(1),
            "the spaces around a message are not part of it, as on the web")
        XCTAssertEqual(
            choiceCardAnswer(note: "Research agent projects like Dot", decidedBy: QuestionCardDeciders.chat, choices: choices),
            .inChat)
        XCTAssertEqual(
            choiceCardAnswer(note: "Research agent projects like Dot", decidedBy: nil, choices: choices),
            .words("Research agent projects like Dot"))
        XCTAssertEqual(choiceCardAnswer(note: "Jobs", decidedBy: nil, choices: choices), .option(0), "the option the Mac recorded")
        XCTAssertEqual(choiceCardAnswer(note: "", decidedBy: nil, choices: choices), .words(""))
    }

    func testAnOfflineChoiceWaitsForItsReceiptAndUsesOnlyTheMacsEnding() {
        let item = OutboxItem(id: "send", action: .decision(approval: "card", run: "r", thread: "t", approve: true, note: "A", remember: false), createdAt: 0)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: .queuedOffline, reply: nil), .waiting)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: .submitting, reply: .attempted), .waiting)
        let received = choiceReceipt(.answered(item, status: "approved"))
        XCTAssertEqual(received?.id, "card")
        XCTAssertEqual(received?.reply, .received)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: .pending, reply: received?.reply), .received)
        XCTAssertEqual(choiceCardDisplay(state: .answered, phase: nil, reply: received?.reply), .ended(.answered, late: false))

        let late = choiceReceipt(.expired(item, status: "approved"))
        XCTAssertEqual(late?.reply, .tooLate, "even an identical choice elsewhere is not this phone's receipt")
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: .queuedOffline, reply: late?.reply), .tooLate)
        for end in [QuestionCardState.answered, .skipped, .expired, .replaced, .closed] {
            XCTAssertEqual(choiceCardDisplay(state: end, phase: .queuedOffline, reply: late?.reply), .ended(end, late: true))
            XCTAssertEqual(choiceCardDisplay(state: end, phase: .submitting, reply: nil), .ended(end, late: false))
        }
        let openAgain = choiceReceipt(.expired(item, status: "left"))
        XCTAssertEqual(openAgain?.reply, .retry, "a conflict whose read-back is still open is not too late")
        XCTAssertEqual(choiceReceipt(.refused(item, failure: .noAnswer))?.reply, .retry)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: .pending, reply: openAgain?.reply), .retry)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: .queuedOffline, reply: .attempted), .waiting)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: .pending, reply: nil), .options)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: nil, reply: .attempted), .waiting)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: nil, reply: .retry), .unconfirmed)
        XCTAssertEqual(choiceCardDisplay(state: .open, phase: .pending, reply: choiceReceipt(.expired(item, status: "new"))?.reply), .unconfirmed)
        XCTAssertNil(choiceReceipt(.done(item)))
    }

    func testChoiceAdmissionAndReceiptsArePerCard() throws {
        let first = OutboxItem(id: "first", action: .decision(approval: "card", run: "r", thread: "t", approve: true, note: "A", remember: false), createdAt: 0)
        let duplicate = OutboxItem(id: "duplicate", action: .decision(approval: "card", run: "r", thread: "t", approve: false, note: "", remember: false), createdAt: 0)
        XCTAssertTrue(canBeginChoice("card", phase: .pending, reply: nil, outbox: []))
        XCTAssertFalse(canBeginChoice("card", phase: .submitting, reply: .attempted, outbox: []), "the callback before an outbox snapshot")
        XCTAssertFalse(canBeginChoice("card", phase: .queuedOffline, reply: .attempted, outbox: [first]))
        XCTAssertFalse(canBeginChoice("card", phase: .pending, reply: .attempted, outbox: [first]), "a stale phase after reopening")
        XCTAssertTrue(canBeginChoice("other", phase: .pending, reply: nil, outbox: [first]))
        XCTAssertEqual(pendingChoice("card", in: [first]), "A", "the card shows what was picked while it is on its way")
        XCTAssertEqual(pendingChoice("card", in: [duplicate]), "", "a dismissal")
        XCTAssertNil(pendingChoice("other", in: [first]))
        XCTAssertTrue(canBeginChoice("card", phase: .pending, reply: .retry, outbox: []), "a definitive refusal removed the attempt")
        XCTAssertFalse(canBeginChoice("card", phase: .pending, reply: .received, outbox: []))
        XCTAssertFalse(canBeginChoice("card", phase: .pending, reply: .tooLate, outbox: []))
        let accepted = try XCTUnwrap(choiceReceipt(.answered(first, status: "approved"))).reply
        let conflict = try XCTUnwrap(choiceReceipt(.expired(duplicate, status: "approved"))).reply
        XCTAssertEqual(choiceReplyAfterReceipt(accepted, conflict), .received, "a late duplicate cannot negate an actual receipt")
        XCTAssertEqual(choiceReplyAfterReceipt(.attempted, conflict), .tooLate, "the only attempt really came too late")
        XCTAssertEqual(choiceReplyAfterReceipt(.attempted, .retry), .retry)
        XCTAssertEqual(choiceReplyAfterReceipt(.tooLate, .retry), .tooLate)
        XCTAssertEqual(choiceReplyAfterReceipt(.tooLate, accepted), .received, "actual receipt from the preceding attempt")
    }

    /// The approval record carries `decided_by` as the API sends it (item 2683's end), `nil` from a daemon before it.
    func testAnApprovalRecordCarriesWhoDecidedIt() throws {
        let json: String = #"""
            [
              {"id":"apr_1","run_id":"run_a","created_at":1,"status":"expired","tool":"ask_user","summary":"Which?",
               "severity":"question","args":{},"note":"The plan found it","decided_by":"agent"},
              {"id":"apr_2","run_id":"run_a","created_at":2,"status":"left","tool":"ask_user","summary":"Which?",
               "severity":"question","args":{},"note":""}
            ]
            """#
        let records: [ApprovalRecord] = try JSONDecoder().decode([ApprovalRecord].self, from: Data(json.utf8))
        XCTAssertEqual(records.map(\.decidedBy), ["agent", nil])
        XCTAssertEqual(records[0].note, "The plan found it")
        XCTAssertEqual(questionCardState(status: records[0].status, decidedBy: records[0].decidedBy), .closed)
    }

    /// A question the run left while it worked, answered by a message written in the chat, carries `decided_by` in its
    /// `approval_decided`: its state is answered, the message its note, and the same reading runs it through
    /// `AskAnchor.cardState`.
    func testAQuestionCardAnsweredInTheChatCarriesItsDecider() {
        let events: [EventRecord] = [
            EventRecord(
                id: 10, runId: "run_a", ts: 10, kind: "question_left",
                data: [
                    "approval_id": .string("apr_1"), "severity": .string("question"), "summary": .string("What should I research?"),
                    "args": .object(["question": .string("What should I research?"), "mid_run": .bool(true)]),
                ]),
            decided("apr_1", at: 11, status: "approved", decidedBy: "chat", note: "Research agent projects like Dot"),
        ]
        var chat: ChatProjection = projection([])
        for event in events {
            (chat, _) = ChatReducer.frame(chat, .event(event), connection: 3)
        }
        let anchors: [AskAnchor] = transcript(of: chat, pending: [], mode: .zen, streaming: true, context: .none)
            .compactMap { if case .decision(let anchor) = $0 { anchor } else { nil } }
        XCTAssertEqual(anchors.map(\.status), ["approved"])
        XCTAssertEqual(anchors.map(\.decidedBy), ["chat"])
        XCTAssertEqual(anchors.map(\.note), ["Research agent projects like Dot"], "the message stands as its note")
        XCTAssertEqual(anchors.compactMap(\.cardState), [.answered])
    }

    /// A card that ends leaves the dock as its `approval_decided` comes, whatever its status: answered here or elsewhere,
    /// replaced by the run, closed by it, or expired. The asks beside it stay.
    func testAnEndedQuestionCardLeavesTheDockAtOnce() {
        var chat: ChatProjection = projection([record("apr_chat"), record("apr_replaced"), record("apr_closed"), record("apr_waiting")])
        for event in [
            decided("apr_chat", at: 1, status: "approved", decidedBy: "chat"),
            decided("apr_replaced", at: 2, status: "expired", decidedBy: "replaced"),
            decided("apr_closed", at: 3, status: "expired", decidedBy: "agent", note: "It found the plan itself"),
        ] {
            (chat, _) = ChatReducer.frame(chat, .event(event), connection: 3)
        }
        XCTAssertEqual(chat.view?.asks.map(\.id), ["apr_waiting"], "only the card still open")
        XCTAssertEqual(chat.runs["run_a"]?.events.count, 3)
    }

    /// A view read that brings a card's end with it (the reconnect's path) keeps that card out of the dock, as the
    /// stream's event does: the view's asks no longer list it once its end is read.
    func testAViewReadAfterACardsEndKeepsItOutOfTheDock() {
        let held: ChatProjection = projection([record("apr_ended"), record("apr_waiting")])
        let view: ThreadView = threadView(
            [record("apr_ended"), record("apr_waiting")], revision: 8,
            newestEvents: [decided("apr_ended", at: 2, status: "expired", decidedBy: "agent", note: "No need now")])
        let (next, _) = ChatReducer.viewLoaded(held, view: view, connection: 3)
        XCTAssertEqual(next.view?.asks.map(\.id), ["apr_waiting"])
    }

    /// Only a question leaves the view at its `approval_decided`: an approval's card stays, with its row and Dismiss,
    /// as it did before item 2689 changed no approval.
    func testAnApprovalsEndReadFromTheStreamKeepsItsCard() {
        let chat: ChatProjection = projection([record("apr_q"), record("apr_a", severity: "approval")])
        let (next, _) = ChatReducer.frame(chat, .event(decided("apr_a", at: 1, status: "approved")), connection: 3)
        XCTAssertEqual(next.view?.asks.map(\.id), ["apr_q", "apr_a"], "the question alone would have left")
    }

    /// Item 4444: the owner answers a question after its run ended. The end takes the words that say the answer again out
    /// of the rows, so the card no longer stands where it was asked: the answer landed on another card, or past the last
    /// row, which stopped the app.
    func testAnAnswerAfterTheRunsEndLandsOnItsOwnCard() {
        func event(_ id: Int, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
            EventRecord(id: id, runId: "run_a", ts: Double(id), kind: kind, data: data)
        }
        func words(_ id: Int) -> EventRecord { event(id, "assistant", ["text": .string("The list is ready."), "step": .int(id)]) }
        func left(_ id: Int, _ approval: String) -> EventRecord {
            event(id, "question_left", ["approval_id": .string(approval), "severity": .string("question"), "summary": .string("Which day?")])
        }
        func statuses(_ events: [EventRecord]) -> [String] {
            var chat: ChatProjection = projection([])
            for event in events { (chat, _) = ChatReducer.frame(chat, .event(event), connection: 3) }
            return transcript(of: chat, pending: [], mode: .hideAll, streaming: true, context: .none)
                .compactMap { if case .decision(let anchor) = $0 { "\(anchor.approvalId) \(anchor.status)" } else { nil } }
        }
        let end: EventRecord = event(20, "run_finished", ["status": .string("done"), "result": .string("The list is ready.")])
        XCTAssertEqual(
            statuses([words(10), left(11, "apr_1"), left(12, "apr_2"), end, decided("apr_1", at: 21, status: "approved")]),
            ["apr_1 approved", "apr_2 left"], "the other card stays open")
        XCTAssertEqual(
            statuses([words(10), left(11, "apr_1"), end, left(21, "apr_1")]), ["apr_1 left"], "a card left again at Dot's start stands once")
        XCTAssertEqual(
            statuses([words(10), words(11), left(12, "apr_1"), end, decided("apr_1", at: 21, status: "approved")]), ["apr_1 approved"],
            "two rows taken away: the place was past the last row")
    }

    /// Item 4382: a run that ended with Dot itself is cancelled too, and its question waits on, on the dock and in the chat.
    func testARunThatEndedWithDotKeepsItsOpenQuestionCard() {
        let left: EventRecord = EventRecord(
            id: 10, runId: "run_a", ts: 10, kind: "question_left",
            data: [
                "approval_id": .string("apr_1"), "severity": .string("question"), "summary": .string("Which plan?"), "stays": .bool(true),
            ])
        let ended: EventRecord = EventRecord(
            id: 11, runId: "run_a", ts: 11, kind: "run_finished",
            data: [
                "status": .string("cancelled"), "result": .string("The daemon was shut down while this run was active."),
                "end_reason": .string("daemon_shutdown"),
            ])
        var chat: ChatProjection = projection([record("apr_1")])
        chat.view = threadView([record("apr_1"), record("apr_step", severity: "high")], status: "blocked")
        for event in [left, ended] {
            (chat, _) = ChatReducer.frame(chat, .event(event), connection: 3)
        }
        XCTAssertEqual(chat.view?.asks.map(\.id), ["apr_1"], "the question can still be answered, the step went with its run")
        XCTAssertEqual(chatPhase(of: chat.view), .waitingOnYou)
    }

    /// Item 3580, the owner's report of 2026-12-20: stopping a run with an open question closes its card and drops
    /// the waiting mark at once, and after a relaunch from a view that still lists its ask.
    func testAStoppedRunClosesItsOpenQuestionCardAndLeavesNoWaitingMark() {
        let left: EventRecord = EventRecord(
            id: 10, runId: "run_a", ts: 10, kind: "question_left",
            data: [
                "approval_id": .string("apr_1"), "severity": .string("question"), "summary": .string("Which plan?"),
                "args": .object([
                    "question": .string("Which plan?"), "mid_run": .bool(true),
                    "options": .array([.object(["label": .string("Basic")]), .object(["label": .string("Pro")])]),
                ]),
            ])
        let stopped: EventRecord = EventRecord(
            id: 11, runId: "run_a", ts: 11, kind: "run_finished",
            data: ["status": .string("cancelled"), "result": .string("The run was stopped.")])
        var chat: ChatProjection = projection([record("apr_1")])
        chat.view = threadView([record("apr_1")], status: "blocked")
        for event in [left, stopped] {
            (chat, _) = ChatReducer.frame(chat, .event(event), connection: 3)
        }
        XCTAssertEqual(chat.view?.runs.map(\.status), ["cancelled"], "the stopped end moves the run at once")
        XCTAssertEqual(chat.view?.asks, [], "the stopped run's ask leaves the dock")
        XCTAssertEqual(chatPhase(of: chat.view), .stopped, "the capsule does not wait on the owner")
        let anchors: [AskAnchor] = transcript(of: chat, pending: [], mode: .zen, streaming: true, context: .none)
            .compactMap { if case .decision(let anchor) = $0 { anchor } else { nil } }
        XCTAssertEqual(anchors.compactMap(\.cardState), [.expired], "the card folds to No longer open, with no buttons")
        XCTAssertNil(workNow(of: chat, run: "run_a", stopping: false))
        // After a relaunch an older view may still list the ask of the cancelled run: it leaves at once too.
        // As a relaunch reads it, the view carries the run's own detail, whose events the transcript is built from.
        let stale: ThreadView = ThreadView(
            revision: 8, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [runRecord(status: "cancelled")], older: false,
            newest: RunDetail(run: runRecord(status: "cancelled"), title: "Chat", active: false, held: false, choices: nil),
            newestEvents: [left, stopped], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [record("apr_1")],
            helpers: [], background: [], reactions: [], drafts: [])
        let (reopened, _): (ChatProjection, [SyncEffect]) = ChatReducer.opening(ChatProjection(threadId: "thr_1"), connection: 1)
        let (reloaded, _) = ChatReducer.viewLoaded(reopened, view: stale, connection: reopened.marks.connection)
        XCTAssertEqual(reloaded.view?.asks, [])
        XCTAssertEqual(chatPhase(of: reloaded.view), .stopped)
        let reused: [AskAnchor] = transcript(of: reloaded, pending: [], mode: .zen, streaming: true, context: .none)
            .compactMap { if case .decision(let anchor) = $0 { anchor } else { nil } }
        XCTAssertEqual(reused.compactMap(\.cardState), [.expired])
    }
}
