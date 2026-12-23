import XCTest

@testable import DotEngine
@testable import DotNext

/// Item 4009: one Start fresh at a time for a bot or a team, held in the model, so a press on one screen and a
/// press on another screen of the same bot or team are the one press, with the one answer.
@MainActor
final class FreshStartTests: XCTestCase {
    /// A press that counts itself and waits to be let go with the answer the test gives it.
    @MainActor
    private final class Press {
        private(set) var count: Int = 0
        private var release: CheckedContinuation<SettingsFailure?, Never>?

        func run() async -> SettingsFailure? {
            count += 1
            return await withCheckedContinuation { release = $0 }
        }

        var isWaiting: Bool { release != nil }

        func letGo(_ failure: SettingsFailure?) {
            release?.resume(returning: failure)
            release = nil
        }
    }

    func testASecondPressWaitsOnTheFirstAndTakesItsAnswer() async {
        let model: AppModel = AppModel()
        let press: Press = Press()
        let first = Task { await model.freshStart("bot:a") { await press.run() } }
        while !press.isWaiting { await Task.yield() }
        let second = Task { await model.freshStart("bot:a") { await press.run() } }
        for _ in 0..<10 { await Task.yield() }
        XCTAssertEqual(press.count, 1, "the second press does not run beside the first")
        press.letGo(.unreachable)
        let firstAnswer: SettingsFailure? = await first.value
        let secondAnswer: SettingsFailure? = await second.value
        XCTAssertEqual(firstAnswer, .unreachable)
        XCTAssertEqual(secondAnswer, .unreachable, "the second screen takes the first press's answer, not an early success")
        // Once the press has answered, the next press is its own.
        let third = Task { await model.freshStart("bot:a") { await press.run() } }
        while !press.isWaiting { await Task.yield() }
        XCTAssertEqual(press.count, 2, "a press after the answer runs again")
        press.letGo(nil)
        let thirdAnswer: SettingsFailure? = await third.value
        XCTAssertNil(thirdAnswer)
    }

    func testAnotherBotOrTeamPressesBesideIt() async {
        let model: AppModel = AppModel()
        let press: Press = Press()
        let bot = Task { await model.freshStart("bot:a") { await press.run() } }
        while !press.isWaiting { await Task.yield() }
        let teamAnswer: SettingsFailure? = await model.freshStart("team:a") { nil }
        XCTAssertNil(teamAnswer, "a team's press is not held by a bot's, even under the same id")
        press.letGo(nil)
        let botAnswer: SettingsFailure? = await bot.value
        XCTAssertNil(botAnswer)
    }
}
