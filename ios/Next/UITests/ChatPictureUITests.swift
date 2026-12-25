import XCTest

/// Chat pictures of item 4126: one photo stays a tile, two or more stand as a stack, mixed media stays visible,
/// and a tap opens the shared photo browser. Part of `ChatUITests`, so the chat shards run them.
extension ChatUITests {
    @MainActor
    private func launchPhotos(language: String = "en", locale: String = "en_US") -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "n2-photos", "-AppleLanguages", "(\(language))", "-AppleLocale", locale, "-DotFastUITests"]
        app.launch()
        return app
    }

    @MainActor
    func testInlineTaskOpensItsOwnNamedFileAndSavesItsOwnPicture() {
        let app = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "n2-task-files", "-AppleLanguages", "(en)", "-AppleLocale", "en_US", "-DotFastUITests"]
        app.launch()
        let files = app.links.matching(identifier: "row-note.md")
        for (index, thread) in ["thr_fixture", "thr_lane_file"].enumerated() {
            let file = files.element(boundBy: index)
            XCTAssertTrue(file.waitForExistence(timeout: 10), app.debugDescription)
            file.tap()
            XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "Copy from " + thread)).firstMatch.waitForExistence(timeout: 5))
            app.buttons["Close"].tap()
        }
        let picture = app.buttons["A picture Dot made"]
        XCTAssertTrue(picture.waitForExistence(timeout: 5))
        picture.press(forDuration: 1)
        app.buttons["Save"].tap()
        XCTAssertTrue(app.staticTexts["Saved"].waitForExistence(timeout: 5), "the fixture accepted the task chat, run and source reference")
    }

    @MainActor
    func testOnePhotoKeepsItsTileAndTwoOrMoreStandAsAStack() {
        let app: XCUIApplication = launchPhotos()
        let single: XCUIElement = app.buttons["owner.file.photo"]
        XCTAssertTrue(single.waitForExistence(timeout: 10), app.debugDescription)
        XCTAssertEqual(app.buttons.matching(identifier: "owner.file.photo").count, 1, "a single photo keeps its own tile")

        let stacks: XCUIElementQuery = app.buttons.matching(identifier: "chat.photo.stack")
        XCTAssertTrue(stacks.firstMatch.waitForExistence(timeout: 10), "two or more pictures stand as a stack")
        XCTAssertGreaterThanOrEqual(stacks.count, 2, "the two-photo message and the six-photo message each stack")

        let counts: [String] = app.staticTexts.matching(identifier: "chat.photo.stack.count").allElementsBoundByIndex.map(\.label)
        XCTAssertTrue(counts.contains("2 photos"), "\(counts)")
        XCTAssertTrue(counts.contains("6 photos"), "\(counts)")
        XCTAssertTrue(counts.contains("3 photos"), "the pictures the run made stack too: \(counts)")

        XCTAssertTrue(app.buttons["owner.file.video"].exists, "a video stays visible beside the stack")
        XCTAssertTrue(app.buttons["owner.file.chip"].exists, "a document stays visible beside the stack")
    }

    @MainActor
    func testAStackOpensThePhotoBrowserAndTheFilmstripFollowsASwipe() {
        let app: XCUIApplication = launchPhotos()
        let stack: XCUIElement = app.buttons.matching(identifier: "chat.photo.stack").firstMatch
        XCTAssertTrue(stack.waitForExistence(timeout: 10), app.debugDescription)
        stack.tap()
        let pages: XCUIElement = app.descendants(matching: .any)["photo.pages"]
        XCTAssertTrue(pages.waitForExistence(timeout: 10), app.debugDescription)
        let caption: XCUIElement = app.staticTexts["photo.caption"]
        XCTAssertTrue(caption.waitForExistence(timeout: 10), "the browser names the current picture")
        let first: String = caption.label
        XCTAssertTrue(app.otherElements["photo.filmstrip"].waitForExistence(timeout: 5) || app.buttons["photo.filmstrip.item"].waitForExistence(timeout: 5))
        app.swipeLeft()
        let moved: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label != %@", first), object: caption)
        _ = XCTWaiter.wait(for: [moved], timeout: 5)
        let thumbs: XCUIElementQuery = app.buttons.matching(identifier: "photo.filmstrip.item")
        XCTAssertGreaterThanOrEqual(thumbs.count, 2)
        thumbs.element(boundBy: 0).tap()
        XCTAssertTrue(caption.waitForExistence(timeout: 5))
        app.buttons["photo.close"].tap()
        XCTAssertTrue(stack.waitForExistence(timeout: 5), "close returns to the chat")
    }

    @MainActor
    func testAPhotoStackCountIsLocalizedInTurkish() {
        let app: XCUIApplication = launchPhotos(language: "tr", locale: "tr_TR")
        let count: XCUIElement = app.staticTexts.matching(identifier: "chat.photo.stack.count").firstMatch
        XCTAssertTrue(count.waitForExistence(timeout: 10), app.debugDescription)
        XCTAssertTrue(count.label.contains("fotoğraf") || count.label.contains("görsel"), count.label)
    }
}
