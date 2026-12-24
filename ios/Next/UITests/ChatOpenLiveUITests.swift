import XCTest

/// What the test reads of a run of the throwaway daemon.
private struct DaemonRun: Decodable {
    let id: String
    let goal: String
    let threadId: String

    enum CodingKeys: String, CodingKey {
        case id, goal
        case threadId = "thread_id"
    }
}

/// Whether a run of the throwaway daemon still works.
private struct DaemonRunState: Decodable {
    let active: Bool
}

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
        chatMenuLine(app, "chat.helpers").tap()
        let helper: XCUIElement = app.descendants(matching: .any).matching(identifier: "helper.row").firstMatch
        XCTAssertTrue(helper.waitForExistence(timeout: 15), "a helper in the Agents sheet")
        helper.tap()
        assertOpensAtItsEnd(app, "helper-chat")
    }

    /// One call of the throwaway daemon with the phone's key; what it answered.
    private func daemon(_ method: String, _ path: String, _ body: Data?) throws -> Data {
        let environment: [String: String] = ProcessInfo.processInfo.environment
        let host: String = try XCTUnwrap(environment["DOTNEXT_E2E_HOST"])
        let key: String = try XCTUnwrap(environment["DOTNEXT_E2E_KEY"])
        var request: URLRequest = URLRequest(url: try XCTUnwrap(URL(string: host + path)))
        request.httpMethod = method
        request.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = body
        let done: XCTestExpectation = expectation(description: "\(method) \(path)")
        nonisolated(unsafe) var answer: Data = Data()
        nonisolated(unsafe) var status: Int = 0
        URLSession.shared.dataTask(with: request) { data, response, _ in
            if let data { answer = data }
            status = (response as? HTTPURLResponse)?.statusCode ?? 0
            done.fulfill()
        }.resume()
        wait(for: [done], timeout: 15)
        XCTAssertTrue((200..<300).contains(status), "\(method) \(path): \(status)")
        return answer
    }

    /// Asks `words` in the chat `thread`, as the Mac would, and waits for the run to end; the run's id.
    private func ask(_ words: String, in thread: String) throws -> String {
        let body: [String: Any] = [
            "goal": words, "thread_id": thread, "key": "k-\(UUID().uuidString)", "attachments": [String](), "mode": "task", "goal_mode": false,
            "standing": false, "speed": "standard", "plan_first": false,
        ]
        let run: DaemonRun = try JSONDecoder().decode(DaemonRun.self, from: daemon("POST", "/api/runs", JSONSerialization.data(withJSONObject: body)))
        let deadline: Date = Date().addingTimeInterval(120)
        while try JSONDecoder().decode(DaemonRunState.self, from: daemon("GET", "/api/runs/\(run.id)", nil)).active {
            XCTAssertLessThan(Date(), deadline, "the run of \(words.prefix(40)) ends")
            if Date() >= deadline { break }
            Thread.sleep(forTimeInterval: 0.5)
        }
        return run.id
    }

    /// Adds to the chat `thread` what came while the owner was away: tall messages, then `last` as its newest; its run.
    private func addWhileAway(to thread: String, last: String) throws -> String {
        for n in 0..<4 {
            let lines: [String] = (0..<20).map { (line: Int) -> String in "Note \(n) of \(last), line \(line): kept in full." }
            _ = try ask(lines.joined(separator: "\n"), in: thread)
        }
        return try ask(last, in: thread)
    }

    private func openRun(_ app: XCUIApplication, _ run: String) throws {
        app.open(try XCTUnwrap(URL(string: "dotnext://run/\(run)")))
    }

    /// Item 4038: a tap on a notification (here its link, which takes the same path) is a new arrival, so it shows the
    /// chat's newest message with nothing scrolled: at the chat already open and read up, whose half-typed words stay;
    /// after the app was ended; and with another chat chosen on that screen, where the tap used to leave that one.
    func testATappedRunOfTheOpenChatShowsItsNewestMessage() throws {
        let app: XCUIApplication = try launch()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 60), "Dot on the home")
        let runs: [DaemonRun] = try JSONDecoder().decode([DaemonRun].self, from: daemon("GET", "/api/runs?limit=200", nil))
        let seeded: DaemonRun = try XCTUnwrap(runs.first { $0.goal == "last words of chat A" }, "chat A is seeded")
        try openRun(app, seeded.id)
        assertOpensAtTheEnd(app, newest: "Echo: last words of chat A", "tapped-first")

        for _ in 0..<3 { transcript(app).swipeDown() }
        XCTAssertTrue(app.buttons["chat.scrollToBottom"].waitForExistence(timeout: 5), "scrolled up, the way down is there")
        let field: XCUIElement = app.descendants(matching: .any).matching(identifier: "composer.field").firstMatch
        field.tap()
        field.typeText("half a thought")
        XCUIDevice.shared.press(.home)
        // One very tall answer among what came, as a finished run often is.
        _ = try ask("heavy: the report that came while away", in: seeded.threadId)
        try openRun(app, addWhileAway(to: seeded.threadId, last: "last words of chat A, tap 1"))
        assertOpensAtTheEnd(app, newest: "Echo: last words of chat A, tap 1", "tapped-same-chat")
        XCTAssertTrue(((field.value as? String) ?? "").contains("half a thought"), "the draft stays: \(String(describing: field.value))")

        app.terminate()
        try openRun(app, addWhileAway(to: seeded.threadId, last: "last words of chat A, tap 2"))
        assertOpensAtTheEnd(app, newest: "Echo: last words of chat A, tap 2", "tapped-cold")

        switchTo(app, chat: "Long chat B")
        assertOpensAtTheEnd(app, newest: "Done: helpers: the reports of chat B", "tapped-other-chosen")
        XCUIDevice.shared.press(.home)
        try openRun(app, addWhileAway(to: seeded.threadId, last: "last words of chat A, tap 3"))
        assertOpensAtTheEnd(app, newest: "Echo: last words of chat A, tap 3", "tapped-back-to-a")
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
