import XCTest

/// A chat's streaming against a throwaway daemon (`scripts/e2e_streaming.sh`): a new chat stays open when its first
/// message is sent and turns into the real chat, and a run that thinks, reads and answers for about half a minute is
/// streamed while the app's frame meter counts the frames (the script reads its record). Skipped unless the script
/// names the daemon (`DOTNEXT_E2E_HOST`, `DOTNEXT_E2E_KEY`).
final class StreamingLiveUITests: XCTestCase {
    private func launch(scene: String, video: Data? = nil) throws -> XCUIApplication {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        guard let host = environment["DOTNEXT_E2E_HOST"], let key = environment["DOTNEXT_E2E_KEY"] else {
            throw XCTSkip("run by scripts/e2e_streaming.sh against a throwaway daemon")
        }
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = [
            "-DotNextScene", scene, "-DotNextHost", host, "-DotNextKey", key, "-DotNextFrameMeter", "1", "-AppleLanguages", "(en)", "-AppleLocale",
            "en_US",
        ]
        if let video { app.launchEnvironment["DotNextTestVideo"] = video.base64EncodedString() }
        app.launch()
        return app
    }

    private func type(_ app: XCUIApplication, _ words: String) {
        let field: XCUIElement = app.textFields["composer.field"].exists ? app.textFields["composer.field"] : app.textViews["composer.field"]
        XCTAssertTrue(field.waitForExistence(timeout: 15))
        field.tap()
        field.typeText(words)
        app.buttons["composer.send"].tap()
    }

    private func shot(_ app: XCUIApplication, _ name: String) {
        let attachment: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    /// A video attached to a message stands in its bubble as a tile at once (item 2109), then as the Mac's (its first frame,
    /// its length, a play glyph) once the daemon has it, and a tap plays it full screen from the Mac's attachment route
    /// (item 1992).
    func testAnAttachedVideoStandsAsATileInTheBubbleAndPlaysFullScreenOnATap() throws {
        let clip: URL = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "attachment-sample", withExtension: "mp4"))
        let app: XCUIApplication = try launch(scene: "home", video: try Data(contentsOf: clip))
        // Dot's chat, which the script made, opens from the home.
        let dot: XCUIElement = app.buttons["home.bot.dot"]
        XCTAssertTrue(dot.waitForExistence(timeout: 60))
        dot.tap()
        let attach: XCUIElement = app.buttons["composer.attach"]
        XCTAssertTrue(attach.waitForExistence(timeout: 15))
        attach.tap()
        let library: XCUIElement = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Photos and videos")).firstMatch
        XCTAssertTrue(library.waitForExistence(timeout: 10))
        library.tap()
        XCTAssertTrue(app.otherElements["composer.videoTile"].waitForExistence(timeout: 30), "the video's tile in the composer")
        shot(app, "composer-tile")
        type(app, "What happens in this video")
        // Item 2109: the video stands in the message at once, from the phone's own preview, before the Mac has it.
        let atOnce: XCUIElement = app.descendants(matching: .any)
            .matching(NSPredicate(format: "identifier IN %@", ["owner.file.sent", "owner.file.video"])).firstMatch
        XCTAssertTrue(atOnce.waitForExistence(timeout: 2), "the video's tile in the bubble at once")
        let tile: XCUIElement = app.buttons["owner.file.video"]
        XCTAssertTrue(tile.waitForExistence(timeout: 45), "the video's tile above the owner's words")
        let length: XCUIElement = tile.staticTexts["tile.duration"]
        XCTAssertTrue(length.waitForExistence(timeout: 20), "its length, read from the Mac's copy")
        XCTAssertTrue(length.label.hasPrefix("0:01"), length.label)
        shot(app, "bubble-tile")
        tile.tap()
        XCTAssertTrue(app.otherElements["player.video"].waitForExistence(timeout: 15), "the player opens full screen")
        shot(app, "player")
        app.buttons["player.close"].tap()
        XCTAssertTrue(tile.waitForExistence(timeout: 10), "back in the chat")
    }

    /// Item 2025, the owner's report of 2026-11-27: a new chat's first message opens the one chat screen, not a bare
    /// screen of its own: the bot's header pill, the message, the composer and the stream's motion at once, and the
    /// swap to the daemon's chat keeps that screen (nothing pushed over it).
    func testANewChatsFirstSendIsTheNormalChatScreen() throws {
        let app: XCUIApplication = try launch(scene: "home")
        let dot: XCUIElement = app.buttons["home.bot.dot"]
        XCTAssertTrue(dot.waitForExistence(timeout: 60))
        dot.tap()
        // A bot has one chat (item 2609): Start fresh leaves it for an empty one, whose first send is this test's.
        startFresh(app)
        XCTAssertTrue(app.descendants(matching: .any)["botNewChat"].waitForExistence(timeout: 10), "the new chat")
        let bars: Int = app.navigationBars.count
        type(app, "Say hello from a new chat")
        let mine: XCUIElement = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "You: Say hello")).firstMatch
        XCTAssertTrue(mine.waitForExistence(timeout: 10), "the message in the chat")
        XCTAssertTrue(app.buttons["botChat.pill"].exists, "the bot's header pill from the first send")
        let field: XCUIElement = app.textFields["composer.field"].exists ? app.textFields["composer.field"] : app.textViews["composer.field"]
        XCTAssertTrue(field.exists, "the composer stays")
        shot(app, "new-chat-first-send")
        let answer: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Echo: Say hello")).firstMatch
        XCTAssertTrue(answer.waitForExistence(timeout: 30), "the run's answer in the same screen")
        XCTAssertTrue(mine.exists && app.buttons["botChat.pill"].exists, "still the one chat screen")
        XCTAssertEqual(app.navigationBars.count, bars, "no screen pushed over it")
        shot(app, "new-chat-named")
    }

    /// The bot's empty chat (item 2609): shown at once for a bot with no chat yet, else by Start fresh in its ⋯ menu.
    private func startFresh(_ app: XCUIApplication) {
        let more: XCUIElement = app.buttons["More"]
        XCTAssertTrue(more.waitForExistence(timeout: 15))
        if app.descendants(matching: .any)["botNewChat"].waitForExistence(timeout: 3) { return }
        more.tap()
        let fresh: XCUIElement = app.buttons["Start fresh"].firstMatch
        XCTAssertTrue(fresh.waitForExistence(timeout: 5))
        fresh.tap()
    }

    func testANewChatStaysOpenAndBecomesTheRealChat() throws {
        let app: XCUIApplication = try launch(scene: "chats")
        let pencil: XCUIElement = app.buttons["New chat"]
        XCTAssertTrue(pencil.waitForExistence(timeout: 20))
        pencil.tap()
        type(app, "Say hello for the new chat")
        // By its start: on a loaded Mac the simulator's keyboard can drop the last letters typed.
        let mine: XCUIElement = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "You: Say hello")).firstMatch
        XCTAssertTrue(mine.waitForExistence(timeout: 10), "the new chat opens with the owner's message")
        let starting: CGRect = mine.frame
        // The daemon's answer comes in the same screen: the chat became the real one and was never left.
        let answer: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Echo: Say hello")).firstMatch
        // The owner's words stay on screen through the swap: never a "Syncing…" blank in between.
        let deadline: Date = Date().addingTimeInterval(30)
        while !answer.exists, Date() < deadline {
            XCTAssertTrue(mine.exists, "the owner's message left the screen before the answer came")
            usleep(200_000)
        }
        XCTAssertTrue(answer.exists, "the run's answer in the opened chat")
        XCTAssertTrue(mine.exists, "still the same chat")
        // The design bar: the bubble stands where the real chat draws it, no jump at the swap (over 1 pt is a bug).
        let real: CGRect = mine.frame
        let measured: String = "starting \(starting), real \(real)"
        add(XCTAttachment(string: measured))
        XCTAssertEqual(starting.minX, real.minX, accuracy: 1, measured)
        XCTAssertEqual(starting.minY, real.minY, accuracy: 1, measured)
        XCTAssertEqual(starting.width, real.width, accuracy: 1, measured)
        XCTAssertEqual(starting.height, real.height, accuracy: 1, measured)
        XCTAssertFalse(app.navigationBars["Chats"].exists, "never thrown back to the chat list")
        shot(app, "new-chat-open")
        // Back leads to the list, where the chat has its one row.
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.navigationBars["Chats"].waitForExistence(timeout: 5))
    }

    /// Item 1919: the moment a message is sent, the stream moves (the starting line, then the run's own line), within
    /// half a second, though the scripted model answers only after 8 s.
    func testASentMessageMovesTheStreamAtOnce() throws {
        let app: XCUIApplication = try launch(scene: "live-chat")
        let field: XCUIElement = app.textFields["composer.field"].exists ? app.textFields["composer.field"] : app.textViews["composer.field"]
        XCTAssertTrue(field.waitForExistence(timeout: 15))
        field.tap()
        field.typeText("slow: take your time")
        let moving: XCUIElement = app.descendants(matching: .any).matching(NSPredicate(format: "identifier IN %@", ["work.starting", "work.line"])).firstMatch
        app.buttons["composer.send"].tap()
        let sent: Date = Date()
        XCTAssertTrue(moving.waitForExistence(timeout: 0.5), "motion within 0.5 s of the send")
        add(XCTAttachment(string: "seen after \(Date().timeIntervalSince(sent)) s"))
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "starting-line"
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// Items 1927 and 3801: a message the Mac has not taken yet wears a clock ("Pending" to VoiceOver), which goes once the
    /// Mac took it (the scripted daemon holds "hold:" for 3 s).
    func testAMessageIsPendingUntilTheMacTakesIt() throws {
        let app: XCUIApplication = try launch(scene: "live-chat")
        type(app, "hold: wait for it")
        let pending: XCUIElement = app.staticTexts.matching(NSPredicate(format: "value BEGINSWITH %@", "Pending")).firstMatch
        XCTAssertTrue(pending.waitForExistence(timeout: 3), "pending in the bubble while the Mac holds it")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "pending"
        shot.lifetime = .keepAlways
        add(shot)
        let gone: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: pending)
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 20), .completed, "the word goes once the Mac took it")
    }

    func testAStreamingRunIsMeasured() throws {
        let app: XCUIApplication = try launch(scene: "live-chat")
        type(app, "stream: where do we stand")
        let end: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "the queue is empty")).firstMatch
        XCTAssertTrue(end.waitForExistence(timeout: 120), "the long answer streamed to its end")
        let done: XCUIElement = app.descendants(matching: .any).matching(NSPredicate(format: "placeholderValue == %@ OR value == %@", "Message Dot", "Message Dot")).firstMatch
        _ = done.waitForExistence(timeout: 30)
        shot(app, "streamed")
        // Leaving the chat closes the meter's "chat" stretch: the whole run, as the owner reading it sees it.
        app.navigationBars.buttons.element(boundBy: 0).tap()
        sleep(1)
    }

    /// A long answer (the "heavy:" script: about 1,500 words of thought and 3,000 of answer with tables and code, a word
    /// every 10 ms) streams to its end in the open chat; the frame meter's "chat" line is the measure of what each word
    /// costs as the answer grows (`e2e_streaming.sh <udid> <derived> testAHeavyAnswerIsMeasured`).
    func testAHeavyAnswerIsMeasured() throws {
        let app: XCUIApplication = try launch(scene: "live-chat")
        type(app, "heavy: the whole report")
        let end: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "That is the whole report")).firstMatch
        XCTAssertTrue(end.waitForExistence(timeout: 900), "the long answer streamed to its end")
        shot(app, "heavy streamed")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        sleep(1)
    }

    /// What a run costs while the owner does not look: once the run is at work, the chat open for 4 s, then the home
    /// for 6 s, then the app in the background for 8 s (the long run, about 45 s, still at work), then the chat again to the
    /// run's end, which it catches up with (the phase meter writes one line per stretch).
    func testAStreamingRunCostsLittleUnseen() throws {
        let app: XCUIApplication = try launch(scene: "live-chat")
        type(app, "stream long: what costs when nobody looks")
        let working: XCUIElement = app.descendants(matching: .any).matching(identifier: "work.line").firstMatch
        XCTAssertTrue(working.waitForExistence(timeout: 30), "the run is at work")
        sleep(4)
        app.navigationBars.buttons.element(boundBy: 0).tap()
        sleep(6)
        XCUIDevice.shared.press(.home)
        sleep(8)
        app.activate()
        // Dot's row on the home opens its latest chat, the one at work.
        let dot: XCUIElement = app.descendants(matching: .any).matching(identifier: "home.bot.dot").firstMatch
        XCTAssertTrue(dot.waitForExistence(timeout: 10), "Dot's row on the home")
        dot.tap()
        let end: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "the queue is empty")).firstMatch
        XCTAssertTrue(end.waitForExistence(timeout: 120), "the chat caught up with the answer written while away")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        sleep(1)
    }

    /// Items 2677 and 4407, on the real engine: a run that starts a helper (`delegate`) draws no row of it among its
    /// messages; the helper stands under the chat while it works, and the ⋯ menu's Helpers line opens the sheet that lists it.
    func testAHelperIsNoRowAndTheMenuHoldsIt() throws {
        let app: XCUIApplication = try launch(scene: "live-chat")
        type(app, "helper: group")
        chatMenuLine(app, "chat.helpers").tap()
        let row: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier == 'helper.row' AND label BEGINSWITH[c] %@", "wait for the test")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 60), "the Helpers sheet lists the helper once it started")
        shot(app, "helpers-live-agents")
        // Asked once the helper is there: before it started, no row says nothing.
        app.navigationBars["Helpers"].buttons["Close"].tap()
        XCTAssertTrue(app.buttons["composer.send"].waitForExistence(timeout: 10), "the chat is back")
        XCTAssertTrue(app.buttons["chat.helper.row"].firstMatch.exists, "the helper stands under the chat while it works")
    }
}
