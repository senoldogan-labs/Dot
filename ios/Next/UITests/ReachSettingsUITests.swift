import XCTest

/// Channels, keeping the Mac awake and Web search on the phone (items 2208-2210), on the debug build's Settings fixture.
final class ReachSettingsUITests: XCTestCase {
    private func launch(_ scene: String) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        return app
    }

    func testChannelsShowIMessageReadOnlyAndSwitchTheProgress() {
        let app: XCUIApplication = launch("settings-channels")
        let channel: XCUIElement = app.descendants(matching: .any)["channels.imessage"]
        XCTAssertTrue(channel.waitForExistence(timeout: 15))
        XCTAssertTrue(channel.label.contains("On"), channel.label)
        XCTAssertTrue(app.staticTexts["+358401234567"].exists, "the paired number, read only")
        XCTAssertFalse(app.switches.matching(identifier: "channels.imessage").firstMatch.exists, "no switch for a way into Dot")
        let progress: XCUIElement = app.switches["channels.progress"]
        XCTAssertEqual(progress.value as? String, "1")
        progress.tap()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == '0'"), object: progress)], timeout: 5), .completed)
    }

    func testWebSearchMovesAnEngineAndTriesOne() {
        let app: XCUIApplication = launch("settings-web-search")
        let brave: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier == 'webSearch.engine' AND label BEGINSWITH %@", "Brave Search API")).firstMatch
        XCTAssertTrue(brave.waitForExistence(timeout: 15))
        brave.tap()
        let up: XCUIElement = app.buttons["Move up"]
        XCTAssertTrue(up.waitForExistence(timeout: 5))
        up.tap()
        let first: XCUIElement = app.buttons.matching(identifier: "webSearch.engine").element(boundBy: 0)
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "label BEGINSWITH 'Brave Search API'"), object: first)], timeout: 5), .completed)
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "identifier == 'webSearch.key' AND label CONTAINS %@", "8f2a")).firstMatch.exists, "a key shows its last characters only")
        let research: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier == 'webSearch.engine' AND label BEGINSWITH %@", "web-research")).firstMatch
        research.tap()
        app.buttons["Try a search"].tap()
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "web-research answered")).firstMatch.waitForExistence(timeout: 5))
    }

    func testDevicesShowsTheMacAndPhoneAccessAndConfirmsDisconnect() {
        let app: XCUIApplication = launch("settings-mac")
        XCTAssertTrue(app.navigationBars["Devices"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.descendants(matching: .any)["devices.macStatus"].exists)
        let count: XCUIElement = app.descendants(matching: .any).matching(
            NSPredicate(format: "identifier == 'devices.pairedCount' AND label CONTAINS %@", "1 added")
        ).firstMatch
        XCTAssertTrue(count.waitForExistence(timeout: 10), "the fixture's one paired phone is counted")
        let disconnect: XCUIElement = app.buttons["devices.disconnect"]
        for _ in 0..<4 where !disconnect.isHittable { app.swipeUp() }
        XCTAssertTrue(disconnect.isHittable)
        disconnect.tap()
        // iOS 26 draws the confirmation as a popover with the destructive button alone; a tap beside it cancels.
        // The fixture launches in English, so the question's words and the button's identifier are both checked.
        let ask: XCUIElement = app.sheets.matching(NSPredicate(format: "label BEGINSWITH %@", "Disconnect this iPhone?")).firstMatch
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        let confirm: XCUIElement = app.buttons["devices.disconnect.confirm"]
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        // The popover's dismiss region covers the screen; its foot is clear of the popover.
        app.otherElements["PopoverDismissRegion"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.9)).tap()
        XCTAssertTrue(confirm.waitForNonExistence(timeout: 5), "a tap beside the question cancels it")
        XCTAssertTrue(app.navigationBars["Devices"].exists)
        XCTAssertTrue(app.buttons["devices.disconnect"].exists, "cancelled, the iPhone is still paired")
    }

    func testTheMacIsKeptAwakeFromThePhone() {
        let app: XCUIApplication = launch("settings-mac")
        let awake: XCUIElement = app.switches["mac.keepAwake"]
        for _ in 0..<8 where !awake.exists || !awake.isHittable { app.swipeUp() }
        XCTAssertTrue(awake.waitForExistence(timeout: 15))
        XCTAssertEqual(awake.value as? String, "1")
        awake.tap()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == '0'"), object: awake)], timeout: 5), .completed)
    }

    func testDevicesShowsQuickDoctorFailuresRecheckAndUnreachableState() {
        let app: XCUIApplication = launch("settings-mac-doctor")
        XCTAssertTrue(app.navigationBars["Devices"].waitForExistence(timeout: 15))
        let failing: XCUIElement = app.descendants(matching: .any)["devices.doctor.row.main"].firstMatch
        XCTAssertTrue(failing.waitForExistence(timeout: 10))
        XCTAssertTrue(failing.label.contains("Main model key is missing."), failing.label)
        XCTAssertTrue(app.descendants(matching: .any)["devices.doctor.row.backups"].firstMatch.exists)
        XCTAssertFalse(app.descendants(matching: .any)["devices.doctor.row.Google Chrome"].firstMatch.exists)
        let checkedAt: XCUIElement = app.descendants(matching: .any)["devices.doctor.checkedAt"].firstMatch
        XCTAssertTrue(checkedAt.exists)
        XCTAssertTrue(checkedAt.label.hasPrefix("Checked at "), checkedAt.label)

        let recheck: XCUIElement = app.buttons["devices.doctor.recheck"]
        for _ in 0..<6 where !recheck.isHittable { app.swipeUp() }
        XCTAssertTrue(recheck.isHittable)
        recheck.tap()
        XCTAssertTrue(app.descendants(matching: .any)["devices.doctor.allPassed"].firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(failing.exists)
        app.terminate()

        let offline: XCUIApplication = launch("settings-offline")
        XCTAssertTrue(offline.descendants(matching: .any)["devices.doctor.unreachable"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertTrue(offline.buttons["devices.doctor.recheck"].exists)
    }
}
