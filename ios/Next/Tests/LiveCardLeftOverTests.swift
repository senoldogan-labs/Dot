import XCTest
@testable import DotNext

/// Item 3246, found on the owner's iPhone: the Dynamic Island card said "Working" for 1:40 with no task at work, because
/// the daemon's end never reached the phone and the app never ended a card itself.
final class LiveCardLeftOverTests: XCTestCase {
    private let now: Double = 1_700_000_000

    private func row(_ status: String, startedAgo seconds: Double) -> DotFleetAttributes.Row {
        DotFleetAttributes.Row(
            runId: "run_\(status)", title: "Plan the week", agent: "", status: status, kind: status, line: "Working",
            startedAt: now - seconds)
    }

    func testACardWhoseRowsAllStartedOverAMinuteAgoIsLeftOver() {
        let stuck = DotFleetAttributes.ContentState(active: 1, rows: [row("working", startedAgo: 6_031)])
        XCTAssertTrue(stuck.mayBeLeftOver(running: [], at: now))
        let ended = DotFleetAttributes.ContentState(active: 0, rows: [row("done", startedAgo: 120)])
        XCTAssertTrue(ended.mayBeLeftOver(running: [], at: now))
        XCTAssertTrue(DotFleetAttributes.ContentState(active: 0, rows: []).mayBeLeftOver(running: [], at: now))
    }

    /// Item 3745: another chat at work does not keep the card of a run that is over, and its own run does.
    func testOnlyTheCardsOwnRunKeepsIt() {
        let card = DotFleetAttributes.ContentState(
            active: 1, rows: [row("working", startedAgo: 6_031), row("done", startedAgo: 6_031)])
        XCTAssertTrue(card.mayBeLeftOver(running: ["run_other"], at: now))
        XCTAssertFalse(card.mayBeLeftOver(running: ["run_working"], at: now))
        XCTAssertEqual(card.workingRuns, ["run_working"])
    }

    func testACardWithARowThatStartedInTheLastMinuteIsKept() {
        let fresh = DotFleetAttributes.ContentState(
            active: 2, rows: [row("working", startedAgo: 5), row("working", startedAgo: 6_031)])
        XCTAssertFalse(fresh.mayBeLeftOver(running: [], at: now))
        let edge = DotFleetAttributes.ContentState(
            active: 1, rows: [row("working", startedAgo: DotFleetAttributes.ContentState.newRowSeconds - 1)])
        XCTAssertFalse(edge.mayBeLeftOver(running: [], at: now))
    }
}
