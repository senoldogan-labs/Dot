import XCTest

/// No dead control in Settings (the lead's order of 2026-11-25): every row of the Settings tab is tapped, and on each
/// native page every button, switch and menu of the page; a tap after which nothing on screen changed (no page, sheet,
/// dialog, menu or value) fails the test with the control's name. Runs on the fixture daemon (`settings-home`), with
/// developer mode on (item 3020), so that every page and control shows.
@MainActor
final class SettingsControlsUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUp() async throws {
        continueAfterFailure = true
        app = XCUIApplication()
        app.launchArguments = ["-developerMode", "YES", "-DotNextScene", "settings-home", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 15))
    }

    /// The labels of the buttons and switches of the page's scroll view that stand on screen, top to bottom, the page
    /// scrolled through once and back to its top. One snapshot of the tree per screenful (querying each element is slow).
    private func controls(skipping: Set<String>) -> [String] {
        var seen: [String] = []
        let window: CGRect = app.windows.firstMatch.frame
        for _ in 0..<8 {
            let before: Int = seen.count
            guard let tree = try? app.scrollViews.firstMatch.snapshot() else { break }
            var stack: [any XCUIElementSnapshot] = [tree]
            while let node = stack.popLast() {
                stack.append(contentsOf: node.children.reversed())
                guard node.elementType == .button || node.elementType == .switch, !node.label.isEmpty, node.isEnabled else { continue }
                guard window.contains(CGPoint(x: node.frame.midX, y: node.frame.midY)), node.frame.midY < window.maxY - 90 else { continue }
                if !seen.contains(node.label) && !skipping.contains(node.label) { seen.append(node.label) }
            }
            if seen.count == before { break }
            app.scrollViews.firstMatch.swipeUp()
        }
        for _ in 0..<8 { app.scrollViews.firstMatch.swipeDown() }
        return seen
    }

    private func element(_ label: String) -> XCUIElement {
        let found: XCUIElement = app.scrollViews.firstMatch.descendants(matching: .any).matching(NSPredicate(format: "label == %@", label)).firstMatch
        for _ in 0..<8 where !(found.exists && found.isHittable) { app.scrollViews.firstMatch.swipeUp() }
        return found
    }

    private var title: String { app.navigationBars.firstMatch.identifier }

    /// Taps `label` and says whether anything changed; then puts the screen back as it was (back, cancel, close).
    private func tapChanges(_ label: String, on page: String) -> Bool {
        let target: XCUIElement = element(label)
        guard target.exists else { return true }
        let before: String = app.debugDescription
        target.tap()
        sleep(1)
        let changed: Bool = app.debugDescription != before
        restore(to: page)
        return changed
    }

    /// Whether a menu is open over the page. iOS 26 draws a SwiftUI `Menu` as a collection view of its own named nothing,
    /// a popover narrower than the window (250 pt on a 402 pt phone), where a page drawn as a list fills the window's
    /// width: a menu left open covered the next row (a former page's "Reasoning" and "Fast mode", 2026-11-27).
    private var menuIsOpen: Bool {
        if app.menuItems.firstMatch.exists || app.collectionViews["menu"].exists { return true }
        let window: CGFloat = app.windows.firstMatch.frame.width
        return app.collectionViews.allElementsBoundByIndex.contains { $0.exists && $0.frame.width < window * 0.8 }
    }

    private func restore(to page: String) {
        for _ in 0..<3 {
            if app.sheets.firstMatch.exists || app.alerts.firstMatch.exists {
                let cancel: XCUIElement = app.buttons.matching(NSPredicate(format: "label IN %@", ["Cancel", "Close"])).firstMatch
                if cancel.exists { cancel.tap() } else { app.tap() }
            } else if app.navigationBars.buttons["Cancel"].exists {
                app.navigationBars.buttons["Cancel"].tap()
                if app.buttons["Discard"].waitForExistence(timeout: 1) { app.buttons["Discard"].tap() }
                // A sheet that is still closing swallows the next push.
                sleep(1)
            } else if title != "Settings", app.navigationBars.buttons["Close"].exists {
                // The settings sheet's own ✕ closes the sheet: only a sheet over it is closed here.
                app.navigationBars.buttons["Close"].tap()
            } else if menuIsOpen {
                app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.1)).tap()
            } else if title != page, app.navigationBars.buttons.firstMatch.exists {
                app.navigationBars.buttons.firstMatch.tap()
            } else {
                return
            }
            sleep(1)
        }
    }

    func testEveryRowOfSettingsOpensItsPage() {
        // Connect apps opens a sheet of its own over the settings (checked below), not a page of the stack.
        let rows: [String] = controls(skipping: ["Connect apps, Accounts, apps and permissions"])
        XCTAssertGreaterThan(rows.count, 14, "the rows of Settings: \(rows)")
        for row in rows {
            let target: XCUIElement = element(row)
            target.tap()
            sleep(1)
            XCTAssertNotEqual(title, "Settings", "the row \(row) opened nothing")
            restore(to: "Settings")
            XCTAssertEqual(title, "Settings", "back from \(row)")
        }
        element("Connect apps, Accounts, apps and permissions").tap()
        XCTAssertTrue(app.navigationBars["Connect apps"].waitForExistence(timeout: 5), "Connect apps opens its sheet")
        app.navigationBars["Connect apps"].buttons["Close"].tap()
    }

    func testProfileAndGeneralOpenDifferentPages() {
        let profile: XCUIElement = app.scrollViews.buttons["settings.profile"]
        XCTAssertTrue(profile.waitForExistence(timeout: 5))
        profile.tap()
        XCTAssertTrue(app.navigationBars["Profile"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.textFields["Dot's name"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.textFields["Your name"].exists)
        let mac: XCUIElement = app.scrollViews.descendants(matching: .any)
            .matching(NSPredicate(format: "label == %@", "Paired Mac, MacBook Air")).firstMatch
        XCTAssertTrue(mac.exists)
        XCTAssertEqual(app.scrollViews.textFields.count, 2, "only the two names are editable")
        restore(to: "Settings")

        element("General").tap()
        XCTAssertTrue(app.navigationBars["General"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Language"].exists)
        XCTAssertFalse(app.textFields["Dot's name"].exists)
        XCTAssertFalse(app.textFields["Your name"].exists)
    }

    func testOpeningThisMacLoadsThePaymentPasskeys() {
        for label in ["Devices"] {
            let row: XCUIElement = app.scrollViews.firstMatch.buttons.matching(NSPredicate(format: "label == %@ OR label BEGINSWITH %@", label, label + ",")).firstMatch
            for _ in 0..<6 where !row.isHittable { app.scrollViews.firstMatch.swipeUp() }
            XCTAssertTrue(row.waitForExistence(timeout: 5), label)
            row.tap()
        }
        XCTAssertTrue(app.navigationBars["This Mac"].waitForExistence(timeout: 5))
        let passkey: XCUIElement = app.scrollViews.firstMatch.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "The confirmed test passkey")).firstMatch
        for _ in 0..<6 where !passkey.exists { app.scrollViews.firstMatch.swipeUp() }
        XCTAssertTrue(passkey.waitForExistence(timeout: 5))
    }

    /// Every control of each native page.
    func testEveryControlOfTheNativePagesDoesSomething() {
        // Each row of the settings sheet (PLAN §27) and the title of its page; the pages Access holds through its rows
        // (item 2649), "Access" before the row's name; Devices is a row of its own (item 3033).
        let pages: [(String, String)] = [
            ("Devices", "Devices"), ("Notifications", "Notifications"), ("General", "General"), ("Appearance", "Appearance"), ("Chat", "Chat"),
            ("AI services", "AI services"), ("Scheduled tasks", "Scheduled tasks"), ("Access › How Dot asks", "Rules"),
            ("Access › Memory", "Memory"), ("Agents", "Agents"), ("Health and version", "Health and version"), ("Usage", "Usage"),
        ]
        var dead: [String] = []
        for (path, page) in pages {
            for label in path.components(separatedBy: " › ") {
                let row: XCUIElement = app.scrollViews.firstMatch.buttons.matching(NSPredicate(format: "label == %@ OR label BEGINSWITH %@", label, label + ",")).firstMatch
                for _ in 0..<8 where !(row.exists && row.isHittable) { app.scrollViews.firstMatch.swipeUp() }
                row.tap()
                sleep(1)
            }
            XCTAssertTrue(app.navigationBars[page].waitForExistence(timeout: 5), "page \(page)")
            sleep(2)
            // A field is typed into, not tapped; Copy of the address is a context menu. Developer mode (item 3020) stays
            // on: switched off, the later pages it lists would be gone; SettingsUITests checks that it switches.
            // Disconnect this iPhone asks in a confirmation dialog that ReachSettingsUITests opens and cancels; tapped
            // here, the walk's generic dismiss could confirm it and leave Settings for pairing.
            for control in controls(skipping: []) where !control.hasPrefix("Developer mode") && !control.hasPrefix("Disconnect this iPhone") && !tapChanges(control, on: page) {
                dead.append("\(page) › \(control)")
            }
            for item in app.navigationBars[page].buttons.allElementsBoundByIndex.dropFirst() where item.isHittable {
                let label: String = item.label
                let before: String = app.debugDescription
                item.tap()
                sleep(1)
                if app.debugDescription == before { dead.append("\(page) › toolbar \(label)") }
                restore(to: page)
            }
            restore(to: "Settings")
            XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 5), "back on Settings after \(page)")
            for _ in 0..<8 { app.scrollViews.firstMatch.swipeDown() }
        }
        XCTAssertEqual(dead, [], "controls that did nothing")
    }
}
