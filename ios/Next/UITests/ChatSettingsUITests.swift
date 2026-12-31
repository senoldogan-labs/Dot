import XCTest

/// The chat's settings sheet (PLAN §24) and Settings › Voice (PLAN §25), drawn from the debug build's fixtures: no daemon.
/// Developer mode is on (item 3020), so every option shows, but where a test says otherwise.
final class ChatSettingsUITests: XCTestCase {
    private func launch(_ scene: String) -> XCUIApplication {
        launch(scene, defaults: [])
    }

    private func launch(_ scene: String, defaults: [String]) -> XCUIApplication {
        launch(scene, developerMode: true, defaults: defaults)
    }

    private func launch(_ scene: String, developerMode: Bool, defaults: [String]) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-developerMode", developerMode ? "YES" : "NO", "-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US", "-models.favourites", "()", "-models.hidden", "()"]
        // These fixtures assert settled state and geometry, not the duration of a transition.
        app.launchArguments.append(contentsOf: ["-DotFastUITests"] + defaults)
        app.launch()
        return app
    }

    private func any(_ app: XCUIApplication, _ identifier: String) -> XCUIElementQuery {
        app.descendants(matching: .any).matching(identifier: identifier)
    }

    /// One settled accessibility tree, so checking several labels or frames does not fetch a fresh tree for each.
    @MainActor
    private func nodes(in app: XCUIApplication) throws -> [any XCUIElementSnapshot] {
        let root = try app.snapshot()
        var pending: [any XCUIElementSnapshot] = [root]
        var result: [any XCUIElementSnapshot] = []
        while let node = pending.popLast() {
            result.append(node)
            pending.append(contentsOf: node.children.reversed())
        }
        return result
    }

    func testTheChipOpensTheSheetWithProvidersBadgesStarsAndOptions() {
        let app: XCUIApplication = launch("n2-chat")
        let field: XCUIElement = any(app, "composer.field").firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        let chip: XCUIElement = app.buttons["composer.model"]
        XCTAssertTrue(chip.waitForExistence(timeout: 5), "the chip shows with the composer")
        chip.tap()
        XCTAssertTrue(app.navigationBars["Chat settings"].waitForExistence(timeout: 5))
        let provider = any(app, "modelCatalog.provider")
        let claude = provider.matching(NSPredicate(format: "label == %@", "Claude Code")).firstMatch
        XCTAssertTrue(claude.isSelected, "the current model's route starts selected")
        let models = any(app, "modelCatalog.model")
        let opus = models.matching(NSPredicate(format: "label BEGINSWITH %@", "Opus 5.5")).firstMatch
        XCTAssertTrue(opus.isSelected)
        XCTAssertFalse(opus.label.contains(", Default"))
        let sonnet = models.matching(NSPredicate(format: "label BEGINSWITH %@", "Sonnet 5.5")).firstMatch
        XCTAssertTrue(sonnet.label.contains(", Default"), "the fixture's main model is Sonnet, not the current Opus")
        let star = any(app, "modelCatalog.star").matching(NSPredicate(format: "label == %@", "Add Sonnet 5.5 to favourites")).firstMatch
        XCTAssertTrue(star.isHittable)
        star.tap()
        XCTAssertTrue(opus.isSelected, "starring another row must not choose its model")
        app.buttons["modelCatalog.favourites"].tap()
        XCTAssertEqual(models.count, 1)
        XCTAssertTrue(sonnet.label.contains("Favourite"))
        let ollama = provider.matching(NSPredicate(format: "label == %@", "Ollama")).firstMatch
        let rail = app.scrollViews["modelCatalog.rail"]
        for _ in 0..<3 {
            if ollama.isHittable { break }
            rail.swipeUp()
        }
        ollama.tap()
        XCTAssertEqual(models.count, 2, "picking a provider replaces the right-hand list")
        XCTAssertFalse(sonnet.exists)

        // The search narrows the list.
        let search: XCUIElement = app.textFields["modelCatalog.search"]
        search.tap()
        search.typeText("flash")
        XCTAssertEqual(models.count, 1, "search finds models outside the browsing route")
        let flash = models.element(boundBy: 0)
        XCTAssertTrue(flash.label.hasPrefix("DeepSeek V4.1 Flash"))
        XCTAssertTrue(flash.label.contains("OpenCode Go"), "a matched model retains its actual route")
        flash.tap()
        app.buttons["Clear the search"].tap()

        // Cancel keeps nothing of the picks.
        app.buttons["chatSettings.cancel"].tap()
        XCTAssertTrue(app.navigationBars["Chat settings"].waitForNonExistence(timeout: 2))
        XCTAssertTrue(chip.label.contains("Opus 5.5"), "Cancel discards the new model choice")
    }

    /// The composer is one row (items 1924 and 3802): + | the box with the model chip and the microphone | one round
    /// button, here the Stop of the task at work, on one centre line, each target 44 pt or more. The call is the
    /// header's. The chip is the provider's mark and a chevron; it opens the chat's grouped picker, and a pick changes
    /// the chip (its VoiceOver label names the model; see ChatListLiveUITests).
    func testTheChipSitsInTheCapsuleOpensThePickerAndAPickChangesIt() {
        let app: XCUIApplication = launch("n2-chat", defaults: ["-DotNextBotChat", "YES"])
        let chip: XCUIElement = app.buttons["composer.model"]
        XCTAssertTrue(chip.waitForExistence(timeout: 10), "the chip is in the capsule at rest")
        XCTAssertTrue(chip.label.hasPrefix("Model: Opus 5.5"), chip.label)
        let mic: XCUIElement = app.buttons["composer.mic"]
        XCTAssertTrue(mic.waitForExistence(timeout: 10), "the round button is Stop, so the microphone stands in the box")
        XCTAssertTrue(app.buttons["botChat.call"].exists, "the call stands in the header")
        let send: XCUIElement = app.buttons["composer.send"]
        let plus: XCUIElement = app.buttons["Attach"]
        for part in [chip, mic, send, plus] {
            XCTAssertGreaterThanOrEqual(part.frame.width, leastTarget, "\(part.identifier) is a 44 pt target")
            XCTAssertGreaterThanOrEqual(part.frame.height, leastTarget)
        }
        print("composer capsule: plus \(plus.frame) chip \(chip.frame) mic \(mic.frame) send \(send.frame)")
        for part in [chip, mic, plus] {
            XCTAssertLessThanOrEqual(abs(part.frame.midY - send.frame.midY), 1, "one centre line: \(part.frame) \(send.frame)")
        }
        XCTAssertLessThan(plus.frame.maxX, chip.frame.minX)
        XCTAssertLessThanOrEqual(chip.frame.maxX, mic.frame.minX + 1)
        XCTAssertLessThanOrEqual(mic.frame.maxX, send.frame.minX + 1)
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "composer-capsule"
        shot.lifetime = .keepAlways
        add(shot)

        chip.tap()
        let picker: XCUIElement = app.navigationBars["Chat settings"]
        var opened = picker.waitForExistence(timeout: 5)
        if !opened {
            print("first tap opened nothing; hittable \(chip.isHittable) frame \(chip.frame)")
            chip.tap()
            opened = picker.waitForExistence(timeout: 5)
        }
        XCTAssertTrue(opened, "the existing grouped picker")
        // A pick changes the chip of a new chat (no fixture keeps a chat's choice): ChatListLiveUITests picks a model there
        // and reads the chip's label.
        app.buttons["chatSettings.cancel"].tap()
        XCTAssertTrue(chip.waitForExistence(timeout: 5))
    }

    /// Dark and light, and the largest accessibility size: the chip stays a 44 pt target (the mark alone at AX3) and the
    /// capsule keeps its parts on one line each. The shots go to the result bundle for the report.
    func testTheCapsuleHoldsInDarkAndAtTheLargestAccessibilitySize() {
        for (name, extra) in [("dark", ["-colorScheme", "dark"]), ("ax3", ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityL"])] {
            let app: XCUIApplication = launch("n2-chat", defaults: extra)
            let chip: XCUIElement = app.buttons["composer.model"]
            XCTAssertTrue(chip.waitForExistence(timeout: 10), "\(name): the chip")
            XCTAssertGreaterThanOrEqual(chip.frame.width, leastTarget, name)
            XCTAssertGreaterThanOrEqual(chip.frame.height, leastTarget, name)
            XCTAssertLessThanOrEqual(chip.frame.maxX, app.windows.firstMatch.frame.maxX, "\(name): nothing pushed off the edge")
            XCTAssertLessThanOrEqual(app.buttons["composer.send"].frame.maxX, app.windows.firstMatch.frame.maxX, name)
            let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
            shot.name = "composer-\(name)"
            shot.lifetime = .keepAlways
            add(shot)
            app.terminate()
        }
    }

    /// The one-line capsule's chip is the mark and a chevron; once the composer expands (more than a line) the chip names the
    /// model, its level in grey after it, on the same centre line as + the microphone and send (item 1991). At the largest
    /// accessibility size the mark stays, the name may truncate and nothing is pushed off the edge.
    func testTheExpandedComposerNamesTheModelAndTheOneLineCapsuleKeepsTheMark() {
        let app: XCUIApplication = launch("n2-chat")
        let chip: XCUIElement = app.buttons["composer.model"]
        XCTAssertTrue(chip.waitForExistence(timeout: 10))
        let oneLine: CGFloat = chip.frame.width
        XCTAssertLessThan(oneLine, 70, "one line: the mark and a chevron alone, \(oneLine) pt")
        let field: XCUIElement = any(app, "composer.field").firstMatch
        // The screen may still be settling: tap, and again if the keyboard did not come.
        field.tap()
        if !app.keyboards.firstMatch.waitForExistence(timeout: 5) { field.tap() }
        field.typeText("one two three four five six seven eight nine ten eleven")
        // The layout follows the typing a moment later: wait for the chip to widen.
        for _ in 0..<50 {
            if chip.frame.width > oneLine + 60 { break }
            Thread.sleep(forTimeInterval: 0.1)
        }
        XCTAssertGreaterThan(chip.frame.width, oneLine + 60, "the expanded chip names the model: \(chip.frame)")
        XCTAssertTrue(chip.label.hasPrefix("Model: Opus 5.5"), chip.label)
        XCTAssertFalse(chip.label.contains("Claude Code"), "the provider's name is not in front of the model's: \(chip.label)")
        let mic: XCUIElement = app.buttons["composer.mic"]
        let send: XCUIElement = app.buttons["composer.send"]
        let plus: XCUIElement = app.buttons["Attach"]
        for part in [chip, mic, plus] {
            XCTAssertLessThanOrEqual(abs(part.frame.midY - send.frame.midY), 1, "one centre line: \(part.frame) \(send.frame)")
            XCTAssertGreaterThanOrEqual(part.frame.height, leastTarget)
        }
        XCTAssertLessThanOrEqual(chip.frame.maxX, mic.frame.minX + 1)
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "composer-expanded-chip"
        shot.lifetime = .keepAlways
        add(shot)
        app.terminate()

        let large: XCUIApplication = launch("n2-chat", defaults: ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXLarge"])
        let bigChip: XCUIElement = large.buttons["composer.model"]
        XCTAssertTrue(bigChip.waitForExistence(timeout: 10))
        XCTAssertGreaterThanOrEqual(bigChip.frame.height, leastTarget)
        XCTAssertLessThanOrEqual(bigChip.frame.maxX, large.windows.firstMatch.frame.maxX, "nothing pushed off the edge")
        XCTAssertLessThanOrEqual(large.buttons["composer.send"].frame.maxX, large.windows.firstMatch.frame.maxX)
        let bigShot: XCTAttachment = XCTAttachment(screenshot: large.screenshot())
        bigShot.name = "composer-expanded-chip-ax3"
        bigShot.lifetime = .keepAlways
        add(bigShot)
    }

    /// Developer mode off (item 3020, the default): the chat's settings keep the models and the approvals; the mode, goal
    /// mode, plan first, the reasoning level and fast mode are not offered.
    @MainActor
    func testDeveloperModeOffLeavesTheModelsAndTheApprovals() throws {
        let app: XCUIApplication = launch("n2-model", developerMode: false, defaults: [])
        XCTAssertTrue(app.navigationBars["Chat settings"].waitForExistence(timeout: 10))
        XCTAssertTrue(any(app, "chatSettings.approvals").firstMatch.waitForExistence(timeout: 5), "the approvals stay")
        // Read the positive and negative evidence in the same picture of the rendered sheet, not separate AX queries.
        let tree = try nodes(in: app)
        let ids = Set(tree.map { $0.identifier })
        XCTAssertTrue(ids.contains("chatSettings.approvals"), "the approvals stay in this picture")
        XCTAssertTrue(ids.contains("modelCatalog.model"), "the models stay")
        for hidden in ["chatSettings.mode", "chatSettings.goalMode", "chatSettings.planFirst", "chatSettings.reasoning", "chatSettings.once", "chatSettings.fast"] {
            XCTAssertFalse(ids.contains(hidden), "\(hidden) is developer mode's")
        }
        XCTAssertFalse(tree.contains { $0.elementType == .staticText && ($0.label == "How Dot works" || $0.identifier == "How Dot works") })
    }

    /// Mode remains a four-choice menu in Options; a chat has neither goal mode nor plan first.
    func testTheModeAndGoalModeArePickedAtTheTopOfTheChatsSettings() {
        for scheme in ["light", "dark"] {
            let app: XCUIApplication = launch("n2-model", defaults: ["-colorScheme", scheme])
            XCTAssertTrue(app.navigationBars["Chat settings"].waitForExistence(timeout: 10), scheme)
            let mode: XCUIElement = any(app, "chatSettings.mode").firstMatch
            for _ in 0..<4 {
                if mode.isHittable { break }
                app.swipeUp()
            }
            XCTAssertTrue(mode.waitForExistence(timeout: 3), "\(scheme): the mode's row is in Options")
            XCTAssertEqual(mode.value as? String, "Auto", "a new chat's words settle its mode")
            XCTAssertGreaterThanOrEqual(mode.frame.height, leastTarget)
            let goal: XCUIElement = app.switches["chatSettings.goalMode"]
            XCTAssertTrue(goal.exists, "\(scheme): goal mode for any mode but a chat")
            XCTAssertGreaterThanOrEqual(goal.frame.height, leastTarget)
            XCTAssertTrue(app.staticTexts["Keep working until the goal is reached"].exists, "what goal mode does, under its name")
            XCTAssertTrue(any(app, "chatSettings.planFirst").firstMatch.exists)

            mode.tap()
            let research: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Research")).firstMatch
            XCTAssertTrue(research.waitForExistence(timeout: 3), "\(scheme): the menu of modes opened")
            // UIKit draws a menu item's second line but keeps it out of the tree XCUITest reads (VoiceOver reads it as the
            // item's hint), so what each mode does is seen by the item's height: a one-line item is about 44 pt tall.
            XCTAssertGreaterThan(research.frame.height, 60, "each mode says what it does under its name: \(research.frame)")
            let menu: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
            menu.name = "chat-settings-mode-menu-\(scheme)"
            menu.lifetime = .keepAlways
            add(menu)
            research.tap()
            XCTAssertEqual(mode.value as? String, "Research")
            let before: String = goal.value as? String ?? ""
            goal.tap()
            XCTAssertNotEqual(goal.value as? String, before, "the switch turns")
            let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
            shot.name = "chat-settings-how-dot-works-\(scheme)"
            shot.lifetime = .keepAlways
            add(shot)

            // A chat has no goal mode and writes no plan: both rows go.
            mode.tap()
            let chat: XCUIElement = app.buttons.matching(NSPredicate(format: "label == %@ OR label BEGINSWITH %@", "Chat", "Chat,")).firstMatch
            XCTAssertTrue(chat.waitForExistence(timeout: 3))
            chat.tap()
            XCTAssertEqual(mode.value as? String, "Chat")
            XCTAssertTrue(goal.waitForNonExistence(timeout: 3), "\(scheme): a chat has no goal mode")
            XCTAssertFalse(any(app, "chatSettings.planFirst").firstMatch.exists, "nor plan first")
            app.terminate()
        }
    }

    /// At the largest accessibility size the mode's row stacks its value under its name and stays a 44 pt target.
    func testTheModesRowHoldsAtTheLargestAccessibilitySize() {
        let app: XCUIApplication = launch("n2-model", defaults: ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXLarge"])
        let mode: XCUIElement = any(app, "chatSettings.mode").firstMatch
        for _ in 0..<6 {
            if mode.isHittable { break }
            app.swipeUp()
        }
        XCTAssertTrue(mode.waitForExistence(timeout: 10))
        XCTAssertGreaterThanOrEqual(mode.frame.height, leastTarget)
        XCTAssertLessThanOrEqual(mode.frame.maxX, app.windows.firstMatch.frame.maxX, "nothing pushed off the edge")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "chat-settings-how-dot-works-ax3"
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// The owner's report of 2026-11-27: fast mode shows only for a model that has it (no greyed switch), the level is a
    /// menu of the chosen model's own levels in full words, and the approvals are an inline menu in the same card
    /// (item 3568 slice 2: no page is pushed).
    func testFastModeShowsOnlyForAModelWithItAndTheLevelAndApprovalsArePicked() {
        let app: XCUIApplication = launch("n2-model")
        XCTAssertTrue(app.navigationBars["Chat settings"].waitForExistence(timeout: 10))
        let fast: XCUIElement = any(app, "chatSettings.fast").firstMatch
        let sonnet: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier == 'modelCatalog.model' AND label BEGINSWITH %@", "Sonnet 5.5")).firstMatch
        for _ in 0..<4 {
            if sonnet.isHittable { break }
            app.swipeUp()
        }
        sonnet.tap()
        let picked = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isSelected == true"), object: sonnet)
        XCTAssertEqual(XCTWaiter.wait(for: [picked], timeout: 3), .completed, "the choice has taken effect")
        XCTAssertFalse(fast.exists, "Sonnet has no fast mode: the row is not there")
        XCTAssertFalse(app.staticTexts["This model has no fast mode."].exists)
        app.buttons.matching(NSPredicate(format: "identifier == 'modelCatalog.model' AND label BEGINSWITH %@", "Opus 5.5")).firstMatch.tap()
        for _ in 0..<4 {
            if fast.isHittable { break }
            app.swipeUp()
        }
        XCTAssertTrue(fast.waitForExistence(timeout: 3), "Opus has it")
        XCTAssertTrue(fast.isEnabled)

        // The level is a menu of the chosen model's own levels, each in full words.
        let reasoning: XCUIElement = any(app, "chatSettings.reasoning").firstMatch
        for _ in 0..<4 {
            if reasoning.isHittable { break }
            app.swipeDown()
        }
        reasoning.tap()
        let high: XCUIElement = app.buttons["High"].firstMatch
        XCTAssertTrue(high.waitForExistence(timeout: 3), "the menu of levels opened")
        high.tap()
        XCTAssertEqual(reasoning.value as? String, "High", "the row says the level picked")

        let approvals: XCUIElement = any(app, "chatSettings.approvals").firstMatch
        for _ in 0..<3 {
            if approvals.isHittable { break }
            app.swipeUp()
        }
        approvals.tap()
        let yolo: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Ask only to pay")).firstMatch
        XCTAssertTrue(yolo.waitForExistence(timeout: 3), "the approvals menu opened in place")
        yolo.tap()
        XCTAssertFalse(app.navigationBars["Approvals"].exists, "no approvals page is pushed")
        XCTAssertEqual(approvals.value as? String, "Ask only to pay", "the row says the approval mode picked")
        XCTAssertTrue(app.buttons["chatSettings.done"].isEnabled)
    }

    /// No word of the level is cut, at the default size and at the largest accessibility size: the row lies whole inside
    /// the window and every choice of its menu whole across it (the menu scrolls at AX3), one item per level with the full
    /// word. Shots of each, light and dark,
    /// go to the result bundle for the report.
    @MainActor
    func testNoLevelIsCutAtTheDefaultSizeOrAtAX3() throws {
        for (name, extra) in [
            ("default", [String]()), ("dark", ["-colorScheme", "dark"]),
            ("ax3", ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]),
        ] {
            let app: XCUIApplication = launch("n2-model", defaults: extra)
            XCTAssertTrue(app.navigationBars["Chat settings"].waitForExistence(timeout: 10), name)
            let window: CGRect = app.windows.firstMatch.frame
            let reasoning: XCUIElement = any(app, "chatSettings.reasoning").firstMatch
            for _ in 0..<6 {
                guard reasoning.exists else {
                    app.swipeUp()
                    continue
                }
                let row: CGRect = reasoning.frame
                if row.maxY <= window.minY {
                    app.swipeDown()
                } else if row.minY >= window.maxY {
                    app.swipeUp()
                } else {
                    // AX3 can expose a hit point before the whole row has scrolled into view. Once the row
                    // crosses an edge, use a short drag so a full swipe cannot send it past the opposite edge.
                    let below: Bool = row.maxY > window.maxY
                    let above: Bool = row.minY < window.minY
                    guard below || above else { break }
                    let lower: XCUICoordinate = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.66))
                    let upper: XCUICoordinate = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.38))
                    (below ? lower : upper).press(forDuration: 0.1, thenDragTo: below ? upper : lower, withVelocity: .slow, thenHoldForDuration: 0.3)
                }
            }
            XCTAssertTrue(reasoning.isHittable, "\(name): the level row")
            XCTAssertGreaterThanOrEqual(reasoning.frame.height, leastTarget, name)
            XCTAssertTrue(window.contains(reasoning.frame), "\(name): the row lies inside the window: \(reasoning.frame)")
            let page: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
            page.name = "chat-settings-\(name)"
            page.lifetime = .keepAlways
            add(page)
            reasoning.tap()
            XCTAssertTrue(app.buttons["Low"].firstMatch.waitForExistence(timeout: 3), "\(name): the level menu opened")
            let menuTree = try nodes(in: app)
            for level in ["Low", "Medium", "High", "Extra high", "Max"] {
                guard let item = menuTree.first(where: { $0.elementType == .button && ($0.identifier == level || $0.label == level) }) else {
                    XCTFail("\(name): \(level) in the menu")
                    continue
                }
                XCTAssertEqual(item.label, level, "\(name): the full word")
                // Whole across the window; at AX3 the system's menu scrolls, so a level may stand below its foot.
                XCTAssertTrue(
                    item.frame.minX >= window.minX && item.frame.maxX <= window.maxX, "\(name): \(level) lies whole across the window: \(item.frame)")
            }
            let menu: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
            menu.name = "chat-settings-levels-\(name)"
            menu.lifetime = .keepAlways
            add(menu)
            app.terminate()
        }
    }

    /// The rail and model targets do not overlap; the search stays at the foot and row controls remain 44 pt.
    func testTheSheetMeasuresToTheDesignBar() {
        let app: XCUIApplication = launch("n2-model")
        XCTAssertTrue(app.navigationBars["Chat settings"].waitForExistence(timeout: 10))
        let window: CGRect = app.windows.firstMatch.frame
        let route = any(app, "modelCatalog.provider").matching(NSPredicate(format: "label == %@", "OpenCode Go")).firstMatch
        XCTAssertTrue(route.waitForExistence(timeout: 3))
        route.tap()
        let rows = any(app, "modelCatalog.model").allElementsBoundByIndex.filter { $0.isHittable }
        XCTAssertEqual(rows.count, 2, "two ordinary rows in the fixture's route")
        let heights = rows.map { $0.frame.height }
        XCTAssertLessThanOrEqual((heights.max() ?? 0) - (heights.min() ?? 0), 1)
        let rail = app.buttons["modelCatalog.favourites"]
        XCTAssertGreaterThanOrEqual(rail.frame.width, leastTarget)
        let panel = app.scrollViews["modelCatalog.results"]
        XCTAssertLessThanOrEqual(abs((rail.frame.minX - window.minX) - (window.maxX - panel.frame.maxX)), 1, "equal outer insets")
        for row in rows {
            XCTAssertGreaterThanOrEqual(row.frame.height, leastTarget)
            XCTAssertLessThanOrEqual(rail.frame.maxX, row.frame.minX)
            XCTAssertLessThanOrEqual(row.frame.maxX, window.maxX)
        }
        let stars = any(app, "modelCatalog.star").allElementsBoundByIndex.filter { $0.isHittable }
        XCTAssertEqual(stars.count, rows.count)
        XCTAssertTrue(stars.allSatisfy { $0.frame.width >= 44 && $0.frame.height >= 44 })
        XCTAssertGreaterThanOrEqual(panel.frame.height, 140, "the panel fills the height the card and search leave: \(panel.frame)")
        let approvals: XCUIElement = any(app, "chatSettings.approvals").firstMatch
        let hidden: XCUIElement = any(app, "chatSettings.manageHidden").firstMatch
        XCTAssertTrue(approvals.exists && hidden.exists, "approvals and hidden models stand in the Options card")
        XCTAssertGreaterThan(approvals.frame.minY, panel.frame.maxY - 1, "the card stands below the panel")
        XCTAssertGreaterThan(hidden.frame.minY, approvals.frame.maxY - 1, "hidden models are the card's last row")
        let search: XCUIElement = app.textFields["modelCatalog.search"]
        let header: XCUIElement = app.staticTexts["Options"]
        for _ in 0..<3 {
            if hidden.isHittable { break }
            // A short sheet scrolls as a whole: drag the card's header, not the panel's list, which scrolls by itself, nor
            // a menu's row, which keeps a finger that rests on it first.
            let from: XCUICoordinate = header.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
            from.press(forDuration: 0.1, thenDragTo: from.withOffset(CGVector(dx: 0, dy: -160)), withVelocity: .slow, thenHoldForDuration: 0.2)
        }
        XCTAssertTrue(hidden.isHittable, "the card's last row can be reached")
        XCTAssertLessThan(hidden.frame.maxY, search.frame.minY, "the card never stands under the search")
        let filter: XCUIElement = app.buttons["modelCatalog.filter"]
        print("design-bar search: \(search.frame) filter \(filter.frame)")
        XCTAssertLessThanOrEqual(abs(search.frame.midY - filter.frame.midY), 1, "the filter and the search field share a centre line")
        XCTAssertGreaterThanOrEqual(filter.frame.height, leastTarget)
        XCTAssertGreaterThan(search.frame.midY, rows.map { $0.frame.midY }.max() ?? 0)
    }

    func testGeneralDictationFooterFollowsTheChosenDestination() {
        for (destination, expected, other) in [
            ("mac", "With Mac dictation, audio goes to your paired Mac for transcription.", "Dictation writes your words on this iPhone; no audio leaves it."),
            ("device", "Dictation writes your words on this iPhone; no audio leaves it.", "With Mac dictation, audio goes to your paired Mac for transcription."),
        ] {
            let app = launch("settings-general", defaults: ["-voice.transcribeOn", destination])
            XCTAssertTrue(app.navigationBars["General"].waitForExistence(timeout: 10))
            let note = app.staticTexts[expected]
            for _ in 0..<7 where !note.isHittable { app.swipeUp() }
            XCTAssertTrue(note.isHittable, destination)
            XCTAssertFalse(app.staticTexts[other].exists, destination)
            app.terminate()
        }
    }

    func testTheVoicePageOffersWhereToTranscribeAndTheMicrophonesInOrder() {
        let app: XCUIApplication = launch("settings-voice")
        XCTAssertTrue(app.navigationBars["Voice"].waitForExistence(timeout: 10))
        let device: XCUIElement = any(app, "voice.device").firstMatch
        let mac: XCUIElement = any(app, "voice.mac").firstMatch
        XCTAssertTrue(device.exists)
        if !device.isSelected { device.tap() }
        XCTAssertTrue(device.isSelected, "this phone is a choice")
        mac.tap()
        XCTAssertTrue(mac.isSelected)
        device.tap()
        // The microphones are the page's last section, and the list draws only what is near the screen: the call's
        // choices above (item 3952) put the last of them below it.
        let last: XCUIElement = any(app, "voice.mic").matching(NSPredicate(format: "label BEGINSWITH %@", "CarPlay")).firstMatch
        for _ in 0..<4 {
            if last.exists { break }
            app.swipeUp()
        }
        // The list adds a handle of its own to each row, named "Drag" or, on a newer iOS, not at all: only the rows' own
        // labels are compared.
        let mics: [String] = any(app, "voice.mic").allElementsBoundByIndex.map { $0.label }.filter { $0 != "Drag" && !$0.isEmpty }
        XCTAssertEqual(mics.map { $0.components(separatedBy: ",").first ?? "" }, ["Other wired", "Other Bluetooth", "Built-in microphone", "CarPlay"])
    }
}
