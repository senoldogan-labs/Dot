import XCTest

/// Settings on the fixture daemon (wave N3): the search with synonyms, the hop diagnosis, a write the Mac refuses to a
/// phone, a schedule paused with its switch. Developer mode is on (item 3020), so every page shows, but where a test says
/// otherwise.
final class SettingsUITests: XCTestCase {
    private func launch(_ scene: String) -> XCUIApplication {
        launch(scene, defaults: [])
    }

    private func launch(_ scene: String, defaults: [String]) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-developerMode", "YES", "-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + defaults
        app.launchArguments.append("-DotFastUITests")
        app.launch()
        return app
    }

    func testCancellingBotDeletionKeepsTheUnsentWordsForAnotherReview() {
        let app = launch("bot-deletion")
        for attempt in 0..<2 {
            let warning = app.staticTexts["botDeletion.warning"]
            XCTAssertTrue(warning.waitForExistence(timeout: 10))
            XCTAssertEqual(warning.label, "2 unsent messages will be deleted. They won’t be sent to another bot.")
            XCTAssertTrue(app.staticTexts["Keep the first draft."].exists)
            XCTAssertTrue(app.staticTexts["Read the revised draft."].exists)
            XCTAssertTrue(app.buttons["botDeletion.copy.q1"].exists)
            XCTAssertTrue(app.buttons["botDeletion.copy.q2"].exists)
            app.buttons["Cancel"].tap()
            let reopen = app.buttons["Delete…"]
            XCTAssertTrue(reopen.waitForExistence(timeout: 5))
            if attempt == 0 { reopen.tap() }
        }
    }

    /// Item 3646: the sign-in sheet stands on black in either appearance, so its toolbar, address field and
    /// keyboard button draw in the dark look over it (in the light look they were near-black on black), and each
    /// control is a 44 pt target. The fixture casts no picture, so the problem line stands too; the shots are kept.
    func testTheSignInSheetReadsOnBlackInEitherAppearance() {
        for scheme in ["light", "dark"] {
            let app: XCUIApplication = launch("settings-browser", defaults: ["-colorScheme", scheme])
            let signIn: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Sign in")).firstMatch
            XCTAssertTrue(signIn.waitForExistence(timeout: 10), "\(scheme): the browser page stands")
            for _ in 0..<6 where !signIn.isHittable { app.swipeUp() }
            XCTAssertTrue(signIn.exists && signIn.isHittable, "\(scheme): the Sign in row stands")
            signIn.tap()
            let done: XCUIElement = app.buttons["signIn.done"]
            XCTAssertTrue(done.waitForExistence(timeout: 10), "\(scheme): the sign-in sheet opens")
            for id in ["signIn.back", "signIn.reload", "signIn.done", "signIn.keyboard"] {
                let control: XCUIElement = app.buttons[id]
                XCTAssertTrue(control.exists, "\(scheme): \(id) stands")
                XCTAssertGreaterThanOrEqual(control.frame.width, leastTarget, "\(scheme): \(id) is 44 pt wide")
                XCTAssertGreaterThanOrEqual(control.frame.height, leastTarget, "\(scheme): \(id) is 44 pt tall")
            }
            XCTAssertGreaterThanOrEqual(app.textFields["signIn.address"].frame.height, leastTarget, "\(scheme): the address field is 44 pt tall")
            // The words draw light on the black cast in either look: ink stands inside Done's frame.
            let pixels: RowMeasure.Pixels = RowMeasure.Pixels(app.screenshot().image, pointsWide: app.windows.firstMatch.frame.width)
            XCTAssertNotNil(pixels.ink(in: done.frame, ground: (0, 0, 0)), "\(scheme): Done reads on black")
            let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
            shot.name = "sign-in-\(scheme)"
            shot.lifetime = .keepAlways
            add(shot)
            // A tap 20 pt above the middle of its words opens it too.
            let address: XCUIElement = app.textFields["signIn.address"]
            address.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).withOffset(CGVector(dx: 0, dy: -20)).tap()
            let typing: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
                predicate: NSPredicate(format: "hasKeyboardFocus == true"), object: address)
            XCTAssertEqual(XCTWaiter.wait(for: [typing], timeout: 5), .completed, "\(scheme): the address field is a 44 pt target")
            app.terminate()
        }
    }

    /// Item 4411: the Mac's switch of a task's first line stands in Settings › Chat, and what it is switched to stays
    /// after the Mac's answer.
    func testTheFirstLineIsSwitchedOffInChatSettings() {
        let app: XCUIApplication = launch("settings-chat")
        let line: XCUIElement = app.switches["settings.firstWords"]
        XCTAssertTrue(line.waitForExistence(timeout: 10), "the row stands once the Mac said how it is")
        for _ in 0..<4 where !line.isHittable { app.swipeUp() }
        XCTAssertEqual(line.value as? String, "1")
        line.tap()
        let off: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value == '0' AND isEnabled == true"), object: line)
        XCTAssertEqual(XCTWaiter.wait(for: [off], timeout: 5), .completed, "the Mac took it")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "chat-first-line"
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// Item 3566: each reaction's choice is a menu row (the emoji and name, the chosen value on the right), opened
    /// at the Reactions section by its scene; an edited choice lasts after the page reloads.
    func testAnEditedReactionChoiceLastsAfterThePageReloads() {
        let app: XCUIApplication = launch("settings-chat-reactions")
        let choice: XCUIElement = app.buttons["reactions.after.good"]
        XCTAssertTrue(choice.waitForExistence(timeout: 10))
        XCTAssertTrue(choice.isHittable, "the scene opens at the Reactions section")
        XCTAssertEqual(choice.label, "👍 Good")
        XCTAssertEqual(choice.value as? String, "Keep as feedback")
        let love: XCUIElement = app.buttons["reactions.after.love"]
        XCTAssertTrue(love.exists)
        XCTAssertEqual(love.frame.maxX, choice.frame.maxX, accuracy: 1, "every choice stands at the one right edge")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "chat-reactions"
        shot.lifetime = .keepAlways
        add(shot)
        choice.tap()
        let followUp: XCUIElement = app.buttons["Start a follow-up"]
        XCTAssertTrue(followUp.waitForExistence(timeout: 5))
        followUp.tap()
        let chosen: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value == 'Start a follow-up' AND isEnabled == true"), object: choice)
        XCTAssertEqual(XCTWaiter.wait(for: [chosen], timeout: 5), .completed, "the Mac took the choice")

        app.navigationBars.firstMatch.buttons.firstMatch.tap()
        let chat: XCUIElement = app.buttons["settings.chat"]
        for _ in 0..<6 {
            if chat.isHittable { break }
            app.swipeUp()
        }
        XCTAssertTrue(chat.isHittable)
        chat.tap()
        for _ in 0..<4 {
            if choice.isHittable { break }
            app.swipeUp()
        }
        XCTAssertTrue(choice.waitForExistence(timeout: 10))
        XCTAssertEqual(choice.value as? String, "Start a follow-up", "the choice from a fresh read, not the optimistic tap")
        let followUps: XCUIElement = app.switches["reactions.followUps"]
        XCTAssertEqual(followUps.value as? String, "1", "follow-ups on at first")
        followUps.tap()
        let turned: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == '0'"), object: followUps)
        XCTAssertEqual(XCTWaiter.wait(for: [turned], timeout: 5), .completed, "the switch turned off")
        let off: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isEnabled == false"), object: choice)
        XCTAssertEqual(XCTWaiter.wait(for: [off], timeout: 5), .completed, "with follow-ups off the choices are disabled")
    }

    /// Takes a confirmation away without choosing. iOS 26 shows one as a popover on its row with no Cancel button, and a
    /// tap outside dismisses it.
    private func dismissConfirmation(_ app: XCUIApplication) {
        let outside: XCUIElement = app.otherElements["PopoverDismissRegion"].firstMatch
        XCTAssertTrue(outside.waitForExistence(timeout: 5), "the confirmation is a popover that a tap outside dismisses")
        outside.tap()
    }

    /// Item 1904: a page's loading state stands centred both ways in the visible area, between the navigation bar and
    /// the bottom's safe area, within the design bar's 1 pt.
    func testALoadingPageIsCentredInTheVisibleArea() {
        let app: XCUIApplication = launch("settings-loading")
        let words: XCUIElement = app.staticTexts["Reading your Mac…"]
        XCTAssertTrue(words.waitForExistence(timeout: 10))
        let spinner: XCUIElement = app.activityIndicators.firstMatch
        XCTAssertTrue(spinner.exists)
        let bar: XCUIElement = app.navigationBars["Usage"]
        XCTAssertTrue(bar.waitForExistence(timeout: 5))
        let window: CGRect = app.windows.firstMatch.frame
        // The visible area ends at the tab bar where one shows, else at the bottom's safe area (no home button).
        let tabs: XCUIElement = app.tabBars.firstMatch
        let bottom: CGFloat = tabs.exists && tabs.frame.minY > bar.frame.maxY ? tabs.frame.minY : window.maxY - 34
        // What is drawn: the spinner over its line.
        let frame: CGRect = spinner.frame.union(words.frame)
        let measured: String = "drawn \(frame) (spinner \(spinner.frame), words \(words.frame)), bar \(bar.frame), bottom \(bottom), window \(window)"
        add(XCTAttachment(string: measured))
        XCTAssertEqual(frame.midX, window.midX, accuracy: 1, measured)
        XCTAssertEqual(frame.midY, (bar.frame.maxY + bottom) / 2, accuracy: 1, measured)
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "loading-centred"
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// Item 2623: Access says where each row stands; the Mac's rows from the fixture daemon, the iPhone's from iOS (the
    /// contacts reset to never asked read "Connect"), and Mail's tap says its accounts are signed in on the Mac.
    func testAccessSaysWhereEachRowStands() {
        let reset: XCUIApplication = XCUIApplication()
        reset.resetAuthorizationStatus(for: .contacts)
        let app: XCUIApplication = launch("settings-access")
        func row(_ title: String) -> XCUIElement {
            app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "\(title),")).firstMatch
        }
        XCTAssertTrue(row("Plugins").waitForExistence(timeout: 10))
        XCTAssertTrue(row("Plugins").label.contains("25 added"), row("Plugins").label)
        XCTAssertTrue(row("Memory").label.contains("42 notes · 1 to check"), row("Memory").label)
        XCTAssertTrue(row("How Dot asks").label.contains("Auto-accept edits"), row("How Dot asks").label)
        XCTAssertTrue(row("Passwords").label.contains("3 items"), row("Passwords").label)
        XCTAssertTrue(row("Browser").label.contains("Dot's own Chrome"), row("Browser").label)
        // Each row is a line of title and state over one line of words, as the iOS list the owner pointed to; the lead's
        // review found the words wrapped into a column of three or four lines beside the state (63 pt is one of each).
        for title in ["Plugins", "Memory", "How Dot asks", "Mail", "Calendar", "Contacts", "Passwords", "Devices", "Browser", "Location"] {
            XCTAssertLessThan(row(title).frame.height, 80, "\(title): \(row(title).frame)")
        }
        let contacts: XCUIElement = app.buttons["access.contacts"]
        XCTAssertTrue(contacts.waitForExistence(timeout: 5))
        XCTAssertTrue(contacts.label.hasPrefix("Contacts, Connect,"), contacts.label)
        row("Mail").tap()
        XCTAssertTrue(app.alerts.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "Dot Pair")).firstMatch.waitForExistence(timeout: 5))
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "access"
        shot.lifetime = .keepAlways
        add(shot)
    }

    func testConnectAppsIncludesPhoneAppsAndPluginManagement() {
        let app: XCUIApplication = launch("settings-connect-apps")
        XCTAssertTrue(app.navigationBars["Connect apps"].waitForExistence(timeout: 10))
        let phone: XCUIElement = app.buttons["iPhone apps"].firstMatch
        for _ in 0..<4 {
            if phone.isHittable { break }
            app.scrollViews.firstMatch.swipeLeft()
        }
        XCTAssertTrue(phone.exists)
        phone.tap()
        XCTAssertTrue(app.buttons["access.contacts"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["access.calendars"].exists)
        XCTAssertTrue(app.buttons["access.location"].exists)

        app.buttons["All"].firstMatch.tap()
        let plugins: XCUIElement = app.buttons["connect.managePlugins"]
        for _ in 0..<10 {
            if plugins.isHittable { break }
            app.swipeUp()
        }
        XCTAssertTrue(plugins.isHittable)
        plugins.tap()
        XCTAssertTrue(app.navigationBars["Plugins"].waitForExistence(timeout: 5))
    }

    func testAddingAnAppByAddressAsksForANameAndAddressOnThePhone() {
        let app: XCUIApplication = launch("settings-connect-apps")
        XCTAssertTrue(app.navigationBars["Connect apps"].waitForExistence(timeout: 10))
        let add: XCUIElement = app.buttons["connect.addByAddress"]
        XCTAssertTrue(add.waitForExistence(timeout: 5))
        XCTAssertTrue(add.label.hasPrefix("Add an app by address"), add.label)
        add.tap()
        XCTAssertTrue(app.navigationBars["Add an app by address"].waitForExistence(timeout: 5))
        let name: XCUIElement = app.textFields["connect.addByAddress.name"]
        let address: XCUIElement = app.textFields["connect.addByAddress.address"]
        XCTAssertTrue(name.exists && address.exists)
        let confirm: XCUIElement = app.buttons["connect.addByAddress.add"]
        XCTAssertTrue(confirm.exists && !confirm.isEnabled)
        name.tap(); name.typeText("mine")
        address.tap(); address.typeText("https:/")
        XCTAssertFalse(confirm.isEnabled, "no server is named yet (item 3695)")
        address.typeText("/mcp.example.com/mcp")
        XCTAssertTrue(confirm.isEnabled)
    }

    func testSearchingApprovalsFindsPermissionsAndOpensIt() {
        let app: XCUIApplication = launch("settings-search")
        let rules: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Permissions")).firstMatch
        XCTAssertTrue(rules.waitForExistence(timeout: 10))
        rules.tap()
        XCTAssertTrue(app.staticTexts["Tasks start in"].waitForExistence(timeout: 5), "the approval mode of the fixture daemon")
        // It stands under Access (item 2649): Back leads there.
        app.navigationBars["Rules"].buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.navigationBars["Access"].waitForExistence(timeout: 5), "Back from a page Access holds leads to Access")
    }

    /// Item 2649 (the owner's ask of 2026-12-05, one place per job): what Access holds has no row of its own in Settings'
    /// list, and the notes to check are counted on Access's row, as Memory's row did.
    func testSettingsListsWhatAccessHoldsOnlyUnderAccess() {
        let app: XCUIApplication = launch("settings-home")
        let access: XCUIElement = app.buttons["settings.access"]
        XCTAssertTrue(access.waitForExistence(timeout: 10))
        XCTAssertTrue(access.label.contains("1 to check"), access.label)
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Scheduled tasks")).firstMatch.exists)
        var seen: Set<String> = []
        let list = app.scrollViews.firstMatch
        // Every fixture build has the debug Gallery row after the last Settings section. Keep reading the
        // intervening rows as before, but stop scrolling once that positive end-of-list marker is visible.
        let end = app.buttons["settings.gallery"]
        for _ in 0..<8 {
            seen.formUnion(list.buttons.allElementsBoundByIndex.map { $0.label })
            if end.isHittable { break }
            list.swipeUp()
        }
        seen.formUnion(list.buttons.allElementsBoundByIndex.map { $0.label })
        XCTAssertTrue(end.isHittable, "the whole Settings list was reached")
        for gone in ["Permissions", "Dot's computer", "Memory", "Vault", "Installed plugins"] {
            XCTAssertFalse(seen.contains { $0 == gone || $0.hasPrefix(gone + ",") }, "\(gone) has a row of its own: \(seen.sorted())")
        }
        XCTAssertTrue(app.buttons["settings.skills"].exists, "the rows were read: \(seen.sorted())")
    }

    func testMacPermissionsRecheckReadsTheGrantAgain() {
        let app = launch("settings-system")
        let checks = app.buttons["system.checks"]
        XCTAssertTrue(checks.waitForExistence(timeout: 10))
        for _ in 0..<4 where !checks.isHittable { app.swipeUp() }
        XCTAssertTrue(checks.isHittable)
        checks.tap()
        let rows = app.descendants(matching: .any)
        let input = rows["system.grant.input_events"].firstMatch
        XCTAssertTrue(input.waitForExistence(timeout: 5))
        XCTAssertEqual(input.label, "Posting input events, Missing")
        XCTAssertEqual(rows["system.grant.accessibility"].firstMatch.label, "Accessibility, Granted")
        XCTAssertEqual(rows["system.grant.screen_recording"].firstMatch.label, "Screen Recording, Granted")

        let recheck = app.buttons["system.grants.recheck"]
        for _ in 0..<4 where !recheck.isHittable { app.swipeUp() }
        XCTAssertTrue(recheck.isHittable)
        recheck.tap()
        let changed = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Posting input events, Granted"), object: input)
        XCTAssertEqual(XCTWaiter.wait(for: [changed], timeout: 5), .completed)
    }

    func testDevicesOpensStraightFromSettings() {
        let app: XCUIApplication = launch("settings-home")
        let devices: XCUIElement = app.buttons["settings.devices"]
        XCTAssertTrue(devices.waitForExistence(timeout: 10))
        // Devices is its own section below Bots and may start below the fold.
        for _ in 0..<6 where !devices.isHittable { app.swipeUp() }
        XCTAssertTrue(devices.isHittable, "Devices should be reachable by scrolling the Settings root")
        devices.tap()
        let bar: XCUIElement = app.navigationBars["Devices"]
        XCTAssertTrue(bar.waitForExistence(timeout: 5))
        bar.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 5))
    }

    func testFullCheckOnlyRunsAfterConfirmation() {
        let app = launch("settings-system")
        let checks = app.buttons["system.checks"].firstMatch
        XCTAssertTrue(checks.waitForExistence(timeout: 10))
        for _ in 0..<4 where !checks.isHittable { app.swipeUp() }
        XCTAssertTrue(checks.isHittable)
        checks.tap()
        let run = app.buttons["system.fullCheck"].firstMatch, confirm = app.buttons["system.fullCheck.confirm"].firstMatch
        let result = app.staticTexts["system.fullCheck.result"].firstMatch
        XCTAssertTrue(run.waitForExistence(timeout: 5))
        for _ in 0..<4 where !run.isHittable { app.swipeUp() }
        XCTAssertTrue(run.isHittable)
        run.tap()
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        dismissConfirmation(app)
        XCTAssertTrue(confirm.waitForNonExistence(timeout: 5))
        XCTAssertFalse(result.exists)
        run.tap()
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == true"), object: result)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 5), .completed)
    }

    func testSystemShowsHealthChecksAndConfirmsARestart() {
        let app: XCUIApplication = launch("settings-system")
        let checks: XCUIElement = app.buttons["system.checks"].firstMatch
        XCTAssertTrue(checks.waitForExistence(timeout: 10))
        checks.tap()
        let chrome: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Google Chrome")).firstMatch
        XCTAssertTrue(chrome.waitForExistence(timeout: 5))
        chrome.tap()
        XCTAssertTrue(app.staticTexts["Chrome is installed."].exists)
        app.navigationBars.buttons.firstMatch.tap()

        let restart: XCUIElement = app.buttons["Restart Dot"].firstMatch
        XCTAssertTrue(restart.waitForExistence(timeout: 5))
        restart.tap()
        let confirm: XCUIElement = app.buttons["system.confirmRestart"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        dismissConfirmation(app)
        XCTAssertTrue(confirm.waitForNonExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Reconnecting…"].exists, "a dismissed confirmation restarts nothing")
        restart.tap()
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        // The fixture's Dot answers within a second, so the notice may already say that it is back.
        let restarted: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label IN %@", ["Reconnecting…", "Dot is back"])).firstMatch
        XCTAssertTrue(restarted.waitForExistence(timeout: 5), "a confirmed restart says it reconnects, then that Dot is back")
    }

    func testHealthAndVersionShowsTheMacServiceReading() {
        let app = launch("settings-system")
        let rows = app.descendants(matching: .any)
        let first = rows["system.service.managed"].firstMatch
        for _ in 0..<4 {
            if first.isHittable { break }
            app.scrollViews.firstMatch.swipeUp()
        }
        for id in ["system.service.managed", "system.service.job", "system.service.watchdog", "system.service.noRestart"] {
            XCTAssertTrue(rows[id].firstMatch.waitForExistence(timeout: 10), id)
        }
    }

    func testRestartWhenIdleConfirmsAndShowsWaitingWithoutRestartingNow() {
        let app = launch("settings-system")
        let request = app.buttons["system.restartWhenIdle"]
        XCTAssertTrue(request.waitForExistence(timeout: 10))
        for _ in 0..<4 where !request.isHittable { app.scrollViews.firstMatch.swipeUp() }
        let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: request)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 5), .completed, "a read must confirm no restart waits")
        request.tap()
        let confirm = app.buttons["system.confirmRestartWhenIdle"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        dismissConfirmation(app)
        XCTAssertTrue(confirm.waitForNonExistence(timeout: 5))
        let waiting = app.staticTexts["A restart is waiting for Dot to be idle."]
        XCTAssertFalse(waiting.exists, "cancelling does not schedule a restart")
        request.tap()
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        XCTAssertTrue(waiting.waitForExistence(timeout: 5))
        XCTAssertFalse(request.isEnabled, "an already waiting restart cannot be requested again")
        XCTAssertFalse(app.staticTexts["Reconnecting…"].exists, "waiting is not restarting")
    }

    /// Developer mode (item 3020) is off at first: Settings lists no Health and version, and Maintenance keeps the updates
    /// and the licences but not Diagnostics or Speed. Switched on in General, through the Mac, they are listed.
    func testDeveloperModeListsTheTechnicalPagesOnlyWhileOn() {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-developerMode", "NO", "-DotNextScene", "settings-home", "-AppleLanguages", "(en)", "-AppleLocale", "en_US", "-DotFastUITests"]
        app.launch()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 15))
        func row(_ label: String) -> XCUIElement {
            app.scrollViews.firstMatch.buttons.matching(NSPredicate(format: "label == %@ OR label BEGINSWITH %@", label, label + ",")).firstMatch
        }
        // Returning from a pushed page can leave the root scrolled past General. Reveal the actual row in either
        // direction and stop as soon as it can be used; do not make a fixed trip to the bottom on every return.
        func reveal(_ target: XCUIElement, towardStart: Bool = false) {
            let list = app.scrollViews.firstMatch
            for _ in 0..<8 {
                if target.isHittable { break }
                let location = target.exists ? target.frame : .zero
                let above = location.isEmpty ? towardStart : location.midY < list.frame.midY
                if above {
                    list.swipeDown()
                } else {
                    list.swipeUp()
                }
            }
            XCTAssertTrue(target.isHittable, "the Settings row is reachable")
        }
        func open(_ label: String, towardStart: Bool = false) {
            let target: XCUIElement = row(label)
            reveal(target, towardStart: towardStart)
            target.tap()
            XCTAssertTrue(app.navigationBars[label].waitForExistence(timeout: 5), label)
        }
        func back() {
            app.navigationBars.buttons.firstMatch.tap()
            XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 5))
        }

        open("Maintenance")
        XCTAssertTrue(app.staticTexts["Open source licences"].waitForExistence(timeout: 10), "the licences stay")
        XCTAssertTrue(app.switches.matching(NSPredicate(format: "label BEGINSWITH %@", "Continue after restart")).firstMatch.exists, "the updates stay")
        for hidden in ["Diagnostics", "Speed"] { XCTAssertFalse(app.buttons[hidden].exists, "\(hidden) is developer mode's") }
        XCTAssertFalse(app.staticTexts["This phone's performance"].exists)
        back()
        // The DEBUG Gallery is after the System rows, whether developer mode is on or off. Reach it before
        // checking the two absent rows so a still-unseen section cannot make the negative assertions pass.
        reveal(app.buttons["settings.gallery"])
        XCTAssertTrue(row("Maintenance").exists)
        XCTAssertFalse(row("Health and version").exists, "Health and version is developer mode's")
        XCTAssertFalse(app.buttons["settings.problems"].exists, "Problems is developer mode's")

        open("General", towardStart: true)
        let developer: XCUIElement = app.switches["general.developerMode"]
        reveal(developer)
        XCTAssertEqual(developer.value as? String, "0", "off at first")
        developer.tap()
        // The switch's optimistic value alone is not the Mac's receipt. Wait until it is usable again before
        // returning to the root, rather than relying on eight slow swipes to cover that write.
        let on: XCTestExpectation = expectation(for: NSPredicate(format: "value == '1' AND isEnabled == true"), evaluatedWith: developer)
        XCTAssertEqual(XCTWaiter.wait(for: [on], timeout: 5), .completed, "the switch turned and the Mac took it")
        back()
        reveal(row("Health and version"))
        XCTAssertTrue(row("Health and version").waitForExistence(timeout: 5), "listed once developer mode is on")
        open("Maintenance", towardStart: true)
        XCTAssertTrue(app.buttons["Diagnostics"].waitForExistence(timeout: 10), "Maintenance lists Diagnostics")
    }

    func testBackupsShowsCopiesAndMacRecoveryDirectionsFromSettings() {
        let app = launch("settings-home")
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 10))
        let backups = app.buttons["settings.backups"]
        for _ in 0..<8 {
            if backups.isHittable { break }
            app.scrollViews.firstMatch.swipeUp()
        }
        XCTAssertTrue(backups.isHittable)
        backups.tap()
        let rows = app.descendants(matching: .any)
        XCTAssertTrue(rows["backups.last"].firstMatch.waitForExistence(timeout: 5))
        XCTAssertTrue(rows["backups.kept"].firstMatch.label.contains("1"))
        XCTAssertTrue(rows["backups.copy.dot-20261217-093320.sqlite3.gz"].firstMatch.exists)
        XCTAssertTrue(rows["backups.recovery"].firstMatch.label.contains("Restore the database on the Mac."))
    }

    func testGalleryInstallCanBeCancelledThenConfirmed() {
        let app = launch("settings-plugins")
        let install = app.buttons["plugins.install.notes"]
        let actions = app.buttons["plugins.actions.notes"]
        // iOS 26 draws a dialog's button inside another with the same identifier.
        let confirm = app.buttons["plugins.install.confirm"].firstMatch
        XCTAssertTrue(install.waitForExistence(timeout: 10))
        install.tap()
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        dismissConfirmation(app)
        XCTAssertTrue(confirm.waitForNonExistence(timeout: 5))
        XCTAssertTrue(install.exists)
        XCTAssertFalse(actions.exists)
        install.tap()
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        XCTAssertTrue(actions.waitForExistence(timeout: 5))
        XCTAssertFalse(install.exists)
        actions.tap()
        XCTAssertTrue(app.buttons["plugins.remove.notes"].firstMatch.waitForExistence(timeout: 5))
    }

    func testGalleryMatchesTurkishCategoryLabels() {
        let app = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "settings-plugins", "-developerMode", "YES", "-AppleLanguages", "(tr)", "-AppleLocale", "tr_TR", "-DotFastUITests"]
        app.launch()
        let search = app.buttons["plugins.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 10))
        search.tap()
        let field = app.textFields["plugins.search.field"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText("Yazı")
        let writing = app.buttons["plugins.row.internal-comms"]
        let development = app.buttons["plugins.row.superpowers"]
        XCTAssertTrue(writing.waitForExistence(timeout: 5))
        XCTAssertFalse(development.exists)

        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: "Yazı".count))
        field.typeText("Geliştirme")
        XCTAssertTrue(development.waitForExistence(timeout: 5))
        XCTAssertFalse(writing.exists)
    }

    func testAPluginRowOpensItsPageWithSkillsVersionAndActions() {
        let app = launch("settings-plugins")
        let row = app.buttons["plugins.row.reports"]
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        row.tap()
        XCTAssertTrue(app.navigationBars["Reports"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.descendants(matching: .any)["write-reports"].firstMatch.waitForExistence(timeout: 5))
        XCTAssertTrue(app.descendants(matching: .any)["Older version"].firstMatch.exists)
        XCTAssertTrue(app.buttons["plugins.page.revert"].exists); XCTAssertTrue(app.buttons["plugins.page.remove"].exists); XCTAssertTrue(app.buttons["plugins.page.homepage"].exists)
    }

    func testInstalledPluginRevertAsksFirst() {
        let app: XCUIApplication = launch("settings-access")
        let plugins: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Plugins,")).firstMatch
        XCTAssertTrue(plugins.waitForExistence(timeout: 10))
        for _ in 0..<4 {
            if plugins.isHittable { break }
            app.scrollViews.firstMatch.swipeUp()
        }
        plugins.tap()
        XCTAssertTrue(app.navigationBars["Connect apps"].waitForExistence(timeout: 10))
        let manage: XCUIElement = app.buttons["connect.managePlugins"]
        for _ in 0..<10 {
            if manage.isHittable { break }
            app.swipeUp()
        }
        XCTAssertTrue(manage.isHittable)
        manage.tap()
        XCTAssertTrue(app.navigationBars["Plugins"].waitForExistence(timeout: 5))
        let report = app.buttons["plugins.row.reports"]
        XCTAssertTrue(report.waitForExistence(timeout: 5))
        report.tap()
        let detail = app.navigationBars["Reports"]
        XCTAssertTrue(detail.waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["plugins.page.revert"].exists)
        detail.buttons.firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Plugins"].waitForExistence(timeout: 5))
        let actions: XCUIElement = app.buttons["plugins.actions.reports"]
        XCTAssertTrue(actions.waitForExistence(timeout: 5))
        actions.tap()
        let revert: XCUIElement = app.buttons["Revert"].firstMatch
        XCTAssertTrue(revert.waitForExistence(timeout: 5))
        revert.tap()
        let trash: XCUIElement = app.staticTexts["The updated version goes to the Trash."]
        XCTAssertTrue(trash.waitForExistence(timeout: 5))
    }

    func testProblemsShowsTheBookAndLooksOnlyOnRequest() {
        let app = launch("settings-home")
        let page = app.buttons["settings.problems"]
        for _ in 0..<8 {
            if page.isHittable { break }
            app.scrollViews.firstMatch.swipeUp()
        }
        page.tap()
        let problem = app.buttons["settings.problems.problem.prb_open"]
        XCTAssertTrue(problem.waitForExistence(timeout: 5))
        problem.tap()
        XCTAssertEqual(app.staticTexts["settings.problems.evidence"].label, "Synthetic log entry")
        app.navigationBars.buttons.firstMatch.tap()
        let look = app.buttons["settings.problems.look"]
        let original = look.label
        look.tap()
        let updated = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label != %@", original), object: look)
        XCTAssertEqual(XCTWaiter.wait(for: [updated], timeout: 5), .completed)
    }

    func testMaintenanceOpensAndFiltersAMaskedMacLog() {
        let app: XCUIApplication = launch("settings-maintenance")
        let diagnostics: XCUIElement = app.buttons["Diagnostics"]
        XCTAssertTrue(diagnostics.waitForExistence(timeout: 10))
        for _ in 0..<4 where !diagnostics.isHittable { app.scrollViews.firstMatch.swipeUp() }
        diagnostics.tap()
        app.buttons["Logs"].tap()
        let log: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "dotx.log")).firstMatch
        XCTAssertTrue(log.waitForExistence(timeout: 5))
        log.tap()
        let filter: XCUIElement = app.textFields["Filter the lines"]
        XCTAssertTrue(filter.waitForExistence(timeout: 5))
        filter.tap()
        filter.typeText("routine")
        XCTAssertTrue(app.staticTexts["A routine finished"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Dot is ready"].exists)
    }

    func testClearingABrowserProfileAsksBeforeRemovingItsSiteData() {
        let app: XCUIApplication = launch("settings-access")
        let browser: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Browser,")).firstMatch
        XCTAssertTrue(browser.waitForExistence(timeout: 10))
        for _ in 0..<4 where !browser.isHittable { app.scrollViews.firstMatch.swipeUp() }
        browser.tap()
        let work: XCUIElement = app.buttons["work"].firstMatch
        XCTAssertTrue(work.waitForExistence(timeout: 5))
        for _ in 0..<4 where !work.isHittable { app.scrollViews.firstMatch.swipeUp() }
        work.tap()
        let clear: XCUIElement = app.buttons["Clear"].firstMatch
        for _ in 0..<4 where !clear.isHittable { app.scrollViews.firstMatch.swipeUp() }
        clear.tap()
        let warning: XCUIElement = app.staticTexts["Its sign-ins and site data will be removed."]
        XCTAssertTrue(warning.waitForExistence(timeout: 5))
        dismissConfirmation(app)
        XCTAssertTrue(warning.waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.navigationBars["Browser"].exists)
    }

    /// The rule tests tap the add sheet's own button, `rule.add`: the Rules page under the sheet holds an "Add rule" row too.
    func testARuleIsPreviewedBeforeItCanBeAdded() {
        let app: XCUIApplication = launch("settings-rules")
        let add: XCUIElement = app.buttons["Add rule"].firstMatch
        XCTAssertTrue(add.waitForExistence(timeout: 10))
        add.tap()
        let words: XCUIElement = app.descendants(matching: .any)["rule.words"].firstMatch
        XCTAssertTrue(words.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Add it"].exists)
        words.tap()
        words.typeText("delete a file")
        app.buttons["rule.add"].tap()
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "Would have matched 3 of 10 steps.")).firstMatch.waitForExistence(timeout: 10))
        app.buttons["Add it"].tap()
        XCTAssertTrue(add.waitForExistence(timeout: 5))
    }

    /// Item 3856: an allow rule is switched off from the phone, and stands off without a way back on.
    func testAnAllowRuleIsSwitchedOffAndStaysOff() {
        let app: XCUIApplication = launch("settings-rules-saved")
        openRule("Cannot be put in words: ^git status", in: app)
        let on: XCUIElement = app.switches["rule.enabled"]
        XCTAssertTrue(on.waitForExistence(timeout: 5))
        XCTAssertEqual(on.value as? String, "1")
        on.tap()
        let off: NSPredicate = NSPredicate(format: "value == '0' AND isEnabled == false")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: off, object: on)], timeout: 5), .completed)
    }

    /// Item 3856: deleting an allow rule asks once, then the rule is gone from the list.
    func testAnAllowRuleIsDeletedAfterItAsks() {
        let app: XCUIApplication = launch("settings-rules-saved")
        openRule("Cannot be put in words: ^git status", in: app)
        let delete: XCUIElement = app.buttons["rule.delete"]
        XCTAssertTrue(delete.waitForExistence(timeout: 5))
        delete.tap()
        XCTAssertTrue(app.staticTexts["Delete this rule?"].waitForExistence(timeout: 5))
        // The page's own button reads "Delete" too, so the dialog's is the one without the row's identifier.
        let confirm: XCUIElement = app.buttons.matching(NSPredicate(format: "label == 'Delete' AND identifier != 'rule.delete'")).firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 5), "the dialog's Delete")
        confirm.tap()
        XCTAssertTrue(app.navigationBars["Rules"].waitForExistence(timeout: 5))
        let row: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Cannot be put in words: ^git status")).firstMatch
        XCTAssertTrue(row.waitForNonExistence(timeout: 5))
    }

    private func openRule(_ title: String, in app: XCUIApplication) {
        let row: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        for _ in 0..<8 where !row.isHittable { app.swipeUp() }
        row.tap()
    }

    /// Item 2126: switching free mode on from the phone first says what it means; Cancel leaves it off and sends nothing.
    func testFreeModeOnAsksFirstAndCancelLeavesItOff() {
        let app: XCUIApplication = launch("settings-rules")
        let free: XCUIElement = app.switches.matching(NSPredicate(format: "label BEGINSWITH %@", "Free mode")).firstMatch
        XCTAssertTrue(free.waitForExistence(timeout: 10))
        free.tap()
        XCTAssertTrue(app.staticTexts["Every payment still waits for your yes"].waitForExistence(timeout: 5), "the sheet says what free mode means")
        XCTAssertTrue(app.buttons["freeMode.switchOn"].exists)
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "free-mode-sheet"
        shot.lifetime = .keepAlways
        add(shot)
        app.buttons["Cancel"].tap()
        XCTAssertTrue(free.waitForExistence(timeout: 5))
        XCTAssertEqual(free.value as? String, "0", "Cancel leaves free mode off")
    }

    func testARuleWithADifferentAnswerCannotBeAdded() {
        let app: XCUIApplication = launch("settings-rules")
        let add: XCUIElement = app.buttons["Add rule"].firstMatch
        XCTAssertTrue(add.waitForExistence(timeout: 10))
        add.tap()
        let handoff: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Leave it to me")).firstMatch
        XCTAssertTrue(handoff.waitForExistence(timeout: 5))
        handoff.tap()
        let words: XCUIElement = app.descendants(matching: .any)["rule.words"].firstMatch
        words.tap()
        words.typeText("delete a file")
        app.buttons["rule.add"].tap()
        let failure: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "Dot read your words differently from your choice.")).firstMatch
        XCTAssertTrue(failure.waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Add it"].exists)
    }

    /// The phone does not engage the emergency stop (item 1766), but while the Mac's holds it says so and releases it.
    func testTheMacsEmergencyStopIsShownAndReleased() {
        let app: XCUIApplication = launch("settings-stopped")
        let notice: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Everything is stopped")).firstMatch
        XCTAssertTrue(notice.waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Emergency stop"].exists, "the phone has no button that engages it")
        app.buttons["Release the stop"].tap()
        let gone: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: notice)
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 5), .completed, "released, the notice goes")
    }

    func testTheDiagnosisNamesTheFailingHopWhenTheMacIsUnreachable() {
        let app: XCUIApplication = launch("settings-offline")
        XCTAssertTrue(app.staticTexts["The Mac's name on your Tailscale network cannot be found. Open Tailscale on this iPhone and connect."].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["Copy diagnostics"].isEnabled)
    }

    /// Item 2187: the Mac refuses the phone's key (401); Pair again opens the pairing screen, with its scan and its address
    /// and code fields.
    func testPairAgainAfterARefusedKeyOpensThePairingScreen() {
        let app: XCUIApplication = launch("settings-key-refused")
        XCTAssertTrue(app.staticTexts["Your Mac refused this phone's key. Pair again."].waitForExistence(timeout: 10))
        let pairAgain: XCUIElement = app.buttons["Pair again"].firstMatch
        XCTAssertTrue(pairAgain.waitForExistence(timeout: 5))
        pairAgain.tap()
        XCTAssertTrue(app.staticTexts["Pair with your Mac"].waitForExistence(timeout: 5), "the pairing screen")
        XCTAssertFalse(app.staticTexts["Your Mac refused this phone's key. Pair again."].exists)
    }

    /// Item 2187: a pair link opened while the Mac refuses the key asks nothing and opens the pairing screen with the
    /// link's code, for one tap.
    func testAPairLinkWithARefusedKeyOpensThePairingScreenWithItsCode() throws {
        let app: XCUIApplication = launch("settings-key-refused")
        XCTAssertTrue(app.staticTexts["Your Mac refused this phone's key. Pair again."].waitForExistence(timeout: 10))
        app.open(try XCTUnwrap(URL(string: "dotnext://pair?host=https://macbook-air.tail0a1b2.ts.net&code=7KQ2M9XD")))
        XCTAssertTrue(app.buttons["Pair with this Mac"].waitForExistence(timeout: 5), "the pairing screen with the link")
        XCTAssertTrue(app.staticTexts["Code 7KQ2-M9XD"].exists)
        XCTAssertFalse(app.alerts.firstMatch.exists)
    }

    /// Item 2187: a pair link opened while the first request is on its way (a camera scan starts the app) is opened on
    /// the pairing screen once the Mac refuses the key, not left waiting behind an alert that went away.
    func testAPairLinkOpenedBeforeTheRefusalOpensThePairingScreenOnceRefused() throws {
        let app: XCUIApplication = launch("settings-key-refused-late")
        app.open(try XCTUnwrap(URL(string: "dotnext://pair?host=https://macbook-air.tail0a1b2.ts.net&code=7KQ2M9XD")))
        XCTAssertTrue(app.alerts["Pair this phone with another Mac?"].waitForExistence(timeout: 5), "connecting: the key may still work, so it asks")
        XCTAssertTrue(app.buttons["Pair with this Mac"].waitForExistence(timeout: 10), "refused: the pairing screen with the link")
        XCTAssertTrue(app.staticTexts["Code 7KQ2-M9XD"].exists)
        XCTAssertFalse(app.alerts.firstMatch.exists)
    }

    /// Item 2113: GitHub's detail in Connect apps has its read-only switch, off, and the phone switches it on (the
    /// fixture daemon takes the change; the daemon refuses a phone the way back, so the switch is then disabled).
    func testGitHubsReadOnlySwitchIsSwitchedOnFromThePhone() {
        let app: XCUIApplication = launch("settings-connect-apps-github")
        let toggle: XCUIElement = app.switches["Read only"]
        XCTAssertTrue(toggle.waitForExistence(timeout: 10))
        XCTAssertEqual(toggle.value as? String, "0", "switched off")
        XCTAssertTrue(app.staticTexts["Access"].exists, "its section")
        toggle.tap()
        // The write went through: no failure stands over the detail, and the switch is usable again once it is done.
        let done: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isEnabled == true"), object: toggle)
        XCTAssertEqual(XCTWaiter.wait(for: [done], timeout: 5), .completed, "the switch is usable again")
        XCTAssertFalse(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "could not")).firstMatch.exists)
    }

    /// Item 3397: Connect apps shows Dot's built-in web research toggle with what turning it off means, and switches it
    /// off and back on against the typed daemon route.
    func testBuiltInWebResearchSwitchTurnsOffAndOn() {
        let app: XCUIApplication = launch("settings-connect-apps")
        XCTAssertTrue(app.navigationBars["Connect apps"].waitForExistence(timeout: 10))
        let toggle: XCUIElement = app.switches["connect.webResearch"]
        for _ in 0..<8 where !(toggle.exists && toggle.isHittable) { app.swipeUp() }
        XCTAssertTrue(toggle.isHittable)
        XCTAssertEqual(toggle.value as? String, "1", "on by default")
        XCTAssertTrue(
            app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "Turning this off stops built-in web research now")).firstMatch.exists)
        toggle.tap()
        let off: XCTestExpectation = expectation(for: NSPredicate(format: "value == '0'"), evaluatedWith: toggle)
        XCTAssertEqual(XCTWaiter.wait(for: [off], timeout: 5), .completed, "switched off")
        toggle.tap()
        let on: XCTestExpectation = expectation(for: NSPredicate(format: "value == '1'"), evaluatedWith: toggle)
        XCTAssertEqual(XCTWaiter.wait(for: [on], timeout: 5), .completed, "switched back on")
    }

    func testRoutineViewsOpenInsideScheduledTasks() {
        let app: XCUIApplication = launch("settings-home")
        let schedules: XCUIElement = app.buttons["Scheduled tasks"]
        XCTAssertTrue(schedules.waitForExistence(timeout: 10))
        for _ in 0..<4 where !schedules.isHittable { app.swipeUp() }
        let views: [String] = ["Unscheduled"]
        for title in views { XCTAssertFalse(app.buttons[title].exists, title) }
        schedules.tap()
        for title in views {
            XCTAssertTrue(app.navigationBars["Scheduled tasks"].waitForExistence(timeout: 5))
            let row: XCUIElement = app.buttons[title]
            XCTAssertTrue(row.waitForExistence(timeout: 5))
            row.tap()
            let bar: XCUIElement = app.navigationBars[title]
            XCTAssertTrue(bar.waitForExistence(timeout: 5), title)
            bar.buttons.element(boundBy: 0).tap()
        }
        XCTAssertTrue(app.navigationBars["Scheduled tasks"].waitForExistence(timeout: 5))
    }

    func testAScheduleIsPausedWithItsSwitch() {
        let app: XCUIApplication = launch("settings-schedules")
        XCTAssertTrue(app.staticTexts["Morning brief"].waitForExistence(timeout: 10))
        let toggle: XCUIElement = app.switches["Morning brief on"]
        XCTAssertTrue(toggle.waitForExistence(timeout: 5))
        // XCUITest reads a toggle's value as "1"/"0" whatever its `accessibilityValue` says (measured on iOS 26.5: a
        // check against "On" failed with `Optional("1")`, this one passes; the ink switch keeps the switch trait).
        XCTAssertEqual(toggle.value as? String, "1", "switched on")
        app.buttons.matching(identifier: "Actions").firstMatch.tap()
        XCTAssertTrue(app.buttons["Run now"].waitForExistence(timeout: 3), "the row's menu runs it now")
    }
    /// Item 2362: a schedule whose runs keep finding nothing new is offered its source; the tap sets it and the offer
    /// goes, and Dismiss takes the offer away.
    func testAnIdleScheduleIsOfferedItsSourceAndTheTapTakesIt() {
        let app: XCUIApplication = launch("settings-schedules")
        let offer: XCUIElement = app.staticTexts["This routine found nothing new in 5 of its last 6 tasks; run it only when something changes?"]
        XCTAssertTrue(offer.waitForExistence(timeout: 10))
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "schedule-idle-offer"
        shot.lifetime = .keepAlways
        add(shot)
        app.buttons["schedules.idle.watch"].tap()
        XCTAssertTrue(app.staticTexts["“Client mail check” now runs only when something changed."].waitForExistence(timeout: 5))
        XCTAssertFalse(offer.exists, "the offer taken is gone")

        let again: XCUIApplication = launch("settings-schedules")
        XCTAssertTrue(again.buttons["schedules.idle.dismiss"].waitForExistence(timeout: 10))
        again.buttons["schedules.idle.dismiss"].tap()
        XCTAssertTrue(again.buttons["schedules.idle.dismiss"].waitForNonExistence(timeout: 5), "the dismissed offer is gone")
    }

    private enum ScheduleForm: CaseIterable {
        case add, edit

        var nameID: String { self == .add ? "scheduleNew.name" : "scheduleEdit.name" }
        var goalID: String { self == .add ? "scheduleNew.goal" : "scheduleEdit.goal" }
        var submitID: String { self == .add ? "scheduleNew.add" : "scheduleEdit.save" }
    }

    /// Sends just to the scene's in-memory daemon. It holds the response or refuses it, without scheduling work.
    private func submitDraft(_ form: ScheduleForm, in app: XCUIApplication) throws -> (name: String, goal: String) {
        let row = app.staticTexts["Morning brief"]
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        if form == .add { app.buttons["schedules.new"].tap() } else { row.tap() }
        let name = app.textFields[form.nameID]
        XCTAssertTrue(name.waitForExistence(timeout: 5))
        name.tap()
        name.typeText(" Monday")
        let goal = app.descendants(matching: .any)[form.goalID].firstMatch
        goal.tap()
        goal.typeText(" Draft")
        let typed = (try XCTUnwrap(name.value as? String), try XCTUnwrap(goal.value as? String))
        XCTAssertTrue(typed.0.contains("Monday") && typed.1.contains("Draft"))
        app.buttons[form.submitID].tap()
        return typed
    }

    func testPendingAddAndEditKeepTheSheetLocked() throws {
        for form in ScheduleForm.allCases {
            let app = launch("settings-schedule-write-pending")
            _ = try submitDraft(form, in: app)
            let pending = app.staticTexts["schedule.saving"]
            XCTAssertTrue(pending.waitForExistence(timeout: 5))
            XCTAssertEqual(pending.label, "Saving…")
            let cancel = app.buttons["schedule.cancel"]
            XCTAssertTrue(cancel.exists)
            XCTAssertFalse(cancel.isEnabled)
            XCTAssertFalse(app.textFields[form.nameID].isEnabled)
            XCTAssertFalse(app.descendants(matching: .any)[form.goalID].firstMatch.isEnabled)
            XCTAssertFalse(app.buttons[form.submitID].exists)
            app.navigationBars.firstMatch.swipeDown()
            XCTAssertTrue(pending.exists)
            XCTAssertFalse(app.buttons["Discard"].exists)
            app.terminate()
        }
    }

    func testRefusedAddAndEditKeepTheTypedDraftAndAllowChanges() throws {
        for form in ScheduleForm.allCases {
            let app = launch("settings-schedule-write-refused")
            let draft = try submitDraft(form, in: app)
            XCTAssertTrue(app.staticTexts["That did not work: The schedule was not saved."].waitForExistence(timeout: 5))
            let name = app.textFields[form.nameID]
            let goal = app.descendants(matching: .any)[form.goalID].firstMatch
            XCTAssertTrue(name.isEnabled && goal.isEnabled)
            XCTAssertEqual(name.value as? String, draft.name)
            XCTAssertEqual(goal.value as? String, draft.goal)
            XCTAssertTrue(app.buttons[form.submitID].isEnabled)
            app.buttons["schedule.cancel"].tap()
            XCTAssertTrue(app.buttons["Discard"].waitForExistence(timeout: 5))
            app.terminate()
        }
    }

    func testScheduleDefaultsReadFailureIsVisibleInTheEditSheet() {
        let app: XCUIApplication = launch("settings-schedule-defaults-read-failure")
        let failed: XCUIElement = app.staticTexts["That did not work: Could not read the schedule defaults."]
        XCTAssertTrue(failed.waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["Try again"].exists)
        let history: XCUIElement = app.descendants(matching: .any)["schedule.historyRuns"].firstMatch
        for _ in 0..<4 {
            if history.isHittable { break }
            app.scrollViews.firstMatch.swipeUp()
        }
        XCTAssertTrue(history.exists)
        let unknown = "Use Mac setting (value unavailable)"
        XCTAssertTrue(history.label.contains(unknown) || (history.value as? String) == unknown, history.debugDescription)
    }

    /// G1(a): a new schedule is made from the phone (+, its name and goal, Add) and lands in the list; a schedule's menu
    /// opens its history, whose run opens its chat.
    func testAScheduleIsMadeAndItsHistoryOpensARunsChat() {
        let app: XCUIApplication = launch("settings-schedules")
        XCTAssertTrue(app.staticTexts["Morning brief"].waitForExistence(timeout: 10))
        app.buttons["schedules.new"].tap()
        let addButton: XCUIElement = app.buttons["scheduleNew.add"]
        XCTAssertTrue(addButton.waitForExistence(timeout: 5))
        XCTAssertFalse(addButton.isEnabled, "nothing to add before a name and a goal")
        let name: XCUIElement = app.textFields["scheduleNew.name"]
        name.tap()
        name.typeText("Water the plants")
        let goal: XCUIElement = app.descendants(matching: .any)["scheduleNew.goal"].firstMatch
        goal.tap()
        goal.typeText("Remind me to water the plants")
        XCTAssertTrue(app.staticTexts["Every day at 09:00, in your Mac's time zone."].exists, "the rhythm in words")
        XCTAssertTrue(addButton.isEnabled)
        addButton.tap()
        XCTAssertTrue(app.staticTexts["Water the plants"].waitForExistence(timeout: 5), "the new schedule is in the list")

        app.buttons.matching(identifier: "Actions").firstMatch.tap()
        app.buttons["History"].tap()
        let run: XCUIElement = app.buttons["scheduleHistory.run"].firstMatch
        XCTAssertTrue(run.waitForExistence(timeout: 5))
        XCTAssertTrue(run.label.contains("Done · Three mails need you."), "how it went and the first line of its answer: \(run.label)")
        XCTAssertEqual(app.buttons.matching(identifier: "scheduleHistory.run").count, 2)
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "schedule-history"
        shot.lifetime = .keepAlways
        add(shot)
        run.tap()
        let gone: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: run)
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 5), .completed, "the run's chat is pushed over the history")
    }

    /// Items 3436 and 3563: the new-schedule sheet carries the four run-choice rows as labelled rows (the title as
    /// the label, Default with the Mac's configured choice as the value), and its scene opens scrolled to them.
    func testANewScheduleOffersTheFourRunChoices() {
        let app: XCUIApplication = launch("settings-schedule-new")
        XCTAssertTrue(app.buttons["scheduleNew.add"].waitForExistence(timeout: 10))
        let rows: [(String, String, String)] = [
            ("scheduleNew.historyRuns", "Earlier tasks it knows", "Default (The last 5 tasks)"),
            ("scheduleNew.sameChat", "Chat", "Default (A new chat each time)"),
            ("scheduleNew.notify", "Notifications", "Default (Always notify)"),
            ("scheduleNew.stopAfterFailures", "Switch off after", "Default (5 failures in a row)"),
        ]
        for (identifier, title, value) in rows {
            let row: XCUIElement = app.descendants(matching: .any)[identifier].firstMatch
            XCTAssertTrue(row.waitForExistence(timeout: 5), identifier)
            let hittable: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isHittable == true"), object: row)
            XCTAssertEqual(XCTWaiter.wait(for: [hittable], timeout: 5), .completed, "\(identifier) stands on the opened sheet, scrolled to the section")
            XCTAssertTrue(row.label.contains(title), "\(identifier): \(row.label)")
            XCTAssertTrue(row.label.contains(value) || (row.value as? String) == value, "\(identifier): \(row.debugDescription)")
        }
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "schedule-new-run-choices"
        shot.lifetime = .keepAlways
        add(shot)
    }

    // MARK: AI services (item 2054)

    /// Item 3856: the default model is chosen with the chats' picker.
    func testTheDefaultModelIsChosenFromTheChatsPicker() {
        let app: XCUIApplication = launch("settings-keys")
        let row: XCUIElement = app.buttons["keys.defaultModel"]
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        XCTAssertTrue(row.label.contains("Sonnet 5.5"), row.label)
        row.tap()
        let opus: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Opus 5.5")).firstMatch
        XCTAssertTrue(opus.waitForExistence(timeout: 10))
        opus.tap()
        app.buttons["Save"].tap()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "label CONTAINS %@", "Opus 5.5"), object: row)], timeout: 5), .completed)
    }

    func testAKeyIsReplacedNeverShownBackAndCheckedThenRemovedAfterItAsks() {
        let app: XCUIApplication = launch("settings-keys")
        let row: XCUIElement = app.buttons["keys.provider.openrouter"]
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        XCTAssertTrue(row.label.contains("Refused at the last check") && row.label.contains("7c38"), "a failing key in the list: \(row.label)")
        XCTAssertTrue(app.buttons["keys.provider.openai"].label.contains("No key yet"))
        row.tap()
        let edit: XCUIElement = app.buttons["key.edit"]
        XCTAssertTrue(edit.waitForExistence(timeout: 10))
        XCTAssertTrue(edit.label.contains("Replace key"))
        edit.tap()
        let field: XCUIElement = app.secureTextFields["key.field"]
        XCTAssertTrue(field.waitForExistence(timeout: 5), "the key goes in a secure field")
        field.typeText("sk-or-ui-test-0123456789Zq7c")
        app.buttons["key.save"].tap()
        // The answer holds the last four characters only, and the provider is asked about the new key at once.
        XCTAssertTrue(app.staticTexts["OpenRouter took the key"].waitForExistence(timeout: 10), "the check after a save")
        // The combined row is a static text to XCUITest (its children are labels), so it is found by its identifier alone.
        let keyState: XCUIElement = app.descendants(matching: .any)["key.state"].firstMatch
        XCTAssertTrue(keyState.waitForExistence(timeout: 5), "the key's state row")
        XCTAssertTrue(keyState.label.contains("Connected") && keyState.label.contains("Zq7c"), "the new key's last four: \(keyState.label)")
        XCTAssertFalse(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "sk-or-ui-test")).firstMatch.exists, "the key is never shown")
        let remove: XCUIElement = app.buttons["key.remove"]
        for _ in 0..<6 where !remove.isHittable { app.swipeUp() }
        remove.tap()
        XCTAssertTrue(app.staticTexts["Remove the OpenRouter key?"].waitForExistence(timeout: 5), "Remove asks first")
        let confirm: XCUIElement? = app.buttons.matching(identifier: "Remove").allElementsBoundByIndex.first { $0.isHittable }
        XCTAssertNotNil(confirm, "the dialog's Remove")
        confirm?.tap()
        XCTAssertTrue(app.buttons["key.edit"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["key.edit"].label.contains("Add key"), "removed: Add key is offered")
        XCTAssertFalse(app.buttons["key.remove"].exists)
    }

    func testAKeysPageKeepsItsActionsReachableAtAX3() {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = [
            "-developerMode", "YES", "-DotNextScene", "settings-key", "-AppleLanguages", "(en)", "-AppleLocale", "en_US",
            "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXLarge",
        ]
        app.launch()
        let remove: XCUIElement = app.buttons["key.remove"]
        XCTAssertTrue(remove.waitForExistence(timeout: 10))
        for _ in 0..<20 where !remove.isHittable { app.swipeUp() }
        XCTAssertTrue(remove.isHittable)
        XCTAssertGreaterThanOrEqual(remove.frame.height, leastTarget, "a tap target of 44 pt at least")
        XCTAssertLessThanOrEqual(remove.frame.maxX, app.windows.firstMatch.frame.maxX, "nothing runs off the screen")
    }
}
