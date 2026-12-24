import XCTest

/// The owner's lines, the skills of other agents, Speed and the licences on the phone
/// (items 2211-2214), on the debug build's Settings fixture.
final class ToolsSettingsUITests: XCTestCase {
    private func launch(_ scene: String) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        return app
    }

    /// Taps a row of Memory that opens a page of its own (item 4132).
    private func openPage(_ app: XCUIApplication, _ row: String) {
        let page: XCUIElement = app.buttons[row]
        XCTAssertTrue(page.waitForExistence(timeout: 15))
        page.tap()
    }

    func testTheOwnersLinesStandInMemoryAndOneIsAdded() {
        let app: XCUIApplication = launch("settings-memory")
        openPage(app, "memory.about")
        XCTAssertTrue(app.staticTexts["Şenol studies software engineering at the University of Oulu."].waitForExistence(timeout: 15), "Dot's line, read only")
        XCTAssertTrue(app.buttons.matching(identifier: "memory.ownerLine").firstMatch.exists, "the owner's own line")
        app.buttons["memory.addOwnerLine"].tap()
        // The form's own field: the page's search field stands on the page too.
        let field: XCUIElement = app.alerts.textFields.firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.typeText("I work from Oulu.")
        app.buttons["Save"].tap()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "count == 2"), object: app.buttons.matching(identifier: "memory.ownerLine"))], timeout: 5), .completed)
    }

    /// Item 2297: a note about the owner a task saved from a page asks whether it is right, and Right says so in one tap.
    func testANoteAboutYouSavedFromAPageIsSaidToBeRight() {
        let app: XCUIApplication = launch("settings-memory")
        openPage(app, "memory.about")
        let right: XCUIElement = app.buttons["memory.rightNote"]
        XCTAssertTrue(right.waitForExistence(timeout: 15), "the note saved from a page asks whether it is right")
        XCTAssertTrue(app.staticTexts["Saved from a page Dot read — is it right?"].exists)
        XCTAssertTrue(app.buttons["Şenol's company site runs on Vercel."].exists, "the fact, which asks nothing")
        right.tap()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: right)], timeout: 5), .completed)
        XCTAssertTrue(app.staticTexts["Tasks are handed this note again."].waitForExistence(timeout: 5))
    }

    /// Item 3856: a note a scheduled task held back is saved; the other one stays waiting.
    func testAHeldNoteIsSaved() {
        decideTheFirstHeldNote("memory.waiting.save")
    }

    /// Item 3856: a held note is dismissed.
    func testAHeldNoteIsDismissed() {
        decideTheFirstHeldNote("memory.waiting.dismiss")
    }

    private func decideTheFirstHeldNote(_ button: String) {
        let app: XCUIApplication = launch("settings-memory-waiting")
        openPage(app, "memory.waitingRow")
        let first: XCUIElement = app.staticTexts["The client invoices are due on the fifth of each month."]
        XCTAssertTrue(first.waitForExistence(timeout: 15))
        app.buttons.matching(identifier: button).firstMatch.tap()
        XCTAssertTrue(first.waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["The supplier raised the price of the standard plan to 29 euros."].exists)
    }

    /// Item 3858: a bot's learned skill is shared, a resting one used again, and one is deleted after a yes.
    func testALearnedSkillIsSharedUsedAgainAndDeleted() {
        let app: XCUIApplication = launch("settings-skills-elsewhere")
        let folds: XCUIElementQuery = app.buttons.matching(identifier: "learned.skill.fold")
        XCTAssertTrue(folds.firstMatch.waitForExistence(timeout: 15))
        folds.element(boundBy: 1).tap()
        let again: XCUIElement = app.buttons["Use again"]
        XCTAssertTrue(again.waitForExistence(timeout: 5))
        again.tap()
        XCTAssertTrue(again.waitForNonExistence(timeout: 5), "it rests no more")
        folds.element(boundBy: 1).tap()
        folds.firstMatch.tap()
        let share: XCUIElement = app.switches["learned.skill.share"]
        XCTAssertTrue(share.waitForExistence(timeout: 5))
        share.tap()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == '1'"), object: share)], timeout: 5), .completed)
        app.buttons["learned.skill.delete"].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Its steps cannot be brought back."].waitForExistence(timeout: 5), "it asks first")
        app.buttons.matching(NSPredicate(format: "label == %@ AND identifier != %@", "Delete", "learned.skill.delete")).firstMatch.tap()
        XCTAssertTrue(folds.firstMatch.waitForNonExistence(timeout: 5))
    }

    /// Item 3858: the actions of a connected app are chosen on the phone; none at all cannot be saved.
    func testTheActionsOfAnAppAreChosen() {
        let app: XCUIApplication = launch("settings-connect-apps-detail")
        let open: XCUIElement = app.buttons["connect.actions"]
        XCTAssertTrue(open.waitForExistence(timeout: 15))
        for _ in 0..<5 where !open.isHittable { app.swipeUp() }
        open.tap()
        let all: XCUIElement = app.switches["connect.actions.all"]
        let save: XCUIElement = app.buttons["connect.actions.save"]
        XCTAssertTrue(all.waitForExistence(timeout: 5))
        XCTAssertEqual(all.value as? String, "0", "one of three is off")
        XCTAssertFalse(save.isEnabled, "nothing changed")
        all.tap()
        XCTAssertTrue(save.isEnabled)
        all.tap()
        XCTAssertFalse(save.isEnabled, "no action at all")
        app.switches.matching(NSPredicate(format: "label BEGINSWITH %@", "search")).firstMatch.tap()
        save.tap()
        XCTAssertTrue(all.waitForNonExistence(timeout: 5), "saved, the sheet closes")
    }

    func testASkillOfAnotherAgentIsAddedAndAServerIsLeftToTheMac() {
        let app: XCUIApplication = launch("settings-skills-elsewhere")
        // Each skill stands folded shut (item 3271): its switch is inside the fold.
        let fold: XCUIElement = app.buttons.matching(identifier: "elsewhere.skill.fold").firstMatch
        XCTAssertTrue(fold.waitForExistence(timeout: 15))
        fold.tap()
        let skill: XCUIElement = app.switches.matching(identifier: "elsewhere.skill").firstMatch
        XCTAssertTrue(skill.waitForExistence(timeout: 5))
        XCTAssertEqual(skill.value as? String, "0")
        skill.tap()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == '1'"), object: skill)], timeout: 5), .completed)
        XCTAssertFalse(app.switches.matching(NSPredicate(format: "label BEGINSWITH %@", "linear")).firstMatch.exists, "a server is added on the Mac alone")
        XCTAssertTrue(app.staticTexts["linear"].exists)
    }

    /// Item 3564 (issue #2884): each skill's fold draws its chevron inside its row, and VoiceOver reads it open or shut.
    /// The scene opens the first skill's fold, so a shut fold and an open one stand together for the screenshot.
    @MainActor
    func testASkillFoldSaysOpenOrShutAndTurnsInPlace() {
        let app: XCUIApplication = launch("settings-skills-elsewhere-open")
        let folds: XCUIElementQuery = app.buttons.matching(identifier: "elsewhere.skill.fold")
        let open: XCUIElement = folds.firstMatch
        XCTAssertTrue(open.waitForExistence(timeout: 15))
        XCTAssertEqual(open.value as? String, "Expanded", "the scene opens the first skill's fold")
        let shut: XCUIElement = folds.element(boundBy: 1)
        XCTAssertTrue(shut.waitForExistence(timeout: 5))
        XCTAssertEqual(shut.value as? String, "Collapsed", "the next fold stands shut")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "skills-elsewhere-folds"
        shot.lifetime = .keepAlways
        add(shot)
        shut.tap()
        let opened: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value == %@", "Expanded"), object: shut)
        XCTAssertEqual(XCTWaiter.wait(for: [opened], timeout: 5), .completed, "a tap opens the fold and VoiceOver says so")
    }

    func testSkillsOpensDirectlyAndBackReturnsToSettings() {
        let app: XCUIApplication = launch("settings-home")
        let row: XCUIElement = app.buttons["settings.skills"]
        XCTAssertTrue(row.waitForExistence(timeout: 15))
        for _ in 0..<4 where !row.isHittable { app.swipeUp() }
        row.tap()
        XCTAssertTrue(app.navigationBars["Skills"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons.matching(identifier: "elsewhere.skill.fold").firstMatch.waitForExistence(timeout: 15))
        app.navigationBars["Skills"].buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.navigationBars["Skills"].exists)
    }

    func testSpeedAndLicencesOpen() {
        let speed: XCUIApplication = launch("settings-speed")
        XCTAssertTrue(speed.staticTexts["shell"].waitForExistence(timeout: 15))
        // Day by day (item 2305): a row a number, its words, today's value and its change since yesterday.
        speed.buttons["Day by day"].tap()
        let stopped: XCUIElement = speed.descendants(matching: .any)["speed.daily.stopped"]
        XCTAssertTrue(stopped.waitForExistence(timeout: 15))
        XCTAssertTrue(stopped.label.contains("Tasks you stopped"), stopped.label)
        XCTAssertTrue(stopped.label.contains("yesterday"), stopped.label)
        speed.terminate()
        let licences: XCUIApplication = launch("settings-licences")
        XCTAssertTrue(licences.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "fastapi")).firstMatch.waitForExistence(timeout: 15))
    }
}
