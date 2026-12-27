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
        if allow.waitForExistence(timeout: 20) { allow.tap() }
        XCUIDevice.shared.press(.home)
        // iOS draws the card in the closed Island once the app has left the screen; a slow Mac takes a while.
        var seen: Set<Data> = []
        let end: Date = Date(timeIntervalSinceNow: 60)
        while seen.count < 4, Date() < end {
            let shot: XCUIScreenshot = XCUIScreen.main.screenshot()
            guard let face = face(in: shot), seen.insert(face).inserted else { continue }
            keep(shot, "closed-\(seen.count)")
        }
        XCTAssertGreaterThan(seen.count, 1, "Dot is not in the closed Island, or holds still there")
        phone.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.03)).press(forDuration: 1.2)
        for index in 0..<3 { keep(XCUIScreen.main.screenshot(), "open-\(index)") }
        XCUIDevice.shared.press(.home)
        // The gallery's notification comes a minute after its start.
        _ = phone.otherElements["NotificationShortLookView"].firstMatch.waitForExistence(timeout: 60)
        keep(XCUIScreen.main.screenshot(), "notice")
        phone.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.002)).press(
            forDuration: 0.1, thenDragTo: phone.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.8)))
        for index in 0..<3 { keep(XCUIScreen.main.screenshot(), "lock-\(index)") }
    }

    /// What stands left of the camera in the closed Island, as it is drawn; `nil` while the Island is not that wide yet, or
    /// is black there.
    private func face(in shot: XCUIScreenshot) -> Data? {
        guard let image = shot.image.cgImage else { return nil }
        let (width, height): (CGFloat, CGFloat) = (CGFloat(image.width), CGFloat(image.height))
        let part: CGRect = CGRect(x: width * 0.26, y: height * 0.024, width: width * 0.075, height: height * 0.024)
        let side: Int = 24
        var pixels: [UInt8] = [UInt8](repeating: 0, count: side * side)
        guard let cut = image.cropping(to: part),
            let context = CGContext(
                data: &pixels, width: side, height: side, bitsPerComponent: 8, bytesPerRow: side, space: CGColorSpaceCreateDeviceGray(),
                bitmapInfo: CGImageAlphaInfo.none.rawValue)
        else { return nil }
        context.draw(cut, in: CGRect(x: 0, y: 0, width: side, height: side))
        let (dark, light): (Int, Int) = (pixels.filter { $0 < 8 }.count, pixels.filter { $0 > 60 }.count)
        // Rounded, so that the wallpaper's or the coder's small change is no movement.
        return dark > 60 && light > 60 ? Data(pixels.map { $0 / 32 }) : nil
    }

    private func keep(_ shot: XCUIScreenshot, _ name: String) {
        let kept = XCTAttachment(screenshot: shot)
        (kept.name, kept.lifetime) = (name, .keepAlways)
        add(kept)
    }
}
