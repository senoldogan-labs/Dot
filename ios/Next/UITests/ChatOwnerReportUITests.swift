import XCTest

/// The owner's report of 2026-11-28 on the fixtures, in `ChatUITests` so the chat part of the `ios` workflow runs them.
extension ChatUITests {
    @MainActor
    private func launchScene(_ scene: String) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        return app
    }

    @MainActor
    func testAQueuedMessageThatMayRunOnItsOwnOffersRunSeparately() {
        let app: XCUIApplication = launchScene("n2-queue")
        XCTAssertTrue(app.navigationBars["Queued"].waitForExistence(timeout: 10))
        XCTAssertEqual(app.buttons.matching(identifier: "queue.apart").count, 1, "the first message may run separately, the second may not")
        let apart: XCUIElement = app.buttons["queue.apart"]
        XCTAssertTrue(apart.isHittable)
        // The sheet opens at the medium detent, drawn at the window's width less 16 pt with its content scaled with it
        // (96 %, as InspectorSheetUITests measures): the target is judged against 44 pt at that scale.
        let scale: CGFloat = app.navigationBars["Queued"].frame.width / app.windows.firstMatch.frame.width
        XCTAssertGreaterThanOrEqual(apart.frame.height, 44 * scale - 0.5, "a tap target of 44 pt (scale \(scale))")
        XCTAssertEqual(apart.label, "Run separately")
    }

    @MainActor
    func testTheQueueOffersSteerOnlyWhileTheChatWorksOnline() {
        for (scene, offersSteer) in [("n2-queue", true), ("n2-queue-idle", false), ("n2-queue-offline", false)] {
            let app: XCUIApplication = launchScene(scene)
            XCTAssertTrue(app.buttons.matching(identifier: "queue.row").firstMatch.waitForExistence(timeout: 10), scene)
            XCTAssertTrue(app.buttons.matching(identifier: "queue.now").firstMatch.exists, scene)
            let steer: XCUIElement = app.buttons.matching(identifier: "queue.steer").firstMatch
            XCTAssertEqual(steer.exists, offersSteer, scene)
            if offersSteer {
                XCTAssertTrue(steer.isEnabled, scene)
                steer.tap()
                XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "queue.steer.failure").firstMatch.waitForExistence(timeout: 5))
                XCTAssertTrue(app.buttons.matching(identifier: "queue.row").firstMatch.exists, "the refusal keeps the message visible")
            }
            app.terminate()
        }
    }

    /// A swipe's Remove takes the message out at once, with no Undo that held the removal back (item 2134).
    @MainActor
    func testRemoveTakesAQueuedMessageOutAtOnce() {
        let app: XCUIApplication = launchScene("n2-queue")
        XCTAssertTrue(app.navigationBars["Queued"].waitForExistence(timeout: 10))
        let rows: XCUIElementQuery = app.buttons.matching(identifier: "queue.row")
        XCTAssertEqual(rows.count, 2)
        app.cells.element(boundBy: 0).swipeLeft()
        let remove: XCUIElement = app.buttons["Remove"]
        XCTAssertTrue(remove.waitForExistence(timeout: 3))
        remove.tap()
        XCTAssertTrue(waitUntil(seconds: 3) { rows.count == 1 }, "the removed message leaves the sheet")
        XCTAssertFalse(app.buttons["Undo"].waitForExistence(timeout: 1), "no Undo holds the removal back")
    }

    /// A word the keyboard still corrects as the message goes does not keep the message in the box (item 4035).
    @MainActor
    func testASentMessageLeavesTheBoxEmptyWhenItsLastWordIsStillCorrected() {
        let app: XCUIApplication = launchScene("n2-chat")
        let field: XCUIElement = app.descendants(matching: .any).matching(identifier: "composer.field").firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("Also check teh")
        app.buttons["composer.send"].firstMatch.tap()
        XCTAssertTrue(waitUntil(seconds: 5) { !((field.value as? String) ?? "").contains("Also check") }, "the box is empty")
        // The next one, written in the box the first left (item 4415), goes the same way and holds nothing of the first.
        let next: XCUIElement = app.descendants(matching: .any).matching(identifier: "composer.field").firstMatch
        next.tap()
        next.typeText("And the footer adn")
        XCTAssertFalse(((next.value as? String) ?? "").contains("Also check"), "the box holds the second message alone")
        app.buttons["composer.send"].firstMatch.tap()
        XCTAssertTrue(waitUntil(seconds: 5) { !((next.value as? String) ?? "").contains("And the") }, "the box is empty again")
    }

    /// A message sent puts the keyboard away; a tap on the field brings it back (item 2133).
    @MainActor
    func testASentMessagePutsTheKeyboardAway() {
        let app: XCUIApplication = launchScene("n2-chat")
        let field: XCUIElement = app.descendants(matching: .any).matching(identifier: "composer.field").firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        if !app.keyboards.firstMatch.waitForExistence(timeout: 5) { field.tap() }
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        field.typeText("Also check the footer")
        app.buttons["composer.send"].tap()
        XCTAssertTrue(waitUntil(seconds: 3) { !app.keyboards.firstMatch.exists }, "the keyboard went away after the send")
        field.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5), "a tap on the field brings it back")
    }

    @MainActor
    private func waitUntil(seconds: Double, _ condition: () -> Bool) -> Bool {
        let deadline: Date = Date().addingTimeInterval(seconds)
        while !condition() {
            if Date() >= deadline { return false }
            usleep(100_000)
        }
        return true
    }
}
