import XCTest

/// The choice card's ends (item 2689), on the debug build's transcript gallery: answered by a message in the chat, asked
/// again, closed by the run with its reason and ended another way, each folded with no options to press, in the light
/// and the dark look. Each look is kept as a screenshot.
@MainActor
final class ChoiceCardUITests: XCTestCase {
    func testAnOfflineChoiceWaitsThenShowsTheMacsAnswerAndLateReceipt() {
        for (locale, waiting, late, macAnswer) in [
            ("en", "Waiting for your Mac to confirm…", "Your response came too late. The question had already ended.", "New launch channels for Gistsmith"),
            ("tr", "Mac’inden onay bekleniyor…", "Yanıtın geç ulaştı. Soru zaten kapanmıştı.", "Gistsmith için yeni tanıtım kanalları"),
        ] {
            let app = XCUIApplication()
            app.launchArguments = ["-DotNextScene", "choiceDelivery", "-AppleLanguages", "(\(locale))", "-AppleLocale", locale == "tr" ? "tr_TR" : "en_US"]
            app.launch()
            let chosen = app.buttons["choiceCard.option.0"]
            XCTAssertTrue(chosen.waitForExistence(timeout: 5))
            chosen.tap()
            XCTAssertTrue(app.staticTexts[waiting].waitForExistence(timeout: 5))
            XCTAssertFalse(chosen.exists)
            XCTAssertFalse(app.buttons["choiceCard.dismiss"].exists)
            app.buttons["choiceGallery.macEnded"].tap()
            XCTAssertTrue(app.staticTexts[late].waitForExistence(timeout: 5))
            XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", macAnswer)).firstMatch.exists)
            XCTAssertFalse(app.staticTexts[waiting].exists)
            XCTAssertFalse(chosen.exists)
            app.terminate()
        }
    }

    func testAQuestionCardFoldsToHowItEndedInBothLooks() {
        for (name, extra) in [("light", [String]()), ("dark", ["-colorScheme", "dark"])] {
            let app: XCUIApplication = XCUIApplication()
            app.launchArguments = ["-DotNextScene", "transcript", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + extra
            app.launch()
            let replaced: XCUIElement = app.staticTexts["Replaced by the same question below"]
            var swipes: Int = 0
            while !(replaced.exists && replaced.isHittable) && swipes < 12 {
                app.swipeUp()
                swipes += 1
            }
            XCTAssertTrue(replaced.isHittable, "the card asked again folds to its words (\(name))")
            XCTAssertTrue(app.staticTexts["Answered in the chat"].exists, "a message written in the chat answers the card (\(name))")
            XCTAssertTrue(app.staticTexts["No longer needed: I found it in your notes"].exists, "the run's reason stands on the card (\(name))")
            XCTAssertTrue(app.staticTexts["No longer open"].exists, "any other end folds the card (\(name))")
            XCTAssertEqual(app.buttons.matching(identifier: "choiceCard.option.0").count, 1, "only the open card has options to press (\(name))")
            let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
            shot.name = "choice-card-ends-\(name)"
            shot.lifetime = .keepAlways
            add(shot)
            app.terminate()
        }
    }
}
