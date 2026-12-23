import XCTest

/// A real paired app in the Simulator and the disposable voice service from e2e_talk.sh. The provider, not a sleep,
/// holds the setup at a known point. Neither a WebSocket upgrade nor the daemon's hello means the voice accepted.
@MainActor
final class TalkConnectionUITests: XCTestCase {
    private func fixture(_ path: String, host: URL, method: String) async throws {
        var request = URLRequest(url: host.appending(path: "api/fixture/talk/\(path)"))
        request.httpMethod = method
        request.setValue("Bearer dotnext-e2e-token", forHTTPHeaderField: "Authorization")
        let (_, response) = try await URLSession.shared.data(for: request)
        XCTAssertEqual((response as? HTTPURLResponse)?.statusCode, 204, "voice fixture: \(path)")
    }

    func testOnlyAnAcceptedCallListensAndStartsItsClock() async throws {
        let env = ProcessInfo.processInfo.environment
        guard env["DOTNEXT_HELD_TALK"] == "1", let raw = env["DOTNEXT_E2E_HOST"], let host = URL(string: raw),
            host.scheme == "http", host.host == "127.0.0.1", let key = env["DOTNEXT_E2E_KEY"]
        else { throw XCTSkip("run e2e_talk.sh with a disposable Simulator") }
        let app = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "home", "-DotNextHost", raw, "-DotNextKey", key, "-talk.service", "google", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        let dot = app.buttons["home.bot.dot"]
        XCTAssertTrue(dot.waitForExistence(timeout: 30))
        dot.tap()
        let call = app.buttons["botChat.call"]
        for (answer, firstState) in [("accept", "Listening"), ("greet", "Speaking"), ("think", "Thinking"), ("refuse", "")] {
            XCTAssertTrue(call.waitForExistence(timeout: 15))
            call.tap()
            try await fixture("waiting", host: host, method: "GET")
            let state = app.staticTexts["call.state"]
            XCTAssertTrue(state.waitForExistence(timeout: 5))
            XCTAssertEqual(state.label, "Connecting…")
            XCTAssertFalse(app.staticTexts["call.clock"].exists, "no live clock while setup is held")
            try await fixture(answer, host: host, method: "POST")
            if answer != "refuse" {
                XCTAssertTrue(app.staticTexts["call.clock"].waitForExistence(timeout: 8))
                XCTAssertEqual(state.label, firstState, "the first accepted provider state is preserved")
                let caption = app.staticTexts["call.said"]
                XCTAssertTrue(caption.waitForExistence(timeout: 5))
                XCTAssertEqual(caption.label, "stand-in hears")
                try await fixture("microphone", host: host, method: "GET")
                app.buttons["call.end"].tap()
            } else {
                let reason = app.staticTexts["composer.talkLine"]
                XCTAssertTrue(reason.waitForExistence(timeout: 8))
                XCTAssertTrue(reason.label.contains("fixture denied setup"), reason.label)
                XCTAssertFalse(app.staticTexts["call.clock"].exists)
            }
        }
    }
}
