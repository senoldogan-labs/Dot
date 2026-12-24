import UIKit
import XCTest

/// The themes (item 2282), on the debug build's fixtures: a theme picked in Settings › Appearance takes at once, with no
/// relaunch, and stays for the chats; the page of a chat is the theme's ground in light and in dark. Dot's messages
/// plain (item 2283) stand with no bubble. Each look is kept as a screenshot.
final class ThemeUITests: XCTestCase {
    /// The colour of a chat's page in the themes shot here, as `ThemePalettes.swift` (and `Palette.light`) hold them: Graphite's is
    /// the chat look's white (item 2997), the others' their own ground. (Appearance's page is `sepia-light`'s ground.)
    private let grounds: [String: (Int, Int, Int)] = [
        "graphite-light": (0xFF, 0xFF, 0xFF), "ocean-light": (0xE9, 0xEB, 0xEC), "nord-dark": (0x2E, 0x34, 0x40),
        "sepia-light": (0xF0, 0xE8, 0xD4),
    ]

    /// Whether this test changed the kept theme and message style, which tearDown puts back by the app's own rows
    /// (launch arguments keep nothing).
    private var restoresTheChoices: Bool = false

    /// The room kept under an element dragged on screen, clear of the home indicator.
    private static let footRoom: CGFloat = 60

    override func tearDown() {
        if restoresTheChoices { chooseGraphiteAndTheBubble() }
        super.tearDown()
    }

    private func launch(_ scene: String, defaults: [String]) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + defaults
        app.launch()
        return app
    }

    private func shoot(_ app: XCUIApplication, _ name: String) {
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// The colour at the page's left margin, `y` points down the window: the ground, outside every bubble and card
    /// (the themes' slider runs to the edge, item 2325: Appearance measures beside a row under it).
    private func ground(_ app: XCUIApplication, y: CGFloat) -> (Int, Int, Int) {
        let window: CGRect = app.windows.firstMatch.frame
        let pixels: RowMeasure.Pixels = RowMeasure.Pixels(app.screenshot().image, pointsWide: window.width)
        return pixels.pixel(Int(4 * pixels.scale), Int(y * pixels.scale))
    }

    /// The ground half way down the window, as a chat shows it.
    private func assertGround(_ app: XCUIApplication, _ key: String, file: StaticString = #filePath, line: UInt = #line) {
        assertGround(app, key, y: app.windows.firstMatch.frame.midY, file: file, line: line)
    }

    private func assertGround(_ app: XCUIApplication, _ key: String, y: CGFloat, file: StaticString = #filePath, line: UInt = #line) {
        guard let expected = grounds[key] else { return XCTFail("no ground for \(key)", file: file, line: line) }
        let height: CGFloat = app.windows.firstMatch.frame.height
        // A pixel read off the screen crashes the whole test runner.
        guard y >= 0, y < height else { return XCTFail("\(key): y \(y) is off the screen, \(height) tall", file: file, line: line) }
        let shown: (Int, Int, Int) = ground(app, y: y)
        let distance: Int = abs(shown.0 - expected.0) + abs(shown.1 - expected.1) + abs(shown.2 - expected.2)
        XCTAssertLessThanOrEqual(distance, 6, "\(key): the page is \(shown), the theme's ground \(expected)", file: file, line: line)
    }

    private func chat(_ defaults: [String]) -> XCUIApplication {
        let app: XCUIApplication = launch("n2-chat", defaults: defaults)
        XCTAssertTrue(app.textViews.firstMatch.waitForExistence(timeout: 15) || app.textFields.firstMatch.waitForExistence(timeout: 5))
        sleep(2)
        return app
    }

    private func scrolledTo(_ element: XCUIElement, in app: XCUIApplication) {
        for _ in 0..<10 where !element.isHittable { app.swipeUp() }
    }

    /// Drags Appearance up with no fling until the middle of `element` is well on screen: its rows of Dot's messages open
    /// below the screen since the dark theme's slider (item 3552), and a swipe can throw one past the top.
    private func draggedOnScreen(_ element: XCUIElement, in app: XCUIApplication) {
        let window: CGRect = app.windows.firstMatch.frame
        for _ in 0..<8 where element.frame.midY > window.maxY - Self.footRoom {
            app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.7)).press(
                forDuration: 0, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.4)), withVelocity: .slow,
                thenHoldForDuration: 0.1)
        }
    }

    /// Whether `card` stands wholly inside the window.
    private func wholly(_ card: XCUIElement, in app: XCUIApplication) -> Bool {
        let window: CGRect = app.windows.firstMatch.frame
        return card.exists && card.frame.minX >= window.minX && card.frame.maxX <= window.maxX
    }

    /// The themes' slider (item 2325) swiped towards `card` until it stands wholly in sight.
    private func revealed(_ card: XCUIElement, in app: XCUIApplication) {
        let slider: XCUIElement = app.scrollViews["theme-slider"]
        XCTAssertTrue(slider.waitForExistence(timeout: 5), "the themes' slider")
        let window: CGRect = app.windows.firstMatch.frame
        for _ in 0..<8 where !wholly(card, in: app) {
            if card.frame.midX > window.midX { slider.swipeLeft() } else { slider.swipeRight() }
        }
        XCTAssertTrue(wholly(card, in: app), "\(card.identifier) in sight: \(card.frame)")
    }

    /// A chat in Graphite light and in two other themes, one light and one dark.
    func testAChatDrawsInTheChosenTheme() {
        let looks: [(String, [String])] = [
            ("graphite-light", ["-theme", "graphite", "-colorScheme", "light"]),
            ("ocean-light", ["-theme", "ocean", "-colorScheme", "light"]),
            ("nord-dark", ["-theme", "nord", "-colorScheme", "dark"]),
        ]
        for (key, defaults) in looks {
            let app: XCUIApplication = chat(defaults)
            assertGround(app, key)
            shoot(app, "chat-\(key)")
            app.terminate()
        }
    }

    /// The colour 5 pt left of a line of Dot's words, half way down it: inside its bubble's padding when it has one (the
    /// card), the page's ground when it stands plain. The line is what the fixture's working run wrote; its first words
    /// ("next week's calendar first") give way to it (item 2573).
    private func besideDotsWords(_ app: XCUIApplication) -> (Int, Int, Int) {
        let words: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "the dentist shows two slots")).firstMatch
        XCTAssertTrue(words.waitForExistence(timeout: 10), "Dot's line of the fixture chat")
        scrolledTo(words, in: app)
        let window: CGRect = app.windows.firstMatch.frame
        let pixels: RowMeasure.Pixels = RowMeasure.Pixels(app.screenshot().image, pointsWide: window.width)
        return pixels.pixel(Int((words.frame.minX - 5) * pixels.scale), Int(words.frame.midY * pixels.scale))
    }

    /// Dot's messages plain (item 2283): its words stand on the chat's ground with no bubble, where in a bubble they stand
    /// on the chat's grey (item 2997). Graphite light: the chat's ground FFFFFF, its bubble F2F2F2.
    func testPlainDrawsDotsWordsWithNoBubble() {
        let near: ((Int, Int, Int), (Int, Int, Int)) -> Bool = { a, b in abs(a.0 - b.0) + abs(a.1 - b.1) + abs(a.2 - b.2) <= 6 }
        let bubbled: XCUIApplication = chat(["-theme", "graphite", "-colorScheme", "light", "-dotMessageStyle", "bubble"])
        let inBubble: (Int, Int, Int) = besideDotsWords(bubbled)
        XCTAssertTrue(near(inBubble, (0xF2, 0xF2, 0xF2)), "in a bubble, Dot's words stand on the chat's grey: \(inBubble)")
        shoot(bubbled, "chat-graphite-light-bubble")
        bubbled.terminate()
        let app: XCUIApplication = chat(["-theme", "graphite", "-colorScheme", "light", "-dotMessageStyle", "plain"])
        let plain: (Int, Int, Int) = besideDotsWords(app)
        XCTAssertTrue(near(plain, (0xFF, 0xFF, 0xFF)), "plain, Dot's words stand on the chat's ground: \(plain)")
        shoot(app, "chat-graphite-light-plain")
        app.terminate()
    }

    /// The slider (item 2325): it opens on the chosen theme, wholly in sight, its neighbour before it standing on the
    /// page's gutter as the look's first card does, and the card past the right edge cut by it, so it reads as more to
    /// scroll.
    func testTheSliderOpensOnTheChosenThemeInTheGutter() {
        let app: XCUIApplication = launch("settings-appearance", defaults: ["-theme", "graphite", "-colorScheme", "light"])
        let graphite: XCUIElement = app.buttons["theme-graphite"]
        XCTAssertTrue(graphite.waitForExistence(timeout: 15))
        sleep(1)
        XCTAssertTrue(wholly(graphite, in: app), "the chosen theme is in sight on open: \(graphite.frame)")
        XCTAssertTrue(graphite.isSelected)
        let forest: XCUIElement = app.buttons["theme-forest"]
        let system: XCUIElement = app.buttons["scheme-system"]
        XCTAssertEqual(forest.frame.minX, system.frame.minX, accuracy: 1, "the slider's first card stands on the gutter")
        let window: CGRect = app.windows.firstMatch.frame
        let contrast: XCUIElement = app.buttons["theme-contrast"]
        XCTAssertTrue(contrast.frame.minX < window.maxX && contrast.frame.maxX > window.maxX, "a card peeks past the right edge: \(contrast.frame)")
        XCTAssertGreaterThan(graphite.frame.height, 44 - pixelSlack)
        shoot(app, "appearance-slider-graphite")
        app.terminate()
    }

    func testAnUnknownThemeSelectsObsidianAndPreservesTheChosenScheme() {
        let app: XCUIApplication = launch("settings-appearance", defaults: ["-theme", "retired", "-colorScheme", "dark"])
        let selected: XCUIElement = app.buttons["theme-obsidian"]
        XCTAssertTrue(selected.waitForExistence(timeout: 15))
        XCTAssertTrue(selected.isSelected)
        XCTAssertTrue(app.buttons["scheme-dark"].isSelected)
        app.terminate()
    }

    /// A theme for dark of its own (item 3552): Appearance shows the light pick in its slider and the dark pick in
    /// the dark one, Same as light unringed beside it, and a chat draws the dark pick on a dark screen and the light
    /// pick on a light one. The picks come by launch argument, so nothing is kept.
    func testADarkThemeOfItsOwnDrawsOnADarkScreen() {
        let picks: [String] = ["-theme", "sepia", "-themeDark", "nord"]
        let app: XCUIApplication = launch("settings-appearance", defaults: picks + ["-colorScheme", "dark"])
        XCTAssertTrue(app.buttons["theme-sepia"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["theme-sepia"].isSelected, "the light pick in the light slider")
        XCTAssertTrue(app.buttons["theme-dark-nord"].isSelected, "the dark pick in the dark slider")
        XCTAssertFalse(app.buttons["theme-dark-same"].isSelected, "Same as light stands unringed")
        shoot(app, "appearance-theme-dark-nord")
        app.terminate()

        let dark: XCUIApplication = chat(picks + ["-colorScheme", "dark"])
        assertGround(dark, "nord-dark")
        shoot(dark, "chat-nord-dark-picked-for-dark")
        dark.terminate()
        let light: XCUIApplication = chat(picks + ["-colorScheme", "light"])
        assertGround(light, "sepia-light")
        shoot(light, "chat-sepia-light-picked-for-light")
        light.terminate()
    }

    /// The picker: a theme tapped in Settings › Appearance colours the page at once, Plain is chosen beside it (item
    /// 2283), and a chat opened after draws in both; the simulator is left on Graphite and the bubble.
    func testATapOnAThemeTakesAtOnceAndStaysForTheChats() {
        // Whatever fails below, tearDown leaves the simulator on Graphite and the bubble, which the other tests take as given.
        restoresTheChoices = true
        var app: XCUIApplication = launch("settings-appearance", defaults: ["-colorScheme", "light"])
        let sepia: XCUIElement = app.buttons["theme-sepia"]
        XCTAssertTrue(sepia.waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["theme-graphite"].isSelected || app.buttons["theme-graphite"].label == "Graphite")
        revealed(sepia, in: app)
        XCTAssertGreaterThanOrEqual(sepia.frame.height, 44 - pixelSlack, "a theme's card is a full tap target")
        sepia.tap()
        XCTAssertTrue(sepia.isSelected, "the tapped theme is the chosen one")
        sleep(1)
        shoot(app, "appearance-sepia-picked")
        // Beside a row under the sliders, which run to the edge.
        let bubble: XCUIElement = app.buttons["dot-messages-bubble"]
        draggedOnScreen(bubble, in: app)
        sleep(1)
        assertGround(app, "sepia-light", y: bubble.frame.midY)
        let plain: XCUIElement = app.buttons["dot-messages-plain"]
        draggedOnScreen(plain, in: app)
        XCTAssertTrue(plain.waitForExistence(timeout: 5))
        plain.tap()
        XCTAssertTrue(plain.isSelected)
        shoot(app, "appearance-plain-picked")
        app.terminate()

        app = chat(["-colorScheme", "light"])
        assertGround(app, "sepia-light")
        shoot(app, "chat-sepia-light-picked")
        app.terminate()

    }

    /// Settings › Appearance, Graphite and the bubble chosen by their rows, as the app keeps them.
    private func chooseGraphiteAndTheBubble() {
        let app: XCUIApplication = launch("settings-appearance", defaults: ["-colorScheme", "light"])
        let graphite: XCUIElement = app.buttons["theme-graphite"]
        XCTAssertTrue(graphite.waitForExistence(timeout: 15))
        revealed(graphite, in: app)
        graphite.tap()
        XCTAssertTrue(graphite.isSelected)
        let bubble: XCUIElement = app.buttons["dot-messages-bubble"]
        draggedOnScreen(bubble, in: app)
        bubble.tap()
        XCTAssertTrue(bubble.isSelected)
        app.terminate()
    }
}
