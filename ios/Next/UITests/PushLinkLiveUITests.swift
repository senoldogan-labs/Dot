import XCTest

/// Exercises the run link with a fixture and a paired, throwaway daemon. APNs delivery requires a signed phone.
final class PushLinkLiveUITests: XCTestCase {
    @MainActor
    func testBackFromARunLinkReturnsToTasks() throws {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "n2-tasks-root", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        let tasks: XCUIElement = app.buttons["home.tab.tasks"]
        XCTAssertTrue(tasks.waitForExistence(timeout: 10))
        XCTAssertTrue(tasks.isSelected)

        // This fixture run resolves through the same run resolver as a notification.
        app.open(try XCTUnwrap(URL(string: "dotnext://run/run_lead")))
        XCTAssertTrue(app.buttons["botChat.pill"].waitForExistence(timeout: 10), "the linked chat opened")
        let edge: XCUICoordinate = app.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0.5))
        edge.withOffset(CGVector(dx: 2, dy: 0)).press(
            forDuration: 0.1, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.75, dy: 0.5)))
        XCTAssertTrue(tasks.waitForExistence(timeout: 10), "Back returned to the root bar")
        XCTAssertTrue(tasks.isSelected, "Back must not switch from Tasks to Chats")
    }

    @MainActor
    func testTheActivityLinkOpensTheTaskChat() throws {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        guard let host = environment["DOTNEXT_E2E_HOST"], let key = environment["DOTNEXT_E2E_KEY"],
            let run = environment["DOTNEXT_NOTIFICATION_RUN"]
        else { throw XCTSkip("run by scripts/e2e_settings.sh against a throwaway daemon") }
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "home", "-DotNextHost", host, "-DotNextKey", key, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        app.open(try XCTUnwrap(URL(string: "dotnext://run/\(run)")))
        let task: XCUIElement = app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Check the notification link.")).firstMatch
        XCTAssertTrue(task.waitForExistence(timeout: 20), app.debugDescription)
    }
}
