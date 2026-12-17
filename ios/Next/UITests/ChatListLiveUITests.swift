import XCTest

/// The chat list, a new chat's settings and voice typing against a throwaway daemon (`scripts/e2e_chats.sh`, PLAN §23
/// and §24): the owner's taps on the real engine and a phone's key; the script reads on the daemon's side what each one
/// did (the run's model, level and approvals, the pins, the deleted chats). Skipped unless the script names the daemon.
final class ChatListLiveUITests: XCTestCase {
    private func launch() throws -> XCUIApplication {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        guard let host = environment["DOTNEXT_E2E_HOST"], let key = environment["DOTNEXT_E2E_KEY"] else {
            throw XCTSkip("run by scripts/e2e_chats.sh against a throwaway daemon")
        }
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = [
            "-DotNextScene", "chats", "-DotNextHost", host, "-DotNextKey", key, "-AppleLanguages", "(en)", "-AppleLocale", "en_US",
            "-voice.transcribeOn", "mac",
        ]
        app.launch()
        return app
    }

    private func any(_ app: XCUIApplication, _ identifier: String) -> XCUIElementQuery {
        app.descendants(matching: .any).matching(identifier: identifier)
    }

    /// A chat's row by its thread id, which the script passes in the launch environment (item 3310): the daemon
    /// renames a chat after its first message, so its row never keeps the goal's words as its label.
    private func row(_ app: XCUIApplication, _ thread: String) -> XCUIElement {
        any(app, "chats.row." + thread).firstMatch
    }

    /// The rows checked in select mode: a checked row carries the selected trait (`chats.row.<thread_id>`).
    private func picked(_ app: XCUIApplication) -> XCUIElementQuery {
        app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'chats.row.' AND selected == true"))
    }

    private func listThread(_ name: String) throws -> String {
        try XCTUnwrap(ProcessInfo.processInfo.environment[name], "scripts/e2e_chats.sh names the seeded chats")
    }

    /// A new empty chat the way the owner reaches one today (item 3310): Dot's row on the home opens its chat, and
    /// Start fresh in its ⋯ menu leaves that chat for an empty one (`botNewChat`); a Dot with no chat to leave is
    /// already on the empty chat. Identifiers only, never visible words.
    private func openNewChat(_ app: XCUIApplication) {
        let dot: XCUIElement = app.buttons["home.bot.dot"]
        XCTAssertTrue(dot.waitForExistence(timeout: 30), "Dot, featured on the home")
        dot.tap()
        let empty: XCUIElement = any(app, "botNewChat").firstMatch
        let menu: XCUIElement = app.buttons["botChat.menu"]
        XCTAssertTrue(menu.waitForExistence(timeout: 30), "the chat's ⋯ menu")
        if empty.waitForExistence(timeout: 5) { return }
        menu.tap()
        let fresh: XCUIElement = app.buttons["botChat.startFresh"]
        XCTAssertTrue(fresh.waitForExistence(timeout: 5), "Start fresh in the menu")
        fresh.tap()
        XCTAssertTrue(empty.waitForExistence(timeout: 15), "the empty chat")
    }

    /// A suggestion card on Dot's empty chat fills an editable draft and sends nothing: the chat stays the empty one
    /// and the cards give way to the draft.
    func testANewChatsSuggestionFillsAnEditableDraftWithoutSending() throws {
        let app: XCUIApplication = try launch()
        openNewChat(app)
        let starter: XCUIElement = app.buttons["chatStarter.week"]
        XCTAssertTrue(starter.waitForExistence(timeout: 10))
        starter.tap()
        let field: XCUIElement = any(app, "composer.field").firstMatch
        XCTAssertTrue((field.value as? String)?.contains("Help me make a simple plan for the week.") == true)
        XCTAssertTrue(any(app, "botNewChat").firstMatch.exists, "a suggestion must not start a chat")
        XCTAssertFalse(starter.exists, "the owner has an editable draft now")
    }

    /// A new chat with a model, level and approval mode picked before its first message: the run starts on them (the
    /// script reads the run record). The model is the one the script names (`DOTNEXT_E2E_MODEL`, a real model's label).
    func testANewChatRunsOnTheSettingsPickedBeforeItsFirstMessage() throws {
        let app: XCUIApplication = try launch()
        let label: String = ProcessInfo.processInfo.environment["DOTNEXT_E2E_MODEL"] ?? ""
        openNewChat(app)
        let chip: XCUIElement = app.buttons["composer.model"]
        XCTAssertTrue(chip.waitForExistence(timeout: 10))
        chip.tap()
        XCTAssertTrue(app.navigationBars["Chat settings"].waitForExistence(timeout: 10))
        // Found by the search, as the owner with hundreds of models would: its provider's group may be folded.
        let search: XCUIElement = app.textFields["modelCatalog.search"]
        XCTAssertTrue(search.waitForExistence(timeout: 15))
        search.tap()
        search.typeText(label)
        let model: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier == 'modelCatalog.model' AND label BEGINSWITH %@", label)).firstMatch
        XCTAssertTrue(model.waitForExistence(timeout: 15), "the model \(label) is offered")
        model.tap()
        app.buttons["Clear the search"].tap()
        if app.keyboards.count > 0 { app.swipeDown() }
        // The level, from the menu of the chosen model's levels (the sheet's Options stand above the providers; item 2023).
        let level: XCUIElement = any(app, "chatSettings.reasoning").firstMatch
        for _ in 0..<6 where !level.isHittable { app.swipeDown() }
        XCTAssertTrue(level.exists, "the picked model offers its levels")
        level.tap()
        let low: XCUIElement = app.buttons["Low"].firstMatch
        XCTAssertTrue(low.waitForExistence(timeout: 5), "the menu of levels opened")
        low.tap()
        let approvals: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Approvals")).firstMatch
        for _ in 0..<6 where !approvals.isHittable { app.swipeDown() }
        approvals.tap()
        any(app, "chatSettings.approval.yolo").firstMatch.tap()
        app.navigationBars["Approvals"].buttons.element(boundBy: 0).tap()
        app.buttons["chatSettings.done"].tap()
        XCTAssertTrue(chip.label.hasPrefix("Model: ") && chip.label.contains(label), "the chip names the picked model: \(chip.label)")

        let field: XCUIElement = any(app, "composer.field").firstMatch
        field.tap()
        field.typeText("[test] Reply with the single word pong.")
        app.buttons["composer.send"].tap()
        // The first message opens the chat in place (item 2609): its transcript takes the empty chat's place, and
        // the script reads the run it started on the daemon's side.
        XCTAssertTrue(any(app, "chat.transcript").firstMatch.waitForExistence(timeout: 30), "the chat the first message opened")
    }

    /// A chat keeps the mode and goal mode picked in its settings (item 2204): Research and goal mode off, kept by the
    /// daemon for its next follow-up (the script reads the chat's choices on the daemon's side).
    func testAChatKeepsTheModeAndGoalModePickedInItsSettings() throws {
        let app: XCUIApplication = try launch()
        // The task's chat is found by its thread id in Dot's chats list (item 3310): the daemon renames a chat after
        // its first message, so no visible title keeps the "[test] choices" words.
        let choices: String = try listThread("DOTNEXT_E2E_CHOICES")
        openChatsList(app)
        let chat: XCUIElement = row(app, choices)
        XCTAssertTrue(chat.waitForExistence(timeout: 20), "the task's chat row, by thread id")
        chat.tap()
        let chip: XCUIElement = app.buttons["composer.model"]
        XCTAssertTrue(chip.waitForExistence(timeout: 15))
        chip.tap()
        XCTAssertTrue(app.navigationBars["Chat settings"].waitForExistence(timeout: 10))
        let mode: XCUIElement = any(app, "chatSettings.mode").firstMatch
        XCTAssertTrue(mode.waitForExistence(timeout: 5))
        XCTAssertEqual(mode.value as? String, "Task", "the chat's own mode, as its first run started")
        mode.tap()
        let research: XCUIElement = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Research")).firstMatch
        XCTAssertTrue(research.waitForExistence(timeout: 5))
        research.tap()
        let goal: XCUIElement = app.switches["chatSettings.goalMode"]
        XCTAssertTrue(goal.waitForExistence(timeout: 5))
        XCTAssertEqual(goal.value as? String, "1", "the Mac's goal mode, on, until it is turned")
        goal.tap()
        XCTAssertEqual(goal.value as? String, "0")
        app.buttons["chatSettings.done"].tap()
        XCTAssertFalse(app.navigationBars["Chat settings"].waitForExistence(timeout: 2))
        // The chip says the mode once the daemon kept it (the chat's view brings its choices back).
        let named: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label CONTAINS %@", "Research"), object: chip)
        XCTAssertEqual(XCTWaiter.wait(for: [named], timeout: 15), .completed, "the chip names the mode: \(chip.label)")
    }

    /// Dot's chats list the way the owner reaches it today (item 3310): Dot's row on the home opens its chat, its
    /// header pill opens its profile, and the profile's Chats row (`profile.chats`) opens the list. Identifiers only.
    private func openChatsList(_ app: XCUIApplication) {
        let dot: XCUIElement = app.buttons["home.bot.dot"]
        XCTAssertTrue(dot.waitForExistence(timeout: 30), "Dot, featured on the home")
        dot.tap()
        let pill: XCUIElement = app.buttons["botChat.pill"]
        XCTAssertTrue(pill.waitForExistence(timeout: 20), "Dot's header pill")
        let chats: XCUIElement = any(app, "profile.chats").firstMatch
        // A tap while the chat is still being pushed is lost: tapped again until the profile shows.
        for _ in 0..<4 where !chats.exists {
            pill.tap()
            _ = chats.waitForExistence(timeout: 8)
        }
        XCTAssertTrue(chats.exists, "the profile's Chats row")
        chats.tap()
    }

    /// Select mode: two chats pinned at once go to Pinned on top; then both deleted after one confirmation. The two
    /// are picked again for the delete, not Select all: the script's "[test] choices" chat is in the same list and
    /// its test still needs it.
    func testSeveralChatsArePinnedAndDeletedTogether() throws {
        let app: XCUIApplication = try launch()
        let one: String = try listThread("DOTNEXT_E2E_LIST_ONE")
        let two: String = try listThread("DOTNEXT_E2E_LIST_TWO")
        openChatsList(app)
        XCTAssertTrue(row(app, one).waitForExistence(timeout: 20), "the first seeded chat's row, by thread id")
        XCTAssertTrue(row(app, two).waitForExistence(timeout: 20), "the second seeded chat's row, by thread id")
        app.buttons["chats.select"].tap()
        row(app, one).tap()
        row(app, two).tap()
        XCTAssertEqual(picked(app).count, 2, "two chats checked")
        app.buttons["chats.pinPicked"].tap()
        XCTAssertTrue(any(app, "chats.section.pinned").firstMatch.waitForExistence(timeout: 15), "the pinned chats have their section")

        app.buttons["chats.select"].tap()
        row(app, one).tap()
        row(app, two).tap()
        XCTAssertEqual(picked(app).count, 2, "two chats checked")
        app.buttons["chats.deletePicked"].tap()
        let confirm: XCUIElement = app.buttons["chats.confirmDelete"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        let gone: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: row(app, one))
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 20), .completed, "the chats left the list")
    }

    /// The microphone turns the composer into the recorder (✕, waveform, clock, ✓) on the Mac's dictation; ✕ brings
    /// the field back with nothing written.
    func testTheMicrophoneTurnsTheComposerIntoARecorder() throws {
        let app: XCUIApplication = try launch()
        openNewChat(app)
        let mic: XCUIElement = app.buttons["composer.mic"]
        XCTAssertTrue(mic.waitForExistence(timeout: 10))
        mic.tap()
        // The system asks for the microphone once, unless the script granted it ahead.
        let springboard: XCUIApplication = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let allow: XCUIElement = springboard.buttons["Allow"]
        if allow.waitForExistence(timeout: 3) { allow.tap() }
        let clock: XCUIElement = any(app, "recorder.clock").firstMatch
        XCTAssertTrue(clock.waitForExistence(timeout: 10), "the recorder took the composer's place")
        XCTAssertTrue(app.buttons["recorder.confirm"].exists)
        let first: String = clock.label
        let moved: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label != %@", first), object: clock)
        XCTAssertEqual(XCTWaiter.wait(for: [moved], timeout: 3), .completed, "the clock runs")
        app.buttons["recorder.cancel"].tap()
        XCTAssertTrue(any(app, "composer.field").firstMatch.waitForExistence(timeout: 5), "the field is back")
        XCTAssertFalse(clock.exists)
    }
}
