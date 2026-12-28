import XCTest

extension XCUIApplication {
    /// Opens the profile from the name in a chat's header: through the menu of the other chats where there are any (item
    /// 4374), else by the tap itself.
    func openProfileFromName() {
        buttons["botChat.pill"].firstMatch.tap()
        let profile: XCUIElement = buttons["switcher.profile"]
        if profile.waitForExistence(timeout: 2) { profile.tap() }
    }
}
