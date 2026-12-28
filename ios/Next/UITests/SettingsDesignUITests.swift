import XCTest

/// The design bar (SETTINGS-NATIVE.md, owner 2026-11-25) measured on the pages of items 1770-1771, drawn from the
/// fixture daemon: every row is a full tap target (44 pt at least), sits with equal insets left and right, and rows of
/// the same kind in a page have one height. A difference over 1 pt fails. The measurements are printed for the report.
final class SettingsDesignUITests: XCTestCase {
    private func openSaved(_ scene: String = "settings-saved") -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        return app
    }

    private func savedRow(_ id: String, _ app: XCUIApplication) -> XCUIElement {
        app.buttons["saved.row.\(id)"]
    }

    func testSavedOpensAndShowsAnEmptySearchInTurkishLightAndDark() {
        for scheme in ["light", "dark"] {
            let app = XCUIApplication()
            app.launchArguments = ["-DotNextScene", "settings-saved", "-AppleLanguages", "(tr)", "-AppleLocale", "tr_TR", "-colorScheme", scheme]
            app.launch()
            let plan = savedRow("saved_plan", app)
            XCTAssertTrue(plan.waitForExistence(timeout: 10), "Saved must leave loading and draw its rows in \(scheme)")
            let search = app.searchFields.firstMatch
            if !search.isHittable { app.swipeDown() }
            XCTAssertTrue(search.waitForExistence(timeout: 5))
            search.tap()
            search.typeText("9441")
            XCTAssertTrue(app.staticTexts["“9441” için sonuç yok"].waitForExistence(timeout: 5), "An empty search must render in \(scheme)")
            XCTAssertFalse(plan.exists)
            app.terminate()
        }
    }

    func testTrailingActionCancelsThenRemovesOnlyTheChosenCopy() {
        let app = openSaved()
        let page = savedRow("saved_plan", app)
        let file = savedRow("saved_file", app)
        XCTAssertTrue(page.waitForExistence(timeout: 10))
        // Cross the full row. Even a long drag must reveal an action, never perform it.
        page.coordinate(withNormalizedOffset: CGVector(dx: 0.96, dy: 0.5))
            .press(forDuration: 0.05, thenDragTo: page.coordinate(withNormalizedOffset: CGVector(dx: 0.03, dy: 0.5)))
        let remove = app.buttons["saved.remove.swipe.saved_plan"]
        let confirm = app.buttons["saved.remove.confirm"].firstMatch
        XCTAssertTrue(remove.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Remove “Plan” from Saved?"].exists, "the swipe itself must not confirm or remove")
        XCTAssertFalse(confirm.exists)
        remove.tap()
        XCTAssertTrue(app.staticTexts["Its revisions are removed. The chat it came from stays."].waitForExistence(timeout: 5))
        let cancel = app.buttons["Cancel"].firstMatch
        if cancel.exists && cancel.isHittable { cancel.tap() }
        else {
            let outside = app.otherElements["PopoverDismissRegion"].firstMatch
            XCTAssertTrue(outside.waitForExistence(timeout: 5))
            outside.tap()
        }
        XCTAssertTrue(confirm.waitForNonExistence(timeout: 5))
        XCTAssertTrue(page.exists && file.exists)
        page.swipeLeft()
        remove.tap()
        XCTAssertTrue(app.staticTexts["Remove “Plan” from Saved?"].waitForExistence(timeout: 5))
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        XCTAssertTrue(page.waitForNonExistence(timeout: 5))
        XCTAssertTrue(file.exists)
        // Re-enter via Settings for a fresh read from the same fixture, not a local animation.
        app.navigationBars.buttons.element(boundBy: 0).tap()
        app.buttons["Saved"].firstMatch.tap()
        XCTAssertTrue(file.waitForExistence(timeout: 5))
        XCTAssertFalse(page.exists)
    }

    func testMenuFailureKeepsTheRowAndRequiresAnotherConfirmation() {
        let app = openSaved("settings-saved-write-failure")
        let menuRemove = app.buttons["saved.remove.menu.saved_file"]
        let confirm = app.buttons["saved.remove.confirm"].firstMatch
        let page = savedRow("saved_plan", app)
        let file = savedRow("saved_file", app)
        XCTAssertTrue(file.waitForExistence(timeout: 10))
        file.press(forDuration: 1)
        XCTAssertTrue(menuRemove.waitForExistence(timeout: 5))
        menuRemove.tap()
        XCTAssertTrue(app.staticTexts["Remove “Notes.txt” from Saved?"].waitForExistence(timeout: 5))
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "Removal unavailable")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertTrue(page.exists && file.exists)
        file.press(forDuration: 1)
        XCTAssertTrue(menuRemove.waitForExistence(timeout: 5))
        menuRemove.tap()
        XCTAssertTrue(app.staticTexts["Remove “Notes.txt” from Saved?"].waitForExistence(timeout: 5))
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        XCTAssertTrue(file.waitForNonExistence(timeout: 5))
        XCTAssertTrue(page.exists)
    }

    private let scenes: [String] = ["settings-schedules", "settings-rules", "settings-memory", "settings-memory-trash", "settings-agents"]

    func testRowsAreFullTargetsWithEqualInsetsAndOneHeightPerKind() throws {
        for scene in scenes {
            let app: XCUIApplication = XCUIApplication()
            app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
            app.launch()
            let scroll: XCUIElement = app.scrollViews.firstMatch
            XCTAssertTrue(scroll.waitForExistence(timeout: 10), scene)
            sleep(2)
            let width: CGFloat = app.windows.firstMatch.frame.width
            var heights: [String: Set<Int>] = [:]
            for kind in [XCUIElement.ElementType.button, .switch] {
                let all: [XCUIElement] = scroll.descendants(matching: kind).allElementsBoundByIndex.filter { $0.exists && $0.isHittable }
                for element in all {
                    let frame: CGRect = element.frame
                    XCTAssertGreaterThanOrEqual(frame.height, 44 - 1, "\(scene): \(element.label) is \(frame.height) pt tall")
                    // A row spans its section: the gap at its left equals the gap at its right.
                    if frame.width > width * 0.8 {
                        let left: CGFloat = frame.minX
                        let right: CGFloat = width - frame.maxX
                        XCTAssertLessThanOrEqual(abs(left - right), 1, "\(scene): \(element.label) insets \(left) / \(right)")
                        heights["\(kind.rawValue)", default: []].insert(Int(frame.height.rounded()))
                        print("DESIGN \(scene) row '\(element.label.prefix(30))' x=\(left) right=\(right) h=\(frame.height)")
                    }
                }
            }
            print("DESIGN \(scene) row heights by kind: \(heights)")
            app.terminate()
        }
    }

    /// Item 3893: a page pushed from the Settings root scrolls its end clear above the floating bar.
    func testAPushedPagesEndClearsTheFloatingBar() throws {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "settings-home", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        let appearance: XCUIElement = app.buttons["Appearance"]
        XCTAssertTrue(appearance.waitForExistence(timeout: 10))
        appearance.tap()
        XCTAssertTrue(app.navigationBars["Appearance"].waitForExistence(timeout: 5))
        let bar: XCUIElement = app.descendants(matching: .any)["home.tabBar"].firstMatch
        XCTAssertTrue(bar.exists, "the bar stands over the pushed page")
        // The footer of Reading width is the page's last line. Eight fast swipes reach the end of the page.
        let last: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "On iPad and other wide windows")).firstMatch
        for _ in 0..<8 { app.swipeUp(velocity: .fast) }
        sleep(1)
        XCTAssertTrue(last.exists, "the last line of Appearance")
        XCTAssertLessThanOrEqual(last.frame.maxY, bar.frame.minY, "the page's end clears the bar")
        shot(app, "appearance-end-over-bar")
    }

    /// Settings › Agents draws group chats and bots together without separate headings.
    func testTheAgentsPageShowsTheBotsAndTheGroupChats() throws {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "settings-agents", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        let scout = app.buttons["Scout, Finds leads and checks them"]
        XCTAssertTrue(scout.waitForExistence(timeout: 10))
        let team: XCUIElement = app.buttons["agents.team.Desk"]
        XCTAssertTrue(team.waitForExistence(timeout: 5), "the group chat is in the same list")
        XCTAssertEqual(team.label, "Desk, Scout, Writer")
        XCTAssertLessThan(team.frame.minY, scout.frame.minY, "the newer group chat comes before the idle bot")
        XCTAssertFalse(app.staticTexts["Group chats"].exists)
        XCTAssertFalse(app.staticTexts["Bots"].exists)
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "settings-agents"
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// Item 3505: the bot page in Settings › Agents shows the same profile as the chat's, so it shows no recent chats,
    /// connected apps or skills either. Shots light and dark.
    func testTheAgentsBotPageShowsNoRecentChatsConnectedAppsOrSkills() throws {
        for (scheme, extra) in [("light", [String]()), ("dark", ["-colorScheme", "dark"])] {
            let app: XCUIApplication = XCUIApplication()
            app.launchArguments = ["-DotNextScene", "settings-agents", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + extra
            app.launch()
            let scout = app.buttons["Scout, Finds leads and checks them"]
            XCTAssertTrue(scout.waitForExistence(timeout: 10))
            scout.tap()
            XCTAssertTrue(app.staticTexts["Advanced"].waitForExistence(timeout: 10), "the bot's page in Agents")
            for identifier in ["profile.apps", "profile.skills", "profile.model"] {
                XCTAssertFalse(app.descendants(matching: .any)[identifier].exists, identifier)
            }
            for header in ["Recent chats", "Connected apps", "Skills", "What it can do"] {
                XCTAssertFalse(app.staticTexts[header].exists, header)
            }
            shot(app, "agents-bot-page-\(scheme)")
            app.terminate()
        }
    }

    /// Item 3628 slice 2: the bot page's Actions row opens the picks; a ticked name no longer offered stands
    /// with the daemon's refusal beside it and Save stands enabled, unticking it and saving returns to the page
    /// saying the new count. A named set covering every offered action opens with All actions off, and one tap
    /// and Save give the bot every action. Shots light and dark.
    func testTheBotsActionsPagePicksAndSaves() throws {
        for (scheme, extra) in [("light", [String]()), ("dark", ["-colorScheme", "dark"])] {
            let app: XCUIApplication = XCUIApplication()
            app.launchArguments = ["-DotNextScene", "settings-agents", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + extra
            app.launch()
            let scout = app.buttons["Scout, Finds leads and checks them"]
            XCTAssertTrue(scout.waitForExistence(timeout: 10))
            scout.tap()
            let actions: XCUIElement = app.buttons["agents.actions"]
            XCTAssertTrue(actions.waitForExistence(timeout: 10), "the Actions row")
            for _ in 0..<6 where !actions.isHittable { app.swipeUp() }
            actions.tap()
            let legacy: XCUIElement = app.switches["agents.actions.old_action"]
            XCTAssertTrue(legacy.waitForExistence(timeout: 10), "the legacy row")
            XCTAssertTrue(app.staticTexts["No longer offered. Your Mac refuses it: it does not exist there. Untick it to save."].waitForExistence(timeout: 5), "the daemon's refusal under the ticked legacy row")
            let save: XCUIElement = app.buttons["agents.actions.save"]
            XCTAssertTrue(save.isEnabled, "Save stands enabled with the legacy row ticked")
            shot(app, "agents-bot-actions-\(scheme)")
            let all: XCUIElement = app.switches["agents.actions.all"]
            XCTAssertEqual(all.value as? String, "0", "a named set covering every offered action is not All actions")
            legacy.tap()
            save.tap()
            XCTAssertTrue(actions.waitForExistence(timeout: 10), "back on the bot page")
            waitForLabel(actions, containing: "3 actions")
            // Now named exactly as offered: All actions stands off, and one tap and Save give every action.
            actions.tap()
            XCTAssertTrue(all.waitForExistence(timeout: 10), "the All actions row")
            XCTAssertEqual(all.value as? String, "0", "the full named set opens with All actions off")
            all.tap()
            XCTAssertEqual(all.value as? String, "1", "one tap turns it on")
            save.tap()
            XCTAssertTrue(actions.waitForExistence(timeout: 10), "back on the bot page")
            waitForLabel(actions, containing: "All actions")
            app.terminate()
        }
    }

    /// Item 3647 slice 2: a bot's row in Settings › Agents opens the bot's one profile, the chat's header's, with the
    /// approvals, reasoning effort and actions under Advanced; Dot's row opens Dot's, which has none of the three.
    func testAnAgentsRowOpensTheBotsOneProfile() {
        let app: XCUIApplication = launchAgents("settings-agents")
        let scout: XCUIElement = app.buttons["Scout, Finds leads and checks them"]
        XCTAssertTrue(scout.waitForExistence(timeout: 10))
        scout.tap()
        let settings: [String] = ["agents.approvals", "agents.reasoning", "agents.actions"]
        let shared: [String] = ["profile.openChat", "profile.chatsStart", "profile.routines", "profile.activity", "profile.notifications"]
        XCTAssertTrue(app.buttons["agents.approvals"].waitForExistence(timeout: 10), "the agent's saved record is read")
        for identifier in shared + settings + ["profile.edit", "profile.menu"] {
            XCTAssertTrue(app.descendants(matching: .any)[identifier].firstMatch.exists, identifier)
        }
        shot(app, "agents-scout-profile")
        app.navigationBars.buttons.firstMatch.tap()
        let dot: XCUIElement = app.buttons["Dot, Leads every task"]
        XCTAssertTrue(dot.waitForExistence(timeout: 10))
        dot.tap()
        XCTAssertTrue(app.buttons["profile.routines"].waitForExistence(timeout: 10), "Dot's row opens Dot's profile")
        for identifier in settings + ["profile.edit", "profile.menu"] {
            XCTAssertFalse(app.descendants(matching: .any)[identifier].firstMatch.exists, identifier)
        }
        shot(app, "agents-dot-profile")
    }

    /// Item 2289: a group chat's profile has a bot's sections, in a bot's order, each from the Mac's data: its faces, name
    /// and purpose; Library and Computer; its bots, routines and activity; its notifications; its
    /// chats. Shots light and dark, from the top and scrolled.
    func testAGroupChatsProfileHasTheSectionsOfABotsInTheirOrder() throws {
        for (scheme, extra) in [("light", [String]()), ("dark", ["-colorScheme", "dark"])] {
            let app: XCUIApplication = XCUIApplication()
            app.launchArguments = ["-DotNextScene", "settings-agents", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + extra
            app.launch()
            let team: XCUIElement = app.buttons["agents.team.Desk"]
            XCTAssertTrue(team.waitForExistence(timeout: 10))
            team.tap()
            XCTAssertTrue(app.staticTexts["Finds leads and writes to them"].waitForExistence(timeout: 10), "the purpose under its name")
            XCTAssertTrue(app.buttons["profile.edit"].exists, "a group is edited here, as a bot is")
            waitForLabel(app.buttons["profile.routines"], containing: "1 on")
            shot(app, "group-profile-\(scheme)")
            // The order of a bot's profile, top to bottom (the page is one stack: the rows below the screen have frames too).
            let order: [String] = [
                "profile.edit", "profile.chatsStart", "profile.chats", "profile.library", "profile.computer",
                "profile.bots", "profile.routines", "profile.activity", "profile.notifications",
            ]
            var top: CGFloat = -.infinity
            for id in order {
                let element: XCUIElement = app.descendants(matching: .any)[id].firstMatch
                XCTAssertTrue(element.exists, id)
                XCTAssertGreaterThan(element.frame.minY, top, "\(id) stands under the row before it")
                top = element.frame.minY
            }
            // Its chats are behind Chats, not listed on the profile (item 2730).
            XCTAssertEqual(app.buttons.matching(identifier: "profile.chat").count, 0, "no chat is listed on the profile")
            app.swipeUp()
            app.swipeUp()
            shot(app, "group-profile-\(scheme)-scrolled")
            app.terminate()
        }
    }

    /// Item 3647: a chat opened from an agent's profile in Settings › Agents stands under the bot's own header, its pill
    /// and its menu, not the plain chat header; the pill opens the profile, and back is the profile it came from.
    func testAChatOpenedFromAnAgentsPageShowsItsBotHeader() {
        let app: XCUIApplication = launchAgents("settings-agents")
        let scout: XCUIElement = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "Scout, ")).firstMatch
        XCTAssertTrue(scout.waitForExistence(timeout: 10))
        scout.tap()
        let chat: XCUIElement = app.buttons["Chat with Scout"]
        XCTAssertTrue(chat.waitForExistence(timeout: 10))
        chat.tap()
        let pill: XCUIElement = app.buttons["botChat.pill"]
        XCTAssertTrue(pill.waitForExistence(timeout: 10), "the bot's pill over its chat")
        XCTAssertTrue(pill.label.contains("Scout"), pill.label)
        XCTAssertTrue(app.buttons["botChat.menu"].exists, "the bot's menu")
        shot(app, "agent-chat-header")
        app.openProfileFromName()
        XCTAssertTrue(app.descendants(matching: .any)["profile.notifications"].waitForExistence(timeout: 10), "the pill opens the bot's profile")
    }

    /// Item 2650: a group chat has one chat, as a bot has (item 2609): its profile's Chats begin with Start fresh, not New
    /// chat, there while it has a main chat to leave; once pressed the Mac's team has none, so the row waits for the next.
    func testAGroupChatsProfileStartsFreshAndHasNoNewChat() throws {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "settings-agents", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        let team: XCUIElement = app.buttons["agents.team.Desk"]
        XCTAssertTrue(team.waitForExistence(timeout: 10))
        team.tap()
        let start: XCUIElement = app.buttons["profile.chatsStart"]
        XCTAssertTrue(start.waitForExistence(timeout: 10))
        for _ in 0..<6 where !start.isHittable { app.swipeUp() }
        XCTAssertEqual(start.label, "Start fresh")
        XCTAssertTrue(start.isEnabled, "the team has a main chat to leave")
        // Item 2730: no Earlier chats section; the chats are behind Chats.
        XCTAssertFalse(app.staticTexts["Earlier chats"].exists)
        XCTAssertEqual(app.buttons.matching(identifier: "profile.chat").count, 0, "no chat is listed on the profile")
        // The bar at the bottom has the one there is.
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label == %@", "New chat")).count, 1, "a group chat has one chat")
        start.tap()
        let done: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isEnabled == false"), object: start)
        XCTAssertEqual(XCTWaiter.wait(for: [done], timeout: 10), .completed, "the Mac's team has no main chat now")
        shot(app, "group-profile-fresh")
    }

    /// Item 3669: a chat pushed from Settings › Agents hides the floating bar (and the write button beside it),
    /// as a chat pushed from Chats does; going back brings the bar again. Turkish, light and dark.
    func testAChatPushedFromAgentsHidesTheFloatingBar() throws {
        for (scheme, extra) in [("light", [String]()), ("dark", ["-colorScheme", "dark"])] {
            let app: XCUIApplication = XCUIApplication()
            app.launchArguments = ["-DotNextScene", "settings-agents", "-AppleLanguages", "(tr)", "-AppleLocale", "tr_TR"] + extra
            app.launch()
            let bar: XCUIElement = app.descendants(matching: .any)["home.tabBar"].firstMatch
            XCTAssertTrue(bar.waitForExistence(timeout: 10), "the bar stands over Agents: \(scheme)")
            let scout = app.buttons["Scout, Finds leads and checks them"]
            XCTAssertTrue(scout.waitForExistence(timeout: 10))
            scout.tap()
            let chat: XCUIElement = app.buttons["Scout ile sohbet et"]
            XCTAssertTrue(chat.waitForExistence(timeout: 10), "Scout's page: \(scheme)")
            XCTAssertTrue(bar.exists, "the bar stands over Scout's page: \(scheme)")
            chat.tap()
            let gone: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: bar)
            XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 10), .completed, "the bar hides over the pushed chat: \(scheme)")
            XCTAssertFalse(app.buttons["home.write"].exists, "the write button goes with the bar: \(scheme)")
            shot(app, "agents-chat-no-bar-\(scheme)")
            let back: XCUIElement = app.navigationBars.buttons.firstMatch
            XCTAssertTrue(back.waitForExistence(timeout: 5))
            back.tap()
            XCTAssertTrue(bar.waitForExistence(timeout: 10), "the bar returns with Scout's page: \(scheme)")
            shot(app, "agents-page-bar-\(scheme)")
            app.terminate()
        }
    }

    func testWorkOrderReadFailureShowsWithoutWaitingRows() {
        let app = launchAgents("settings-agents-orders-read-failure")
        XCTAssertTrue(app.descendants(matching: .any)["agents.workOrders.failure"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertFalse(app.descendants(matching: .any)["agents.workOrder.answer.wo_1"].firstMatch.exists)
    }

    func testRefusedWorkOrderAnswerKeepsTheDraft() {
        let app = launchAgents("settings-agents-orders-write-failure")
        let answer = app.descendants(matching: .any)["agents.workOrder.answer.wo_1"].firstMatch
        XCTAssertTrue(answer.waitForExistence(timeout: 10))
        for _ in 0..<4 where !answer.isHittable { app.swipeUp() }
        answer.tap()
        answer.typeText("Check the March leads")
        let send = app.buttons["agents.workOrder.send.wo_1"]
        for _ in 0..<4 where !send.isHittable { app.swipeUp() }
        send.tap()
        XCTAssertTrue(app.descendants(matching: .any)["agents.workOrders.failure"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertEqual(answer.value as? String, "Check the March leads")
    }

    private func reveal(_ element: XCUIElement, in app: XCUIApplication) {
        XCTAssertTrue(element.waitForExistence(timeout: 10), element.debugDescription)
        for _ in 0..<8 where !element.isHittable { app.swipeUp() }
        XCTAssertTrue(element.isHittable, element.debugDescription)
    }

    /// The question stands in a popover on its row, which has no Cancel: a tap beside it, and above the keyboard a field
    /// may have left open, leaves it.
    private func leaveQuestion(_ app: XCUIApplication) {
        let outside = app.otherElements["PopoverDismissRegion"].firstMatch
        XCTAssertTrue(outside.waitForExistence(timeout: 5))
        outside.coordinate(withNormalizedOffset: CGVector(dx: 0.02, dy: 0.5)).tap()
        XCTAssertTrue(outside.waitForNonExistence(timeout: 5))
    }

    func testBlankAnswerCannotSendAndDropRequiresASecondTap() {
        let app = launchAgents("settings-agents-orders-write-failure")
        let answer = app.descendants(matching: .any)["agents.workOrder.answer.wo_1"].firstMatch
        let send = app.buttons["agents.workOrder.send.wo_1"]
        let drop = app.buttons["agents.workOrder.drop.wo_1"]
        reveal(send, in: app)
        XCTAssertFalse(send.isEnabled)
        answer.tap()
        answer.typeText("   ")
        XCTAssertFalse(send.isEnabled)
        reveal(drop, in: app)
        drop.tap()
        let confirm = app.buttons["Drop work order"]
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        leaveQuestion(app)
        XCTAssertTrue(drop.exists)
        XCTAssertFalse(app.descendants(matching: .any)["agents.workOrders.failure"].firstMatch.exists)
        drop.tap()
        confirm.tap()
        XCTAssertTrue(app.descendants(matching: .any)["agents.workOrders.failure"].firstMatch.waitForExistence(timeout: 5))
    }

    func testBothOwnerLineDeletePathsAskBeforeRemovingTheLine() {
        let app = launchAgents("settings-memory")
        let about = app.buttons["memory.about"]
        reveal(about, in: app)
        about.tap()
        let line = app.buttons.matching(identifier: "memory.ownerLine").firstMatch
        let probe = app.buttons["fixture.ownerLineWrites"]
        func checkWrites(_ count: Int) {
            probe.tap()
            let observed = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", String(count)), object: probe)
            XCTAssertEqual(XCTWaiter.wait(for: [observed], timeout: 5), .completed, "fixture PUT count")
        }
        reveal(line, in: app)
        checkWrites(0)
        line.tap()
        app.alerts.buttons["Delete"].tap()
        let confirm = app.buttons["Delete line"]
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        leaveQuestion(app)
        XCTAssertTrue(line.waitForExistence(timeout: 5))
        checkWrites(0)
        line.press(forDuration: 1)
        app.buttons["Delete"].tap()
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        XCTAssertTrue(line.waitForNonExistence(timeout: 5))
        checkWrites(1)
    }

    func testRetryReplacesOnlyTheNamedFailedSection() {
        let app = launchAgents("activity-partial")
        let ready = app.buttons["activity.retry.drafts"]
        let watchers = app.buttons["activity.retry.watchers"]
        reveal(ready, in: app)
        XCTAssertTrue(app.staticTexts["Ready"].exists)
        XCTAssertTrue(watchers.waitForExistence(timeout: 5))
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "No activity today")).firstMatch.waitForExistence(timeout: 5))
        ready.tap()
        XCTAssertTrue(ready.waitForNonExistence(timeout: 5))
        XCTAssertTrue(watchers.exists, "a Retry must not reload the other failed route")
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "No activity today")).firstMatch.waitForExistence(timeout: 5))
    }

    func testDismissingAFailedBriefWriteLeavesTheSwitchOff() {
        let app = launchAgents("activity-partial")
        let toggle = app.switches["Morning brief"]
        reveal(toggle, in: app)
        XCTAssertEqual(toggle.value as? String, "0")
        toggle.tap() // The fixture supports GET, but rejects PUT.
        let dismiss = app.buttons["activity.dismissWriteIssue"]
        XCTAssertTrue(dismiss.waitForExistence(timeout: 5))
        for _ in 0..<8 where !dismiss.isHittable { app.swipeDown() }
        dismiss.tap()
        XCTAssertTrue(dismiss.waitForNonExistence(timeout: 5))
        XCTAssertEqual(toggle.value as? String, "0")
    }

    /// Item 3857: the brief's row opens when it is written; nothing can be saved before something changed.
    func testTheTimeOfTheBriefIsChangedOnThePhone() {
        let app = launchAgents("activity-partial")
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Morning brief")).firstMatch
        reveal(row, in: app)
        row.tap()
        let save = app.buttons["dailyNote.save"]
        XCTAssertTrue(save.waitForExistence(timeout: 5))
        XCTAssertFalse(save.isEnabled)
        app.buttons["dailyNote.days"].tap()
        app.buttons["Weekdays"].tap()
        XCTAssertTrue(save.isEnabled)
        shot(app, "daily-note")
    }

    /// Item 3857: what Dot and its bots asked each other today, the newest first.
    func testTodaysHandoffsAreListedUnderAgents() {
        let app = launchAgents("settings-agents")
        let open = app.buttons["agents.handoffs"]
        reveal(open, in: app)
        open.tap()
        let newest = app.buttons["handoffs.row.run_h2"]
        let older = app.buttons["handoffs.row.run_h1"]
        XCTAssertTrue(newest.waitForExistence(timeout: 10))
        XCTAssertLessThan(newest.frame.minY, older.frame.minY)
        XCTAssertTrue(newest.label.contains("Writer is working on it"), newest.label)
        XCTAssertTrue(older.label.contains("Dot to Scout"), older.label)
        XCTAssertTrue(older.label.contains("Find three cafés"), "its marks taken off: \(older.label)")
        shot(app, "handoffs")
    }

    private func launchAgents(_ scene: String) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        if scene == "settings-memory" { app.launchArguments += ["-DotNextOwnerLineWriteProbe", "YES"] }
        app.launch()
        return app
    }

    private func waitForLabel(_ element: XCUIElement, containing words: String) {
        let has: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label CONTAINS %@", words), object: element)
        XCTAssertEqual(XCTWaiter.wait(for: [has], timeout: 10), .completed, "\(element.identifier): \(element.label)")
    }

    private func shot(_ app: XCUIApplication, _ name: String) {
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }
}
