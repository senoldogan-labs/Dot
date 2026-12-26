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
        app.launchArguments.append("-DotFastUITests")
        app.launch()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 15))
    }

    /// The labels of the buttons and switches of the page's scroll view that stand on screen, top to bottom, the page
    /// scrolled through once and back to its top. One snapshot of the tree per screenful (querying each element is slow).
    private func controls(skipping: Set<String>) -> [String] {
        var seen: [String] = []
        var swipes: Int = 0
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
            swipes += 1
        }
        for _ in 0..<swipes { app.scrollViews.firstMatch.swipeDown() }
        return seen
    }

    /// Whether a tap on `element` reaches it. The floating bar lies over the page, and XCUITest calls a row under it
    /// hittable while a tap there picks one of the bar's roots (item 3887: "Channels" opened Tasks).
    private func takesTaps(_ element: XCUIElement) -> Bool {
        guard element.exists, element.isHittable else { return false }
        let bar: XCUIElement = app.descendants(matching: .any)["home.tabBar"].firstMatch
        return !bar.exists || element.frame.midY < bar.frame.minY
    }

    /// Scrolls the page up, at most eight times, until a tap on `element` reaches it.
    private func bringClear(_ element: XCUIElement) {
        let page: XCUIElement = app.scrollViews.firstMatch
        for _ in 0..<8 {
            if takesTaps(element) { return }
            // On screen but under the bar: a drag with no fling, which cannot throw it past the top. Further down: a swipe.
            if element.exists && element.frame.minY < app.windows.firstMatch.frame.maxY {
                page.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.7)).press(
                    forDuration: 0, thenDragTo: page.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.4)), withVelocity: .slow,
                    thenHoldForDuration: 0.1)
            } else {
                page.swipeUp()
            }
        }
    }

    private func element(_ label: String) -> XCUIElement {
        let found: XCUIElement = app.scrollViews.firstMatch.descendants(matching: .any).matching(NSPredicate(format: "label == %@", label)).firstMatch
        bringClear(found)
        return found
    }

    private var title: String { app.navigationBars.firstMatch.identifier }

    /// Taps the Settings row named `label` (a row's accessibility label is its name, then its line); false when no row of
    /// that name stands on this screen, however far it is scrolled.
    private func tap(row label: String) -> Bool {
        let row: XCUIElement = app.scrollViews.firstMatch.buttons.matching(NSPredicate(format: "label == %@ OR label BEGINSWITH %@", label, label + ",")).firstMatch
        bringClear(row)
        guard takesTaps(row) else { return false }
        let previous = title
        row.tap()
        _ = app.navigationBars[previous].waitForNonExistence(timeout: 1)
        return true
    }

    /// Opens the row named `label` and says the title of the page it opened. The row stands on Settings or, one page in, on
    /// Access (Devices stood there until item 3033): both are looked in, so a row that moves between them is still found,
    /// and the title is read from the page, not typed. Nil when no row of that name opens a page.
    private func open(_ label: String) -> String? {
        if tap(row: label), title != "Settings" { return title }
        restore(to: "Settings")
        for _ in 0..<8 { app.scrollViews.firstMatch.swipeDown() }
        guard tap(row: "Access") else { return nil }
        if tap(row: label), title != "Access" { return title }
        restore(to: "Settings")
        return nil
    }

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
                if cancel.exists { cancel.tap() } else { tapOutsideTheDialog() }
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

    /// Closes a dialog that has no Cancel of its own: iOS draws it as a bubble from the row it was asked on, closed by a
    /// tap anywhere else. The screen's middle can be inside the bubble ("Restart when idle?"), so the tap goes above it,
    /// or below it when it starts near the top.
    private func tapOutsideTheDialog() {
        let dialog: XCUIElement = app.sheets.firstMatch.exists ? app.sheets.firstMatch : app.alerts.firstMatch
        let window: CGRect = app.windows.firstMatch.frame
        let above: CGFloat = window.height * 0.1
        let y: CGFloat = dialog.frame.minY > above + 8 ? above : dialog.frame.maxY + 24
        app.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: window.midX, dy: y)).tap()
    }

    func testEveryRowOfSettingsOpensItsPage() {
        // Connect apps opens a sheet of its own over the settings, and the Mac's screen (item 4028) a full screen cover:
        // neither is a page of the stack. Stop everything (item 4131) is a button that asks. All three are checked below.
        let mac: String = "See and use the Mac"
        let rows: [String] = controls(skipping: ["Connect apps", mac, "Stop everything"])
        XCTAssertGreaterThan(rows.count, 14, "the rows of Settings: \(rows)")
        for row in rows {
            // The row itself: a section header is named General too, and a tap on it opened the row under it.
            let target: XCUIElement = app.scrollViews.firstMatch.buttons.matching(NSPredicate(format: "label == %@", row)).firstMatch
            bringClear(target)
            XCTAssertTrue(takesTaps(target), "the row \(row) cannot be brought clear of the bar")
            target.tap()
            _ = app.navigationBars["Settings"].waitForNonExistence(timeout: 1)
            XCTAssertNotEqual(title, "Settings", "the row \(row) opened nothing")
            restore(to: "Settings")
            XCTAssertEqual(title, "Settings", "back from \(row)")
        }
        // Back to the top: the row stands far above the last one.
        for _ in 0..<8 { app.scrollViews.firstMatch.swipeDown() }
        element("Connect apps").tap()
        XCTAssertTrue(app.navigationBars["Connect apps"].waitForExistence(timeout: 5), "Connect apps opens its sheet")
        app.navigationBars["Connect apps"].buttons["Close"].tap()
        XCTAssertTrue(app.navigationBars["Connect apps"].waitForNonExistence(timeout: 5))
        element(mac).tap()
        let close: XCUIElement = app.buttons["Close"].firstMatch
        XCTAssertTrue(close.waitForExistence(timeout: 10), "\(mac) opens the Mac's screen")
        close.tap()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 5), "Close gives Settings back")
        let stop: XCUIElement = app.buttons["stopEverything"]
        for _ in 0..<8 where !stop.isHittable { app.scrollViews.firstMatch.swipeUp() }
        stop.tap()
        XCTAssertTrue(app.staticTexts["Stop everything?"].waitForExistence(timeout: 5), "it asks before anything stops")
        restore(to: "Settings")
        XCTAssertTrue(app.staticTexts["Stop everything?"].waitForNonExistence(timeout: 5))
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

        // The row: a section's header is named General too.
        XCTAssertTrue(tap(row: "General"))
        XCTAssertTrue(app.navigationBars["General"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Language"].exists)
        XCTAssertFalse(app.textFields["Dot's name"].exists)
        XCTAssertFalse(app.textFields["Your name"].exists)
    }

    func testOpeningThisMacLoadsThePaymentPasskeys() {
        let page: String? = open("Devices")
        XCTAssertNotNil(page, "a row of Settings opens the page of this Mac")
        XCTAssertTrue(page?.hasPrefix("Devices") == true, "the Devices row opened \(page ?? "nothing"), not its own page")
        let passkey: XCUIElement = app.scrollViews.firstMatch.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "The confirmed test passkey")).firstMatch
        for _ in 0..<6 where !passkey.exists { app.scrollViews.firstMatch.swipeUp() }
        XCTAssertTrue(passkey.waitForExistence(timeout: 5))
    }

    /// Every control of each native page.
    func testEveryControlOfTheNativePagesDoesSomething() {
        // Each page the owner relies on, by the name of its row (PLAN §27): the walk finds the row wherever it stands (on
        // Settings or one page in, on Access, item 2649) and takes the page's title from the page, so a row that moves
        // or a page that is renamed does not break it, and a row nothing opens does. The page it opens must be the row's
        // own: titled as the row is named (or starting with its name), so a row wired to another page fails.
        let rows: [String] = [
            "Devices", "Notifications", "General", "Appearance", "Chat", "AI services", "Scheduled tasks", "How Dot asks", "Memory", "Agents",
            "Health and version", "Usage",
        ]
        // The one row whose page is titled for what it holds and not for how the row asks (Access, RulesPages.swift).
        let titled: [String: String] = ["How Dot asks": "Rules"]
        var dead: [String] = []
        for row in rows {
            guard let page = open(row) else {
                dead.append("\(row) › no row of Settings opens it")
                continue
            }
            let expected: String = titled[row] ?? row
            guard page.hasPrefix(expected) else {
                dead.append("\(row) › opened the page \(page), not \(expected)")
                restore(to: "Settings")
                continue
            }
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
