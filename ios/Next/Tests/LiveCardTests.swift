import XCTest
@testable import DotNext

/// What the Live Activity says at a glance (item 4336).
final class LiveCardTests: XCTestCase {
    private func row(_ id: String, _ status: String, kind: String = "browsing", line: String = "Browsing the web") -> DotFleetAttributes.Row {
        DotFleetAttributes.Row(runId: id, title: id, agent: "", status: status, kind: kind, line: line, startedAt: 1)
    }

    func testTheCardIsAboutTheTaskThatWaitsForTheOwner() {
        let card = LiveCard(.init(active: 5, rows: [row("a", "working"), row("b", "waiting"), row("c", "working"), row("d", "done")]))
        XCTAssertEqual(card.lead?.runId, "b")
        XCTAssertEqual(card.mood, .waiting)
        XCTAssertEqual(card.others.map(\.runId), ["a", "c"], "a task that ended is no task at work")
        XCTAssertEqual(card.more, 4)
        XCTAssertEqual(DotFleetAttributes.ContentState(active: 2, rows: [row("a", "working"), row("b", "waiting")]).tapRunId, "b", "a tap opens the same one")
    }

    /// The card of a task that ended stood empty: its row was left out.
    func testACardWhoseTasksEndedSaysHowTheLastOneDid() {
        let done = LiveCard(.init(active: 0, rows: [row("a", "done"), row("b", "failed")]))
        XCTAssertEqual(done.lead?.runId, "a")
        XCTAssertEqual(done.mood, .done)
        XCTAssertEqual(done.more, 0)
        XCTAssertEqual(LiveCard(.init(active: 0, rows: [row("b", "failed")])).mood, .failed)
        XCTAssertEqual(LiveCard(.init(active: 0, rows: [])).mood, .starting)
    }

    /// The Mac sends its lines in English, and the card drew them so on a Turkish phone.
    func testWhatATaskDoesIsSaidInThePhonesLanguage() {
        XCTAssertEqual(liveWords(row("a", "working")), String(localized: "Browsing the web"))
        XCTAssertEqual(liveWords(row("a", "working", kind: "app", line: "Using Linear")), String(localized: "Using \("Linear")"))
        XCTAssertEqual(liveWords(row("a", "working", kind: "new", line: "Doing something new")), String(localized: "Working"))
        XCTAssertEqual(liveWords(row("a", "waiting", kind: "waiting", line: "Waiting for you")), String(localized: "Waiting for you"))
        XCTAssertEqual(liveWords(row("a", "failed", kind: "failed", line: "Stopped")), String(localized: "Stopped"))
        XCTAssertEqual(liveWords(row("a", "failed", kind: "failed", line: "Ended")), String(localized: "Ended"))
        XCTAssertEqual(liveWords(row("a", "working", kind: "helpers", line: "Asking another model")), String(localized: "Asking another model"))
        XCTAssertEqual(liveWords(row("a", "working", kind: "helpers", line: "Working with helpers")), String(localized: "Working with helpers"))
    }
}
