import Foundation
import XCTest

@testable import DotEngine

/// A question card's ends on the phone (item 2689), as the daemon keeps them (`agent/question_cards.py`) and the page
/// mirrors them (`static/js/cardstate.js`): one pure read of the state from a record's status and who decided, the
/// engine's reading of that from an approval record and an `approval_decided` event, and the dock's letting the card go
/// at once whatever ended it.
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
        XCTAssertEqual(choiceCardAnswer(note: "Gistsmith", decidedBy: nil, choices: choices, picked: nil), .option(1))
        XCTAssertEqual(
            choiceCardAnswer(note: "Gistsmith", decidedBy: QuestionCardDeciders.chat, choices: choices, picked: nil), .option(1),
            "a message that is exactly an option's label is that option")
        XCTAssertEqual(
            choiceCardAnswer(note: " Gistsmith\n", decidedBy: QuestionCardDeciders.chat, choices: choices, picked: nil), .option(1),
            "the spaces around a message are not part of it, as on the web")
        XCTAssertEqual(
            choiceCardAnswer(note: "Research agent projects like Dot", decidedBy: QuestionCardDeciders.chat, choices: choices, picked: nil),
            .inChat)
        XCTAssertEqual(
            choiceCardAnswer(note: "Research agent projects like Dot", decidedBy: nil, choices: choices, picked: nil),
            .words("Research agent projects like Dot"))
        XCTAssertEqual(choiceCardAnswer(note: "", decidedBy: nil, choices: choices, picked: "Jobs"), .option(0), "the option just tapped")
        XCTAssertEqual(choiceCardAnswer(note: "", decidedBy: nil, choices: choices, picked: nil), .words(""))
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
        XCTAssertEqual(chatPhase(of: chat.view), .stopped, "the capsule has no Waiting for you")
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
