import XCTest

/// A chat opens at its newest message (the owner's report of 2026-12-07, item 2748: a chat, or a helper's chat from the
/// Agents sheet, often opened in the middle, and switching to another chat showed a black transcript until a scroll).
/// Against a throwaway daemon holding three long chats of Dot's (`scripts/e2e_chat_open.sh`): Dot's chat, the others
/// through the Chats button and back, each left scrolled up, and a helper's chat from the Agents sheet each show their
/// newest row over the composer, with rows drawn and no "Scroll to the newest message" button, nothing scrolled by the
/// test. Skipped unless the script names the daemon (`DOTNEXT_E2E_HOST`, `DOTNEXT_E2E_KEY`).
@MainActor
final class ChatOpenLiveUITests: XCTestCase {
    private func launch() throws -> XCUIApplication {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        guard let host = environment["DOTNEXT_E2E_HOST"], let key = environment["DOTNEXT_E2E_KEY"] else {
            throw XCTSkip("run by scripts/e2e_chat_open.sh against a throwaway daemon")
        }
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "home", "-DotNextHost", host, "-DotNextKey", key, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        return app
    }

    private func shot(_ app: XCUIApplication, _ name: String) {
        let attachment: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = "chat-open-\(name)"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    /// The transcript on top: a sheet's chat comes after the chat under it in the tree.
    private func transcript(_ app: XCUIApplication) -> XCUIElement {
        let all: [XCUIElement] = app.scrollViews.matching(identifier: "chat.transcript").allElementsBoundByIndex
        return all.last ?? app.scrollViews["chat.transcript"]
    }

    /// Where the rows can be read: from the transcript's top to the composer's top.
    private func readable(_ app: XCUIApplication) -> CGRect {
        let frame: CGRect = transcript(app).frame
        let fields: [XCUIElement] = app.descendants(matching: .any).matching(identifier: "composer.field").allElementsBoundByIndex
        let bottom: CGFloat = fields.last.map { min($0.frame.minY, frame.maxY) } ?? frame.maxY
        return CGRect(x: frame.minX, y: frame.minY, width: frame.width, height: bottom - frame.minY)
    }

    /// The transcript's texts whose frame stands in the readable part, by their labels.
    private func shownTexts(_ app: XCUIApplication) -> [String] {
        let area: CGRect = readable(app)
        return transcript(app).staticTexts.allElementsBoundByIndex.filter { $0.exists && area.intersects($0.frame) && $0.frame.height > 1 }.map(\.label)
    }

    /// The chat shows its newest row: once its rows are in, the row `words` names stands within the readable part, other
    /// rows are drawn, and the jump button is not there, so the transcript is at its end. Read after the open settles,
    /// with nothing scrolled: the owner's black screen stayed until they scrolled.
    private func assertOpensAtTheEnd(_ app: XCUIApplication, newest words: String, _ name: String) {
        let named: XCUIElementQuery = transcript(app).staticTexts.matching(NSPredicate(format: "label CONTAINS %@", words))
        XCTAssertTrue(named.firstMatch.waitForExistence(timeout: 30), "\(name): the newest row \(words) is in the transcript")
        sleep(2)
        // The last of the rows of those words: a chat may say them twice.
        let newest: XCUIElement = named.element(boundBy: max(0, named.count - 1))
        shot(app, name)
        let area: CGRect = readable(app)
        XCTAssertTrue(newest.exists, "\(name): the newest row stays in the transcript")
        XCTAssertTrue(
            area.minY - 1 <= newest.frame.minY && newest.frame.maxY <= area.maxY + 1,
            "\(name): the newest row \(newest.frame) stands in the readable part \(area)")
        let shown: [String] = shownTexts(app)
        print("chat-open \(name) newest=\(newest.frame) area=\(area) shown=\(shown.count)")
        XCTAssertGreaterThanOrEqual(shown.count, 2, "\(name): the transcript is drawn, not blank: \(shown)")
        XCTAssertFalse(app.buttons["chat.scrollToBottom"].exists, "\(name): no jump button, the chat stands at its end")
    }

    /// A chat whose newest row has no words of its own to find (a helper's report ends in a table): the lowest text drawn
    /// stands in the readable part, rows are drawn, and the jump button is not there.
    private func assertOpensAtItsEnd(_ app: XCUIApplication, _ name: String) {
        XCTAssertTrue(transcript(app).staticTexts.firstMatch.waitForExistence(timeout: 30), "\(name): the chat's rows are in")
        sleep(2)
        shot(app, name)
        let area: CGRect = readable(app)
        let shown: [String] = shownTexts(app)
        let lowest: CGFloat = transcript(app).staticTexts.allElementsBoundByIndex.filter(\.exists).map(\.frame.maxY).max() ?? 0
        print("chat-open \(name) lowest=\(lowest) area=\(area) shown=\(shown.count)")
        XCTAssertGreaterThanOrEqual(shown.count, 2, "\(name): the transcript is drawn, not blank: \(shown)")
        XCTAssertLessThanOrEqual(lowest, area.maxY + 1, "\(name): no row drawn below the readable part, the newest is in sight")
        XCTAssertFalse(app.buttons["chat.scrollToBottom"].exists, "\(name): no jump button, the chat stands at its end")
    }

    /// The chat named by its words, from the Chats button on the composer.
    private func switchTo(_ app: XCUIApplication, chat words: String) {
        let chats: XCUIElement = app.buttons["capsule.chats"]
        XCTAssertTrue(chats.waitForExistence(timeout: 20), "the Chats button")
        chats.tap()
        let row: XCUIElement = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'chats.row.' AND label CONTAINS %@", words)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15), "the chat \(words) in the Chats sheet")
        row.tap()
    }

    func testChatsAndAHelpersChatOpenAtTheirNewestMessage() throws {
        let app: XCUIApplication = try launch()
        let dot: XCUIElement = app.buttons["home.bot.dot"]
        XCTAssertTrue(dot.waitForExistence(timeout: 60), "Dot on the home")
        dot.tap()
        // Dot's chat is the one it holds: chat A, its first.
        assertOpensAtTheEnd(app, newest: "Echo: last words of chat A", "dot-opens-a")
        // The owner reads up the chat, then goes to the other one and back: each opens at its newest message, the one left
        // on an older message too.
        for _ in 0..<3 { transcript(app).swipeDown() }
        XCTAssertTrue(app.buttons["chat.scrollToBottom"].waitForExistence(timeout: 5), "scrolled up, the way down is there")

        switchTo(app, chat: "Long chat B")
        assertOpensAtTheEnd(app, newest: "Done: helpers: the reports of chat B", "switched-to-b")
        for _ in 0..<3 { transcript(app).swipeDown() }

        switchTo(app, chat: "Long chat A")
        assertOpensAtTheEnd(app, newest: "Echo: last words of chat A", "back-to-a-left-up")

        switchTo(app, chat: "Long chat B")
        assertOpensAtTheEnd(app, newest: "Done: helpers: the reports of chat B", "back-to-b-left-up")

        // A helper's chat from the Agents sheet: chat C's newest run waits on its helper.
        switchTo(app, chat: "Long chat C")
        assertOpensAtTheEnd(app, newest: "waithelper: the helper of chat C", "switched-to-c")
        let helpers: XCUIElement = app.buttons["capsule.helpers"]
        XCTAssertTrue(helpers.waitForExistence(timeout: 20), "the helpers' segment of the capsule")
        helpers.tap()
        let helper: XCUIElement = app.descendants(matching: .any).matching(identifier: "helper.row").firstMatch
        XCTAssertTrue(helper.waitForExistence(timeout: 15), "a helper in the Agents sheet")
        helper.tap()
        assertOpensAtItsEnd(app, "helper-chat")
    }

    /// The phone opens where the owner left off (item 3444): a chat left open is the one a relaunch opens, with no
    /// scene named; left from Home, a relaunch lands on Home. The launch arguments name no scene, as the owner's
    /// own launch does not.
    func testARelaunchOpensTheChatLastOpen() throws {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        guard let host = environment["DOTNEXT_E2E_HOST"], let key = environment["DOTNEXT_E2E_KEY"] else {
            throw XCTSkip("run by scripts/e2e_chat_open.sh against a throwaway daemon")
        }
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextHost", host, "-DotNextKey", key, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        // Another test of this class may have left a chat open on this daemon: go Home first, which forgets it.
        if transcript(app).waitForExistence(timeout: 10), !app.buttons["home.bot.dot"].isHittable {
            app.navigationBars.buttons.element(boundBy: 0).tap()
        }
        let dot: XCUIElement = app.buttons["home.bot.dot"]
        XCTAssertTrue(dot.waitForExistence(timeout: 60), "Dot on the home")
        dot.tap()
        assertOpensAtTheEnd(app, newest: "Echo: last words of chat A", "last-chat-open")
        app.terminate()
        app.launch()
        // No tap: the chat itself is back, not the home.
        assertOpensAtTheEnd(app, newest: "Echo: last words of chat A", "last-chat-relaunched")
        XCTAssertFalse(dot.isHittable, "the home is not what the relaunch opened")
        // Leaving to Home forgets it: the next relaunch lands there.
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(dot.waitForExistence(timeout: 20), "back on the home")
        app.terminate()
        app.launch()
        XCTAssertTrue(dot.waitForExistence(timeout: 60), "the home after leaving the chat")
        XCTAssertTrue(dot.isHittable, "the home is what the relaunch opened")
    }
}
