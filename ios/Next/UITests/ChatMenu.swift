import XCTest

/// Opens a chat's ⋯ menu and gives back its line `identifier` (`chat.plan`, `chat.helpers`, `chat.files`), not tapped yet
/// (item 3999: the plan and the helpers are lines of this menu and no part of the capsule).
func chatMenuLine(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
    let menu: XCUIElement = app.buttons["botChat.menu"]
    XCTAssertTrue(menu.waitForExistence(timeout: 10), "the chat's ⋯ menu")
    menu.tap()
    let line: XCUIElement = app.buttons[identifier]
    XCTAssertTrue(line.waitForExistence(timeout: 5), "\(identifier) in the ⋯ menu")
    return line
}

/// Holds the open ⋯ menu to saying `words` with its `line`: a line of two texts is read as one label, or as its title with
/// the words as a text of their own, which stands in the line or right under it (the words on another line do not count).
/// A menu that opened before the chat was whole takes them up as they come.
func assertMenu(_ app: XCUIApplication, _ line: XCUIElement, says words: String, file: StaticString = #filePath, at: UInt = #line) {
    let own: XCUIElementQuery = app.staticTexts.matching(NSPredicate(format: "label == %@", words))
    let said: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
        predicate: NSPredicate { _, _ in
            if line.label.contains(words) { return true }
            let place: CGRect = line.frame.insetBy(dx: 0, dy: -8)
            return own.allElementsBoundByIndex.contains { place.contains(CGPoint(x: $0.frame.midX, y: $0.frame.midY)) }
        }, object: nil)
    XCTAssertEqual(XCTWaiter.wait(for: [said], timeout: 5), .completed, "\(line.label) says \(words)", file: file, line: at)
}
