import DotEngine
import XCTest

@testable import DotNext

/// What the waiting line says and holds (item 4413).
final class WaitingLineTests: XCTestCase {
    private func work(_ json: String) throws -> BackgroundWork { try JSONDecoder().decode(BackgroundWork.self, from: Data(json.utf8)) }

    private func build() throws -> BackgroundWork {
        try work(#"{"kind":"command","id":"t4","title":"Build the site","command":"npm run build","started_at":20}"#)
    }

    private func check(_ step: HelperStep, canEnd: Bool) -> WaitItem { waitCheck(step, run: "run_a", canEnd: canEnd, asked: nil) }

    private let watching: HelperStep = HelperStep(tool: "wait_until", target: "test -f /tmp/a", line: "Watching pull request #554", at: 0)

    func testTheCheckComesFirstThenTheCommandsInTheOrderTheyBegan() throws {
        let older: BackgroundWork = try work(#"{"kind":"command","id":"t1","title":"npm test","started_at":10}"#)
        let loop: BackgroundWork = try work(#"{"kind":"loop","id":"sch_1","title":"Check the mail","started_at":1}"#)
        let items: [WaitItem] = waitItems(check: check(watching, canEnd: true), background: [try build(), loop, older])
        XCTAssertEqual(items.map(\.title), ["Watching pull request #554", "npm test", "Build the site"], "a loop waits on nothing")
        XCTAssertEqual(items.map(\.command), ["", "npm test", "npm run build"], "a Mac before the field gives the command as the title")
        XCTAssertEqual(items.map(\.kind), [.check(run: "run_a"), .command(session: "t1"), .command(session: "t4")])
        XCTAssertFalse(check(watching, canEnd: false).canStop, "a wait nobody can end from here has no Stop")
    }

    func testTheLineNamesOneThingAndCountsMore() throws {
        let one: [WaitItem] = waitItems(check: nil, background: [try build()])
        XCTAssertEqual(waitingHeadline(one), waitingOn("Build the site"))
        let nameless: HelperStep = HelperStep(tool: "wait_until", target: "", line: "", at: 0)
        XCTAssertEqual(
            waitingHeadline([check(nameless, canEnd: true)]), String(localized: "Waiting for a condition", comment: "Tool row: a wait_until step at work"),
            "said once, with no name before it")
        XCTAssertTrue(waitingHeadline(one + one).contains("2"))
        let both: String = waitingHeadline(waitItems(check: check(watching, canEnd: true), background: [try build()]))
        XCTAssertFalse(both.contains("2"), "one command and one check, not two of either: \(both)")
    }
}
