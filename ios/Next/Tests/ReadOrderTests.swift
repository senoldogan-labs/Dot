import DotEngine
import XCTest

@testable import DotNext

/// Item 3742: of two reads under way the later one's answer stays, whichever comes last.
@MainActor
final class ReadOrderTests: XCTestCase {
    func testALateAnswerOfAnOlderReadIsLeft() async {
        let model: AppModel = AppModel()
        model.showSettingsFixture(.root)
        let before: ReadOrder = model.readOrder
        let (gate, open) = AsyncStream<Void>.makeStream()
        let older = Task {
            await model.readPaired(.agents) { _ throws(DaemonRequestError) -> String in
                for await _ in gate { break }
                return "old name"
            }
        }
        while model.readOrder == before { await Task.yield() }
        let newer = await model.readPaired(.agents) { _ throws(DaemonRequestError) -> String in "new name" }
        XCTAssertEqual(newer.value, "new name")
        // Another thing's read is of its own order.
        let teams = await model.readPaired(.teams) { _ throws(DaemonRequestError) -> String in "teams" }
        XCTAssertEqual(teams.value, "teams")
        open.yield()
        let late = await older.value
        XCTAssertNil(late.value)
    }

    /// A later read that failed brought nothing: the answer of the one before it is still the newest there is.
    func testAFailedLaterReadLeavesTheEarlierAnswer() async {
        let model: AppModel = AppModel()
        model.showSettingsFixture(.root)
        let before: ReadOrder = model.readOrder
        let (gate, open) = AsyncStream<Void>.makeStream()
        let older = Task {
            await model.readPaired(.agents) { _ throws(DaemonRequestError) -> String in
                for await _ in gate { break }
                return "name"
            }
        }
        while model.readOrder == before { await Task.yield() }
        let newer = await model.readPaired(.agents) { _ throws(DaemonRequestError) -> String in throw .daemonTooOld(host: "mac") }
        guard case .failed = newer else { return XCTFail("the failure is said") }
        open.yield()
        let late = await older.value
        XCTAssertEqual(late.value, "name")
    }

    func testAnswersInTheirOrderAreAllTaken() {
        var order: ReadOrder = ReadOrder()
        let first: Int = order.begin()
        let second: Int = order.begin()
        XCTAssertTrue(order.isNewest(first, of: .agents))
        order.take(first, of: .agents)
        XCTAssertTrue(order.isNewest(second, of: .agents))
        order.take(second, of: .agents)
        XCTAssertFalse(order.isNewest(first, of: .agents))
    }
}
