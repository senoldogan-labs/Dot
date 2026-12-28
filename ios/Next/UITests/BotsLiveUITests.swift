import XCTest

/// The bots of the home against a throwaway daemon (PLAN §27, items 1881-1885; `scripts/e2e_bots.sh`): a bot made from
/// the home greets in its chat, its header's menu opens its profile, and the floating bar opens the Settings root (item 3615). The
/// script checks on the daemon's side that the agent was made and its first meeting ran. Skipped unless the script
/// names the daemon (`DOTNEXT_E2E_HOST`, `DOTNEXT_E2E_KEY`). With `DOTNEXT_SHOTS` it keeps a shot of each screen.
@MainActor
final class BotsLiveUITests: XCTestCase {
    private func launch() throws -> XCUIApplication {
        try launch(extra: ["-AppleLanguages", "(en)", "-AppleLocale", "en_US"])
    }

    private func launch(extra: [String]) throws -> XCUIApplication {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        guard let host = environment["DOTNEXT_E2E_HOST"], let key = environment["DOTNEXT_E2E_KEY"] else {
            throw XCTSkip("run by scripts/e2e_bots.sh against a throwaway daemon")
        }
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "home", "-DotNextHost", host, "-DotNextKey", key] + extra
        app.launch()
        return app
    }

    private func shot(_ app: XCUIApplication, _ name: String) {
        let attachment: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    /// The field an identifier names, whichever kind the system reports it as (a multi-line one may be either), waited
    /// for rather than guessed: the page or the sheet it lives in may still be arriving.
    private func field(_ app: XCUIApplication, _ identifier: String, timeout: TimeInterval = 10) -> XCUIElement {
        let textField: XCUIElement = app.textFields[identifier]
        if textField.waitForExistence(timeout: timeout) { return textField }
        return app.textViews[identifier]
    }

    /// New bot and New group chat stand at the top of New chat (item 3951): a tap on Home's write button opens it, then
    /// the row is tapped.
    private func openWritePicker(_ app: XCUIApplication) {
        let write: XCUIElement = app.buttons["home.write"]
        XCTAssertTrue(write.waitForExistence(timeout: 20), "Home's write button")
        write.tap()
        XCTAssertTrue(app.buttons["home.newBot"].waitForExistence(timeout: 10), "the write picker's New bot row")
    }

    /// Settings is a root of the floating bar (item 3615): its button is a 44 pt target named Settings, and a
    /// tap stands on the Settings root itself — selected, with no sheet and no close button.
    func testSettingsIsARootOfTheFloatingBar() throws {
        let app: XCUIApplication = try launch()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 60), "Dot's plain row pinned at the top of All")
        let settings: XCUIElement = app.buttons["home.tab.settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 10), "the Settings root of the floating bar")
        XCTAssertEqual(settings.label, "Settings")
        XCTAssertGreaterThanOrEqual(settings.frame.height, leastTarget, "a 44 pt target")
        XCTAssertTrue(app.buttons["home.tab.chats"].isSelected, "Chats stands first")
        shot(app, "home-tab-bar")
        settings.tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Access")).firstMatch.waitForExistence(timeout: 30), "the Settings root")
        XCTAssertTrue(settings.isSelected, "Settings stands chosen")
        XCTAssertFalse(app.buttons["settings.close"].exists, "no sheet, no close button")
        app.buttons["home.tab.chats"].tap()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 10), "back on Chats")
    }

    /// Starts a chat with Dot on the throwaway daemon, as the Mac or a code review would (`POST /api/runs`).
    private func startDotChat(_ goal: String) throws {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        let host: String = try XCTUnwrap(environment["DOTNEXT_E2E_HOST"])
        let key: String = try XCTUnwrap(environment["DOTNEXT_E2E_KEY"])
        var request: URLRequest = URLRequest(url: try XCTUnwrap(URL(string: host + "/api/runs")))
        request.httpMethod = "POST"
        request.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let body: [String: Any] = [
            "goal": goal, "key": "k-\(UUID().uuidString)", "attachments": [String](), "mode": "task", "standing": false, "speed": "standard",
            "plan_first": false,
        ]
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let done: XCTestExpectation = expectation(description: "the daemon took the chat")
        nonisolated(unsafe) var status: Int = 0
        URLSession.shared.dataTask(with: request) { _, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode ?? 0
            done.fulfill()
        }.resume()
        wait(for: [done], timeout: 15)
        XCTAssertTrue((200..<300).contains(status), "POST /api/runs: \(status)")
    }

    /// The owner's build 6 (item 1923): while they read one of Dot's chats, a code review started a new chat under Dot
    /// and the open screen jumped to it. A newer chat of the bot only shows in the list; the open one stays.
    func testANewChatOfDotNeverReplacesTheOneOpen() throws {
        try startDotChat("hello: the chat the owner reads")
        let app: XCUIApplication = try launch(extra: ["-AppleLanguages", "(en)", "-AppleLocale", "en_US", "-showMascot", "YES"])
        let dot: XCUIElement = app.buttons["home.bot.dot"]
        XCTAssertTrue(dot.waitForExistence(timeout: 60))
        dot.tap()
        let reading: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'the chat the owner reads'")).firstMatch
        XCTAssertTrue(reading.waitForExistence(timeout: 30), "Dot's chat opens")
        // Item 3287: the header shows Dot's mascot (`botChat.pill`), so the chat's top shows no second Dot face and
        // name (`chat.hero`), and no unread count stands beside Back (`botChat.unread`).
        XCTAssertTrue(app.buttons["botChat.pill"].waitForExistence(timeout: 10), "the mascot in Dot's header")
        XCTAssertFalse(app.descendants(matching: .any)["chat.hero"].exists, "no second Dot face under the mascot")
        XCTAssertFalse(app.descendants(matching: .any)["botChat.unread"].exists, "no unread count beside Back")
        try startDotChat("hello: a newer chat that starts meanwhile")
        let newer: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'a newer chat that starts meanwhile'")).firstMatch
        XCTAssertFalse(newer.waitForExistence(timeout: 12), "the newer chat does not take the screen")
        XCTAssertTrue(reading.exists, "the chat the owner reads stays open")
    }

    func testABotMadeFromTheHomeGreetsAndItsMenuProfileAndTheSettingsSheetOpen() throws {
        let app: XCUIApplication = try launch()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 20), "Dot's plain row pinned at the top of All")
        XCTAssertFalse(app.tabBars.firstMatch.exists, "no tab bar")
        shot(app, "home")

        openWritePicker(app)
        app.buttons["home.newBot"].tap()
        let name: XCUIElement = app.textFields["newBot.name"]
        XCTAssertTrue(name.waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["newBot.import"].isHittable, "the form opens at its top (item 3942)")
        name.tap()
        name.typeText("Scout")
        let does: XCUIElement = app.textFields["newBot.does"].exists ? app.textFields["newBot.does"] : app.textViews["newBot.does"]
        does.tap()
        does.typeText("Watch the market and tell me each morning")
        shot(app, "new-bot")
        // Create with the instructions left empty has the Mac write them (item 2150): they are shown to be read and
        // edited, and the next Create saves the bot.
        app.buttons["newBot.create"].tap()
        let instructions: XCUIElement = app.descendants(matching: .any)["newBot.instructions"]
        let written: XCTestExpectation = expectation(for: NSPredicate(format: "value CONTAINS %@", "Way of working"), evaluatedWith: instructions)
        wait(for: [written], timeout: 30)
        shot(app, "new-bot-instructions")
        app.buttons["newBot.create"].tap()

        // Its chat opens under its header: the pill with its name, and it greets first.
        let pill: XCUIElement = app.buttons["Scout"]
        XCTAssertTrue(pill.waitForExistence(timeout: 30), "the bot's pill in its chat header")
        // The composer is a text field or a text view by its size; either counts.
        let field: XCUIElement = app.descendants(matching: .any)["composer.field"]
        XCTAssertTrue(field.waitForExistence(timeout: 60), "the composer of the bot's chat")
        sleep(3)
        shot(app, "bot-chat")
        // Item 3287: another bot's chat keeps its hero at the top; only a chat with Dot under its mascot drops it.
        let transcript: XCUIElement = app.scrollViews["chat.transcript"]
        if transcript.exists {
            for _ in 0..<3 { transcript.swipeDown() }
        }
        XCTAssertTrue(
            app.descendants(matching: .any)["chat.hero"].waitForExistence(timeout: 10),
            "another bot's chat keeps its face and name at the top")

        // Start fresh in the menu (item 2609) leaves the bot's one chat for an empty one in place, under the same header and
        // with no ✕, the bot's face and name centred above the composer; its first message goes to the bot, in the same
        // screen, and starts the bot's new main chat. There is no New chat.
        app.buttons["More"].tap()
        XCTAssertFalse(app.buttons["New chat"].exists, "a bot has one chat")
        app.buttons["Start fresh"].tap()
        let greeting: XCUIElement = app.descendants(matching: .any)["newChat.greeting"]
        XCTAssertTrue(greeting.waitForExistence(timeout: 10), "the bot's face and name in its empty chat")
        XCTAssertFalse(app.buttons["Close"].exists, "a pushed chat, not a sheet with a ✕")
        let bar: XCUIElement = app.navigationBars.firstMatch
        XCTAssertTrue(app.buttons["Scout"].exists, "the bot's pill stays in the header")
        XCTAssertTrue(app.buttons["More"].isHittable, "and its ⋯ menu")
        let newField: XCUIElement = app.descendants(matching: .any)["composer.field"]
        XCTAssertTrue(newField.waitForExistence(timeout: 10))
        XCTAssertFalse(
            app.descendants(matching: .any)["chatStarters"].exists, "an empty chat offers no suggestion cards (item 3308)")
        XCTAssertEqual(greeting.frame.midX, app.windows.firstMatch.frame.midX, accuracy: 1, "centred across")
        let above: CGFloat = greeting.frame.minY - bar.frame.maxY
        let below: CGFloat = newField.frame.minY - greeting.frame.maxY
        XCTAssertGreaterThan(above, 0)
        XCTAssertGreaterThan(below, 0)
        // The composer's own padding lies between the field and the space the greeting is centred in.
        XCTAssertEqual(above, below, accuracy: 60, "centred down: \(above) above, \(below) below")
        shot(app, "bot-new-chat")
        // The screen may still be settling: tap once it can take the tap, again if the keyboard did not come.
        XCTAssertTrue(NSPredicate(format: "isHittable == true").evaluate(with: newField) || newField.waitForExistence(timeout: 5))
        newField.tap()
        if !app.keyboards.firstMatch.waitForExistence(timeout: 5) { newField.tap() }
        newField.typeText("Hello from a new chat")
        app.buttons["composer.send"].tap()
        XCTAssertTrue(app.staticTexts["You: Hello from a new chat"].waitForExistence(timeout: 20), "the first message opens the chat in place, the owner's bubble named for VoiceOver")

        // Swipe to quote (item 1972): the message pulled to the right becomes a chip above the text; sent, the message
        // carries it as a "> quote" and the chat shows it as one. The swipe starts away from the screen's edge.
        let chatField: XCUIElement = app.descendants(matching: .any)["composer.field"]
        XCTAssertTrue(chatField.waitForExistence(timeout: 30), "the chat itself, with its composer")
        let said: XCUIElement = app.scrollViews.staticTexts["You: Hello from a new chat"]
        XCTAssertTrue(said.waitForExistence(timeout: 10))
        let origin: XCUICoordinate = app.coordinate(withNormalizedOffset: .zero)
        let from: CGVector = CGVector(dx: said.frame.midX - 40, dy: said.frame.midY)
        origin.withOffset(from).press(forDuration: 0.1, thenDragTo: origin.withOffset(CGVector(dx: from.dx + 160, dy: from.dy)))
        let chip: XCUIElement = app.descendants(matching: .any)["composer.quote"]
        XCTAssertTrue(chip.waitForExistence(timeout: 10), "the swipe put the message in the composer as a quote")
        XCTAssertTrue(chip.label.contains("Hello from a new chat"), chip.label)
        XCTAssertGreaterThanOrEqual(app.buttons["composer.quote.remove"].frame.height, leastTarget)
        shot(app, "bot-quote")
        chatField.tap()
        chatField.typeText("Say it again")
        app.buttons["composer.send"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["message.quote"].waitForExistence(timeout: 20), "the sent message shows its quote")
        XCTAssertFalse(chip.exists, "the chip went with the message")
        // Start fresh pushed nothing (item 2609): the screen is the bot's one chat, its new main chat, with no way back
        // to an earlier one but its profile's chats.
        XCTAssertTrue(pill.exists, "still the bot's chat under its header")

        app.buttons["More"].tap()
        XCTAssertTrue(app.buttons["Find in chat"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Share as template…"].exists)
        XCTAssertTrue(app.buttons["Start fresh"].exists, "the new main chat can be left again")
        shot(app, "bot-menu")
        app.buttons["View profile"].tap()
        XCTAssertTrue(app.buttons["profile.routines"].waitForExistence(timeout: 10), "the bot's profile")
        XCTAssertTrue(app.staticTexts["Watch the market and tell me each morning"].exists, "its role")
        shot(app, "profile")

        // The profile as Grok's (item 1963): Library and Computer, Set up the bot with Routines "N on", a Notifications
        // switch, and Edit under the avatar and the name.
        let library: XCUIElement = app.buttons["profile.library"]
        let computer: XCUIElement = app.buttons["profile.computer"]
        let edit: XCUIElement = app.buttons["profile.edit"]
        XCTAssertTrue(library.exists && computer.exists && edit.exists)
        XCTAssertTrue(computer.label.contains("Idle") || computer.label.contains("Working"), "the bot's computer says what it does: \(computer.label)")
        // The count comes with the schedules' read, a moment after the page.
        let routinesOn: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label CONTAINS %@", "0 on"), object: app.buttons["profile.routines"])
        XCTAssertEqual(XCTWaiter.wait(for: [routinesOn], timeout: 10), .completed, app.buttons["profile.routines"].label)
        XCTAssertTrue(app.descendants(matching: .any)["profile.notifications"].exists)
        XCTAssertLessThanOrEqual(abs(library.frame.height - computer.frame.height), 1, "rows of one kind are identical")
        XCTAssertLessThanOrEqual(abs(edit.frame.midX - app.windows.firstMatch.frame.midX), 1, "Edit sits under the avatar, centred")
        XCTAssertGreaterThanOrEqual(edit.frame.height, leastTarget)

        // Its Activity is the real page, scoped to its work (item 2022), not a "next version" placeholder.
        app.buttons["profile.activity"].tap()
        XCTAssertTrue(app.navigationBars["Activity"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.staticTexts["Activity comes in the next version"].exists)
        shot(app, "profile-activity")
        app.navigationBars["Activity"].buttons.firstMatch.tap()
        XCTAssertTrue(edit.waitForExistence(timeout: 10), "back on the profile")

        edit.tap()
        let nameField: XCUIElement = app.textFields["botEdit.name"]
        XCTAssertTrue(nameField.waitForExistence(timeout: 10), "the edit page")
        XCTAssertEqual(nameField.value as? String, "Scout")
        XCTAssertEqual(app.textFields["botEdit.role"].value as? String, "Watch the market and tell me each morning", "its role, editable here (item 3515)")
        XCTAssertTrue(app.textViews["botEdit.instructions"].exists || app.textFields["botEdit.instructions"].exists, "its instructions, editable here")
        XCTAssertTrue(app.textViews["botEdit.refuses"].exists || app.textFields["botEdit.refuses"].exists, "what it never does, editable here (item 3857)")
        XCTAssertFalse(app.buttons["botEdit.done"].isEnabled, "nothing changed yet")
        app.buttons["botEdit.avatar"].tap()
        let cloud: XCUIElement = app.buttons["avatar.shape.cloud"]
        XCTAssertTrue(cloud.waitForExistence(timeout: 10))
        XCTAssertGreaterThanOrEqual(cloud.frame.height, leastTarget)
        cloud.tap()
        app.buttons["avatar.colour.teal"].tap()
        shot(app, "bot-avatar")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.buttons["botEdit.done"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["botEdit.done"].isEnabled, "a new look is a change")
        shot(app, "bot-edit")
        app.buttons["botEdit.done"].tap()
        XCTAssertTrue(app.buttons["profile.edit"].waitForExistence(timeout: 10), "Done keeps it and goes back to the profile")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(pill.waitForExistence(timeout: 10))
        app.navigationBars.buttons.element(boundBy: 0).tap()

        // The home lists the bot; the Settings root opens from the floating bar (item 3615).
        let scout: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@ AND label BEGINSWITH %@", "home.bot.", "Scout")).firstMatch
        XCTAssertTrue(scout.waitForExistence(timeout: 10), "the new bot on the home")
        shot(app, "home-with-bot")
        app.buttons["home.tab.settings"].tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Access")).firstMatch.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["More settings are in Dot Pair on your Mac."].exists || app.scrollViews.staticTexts["More settings are in Dot Pair on your Mac."].exists)
        shot(app, "settings-root")
        app.buttons["home.tab.chats"].tap()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 10))
    }

    // MARK: A bot's profile (the daemon seeds Scribe with `--seed-work`)

    /// Opens Scribe's profile from the home: its chat, then the pill in the header.
    private func openScribeProfile(_ app: XCUIApplication) {
        let scribe: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@ AND label BEGINSWITH %@", "home.bot.", "Scribe")).firstMatch
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 60), "the home")
        // The bots stand under the group chats, in a lazy list: at the largest sizes Scribe's row is made once scrolled to.
        for _ in 0..<8 where !scribe.waitForExistence(timeout: 3) { app.swipeUp() }
        XCTAssertTrue(scribe.exists, "Scribe, the seeded bot, on the home")
        scribe.tap()
        let pill: XCUIElement = app.buttons["botChat.pill"]
        if !pill.waitForExistence(timeout: 30) { shot(app, "no-pill") }
        XCTAssertTrue(pill.exists, "Scribe's chat header")
        app.openProfileFromName()
        XCTAssertTrue(app.buttons["profile.routines"].waitForExistence(timeout: 20), "the profile")
    }

    private func waitForLabel(_ element: XCUIElement, containing text: String, timeout: TimeInterval) {
        let expectation: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label CONTAINS %@", text), object: element)
        XCTAssertEqual(XCTWaiter.wait(for: [expectation], timeout: timeout), .completed, "\(element.identifier): \(element.label)")
    }

    /// Items 2286 and 2287: the templates hold the catalogue under Dot's own, a search narrows them, and a catalogue
    /// bot's page says where it comes from; Import reads pasted instructions into the new bot's form, its actions shown
    /// and every action off. Nothing is made.
    func testTheTemplatesShowTheCatalogueAndImportFillsTheNewBotForm() throws {
        let app: XCUIApplication = try launch()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 20), "Dot's plain row pinned at the top of All")
        openWritePicker(app)
        app.buttons["home.newBot"].tap()

        let importRow: XCUIElement = app.buttons["newBot.import"]
        XCTAssertTrue(importRow.waitForExistence(timeout: 10))
        importRow.tap()
        let text: XCUIElement = app.textViews["import.text"].exists ? app.textViews["import.text"] : app.textFields["import.text"]
        XCTAssertTrue(text.waitForExistence(timeout: 10))
        text.tap()
        text.typeText("You are Brand Pulse, a bot that reads public mentions of the brand on the web and drafts a short digest.")
        shot(app, "import")
        app.buttons["import.read"].tap()
        let every: XCUIElement = app.switches["newBot.everyAction"]
        XCTAssertTrue(every.waitForExistence(timeout: 20), "the form, filled, shows the draft's actions")
        XCTAssertEqual(every.value as? String, "0", "every action is off: the draft's actions only")
        shot(app, "import-form")

        let templates: XCUIElement = app.buttons["newBot.templates"]
        XCTAssertTrue(templates.waitForExistence(timeout: 10))
        templates.tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'template.'")).firstMatch.waitForExistence(timeout: 20))
        let search: XCUIElement = app.searchFields.firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 10), "a search over the ready-made bots")
        search.tap()
        search.typeText("mergisi")
        let catalogued: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'template.agb-'")).firstMatch
        XCTAssertTrue(catalogued.waitForExistence(timeout: 10), "a catalogue bot of awesome-grokbot")
        XCTAssertFalse(app.buttons["template.copy-editor"].exists, "the search leaves Dot's own that do not hold it")
        shot(app, "catalogue")
        catalogued.tap()
        XCTAssertTrue(app.buttons["template.source"].waitForExistence(timeout: 10), "where its words come from")
        shot(app, "catalogue-template")
    }

    /// Item 2688, the phone's half of 2684: a sentence at the head of the ready-made bots finds the bots that fit it, and
    /// Make a bot for just this asks the one-job bot's questions and opens the new bot's form with the name the fast
    /// model proposed and with the sentence and the answers as what it should do. Only that form's Create makes a bot,
    /// and this test never presses it: the script checks none was made. The scripted fast model answers the match.
    func testASentenceAtTheHeadOfTheTemplatesFindsBotsAndOpensTheNewBotFilled() throws {
        let app: XCUIApplication = try launch()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 20), "Dot's plain row pinned at the top of All")
        openWritePicker(app)
        app.buttons["home.newBot"].tap()
        let templates: XCUIElement = app.buttons["newBot.templates"]
        XCTAssertTrue(templates.waitForExistence(timeout: 10))
        templates.tap()

        let need: XCUIElement = field(app, "templates.need", timeout: 20)
        XCTAssertTrue(need.exists, "the box at the head of the ready-made bots")
        need.tap()
        need.typeText("Every morning, tell me which emails need a reply")
        let find: XCUIElement = app.buttons["templates.need.find"]
        for _ in 0..<4 where !find.isHittable { app.swipeUp() }
        find.tap()
        let pick: XCUIElement = app.buttons["templates.need.pick.copy-editor"]
        XCTAssertTrue(pick.waitForExistence(timeout: 30), "the ready-made bot the scripted fast model picked")
        XCTAssertTrue(app.buttons["templates.need.pick.research-desk"].waitForExistence(timeout: 10), "the other bot it picked")
        XCTAssertTrue(pick.label.contains("It polishes the draft you describe."), "its line on why: \(pick.label)")
        shot(app, "need-picks")

        let make: XCUIElement = app.buttons["templates.need.make"]
        for _ in 0..<4 where !make.isHittable { app.swipeUp() }
        make.tap()
        let question: XCUIElement = field(app, "needJob.question.0")
        XCTAssertTrue(question.exists, "the one-job bot's questions")
        XCTAssertTrue(app.staticTexts["Which inbox?"].exists && app.staticTexts["How often?"].exists, "both questions the fast model asked")
        XCTAssertTrue(
            app.staticTexts["Never type a password, a code, a card number or an account number here."].exists,
            "the line that no secret goes here")
        question.tap()
        question.typeText("Work")
        shot(app, "need-questions")
        app.buttons["needJob.continue"].tap()

        let name: XCUIElement = app.textFields["newBot.name"]
        XCTAssertTrue(name.waitForExistence(timeout: 20), "the new bot's form, opened filled")
        XCTAssertEqual(name.value as? String, "Inbox triager", "the name the fast model proposed")
        let does: XCUIElement = field(app, "newBot.does")
        XCTAssertTrue(does.exists, "the form's what-it-should-do field")
        let brief: String = (does.value as? String) ?? ""
        XCTAssertTrue(brief.hasPrefix("Every morning, tell me which emails need a reply"), "the sentence is what it should do: \(brief)")
        XCTAssertTrue(brief.contains("Which inbox?\nWork"), "the answer stands under its question: \(brief)")
        shot(app, "need-form")
        XCTAssertTrue(app.buttons["newBot.create"].exists, "nothing is made before Create")
    }

    /// The "+" (PLAN §27): a bot from a template, its question answered and its schedule added switched off; then a group
    /// chat of Scribe, the seeded bot, whose box starts a chat with the team. The script reads both on the daemon's side.
    func testTheWritePickerMakesABotFromATemplateAndAGroupChat() throws {
        let app: XCUIApplication = try launch()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 20), "Dot's plain row pinned at the top of All")
        openWritePicker(app)
        app.buttons["home.newBot"].tap()
        let templates: XCUIElement = app.buttons["newBot.templates"]
        XCTAssertTrue(templates.waitForExistence(timeout: 10))
        templates.tap()
        let first: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'template.'")).firstMatch
        XCTAssertTrue(first.waitForExistence(timeout: 20), "the templates the Mac offers")
        shot(app, "templates")
        let made: String = String(first.label.split(separator: ",").first ?? "")
        first.tap()
        let make: XCUIElement = app.buttons["template.make"]
        XCTAssertTrue(make.waitForExistence(timeout: 10))
        shot(app, "template")
        make.tap()
        XCTAssertTrue(app.buttons[made].waitForExistence(timeout: 30), "the new bot's chat opens under its pill: \(made)")
        app.navigationBars.buttons.element(boundBy: 0).tap()

        XCTAssertTrue(app.buttons["home.write"].waitForExistence(timeout: 20))
        openWritePicker(app)
        app.buttons["home.newTeam"].tap()
        let name: XCUIElement = app.textFields["newTeam.name"]
        XCTAssertTrue(name.waitForExistence(timeout: 10))
        name.tap()
        name.typeText("Desk")
        let scribe: XCUIElement = app.switches["newTeam.bot.Scribe"]
        XCTAssertTrue(scribe.waitForExistence(timeout: 10), "the seeded bot to pick")
        scribe.tap()
        shot(app, "new-team")
        app.buttons["newTeam.create"].tap()
        // The team opens as a chat does (item 2225), under its own header (item 2277): the composer, with its attach
        // button and model chip, and the pill that names the team.
        let box: XCUIElement = app.descendants(matching: .any)["composer.field"]
        XCTAssertTrue(box.waitForExistence(timeout: 20), "the team's chat opens on the composer")
        XCTAssertTrue(app.descendants(matching: .any)["composer.attach"].exists, "a photo or a file can go with the first message")
        XCTAssertTrue(app.descendants(matching: .any)["composer.model"].exists, "the model is chosen before the first message")
        let pill: XCUIElement = app.buttons["botChat.pill"]
        XCTAssertTrue(pill.waitForExistence(timeout: 10), "the group chat's pill")
        XCTAssertEqual(pill.label, "Desk", "the pill names the team, not Dot")
        box.tap()
        box.typeText("Plan the launch")
        shot(app, "team")
        app.buttons["composer.send"].tap()
        XCTAssertTrue(app.staticTexts["You: Plan the launch"].waitForExistence(timeout: 30), "the team's new chat opens with the message")
        XCTAssertEqual(app.buttons["botChat.pill"].label, "Desk", "the chat the message started is the team's too")
        shot(app, "team-chat")
        // The pill opens the team's bots and chats; the chat is listed there.
        app.openProfileFromName()
        // Its one chat is under Chats (items 2730 and 2983).
        XCTAssertTrue(app.descendants(matching: .any)["profile.chats"].waitForExistence(timeout: 20), "the team's chats are in its profile, behind its pill")
        XCTAssertFalse(app.buttons["profile.chat"].exists, "the profile lists no chat")
        shot(app, "team-details")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        // On the home the chat is the team's: its row says where it stands, and Dot's own row does not carry it.
        XCTAssertTrue(app.buttons["botChat.pill"].waitForExistence(timeout: 10))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        let row: XCUIElement = app.buttons["home.team.Desk"]
        XCTAssertTrue(row.waitForExistence(timeout: 20), "the group chat's row on the home")
        XCTAssertFalse(app.staticTexts["Group chats"].exists, "the team is in the main list, not a separate section")
        XCTAssertFalse(app.staticTexts["Bots"].exists, "there is no second section for bots")
        XCTAssertTrue(
            row.label.contains("Plan the launch") || row.label.contains("Working") || row.label.contains("Done"),
            "the row says where its chat stands: \(row.label)")
        XCTAssertFalse(app.buttons["home.bot.dot"].label.contains("Plan the launch"), "Dot's row does not carry the team's chat")
        shot(app, "team-row")
        row.tap()
        XCTAssertTrue(app.staticTexts["You: Plan the launch"].waitForExistence(timeout: 20), "the row opens the team's latest chat")
        XCTAssertEqual(app.buttons["botChat.pill"].label, "Desk", "under the team's header")
    }

    /// Item 2289: Scribe's profile and the profile of its group chat Writers (seeded with a chat and that chat's routine)
    /// are one layout: the same rows in the same order, the group's backed by the daemon (its bots, its chats'
    /// routine). Shots of both, light and dark; then the group's Edit says again what it is for, kept on the Mac.
    func testABotsProfileAndAGroupChatsProfileAreOneLayout() throws {
        let shared: [String] = [
            "profile.chatsStart", "profile.chats", "profile.library", "profile.computer",
            "profile.routines", "profile.activity", "profile.notifications",
        ]
        for (scheme, extra) in [("light", [String]()), ("dark", ["-colorScheme", "dark"])] {
            let app: XCUIApplication = try launch(extra: ["-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + extra)
            openScribeProfile(app)
            assertInOrder(shared, in: app, "Scribe's profile")
            shot(app, "standard-bot-\(scheme)")
            app.swipeUp()
            app.swipeUp()
            shot(app, "standard-bot-\(scheme)-scrolled")
            app.navigationBars.buttons.element(boundBy: 0).tap()
            XCTAssertTrue(app.buttons["botChat.pill"].waitForExistence(timeout: 10))
            app.navigationBars.buttons.element(boundBy: 0).tap()
            let row: XCUIElement = app.buttons["home.team.Writers"]
            XCTAssertTrue(row.waitForExistence(timeout: 20), "the seeded group chat on the home")
            row.tap()
            let pill: XCUIElement = app.buttons["botChat.pill"]
            XCTAssertTrue(pill.waitForExistence(timeout: 20))
            XCTAssertEqual(pill.label, "Writers")
            app.openProfileFromName()
            XCTAssertTrue(app.buttons["profile.routines"].waitForExistence(timeout: 20), "the group's profile")
            XCTAssertTrue(app.staticTexts["Writes what goes out each week"].exists, "its purpose under its name")
            // Its bots and the routine of its chat.
            waitForLabel(app.buttons["profile.routines"], containing: "1 on", timeout: 15)
            waitForLabel(app.buttons["profile.bots"], containing: "1", timeout: 15)
            assertInOrder(shared, in: app, "the group's profile")
            shot(app, "standard-group-\(scheme)")
            app.swipeUp()
            app.swipeUp()
            shot(app, "standard-group-\(scheme)-scrolled")
            if scheme == "dark" {
                app.swipeDown()
                app.swipeDown()
                app.buttons["profile.edit"].tap()
                let purpose: XCUIElement = app.textViews["teamEdit.purpose"].exists ? app.textViews["teamEdit.purpose"] : app.textFields["teamEdit.purpose"]
                XCTAssertTrue(purpose.waitForExistence(timeout: 10), "the group's edit page")
                XCTAssertTrue(app.descendants(matching: .any)["teamEdit.member"].exists, "its bots, to order")
                shot(app, "group-edit")
                // At the end of its words, where the caret goes on a tap past them.
                purpose.coordinate(withNormalizedOffset: CGVector(dx: 0.97, dy: 0.5)).tap()
                purpose.typeText(" and the launch")
                app.buttons["teamEdit.save"].tap()
                XCTAssertTrue(
                    app.staticTexts["Writes what goes out each week and the launch"].waitForExistence(timeout: 20), "Save goes back to the profile, which reads it again")
            }
            app.terminate()
        }
    }

    /// Item 3505: a bot's profile shows no recent chats, model, connected apps or skills; Dot's profile, which held
    /// the model row, shows none of them either. What stays: Edit, Library, Computer and the ⋯ menu.
    func testABotsProfileShowsNoRecentChatsModelConnectedAppsOrSkills() throws {
        let app: XCUIApplication = try launch()
        openScribeProfile(app)
        for identifier in ["profile.apps", "profile.skills", "profile.model"] {
            XCTAssertFalse(app.descendants(matching: .any)[identifier].exists, identifier)
        }
        XCTAssertEqual(
            app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH %@", "profile.recentChat.")).count, 0,
            "no recent chat is listed on the profile")
        for header in ["Recent chats", "Connected apps", "Skills", "What it can do"] {
            XCTAssertFalse(app.staticTexts[header].exists, header)
        }
        XCTAssertTrue(app.buttons["profile.edit"].exists && app.buttons["profile.library"].exists)
        XCTAssertTrue(app.buttons["profile.computer"].exists && app.buttons["profile.menu"].exists)
        shot(app, "bot-profile-plain")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.buttons["botChat.pill"].waitForExistence(timeout: 10))
        app.navigationBars.buttons.element(boundBy: 0).tap()
        let dot: XCUIElement = app.buttons["home.bot.dot"]
        for _ in 0..<8 where !dot.waitForExistence(timeout: 3) { app.swipeDown() }
        XCTAssertTrue(dot.exists, "Dot on the home")
        dot.tap()
        let pill: XCUIElement = app.buttons["botChat.pill"]
        XCTAssertTrue(pill.waitForExistence(timeout: 20), "Dot's chat header")
        app.openProfileFromName()
        XCTAssertTrue(app.buttons["profile.routines"].waitForExistence(timeout: 20), "Dot's profile")
        for identifier in ["profile.apps", "profile.skills", "profile.model"] {
            XCTAssertFalse(app.descendants(matching: .any)[identifier].exists, "Dot: \(identifier)")
        }
        XCTAssertEqual(
            app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH %@", "profile.recentChat.")).count, 0,
            "no recent chat is listed on Dot's profile")
        shot(app, "dot-profile-plain")
    }

    /// Item 2326: a group chat's row held offers what a bot's does (Pin, Mute; Remove…, as the web says it, with its confirmation) and its
    /// profile (Group settings); pinned, its row says so. Item 2327: Settings › Agents leads to the ready-made bots.
    func testAGroupChatsHeldRowHasItsMenuAndTheAgentsPageTheReadyMadeBots() throws {
        let app: XCUIApplication = try launch()
        let row: XCUIElement = app.buttons["home.team.Writers"]
        XCTAssertTrue(row.waitForExistence(timeout: 30), "the seeded group chat on the home")
        row.press(forDuration: 1.2)
        XCTAssertTrue(app.buttons["Pin"].waitForExistence(timeout: 10), "the group chat's menu")
        XCTAssertTrue(app.buttons["Mute"].exists)
        XCTAssertTrue(app.buttons["Group settings"].exists)
        XCTAssertTrue(app.buttons["Remove…"].exists)
        shot(app, "group-menu")
        app.buttons["Pin"].tap()
        row.press(forDuration: 1.2)
        XCTAssertTrue(app.buttons["Unpin"].waitForExistence(timeout: 10), "pinned, its menu unpins it")
        app.buttons["Unpin"].tap()
        row.press(forDuration: 1.2)
        app.buttons["Remove…"].tap()
        XCTAssertTrue(
            app.staticTexts["Only the group is removed. You keep its bots and chats with Dot."].waitForExistence(timeout: 10),
            "Remove… says what goes first")
        shot(app, "group-remove")
        // iOS 26 shows the confirmation as a popover with no Cancel button: a tap outside takes it away (SettingsUITests),
        // in the empty part under the list (its centre is Writers' row, which the tap would open).
        let outside: XCUIElement = app.otherElements["PopoverDismissRegion"].firstMatch
        XCTAssertTrue(outside.waitForExistence(timeout: 5), "the confirmation is a popover that a tap outside dismisses")
        outside.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.72)).tap()
        XCTAssertTrue(row.waitForExistence(timeout: 10), "a dismissed Remove… keeps the group chat")
        row.press(forDuration: 1.2)
        app.buttons["Group settings"].tap()
        XCTAssertTrue(app.buttons["profile.routines"].waitForExistence(timeout: 20), "Group settings opens its profile")
        // Its purpose, which the profile test may have said more of.
        XCTAssertTrue(
            app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Writes what goes out each week")).firstMatch.exists, "the group's own")
        app.navigationBars.buttons.element(boundBy: 0).tap()

        XCTAssertTrue(app.buttons["home.tab.settings"].waitForExistence(timeout: 10))
        app.buttons["home.tab.settings"].tap()
        app.buttons["Agents"].tap()
        let ready: XCUIElement = app.buttons["agents.templates"]
        XCTAssertTrue(ready.waitForExistence(timeout: 20), "Ready-made bots on the Agents page")
        shot(app, "agents-ready-made")
        ready.tap()
        XCTAssertTrue(
            app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'template.'")).firstMatch.waitForExistence(timeout: 20), "the templates the Mac offers")
        shot(app, "agents-templates")
    }

    /// The elements of `ids` stand one under the other in that order (the profile is one stack: rows below the screen have frames too).
    private func assertInOrder(_ ids: [String], in app: XCUIApplication, _ what: String) {
        var top: CGFloat = -.infinity
        for id in ids {
            let element: XCUIElement = app.descendants(matching: .any)[id].firstMatch
            XCTAssertTrue(element.waitForExistence(timeout: 10), "\(what): \(id)")
            XCTAssertGreaterThan(element.frame.minY, top, "\(what): \(id) stands under the row before it")
            top = element.frame.minY
        }
    }

    func testTheMenuPausesAndResumesABot() throws {
        let app: XCUIApplication = try launch()
        openScribeProfile(app)
        // Pause and Resume in the profile's ⋯ menu; it ends paused, which the script reads on the daemon's side.
        let menu: XCUIElement = app.buttons["profile.menu"]
        XCTAssertTrue(menu.waitForExistence(timeout: 10), "the ⋯ menu of an agent's profile")
        // A toolbar button's accessibility frame is 36 pt across (the glass around it is 44).
        XCTAssertGreaterThanOrEqual(menu.frame.height, 36)
        XCTAssertFalse(app.descendants(matching: .any)["profile.paused"].exists, "running")
        menu.tap()
        let pause: XCUIElement = app.buttons["profile.pause"]
        XCTAssertTrue(pause.waitForExistence(timeout: 10), "the menu opens with Pause bot")
        pause.tap()
        XCTAssertTrue(app.descendants(matching: .any)["profile.paused"].waitForExistence(timeout: 20), "the paused notice")
        shot(app, "work-paused")
        menu.tap()
        let resume: XCUIElement = app.buttons["profile.resume"]
        XCTAssertTrue(resume.waitForExistence(timeout: 10), "the menu opens with Resume bot")
        XCTAssertFalse(app.buttons["profile.pause"].exists, "Pause becomes Resume")
        resume.tap()
        let gone: NSPredicate = NSPredicate(format: "exists == false")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: gone, object: app.descendants(matching: .any)["profile.paused"])], timeout: 20), .completed, "resumed")
        menu.tap()
        XCTAssertTrue(pause.waitForExistence(timeout: 10), "the menu opens with Pause bot again")
        pause.tap()
        XCTAssertTrue(app.descendants(matching: .any)["profile.paused"].waitForExistence(timeout: 20), "paused again: the script reads it on the daemon")
    }
}
