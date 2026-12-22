import XCTest

/// Connect apps against a throwaway daemon (item 1862, `scripts/e2e_settings.sh`): the sheet reads the daemon's real
/// catalogue with a phone's key, a chip filters a section, the search finds a service, and a row opens its detail.
/// Nothing is connected: a step would ask macOS on the Mac that runs the test. Skipped unless the script names the
/// daemon (`DOTNEXT_E2E_HOST`, `DOTNEXT_E2E_KEY`).
@MainActor
final class ConnectAppsLiveUITests: XCTestCase {
    /// Swipes the chips' row until `chip` stands wholly in the window: the row is wider than the phone.
    private func reveal(_ chip: XCUIElement, in app: XCUIApplication) {
        let chips: XCUIElement = app.scrollViews["connect.chips"]
        let window: CGRect = app.windows.firstMatch.frame
        for _ in 0..<8 where chip.frame.minX < window.minX || chip.frame.maxX > window.maxX {
            if chip.frame.midX > window.midX { chips.swipeLeft(velocity: .slow) } else { chips.swipeRight(velocity: .slow) }
        }
    }

    func testTheSheetFiltersSearchesAndOpensADetail() throws {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        guard let host = environment["DOTNEXT_E2E_HOST"], let key = environment["DOTNEXT_E2E_KEY"] else {
            throw XCTSkip("run by scripts/e2e_settings.sh against a throwaway daemon")
        }
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "settings", "-DotNextHost", host, "-DotNextKey", key, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()

        // The Settings row opens the same Connect apps sheet as Home.
        let row: XCUIElement = app.scrollViews.buttons.matching(NSPredicate(format: "label == %@ OR label BEGINSWITH %@", "Connect apps", "Connect apps,")).firstMatch
        for _ in 0..<6 where !row.isHittable { app.swipeUp() }
        XCTAssertTrue(row.waitForExistence(timeout: 15))
        row.tap()

        // The catalogue is read: Featured holds the web's Popular services, and the pill counts the connected ones.
        XCTAssertTrue(app.buttons["Featured"].firstMatch.waitForExistence(timeout: 20))
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "GitHub")).firstMatch.exists)
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", " connected")).firstMatch.exists)

        // The Code chip lists that section alone.
        let code: XCUIElement = app.buttons["Code"].firstMatch
        reveal(code, in: app)
        code.tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Sentry")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Slack")).firstMatch.exists)
        let all: XCUIElement = app.buttons["All"].firstMatch
        reveal(all, in: app)
        all.tap()

        // The search finds a service by a word of its name.
        let search: XCUIElement = app.textFields["Search apps and skills"]
        XCTAssertTrue(search.waitForExistence(timeout: 5))
        search.tap()
        search.typeText("notion")
        let notion: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Notion")).firstMatch
        XCTAssertTrue(notion.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "GitHub")).firstMatch.exists)

        // A row opens the detail: what it can do, and where it is finished. Notion signs in with Dot's own client, so the
        // phone signs in to it (item 2459). Its Connect is not tapped: it would open the sign-in page.
        notion.tap()
        XCTAssertTrue(app.staticTexts["What it can do"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Sign in to Notion here")).firstMatch.waitForExistence(timeout: 5))
    }
}
