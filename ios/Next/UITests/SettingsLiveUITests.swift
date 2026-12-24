import XCTest

/// Settings against a throwaway daemon (wave N3, `scripts/e2e_settings.sh`): every page that writes, tapped as the owner
/// would, on the real engine and a phone's key. The script checks on the daemon's side what each tap wrote. Skipped
/// unless the script names the daemon (`DOTNEXT_E2E_HOST`, `DOTNEXT_E2E_KEY`).
final class SettingsLiveUITests: XCTestCase {
    private func launch() throws -> XCUIApplication {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        guard let host = environment["DOTNEXT_E2E_HOST"], let key = environment["DOTNEXT_E2E_KEY"] else {
            throw XCTSkip("run by scripts/e2e_settings.sh against a throwaway daemon")
        }
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "settings", "-DotNextHost", host, "-DotNextKey", key, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        return app
    }

    private func open(_ app: XCUIApplication, _ row: String) {
        // The row's own label ("Chat", or "This Mac, Connected"), never a tab of the same start ("Chats").
        let button: XCUIElement = app.scrollViews.buttons.matching(NSPredicate(format: "label == %@ OR label BEGINSWITH %@", row, row + ",")).firstMatch
        // A row above the screen (back from a page the list was scrolled for, such as Agents) is brought down; a row
        // below it, up. Only up left a row under the navigation bar on GitHub's runner.
        let middle: CGFloat = app.windows.firstMatch.frame.midY
        for _ in 0..<6 where button.exists && !button.isHittable && button.frame.midY < middle { app.swipeDown() }
        for _ in 0..<6 where !button.isHittable { app.swipeUp() }
        XCTAssertTrue(button.waitForExistence(timeout: 10), "row \(row)")
        button.tap()
    }

    private func back(_ app: XCUIApplication) {
        app.navigationBars.buttons.element(boundBy: 0).tap()
    }

    func testEveryPageThatWritesWritesToTheMac() throws {
        let app: XCUIApplication = try launch()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 15))

        // Access › Devices (the This Mac page, item 2649): every hop passes and the daemon proved it holds the key.
        open(app, "Access")
        open(app, "Devices")
        XCTAssertTrue(app.staticTexts["Your Mac proved it holds this phone's key."].waitForExistence(timeout: 15))
        back(app)
        back(app)

        // Notifications: Done, failed or blocked off.
        open(app, "Notifications")
        let done: XCUIElement = app.switches.matching(NSPredicate(format: "label BEGINSWITH %@", "Done, failed or blocked")).firstMatch
        XCTAssertTrue(done.waitForExistence(timeout: 10))
        done.tap()
        sleep(2)
        back(app)

        // Profile: Dot's name.
        let profile: XCUIElement = app.scrollViews.buttons["settings.profile"]
        for _ in 0..<6 where !profile.isHittable { app.swipeDown() }
        XCTAssertTrue(profile.waitForExistence(timeout: 10))
        profile.tap()
        XCTAssertTrue(app.navigationBars["Profile"].waitForExistence(timeout: 10))
        let name: XCUIElement = app.textFields["Dot's name"]
        XCTAssertTrue(name.waitForExistence(timeout: 10))
        name.tap()
        name.press(forDuration: 1.2)
        if app.menuItems["Select All"].waitForExistence(timeout: 2) { app.menuItems["Select All"].tap() }
        name.typeText(XCUIKeyboardKey.delete.rawValue)
        name.typeText("Nokta\n")
        sleep(2)
        back(app)

        // Chat: reactions start no follow-up.
        open(app, "Chat")
        let follow: XCUIElement = app.switches.matching(NSPredicate(format: "label BEGINSWITH %@", "Reactions start a follow-up")).firstMatch
        XCTAssertTrue(follow.waitForExistence(timeout: 10))
        follow.tap()
        sleep(2)
        back(app)

        // Scheduled tasks: pause the seeded one with its switch, then rename it.
        open(app, "Scheduled tasks")
        XCTAssertTrue(app.staticTexts["E2E brief"].waitForExistence(timeout: 10))
        app.switches["E2E brief on"].tap()
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "Paused")).firstMatch.waitForExistence(timeout: 10))
        app.staticTexts["E2E brief"].tap()
        let title: XCUIElement = app.textFields["Name"]
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        title.tap()
        title.typeText(" edited")
        app.buttons["Save"].tap()
        XCTAssertTrue(app.staticTexts["E2E brief edited"].waitForExistence(timeout: 10))
        back(app)

        // Access › How Dot asks (the approval mode and the rules, items 1881-1885 and 2649): free mode, switched on on the
        // Mac, switched off from the phone (a phone may).
        open(app, "Access")
        open(app, "How Dot asks")
        let free: XCUIElement = app.switches.matching(NSPredicate(format: "label BEGINSWITH %@", "Free mode")).firstMatch
        XCTAssertTrue(free.waitForExistence(timeout: 10))
        free.tap()
        sleep(2)
        back(app)

        // Access › Memory: use the run's proposed words, then edit the note.
        open(app, "Memory")
        let waiting: XCUIElement = app.buttons["memory.waitingRow"]
        XCTAssertTrue(waiting.waitForExistence(timeout: 10), "what waits for a yes has its row")
        waiting.tap()
        XCTAssertTrue(app.staticTexts["From outside content"].waitForExistence(timeout: 10))
        app.buttons["Use"].tap()
        XCTAssertTrue(app.buttons["Use"].waitForNonExistence(timeout: 10))
        back(app)
        let note: XCUIElement = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "commands written out")).firstMatch
        XCTAssertTrue(note.waitForExistence(timeout: 10))
        note.tap()
        // The open note's own Edit.
        let edit: XCUIElement = app.buttons["memory.note.edit"]
        XCTAssertTrue(edit.waitForExistence(timeout: 5), "the open note's Edit")
        edit.tap()
        // The note's field holds its words (its placeholder is not its identifier).
        let words: XCUIElement = app.textFields.matching(NSPredicate(format: "value BEGINSWITH %@", "The owner prefers")).firstMatch
        XCTAssertTrue(words.waitForExistence(timeout: 5), "the note's field")
        words.tap()
        words.typeText(" Edited.")
        app.buttons["Save"].tap()
        sleep(2)

        // A new note with a tag, pinned, forgotten, and brought back from the trash.
        app.buttons["New note"].tap()
        let fresh: XCUIElement = app.textFields["What should Dot remember?"]
        XCTAssertTrue(fresh.waitForExistence(timeout: 5), "the new note's field")
        fresh.tap()
        fresh.typeText("Phone note about the invoices.")
        let freshTags: XCUIElement = app.textFields["Tags"]
        freshTags.tap()
        freshTags.typeText("phone, e2e")
        app.buttons["Save"].tap()
        let added: XCUIElement = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Phone note about the invoices")).firstMatch
        XCTAssertTrue(added.waitForExistence(timeout: 10), "the new note is listed")
        added.tap()
        app.buttons["memory.note.pin"].tap()
        let pinned: XCUIElement = app.buttons.matching(NSPredicate(format: "label CONTAINS %@ AND label CONTAINS %@", "Phone note about the invoices", "Pinned")).firstMatch
        XCTAssertTrue(pinned.waitForExistence(timeout: 10), "the note shows it is pinned")
        pinned.tap()
        app.buttons["memory.note.forget"].tap()
        let forgetNow: XCUIElement = app.sheets["Forget this note?"].buttons["Forget"]
        XCTAssertTrue(forgetNow.waitForExistence(timeout: 5), "the confirmation of forgetting")
        forgetNow.tap()
        XCTAssertTrue(added.waitForNonExistence(timeout: 10), "the forgotten note leaves the list")
        let trash: XCUIElement = app.buttons.matching(NSPredicate(format: "label == %@", "Trash")).firstMatch
        for _ in 0..<6 where !trash.isHittable { app.swipeUp() }
        trash.tap()
        let forgotten: XCUIElement = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Phone note about the invoices")).firstMatch
        XCTAssertTrue(forgotten.waitForExistence(timeout: 10), "the forgotten note is in the trash")
        forgotten.tap()
        app.buttons.matching(NSPredicate(format: "label == %@", "Restore")).firstMatch.tap()
        XCTAssertTrue(app.staticTexts["The trash is empty"].waitForExistence(timeout: 10), "the note left the trash")
        back(app)
        back(app)
        back(app)

        // Agents: a chat with the seeded agent, which greets the owner in its first one.
        open(app, "Agents")
        let scout: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "E2E Scout")).firstMatch
        XCTAssertTrue(scout.waitForExistence(timeout: 10))
        scout.tap()
        let chat: XCUIElement = app.buttons["Chat with E2E Scout"]
        XCTAssertTrue(chat.waitForExistence(timeout: 10))
        chat.tap()
        sleep(3)
        back(app)
        back(app)
        back(app)
    }
}
