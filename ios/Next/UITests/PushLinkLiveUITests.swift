import XCTest

/// Exercises the run link with a fixture and a paired, throwaway daemon. APNs delivery requires a signed phone.
final class PushLinkLiveUITests: XCTestCase {
    @MainActor
    func testBackFromARunLinkReturnsToChats() throws {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "n2-home-at-work", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        let chats: XCUIElement = app.buttons["home.tab.chats"]
        XCTAssertTrue(chats.waitForExistence(timeout: 10))
        XCTAssertTrue(chats.isSelected)

        // This fixture run resolves through the same run resolver as a notification.
        app.open(try XCTUnwrap(URL(string: "dotnext://run/run_lead")))
        XCTAssertTrue(app.buttons["botChat.pill"].waitForExistence(timeout: 10), "the linked chat opened")
        let edge: XCUICoordinate = app.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0.5)).withOffset(CGVector(dx: 2, dy: 0))
        let across: XCUICoordinate = app.coordinate(withNormalizedOffset: CGVector(dx: 0.75, dy: 0.5))
        edge.press(forDuration: 0.1, thenDragTo: across)
        // iOS takes no swipe while the page still slides in, which a slow Mac shows for a while.
        if !chats.waitForExistence(timeout: 5) { edge.press(forDuration: 0.1, thenDragTo: across) }
        XCTAssertTrue(chats.waitForExistence(timeout: 10), "Back returned to the root bar")
        XCTAssertTrue(chats.isSelected, "Back returns to Chats")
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
