import XCTest

/// The global settings the phone gained so that every setting of the Mac's is on both (items 2205-2207), on the debug
/// build's Settings fixture: the sandbox goes on here and stands greyed once on (off is the Mac's), the extra checker
/// switches on and, after its confirmation, off again, and Dot.app's
/// own settings stand in Maintenance.
final class GlobalSettingsUITests: XCTestCase {
    private func launch(_ scene: String) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        return app
    }

    private func scrolledTo(_ element: XCUIElement, in app: XCUIApplication) -> XCUIElement {
        for _ in 0..<8 where !element.isHittable { app.swipeUp() }
        return element
    }

    func testASafetySwitchGoesOnHereAndThenStandsGreyed() {
        let app: XCUIApplication = launch("settings-rules")
        let sandbox: XCUIElement = app.switches["rules.sandbox"]
        XCTAssertTrue(sandbox.waitForExistence(timeout: 15))
        XCTAssertTrue(app.switches["rules.judge"].exists, "the extra checker stands beside it")
        _ = scrolledTo(sandbox, in: app)
        XCTAssertEqual(sandbox.value as? String, "0")
        XCTAssertTrue(sandbox.isEnabled, "off, it can be switched on from the phone")
        sandbox.tap()
        let on: NSPredicate = NSPredicate(format: "value == '1' AND isEnabled == false")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: on, object: sandbox)], timeout: 5), .completed)
    }

    func testTheExtraCheckerSwitchesOnAndOffHereWithAConfirmation() {
        let app: XCUIApplication = launch("settings-rules")
        let judge: XCUIElement = app.switches["rules.judge"]
        XCTAssertTrue(judge.waitForExistence(timeout: 15))
        _ = scrolledTo(judge, in: app)
        XCTAssertEqual(judge.value as? String, "0")
        judge.tap()
        let on: NSPredicate = NSPredicate(format: "value == '1' AND isEnabled == true")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: on, object: judge)], timeout: 5), .completed,
                       "on, it can still be switched off from the phone")
        judge.tap()
        let confirm: XCUIElement = app.buttons["Switch off"]
        XCTAssertTrue(confirm.waitForExistence(timeout: 5), "switching it off asks first")
        XCTAssertEqual(judge.value as? String, "1", "nothing is sent before the owner confirms")
        confirm.tap()
        let off: NSPredicate = NSPredicate(format: "value == '0' AND isEnabled == true")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: off, object: judge)], timeout: 5), .completed)
    }

    func testDotAppsOwnSettingsStandInMaintenance() {
        let app: XCUIApplication = launch("settings-maintenance")
        let login: XCUIElement = app.switches["desktopApp.login"]
        XCTAssertTrue(login.waitForExistence(timeout: 15))
        XCTAssertEqual(login.value as? String, "1")
        XCTAssertTrue(app.descendants(matching: .any)["desktopApp.language"].exists)
    }
}
