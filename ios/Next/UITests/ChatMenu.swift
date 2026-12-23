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
