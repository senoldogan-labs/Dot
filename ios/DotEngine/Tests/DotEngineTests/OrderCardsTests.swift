import XCTest

@testable import DotEngine

/// The work orders' cards (item 4095): the rows and their order, the counts, the one that waits first, the job that
/// ended and where its line stands.
final class OrderCardsTests: XCTestCase {
    private func order(_ id: String, _ status: String, run: String = "run_a", handed: Double, changed: Double) -> ChatOrder {
        ChatOrder(
            id: id, title: id, status: status, agentId: "agent_1", agentName: "Scout", runId: run, tryThreadId: "thr_\(id)",
            handedAt: handed, changedAt: changed)
    }

    private func chat(_ orders: [ChatOrder]) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        let run: RunRecord = RunRecord(
            id: "run_a", threadId: "thr_1", goal: "Launch", mode: "task", model: "m", status: "done", createdAt: 1, finishedAt: 2,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        var view: ThreadView = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Launch", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [], shownEvents: nil)
        view.orders = orders
        chat.view = view
        return chat
    }

    func testTheOneThatWaitsStandsFirstAndTheDoneAreCounted() throws {
        let cards: [OrderCard] = orderCards([
            order("a", "accepted", handed: 1, changed: 5),
            order("b", "working", handed: 2, changed: 3),
            order("c", "escalated", handed: 3, changed: 4),
            order("d", "in_review", handed: 4, changed: 4),
            order("e", "returned", handed: 5, changed: 5),
        ])

        let card: OrderCard = try XCTUnwrap(cards.first)
        XCTAssertEqual(cards.count, 1)
        XCTAssertEqual(card.rows.map(\.id), ["c", "a", "b", "d", "e"])
        XCTAssertEqual(card.rows.map(\.state), [.waiting, .done, .atWork, .checking, .sentBack])
        XCTAssertEqual([card.done, card.total], [1, 5])
        XCTAssertTrue(card.open)
    }

    func testAJobWhoseOrdersAllEndedIsClosedAndALaterRunsOrderStartsAnother() {
        let cards: [OrderCard] = orderCards([
            order("a", "accepted", handed: 1, changed: 5),
            order("b", "cancelled", handed: 2, changed: 6),
            order("c", "working", run: "run_b", handed: 10, changed: 10),
        ])

        XCTAssertEqual(cards.map(\.open), [false, true])
        XCTAssertEqual(cards.map(\.done), [1, 0])
        XCTAssertEqual(cards.map(\.total), [2, 1])
        XCTAssertEqual(cards[0].rows.map(\.state), [.done, .stopped])
    }

    func testAnOrderHandedOutWhileAnotherRunsOrLaterByTheSameRunJoinsTheJob() {
        let whileOpen: [OrderCard] = orderCards([
            order("a", "working", handed: 1, changed: 1), order("b", "working", run: "run_b", handed: 9, changed: 9),
        ])
        let sameRun: [OrderCard] = orderCards([
            order("a", "accepted", handed: 1, changed: 2), order("b", "working", handed: 9, changed: 9),
        ])

        XCTAssertEqual(whileOpen.map(\.total), [2])
        XCTAssertEqual(sameRun.map(\.total), [2])
    }

    func testTheOpenCardStandsAtTheEndAndAnEndedJobsLineWhereItEnded() {
        let rows: [TranscriptItem] = [.owner(id: "u:run_a", text: "Launch", delivery: nil, files: []), .owner(id: "p:k", text: "more", delivery: nil, files: [])]
        let ended: [TranscriptItem] = placingOrders(rows, in: chat([order("a", "accepted", handed: 1, changed: 5)]))
        let open: [TranscriptItem] = placingOrders(rows, in: chat([order("a", "working", handed: 1, changed: 5)]))

        XCTAssertEqual(ended.map(\.id), ["u:run_a", "wos:a", "p:k"])
        XCTAssertEqual(open.map(\.id), ["u:run_a", "p:k", "wos:a"])
        XCTAssertEqual(lastBesideOrders(open)?.id, "p:k")
    }
}
