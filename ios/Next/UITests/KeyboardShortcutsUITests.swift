import XCTest

/// Item 3556: the phone's hardware-keyboard shortcuts on the home fixture (the real home shell): ⌘K and "/" focus
/// the search, ⇧⌥⌘A cycles the colour scheme with its toast, and ⌥⌘A stands on the Settings root at Appearance
/// (item 3615), from where ⌘K returns to Chats and searches again, and ⇧⌘O opens Dot's empty new chat (nothing
/// is sent, so no Mac is needed).
@MainActor
final class KeyboardShortcutsUITests: XCTestCase {
    func testTheKeysOnHomeAndInSettings() {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "n2-home-filters", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        XCTAssertTrue(app.buttons["home.searchButton"].waitForExistence(timeout: 15), "the search button beside the title")
        XCTAssertFalse(app.textFields["home.search"].exists, "no search field at rest (item 3804)")
        XCTAssertFalse(app.buttons["home.apps"].exists, "Connect apps is in Settings alone")

        // ⌘K focuses the search: its chips stand.
        app.typeKey("k", modifierFlags: .command)
        XCTAssertTrue(app.buttons["search.chip.all"].waitForExistence(timeout: 5), "⌘K opened the search")
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5) || app.textFields["home.search"].value(forKey: "hasKeyboardFocus") as? Bool == true, "its field takes the keys")
        // Closed again, "/" on Home focuses it too.
        app.buttons["Close"].firstMatch.tap()
        XCTAssertTrue(app.buttons["search.chip.all"].waitForNonExistence(timeout: 5), "the search closed")
        XCTAssertFalse(app.textFields["home.search"].exists, "and took its field with it")
        app.typeKey("/", modifierFlags: [])
        XCTAssertTrue(app.buttons["search.chip.all"].waitForExistence(timeout: 5), "/ opened the search")
        // ⇧⌥⌘A cycles System → Light → Dark, said in a toast; three more presses leave the scheme as it was found.
        var said: [String] = []
        for _ in 0..<4 {
            app.typeKey("a", modifierFlags: [.command, .option, .shift])
            let toast: XCUIElement = app.staticTexts.matching(
                NSPredicate(format: "label BEGINSWITH %@ AND label != %@", "Color scheme: ", said.last ?? "")
            ).firstMatch
            XCTAssertTrue(toast.waitForExistence(timeout: 5), "the scheme toast")
            said.append(toast.label)
        }
        XCTAssertEqual(Set(said.dropLast()).count, 3, "three schemes in turn: \(said)")
        XCTAssertEqual(said.first, said.last, "the fourth press is back where it started: \(said)")

        // ⌥⌘A stands on the Settings root at Appearance; ⌘K there returns to Chats and focuses the search again.
        app.typeKey("a", modifierFlags: [.command, .option])
        XCTAssertTrue(app.buttons["home.tab.settings"].waitForExistence(timeout: 5), "⌥⌘A opened Settings")
        XCTAssertTrue(app.buttons["home.tab.settings"].isSelected, "the Settings root stands")
        XCTAssertTrue(app.staticTexts["Appearance"].firstMatch.waitForExistence(timeout: 5), "at Appearance")
        app.typeKey("k", modifierFlags: .command)
        XCTAssertTrue(app.buttons["home.tab.chats"].isSelected, "⌘K returned to Chats")
        XCTAssertTrue(app.buttons["search.chip.all"].waitForExistence(timeout: 5), "⌘K focused the search again")
        // ⇧⌘O from Home opens Dot's empty new chat; nothing is sent, so the fixture needs no Mac.
        app.buttons["Close"].firstMatch.tap()
        app.typeKey("o", modifierFlags: [.command, .shift])
        XCTAssertTrue(app.descendants(matching: .any)["botNewChat"].waitForExistence(timeout: 5), "⇧⌘O opened Dot's empty new chat")
    }
}
