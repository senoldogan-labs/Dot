import XCTest

/// Home's filters (item 3562, issue #2882): a filter with no chats shows one empty state, centred, with the app's own
/// glyph in the quiet ink, a short title and one calm sentence, read by VoiceOver as a single element.
@MainActor
final class HomeUITests: XCTestCase {
    private func launch(_ scene: String, defaults: [String] = []) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + defaults
        app.launch()
        return app
    }

    /// The scene opens on Working with no chats: one empty state stands below the filter words. All, chosen next, shows
    /// the same state for every chat, with its own words.
    func testAFilterWithNoChatsShowsOneEmptyState() {
        let app: XCUIApplication = launch("n2-home-filters-empty")
        let working: XCUIElement = app.buttons["home.filter.working"]
        XCTAssertTrue(working.waitForExistence(timeout: 15))
        XCTAssertTrue(working.isSelected, "the scene opens Home on Working")
        let empty: XCUIElement = app.descendants(matching: .any)["home.filter.empty"].firstMatch
        XCTAssertTrue(empty.waitForExistence(timeout: 5))
        XCTAssertTrue(empty.label.contains("No chats are working."), empty.label)
        XCTAssertTrue(empty.label.contains("Chats that are running show here while Dot works."), empty.label)
        XCTAssertEqual(app.descendants(matching: .any).matching(identifier: "home.filter.empty").count, 1, "one element")
        XCTAssertFalse(app.staticTexts["No chats are working."].exists, "VoiceOver reads the empty state as one element")
        XCTAssertEqual(empty.frame.midX, app.windows.firstMatch.frame.midX, accuracy: 2, "centred across the page")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "home-filter-working-empty"
        shot.lifetime = .keepAlways
        add(shot)

        app.buttons["home.filter.all"].tap()
        let all: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label CONTAINS %@", "No chats yet"), object: empty)
        XCTAssertEqual(XCTWaiter.wait(for: [all], timeout: 5), .completed, "All shows its own empty state: \(empty.label)")
        XCTAssertTrue(empty.label.contains("Start a chat with Dot, or make a bot to begin."), empty.label)
        XCTAssertFalse(app.staticTexts["No chats yet"].exists, "still one element for VoiceOver")
        XCTAssertTrue(app.descendants(matching: .any)["home.bot.dot"].exists, "Dot's row stays above All's words: it is the way into a chat with Dot")
    }

    /// The empty state follows the chosen text size.
    func testTheEmptyStateFollowsTheChosenTextSize() {
        var heights: [CGFloat] = []
        for size in ["xSmall", "xxxLarge"] {
            let app: XCUIApplication = launch("n2-home-filters-empty", defaults: ["-textSize", size])
            let empty: XCUIElement = app.descendants(matching: .any)["home.filter.empty"].firstMatch
            XCTAssertTrue(empty.waitForExistence(timeout: 15))
            XCTAssertLessThanOrEqual(empty.frame.maxX, app.windows.firstMatch.frame.maxX + 0.5, "\(size): \(empty.frame)")
            heights.append(empty.frame.height)
            app.terminate()
        }
        XCTAssertGreaterThan(heights[1], heights[0] * 1.3, "the empty state grows with the chosen text size: \(heights)")
    }
}
