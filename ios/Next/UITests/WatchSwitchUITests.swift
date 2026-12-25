import XCTest

extension ChatUITests {
    /// A changed title alone proves nothing: sample the actually drawn frame, then zoom it before switching away.
    @MainActor
    func testChooseRunSwitchesThePictureAndFitsItAgain() {
        let app = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "run-switch", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        let picture = app.images["live.picture"]
        XCTAssertTrue(picture.waitForExistence(timeout: 10))
        for (index, name) in ["Amber", "Blue", "Amber"].enumerated() {
            if index != 0 {
                app.buttons["Choose run"].tap()
                app.buttons[name].tap()
            }
            let fitted = NSPredicate(format: "value BEGINSWITH %@ AND value ENDSWITH %@", name + ",", "100%")
            XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: fitted, object: picture)], timeout: 5), .completed, name)
            let pixels = RowMeasure.Pixels(app.screenshot().image, pointsWide: app.windows.firstMatch.frame.width)
            let (r, _, b) = pixels.pixel(pixels.width / 2, pixels.height / 2)
            XCTAssertGreaterThan(name == "Amber" ? r - b : b - r, 100, "The drawn picture must belong to \(name)")
            if index < 2 {
                picture.doubleTap()
                let zoomed = NSPredicate(format: "value ENDSWITH %@", "250%")
                XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: zoomed, object: picture)], timeout: 5), .completed)
            }
        }
    }
}
