import XCTest

@testable import DotEngine

/// Issue 1865: the wake a new chat waits for is the read that makes the list live, as the response applies, not whether
/// the list was live when the read went out. A same-connection resync can put the list into syncing while the read is on
/// the wire; the response that makes it live again must wake the outbox once, and a read of a list already live none.
final class OutboxWakeTests: XCTestCase {
    private func row(_ id: String) -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: id, title: id, source: "ui", createdAt: 1, updatedAt: 1, pinnedAt: nil, runCount: 1, latestRunId: "r", latestStatus: "done",
                latestCreatedAt: 1, unread: false, actorId: nil, lastMessage: "", lastRole: "user"),
            revision: 1, asks: 0, helpers: 0, background: [])
    }

    func testTheReadThatMakesTheListLiveAgainWakesTheOutboxExactlyOnce() {
        let (opened, opening): (ListProjection, [ListEffect]) = ListReducer.opening(ListProjection(), connection: 1)
        XCTAssertEqual(opening, [.readList])
        let connection: Int = opened.marks.connection
        let asked: ListProjection = ListReducer.opened(ListReducer.asked(opened), connection: connection)
        let (live, first): (ListProjection, [ListEffect]) = ListReducer.loaded(
            asked, view: ThreadsView(revision: 4, threads: [row("thr_a")]), connection: connection)
        XCTAssertEqual(live.freshness, .live)
        XCTAssertEqual(first, [.wakeOutbox], "the read that first made the list live wakes a new chat")
        // A same-connection resync puts the list into syncing while the next read is on the wire.
        let (syncing, resync): (ListProjection, [ListEffect]) = ListReducer.frame(live, .resync, connection: connection)
        XCTAssertEqual(syncing.freshness, .syncing)
        XCTAssertEqual(resync, [.readList])
        let (again, second): (ListProjection, [ListEffect]) = ListReducer.loaded(
            ListReducer.asked(syncing), view: ThreadsView(revision: 5, threads: [row("thr_a")]), connection: connection)
        XCTAssertEqual(again.freshness, .live)
        XCTAssertEqual(second, [.wakeOutbox], "the response that made it live again wakes the chat queued meanwhile, once")
        let (_, third): (ListProjection, [ListEffect]) = ListReducer.loaded(
            ListReducer.asked(again), view: ThreadsView(revision: 6, threads: [row("thr_a")]), connection: connection)
        XCTAssertEqual(third, [], "a read of a list already live wakes nothing: a failed sending's wait is not cut short")
    }
}
