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

    /// A section with more than three rows shows three at rest with a quiet "Show more (N)" row; a tap shows every
    /// row and reads "Show less", and the open choice stays after a relaunch (item 3572). The one running chat and the
    /// one unread chat count first and never fold behind the cap.
    func testASectionShowsThreeRowsAndRemembersShowMore() {
        let app: XCUIApplication = launch("n2-chats-fold")
        let rows: NSPredicate = NSPredicate(format: "identifier BEGINSWITH 'chats.row.'")
        let more: XCUIElement = app.buttons["chats.recent.more"]
        XCTAssertTrue(more.waitForExistence(timeout: 15), "the section's Show more row")
        // A section left open by an earlier run is folded first, so every run starts from the three rows.
        if more.label == "Show less" { more.tap() }
        let folded: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Show more (5)"), object: more)
        XCTAssertEqual(XCTWaiter.wait(for: [folded], timeout: 5), .completed, "the row names the hidden count: \(more.label)")
        XCTAssertEqual(app.descendants(matching: .any).matching(rows).count, 3, "three rows at rest")
        XCTAssertTrue(app.descendants(matching: .any)["chats.row.thr_fold_work"].exists, "the running chat counts first and never folds")
        XCTAssertTrue(app.descendants(matching: .any)["chats.row.thr_fold_unread"].exists, "the unread chat counts first and never folds")
        XCTAssertFalse(app.descendants(matching: .any)["chats.row.thr_fold_rest4"].exists, "the fourth chat at rest stands behind Show more")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "chats-section-folded"
        shot.lifetime = .keepAlways
        add(shot)

        more.tap()
        let open: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Show less"), object: more)
        XCTAssertEqual(XCTWaiter.wait(for: [open], timeout: 5), .completed, "open, the row reads Show less: \(more.label)")
        let fourth: XCUIElement = app.descendants(matching: .any)["chats.row.thr_fold_rest4"]
        if !fourth.waitForExistence(timeout: 3) { app.swipeUp() }
        XCTAssertTrue(fourth.exists, "the rows behind Show more show")

        app.terminate()
        let again: XCUIApplication = launch("n2-chats-fold")
        let againMore: XCUIElement = again.buttons["chats.recent.more"]
        XCTAssertTrue(againMore.waitForExistence(timeout: 15), "the section's row after a relaunch")
        let kept: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Show less"), object: againMore)
        XCTAssertEqual(XCTWaiter.wait(for: [kept], timeout: 5), .completed, "the open section is remembered: \(againMore.label)")
        let againFourth: XCUIElement = again.descendants(matching: .any)["chats.row.thr_fold_rest4"]
        if !againFourth.waitForExistence(timeout: 3) { again.swipeUp() }
        XCTAssertTrue(againFourth.exists, "the row behind Show more shows after a relaunch")
    }

    /// Two held rewind notes for chats that are not open, recovered into their drafts at launch (item 3578).
    func testRecoveredRewindDraftsMarkTheirChatRows() {
        let app: XCUIApplication = launch("n2-recovered-all")
        for (id, words) in [
            ("thr_rec_a", "Draft · Recovered words for the harbour chat"),
            ("thr_rec_b", "Draft · Recovered words for the tickets chat"),
        ] {
            let row: XCUIElement = app.descendants(matching: .any)["chats.row." + id]
            XCTAssertTrue(row.waitForExistence(timeout: 15), "the row of \(id)")
            XCTAssertTrue(row.label.contains(words), "its recovered draft marked: \(row.label)")
        }
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "recovered-rewind-drafts"
        shot.lifetime = .keepAlways
        add(shot)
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
