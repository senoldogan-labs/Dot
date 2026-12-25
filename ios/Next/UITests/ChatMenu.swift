import XCTest

/// Opens the ⋯ menu of the chat in front and gives back its line `identifier` (`chat.plan`, `chat.helpers`,
/// `chat.chats`), not tapped yet (items 3999 and 4163).
func chatMenuLine(_ app: XCUIApplication, _ identifier: String) -> XCUIElement {
    let menus: XCUIElementQuery = app.buttons.matching(identifier: "botChat.menu")
    XCTAssertTrue(menus.firstMatch.waitForExistence(timeout: 20), "the chat's ⋯ menu")
    // A chat in a sheet stands over another one, whose menu cannot be tapped.
    (menus.allElementsBoundByIndex.first { $0.isHittable } ?? menus.firstMatch).tap()
    let line: XCUIElement = app.buttons[identifier]
    XCTAssertTrue(line.waitForExistence(timeout: 5), "\(identifier) in the ⋯ menu")
    return line
}
