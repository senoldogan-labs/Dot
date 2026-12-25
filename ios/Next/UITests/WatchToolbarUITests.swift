import XCTest

extension ChatUITests {
    @MainActor
    func testVoiceOverBringsBackTheWatchControlsAndKeepsThem() {
        let app = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "watch-toolbar", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        let close = app.buttons["Close"], menu = app.buttons["Choose run"]
        let rotate = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Rotate to ")).firstMatch
        let reader = app.buttons["sample.reader"]
        XCTAssertTrue(reader.waitForExistence(timeout: 10))
        XCTAssertTrue(close.waitForNonExistence(timeout: 8), "the normal live bar hides")
        reader.tap()
        XCTAssertTrue(close.waitForExistence(timeout: 5))
        XCTAssertTrue(rotate.isHittable)
        XCTAssertTrue(menu.isHittable)
        app.images["live.picture"].tap()
        XCTAssertTrue(close.isHittable)
        XCTAssertTrue(rotate.isHittable)
        XCTAssertTrue(menu.isHittable)
        reader.tap()
        XCTAssertTrue(close.waitForNonExistence(timeout: 8), "turning the fixture reader off resumes the usual timeout")
    }
}
