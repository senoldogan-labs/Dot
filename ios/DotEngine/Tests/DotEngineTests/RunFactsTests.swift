import XCTest

@testable import DotEngine

/// Item 3644: what the screen reads of a run's stored events is read once.
final class RunFactsTests: XCTestCase {
    private func event(_ id: Int, _ kind: String) -> EventRecord {
        EventRecord(id: id, runId: "run_1", ts: Double(id), kind: kind, data: [:])
    }

    private func timeline(_ events: [EventRecord]) -> RunTimeline {
        events.reduce(RunTimeline()) { held, event in held.adding(event) ?? held }
    }

    private func decided() -> RunFacts<Int> { RunFacts { $0.kind == "approval_decided" ? $0.id : nil } }

    func testAChatThatOnlyStreamsReadsNoStoredEventAgain() {
        let facts: RunFacts<Int> = decided()
        let held: RunTimeline = timeline((1...5000).map { event($0, $0 % 1000 == 0 ? "approval_decided" : "tool_call") })
        for _ in 0..<100 { XCTAssertEqual(facts.facts(in: ["run_1": held]), [1000, 2000, 3000, 4000, 5000]) }
        XCTAssertEqual(facts.eventsRead, 5000)
        XCTAssertEqual(facts.facts(in: ["run_1": held.adding(event(5001, "approval_decided"))!]).last, 5001)
        XCTAssertEqual(facts.eventsRead, 5001, "an event stored at the end is read alone")
    }

    func testAnEventStoredLateIsFoundInItsPlace() {
        let facts: RunFacts<Int> = decided()
        let held: RunTimeline = timeline([event(1, "approval_decided"), event(4, "approval_decided")])
        XCTAssertEqual(facts.facts(of: "run_1", in: held), [1, 4])
        let late: RunTimeline = held.adding(event(2, "approval_decided"))!
        XCTAssertEqual(facts.facts(of: "run_1", in: late), [1, 2, 4])
        // One before and one after what was read: the count alone would take it for a run grown at its end.
        XCTAssertEqual(facts.facts(of: "run_1", in: late.adding(event(3, "approval_decided"))!.adding(event(5, "approval_decided"))!), [1, 2, 3, 4, 5])
    }

    func testARunThatLeftTheChatIsForgotten() {
        let facts: RunFacts<Int> = decided()
        XCTAssertEqual(facts.facts(in: ["run_1": timeline([event(1, "approval_decided")])]), [1])
        XCTAssertEqual(facts.facts(in: [:]), [])
    }
}
