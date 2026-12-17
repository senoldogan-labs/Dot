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
        XCTAssertTrue(stuck.isLeftOver(at: now))
        let ended = DotFleetAttributes.ContentState(active: 0, rows: [row("done", startedAgo: 120)])
        XCTAssertTrue(ended.isLeftOver(at: now))
        XCTAssertTrue(DotFleetAttributes.ContentState(active: 0, rows: []).isLeftOver(at: now))
    }

    func testACardWithARowThatStartedInTheLastMinuteIsKept() {
        let fresh = DotFleetAttributes.ContentState(
            active: 2, rows: [row("working", startedAgo: 5), row("working", startedAgo: 6_031)])
        XCTAssertFalse(fresh.isLeftOver(at: now))
        let edge = DotFleetAttributes.ContentState(
            active: 1, rows: [row("working", startedAgo: DotFleetAttributes.ContentState.newRowSeconds - 1)])
        XCTAssertFalse(edge.isLeftOver(at: now))
    }
}
