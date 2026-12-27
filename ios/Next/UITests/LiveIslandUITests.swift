import XCTest

/// The Live Activity where iOS draws it (item 4343): a real card, started from the gallery, over the home screen.
final class LiveIslandUITests: XCTestCase {
    @MainActor func testDotMovesInTheDynamicIsland() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "liveCard", "-DotNextLiveCard", "1", "-AppleLanguages", "(tr)", "-AppleLocale", "tr_TR"]
        app.launch()
        let phone = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        // The notification the gallery shows later asks for a permission first.
        let allow = phone.alerts.buttons.element(boundBy: 1)
        if allow.waitForExistence(timeout: 8) { allow.tap() }
        XCUIDevice.shared.press(.home)
        let island = phone.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.03))
        // iOS shows the card in the closed Island once the app has left the screen.
        _ = phone.wait(for: .runningForeground, timeout: 5)
        let still: Set<Data> = Set((0..<12).map { index in
            let shot: XCUIScreenshot = XCUIScreen.main.screenshot()
            if index < 3 { keep(shot, "closed-\(index)") }
            return top(of: shot)
        })
        XCTAssertGreaterThan(still.count, 1, "the mascot holds still in the closed Island")
        island.press(forDuration: 1.2)
        for index in 0..<3 { keep(XCUIScreen.main.screenshot(), "open-\(index)") }
        XCUIDevice.shared.press(.home)
        // The notification of the gallery comes 15 s after its start.
        let notice = phone.otherElements["NotificationShortLookView"].firstMatch
        _ = notice.waitForExistence(timeout: 20)
        keep(XCUIScreen.main.screenshot(), "notice")
        phone.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.002)).press(
            forDuration: 0.1, thenDragTo: phone.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.8)))
        for index in 0..<3 { keep(XCUIScreen.main.screenshot(), "lock-\(index)") }
    }

    /// The closed Island's own pixels, without the clock and the battery beside it.
    private func top(of shot: XCUIScreenshot) -> Data {
        guard let image = shot.image.cgImage else { return Data() }
        let (width, height): (CGFloat, CGFloat) = (CGFloat(image.width), CGFloat(image.height))
        let island: CGRect = CGRect(x: width * 0.24, y: height * 0.012, width: width * 0.14, height: height * 0.05)
        return image.cropping(to: island).flatMap { UIImage(cgImage: $0).pngData() } ?? Data()
    }

    private func keep(_ shot: XCUIScreenshot, _ name: String) {
        let kept = XCTAttachment(screenshot: shot)
        (kept.name, kept.lifetime) = (name, .keepAlways)
        add(kept)
    }
}
