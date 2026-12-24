import XCTest

/// A file's preview reads by its format (the owner's shot of 2026-11-28: `C8.out.md` showed `## Rapor`, `**87 not**` and
/// a table's pipes as raw text, its last lines under Open on Mac and the Share pill). Part of `ChatUITests`, so that
/// ios.yml's chat part runs it on GitHub. The files come from the fixture daemon (`FileFixture`).
extension ChatUITests {
    private func openFile(_ name: String, dark: Bool) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = [
            "-DotNextScene", "n2-file", "-DotNextFile", name, "-AppleLanguages", "(en)", "-AppleLocale", "en_US", "-colorScheme", dark ? "dark" : "light",
        ]
        app.launch()
        XCTAssertTrue(app.navigationBars[name].waitForExistence(timeout: 20), "the preview of \(name)")
        return app
    }

    private func keep(_ app: XCUIApplication, _ name: String) {
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// A Markdown report is drawn as the chat draws an answer: its heading, its bold words without their stars, its
    /// table as a grid; its name and its actions stand at the top, so its last line has nothing over it; and its source is
    /// in the ⋯ menu (item 4143).
    func testAMarkdownFileReadsFormattedWithNothingOverIt() {
        for dark in [false, true] {
            let app: XCUIApplication = openFile("C8.out.md", dark: dark)
            let document: XCUIElement = app.descendants(matching: .any).matching(identifier: "file.markdown").firstMatch
            XCTAssertTrue(document.waitForExistence(timeout: 10), "the formatted report")
            XCTAssertTrue(app.staticTexts["Rapor 1"].exists, "the heading without its marks")
            XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "answer.table").firstMatch.exists, "the table as a grid")
            XCTAssertTrue(app.staticTexts["Not"].exists && app.staticTexts["Karakter"].exists, "the table's header cells")
            for raw in ["## ", "**", "|---", "| N1 |"] {
                XCTAssertFalse(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", raw)).firstMatch.exists, "no raw \(raw)")
            }
            keep(app, "file-markdown-\(dark ? "dark" : "light")")
            // The end of the file, under every control.
            let last: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "Son satır")).firstMatch
            for _ in 0..<12 where !(last.exists && last.isHittable) { document.swipeUp() }
            document.swipeUp()
            usleep(800_000)
            XCTAssertTrue(last.exists, "the last line")
            XCTAssertFalse(app.toolbars.firstMatch.exists, "no bar at the bottom")
            for control in [app.buttons["file.share"], app.buttons["file.more"]] {
                XCTAssertTrue(control.exists, "Share and the menu")
                XCTAssertGreaterThanOrEqual(last.frame.minY, control.frame.maxY, "\(control.label) stands over the text: \(last.frame) \(control.frame)")
            }
            keep(app, "file-markdown-end-\(dark ? "dark" : "light")")
            app.buttons["file.more"].tap()
            app.buttons["Show source"].tap()
            XCTAssertTrue(
                app.descendants(matching: .any).matching(NSPredicate(format: "identifier == 'change.line' AND label CONTAINS %@", "## Rapor 1")).firstMatch.waitForExistence(timeout: 5),
                "the source as written")
            keep(app, "file-markdown-source-\(dark ? "dark" : "light")")
            app.terminate()
        }
    }

    /// A CSV file is a grid: its header row, its rows read by VoiceOver with their column names.
    func testACSVFileIsATable() {
        let app: XCUIApplication = openFile("rows.csv", dark: false)
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "file.table").firstMatch.waitForExistence(timeout: 10), "the grid")
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "file.table.header").firstMatch.exists, "the header row")
        let row: XCUIElement = app.descendants(matching: .any).matching(NSPredicate(format: "identifier == 'file.table.row' AND label BEGINSWITH %@", "id: 1, name: Client 1,"))
            .firstMatch
        XCTAssertTrue(row.exists, "a row with its column names")
        keep(app, "file-csv-light")
    }

    /// A JSON file on one line is laid out, one key to a line; a plain log wraps as text.
    func testAJSONFileIsLaidOutAndALogIsText() {
        let app: XCUIApplication = openFile("doneq.json", dark: false)
        let line: XCUIElement = app.descendants(matching: .any).matching(NSPredicate(format: "identifier == 'change.line' AND label CONTAINS %@", "\"left\": 12")).firstMatch
        XCTAssertTrue(line.waitForExistence(timeout: 10), "the JSON laid out")
        keep(app, "file-json-light")
        app.terminate()
        let log: XCUIApplication = openFile("run.log", dark: true)
        XCTAssertTrue(log.descendants(matching: .any).matching(identifier: "file.text").firstMatch.waitForExistence(timeout: 10), "the log as text")
        XCTAssertTrue(log.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "merged into 17")).firstMatch.exists)
        keep(log, "file-log-dark")
    }

    /// A video of the Mac plays in the sheet with the system's controls, a sound too (item 2671: the owner's video showed
    /// its size, date and folder and an English line on a Turkish phone); a file of no kind the Mac shows says so in the
    /// phone's language.
    func testAVideoAndASoundPlayAndAnotherKindSaysSoInThePhonesLanguage() {
        let video: XCUIApplication = openFile("content_team_intro_HD.mp4", dark: true)
        XCTAssertTrue(video.descendants(matching: .any).matching(identifier: "file.video").firstMatch.waitForExistence(timeout: 10), "the player")
        XCTAssertFalse(video.descendants(matching: .any).matching(identifier: "file.facts").firstMatch.exists, "no facts in its place")
        XCTAssertTrue(video.buttons["file.media.saveVideo"].waitForExistence(timeout: 5), "video offers a Photos copy")
        XCTAssertTrue(video.buttons["file.media.share"].exists, "video offers Share")
        keep(video, "file-video-dark")
        video.terminate()
        let sound: XCUIApplication = openFile("memo.m4a", dark: false)
        XCTAssertTrue(sound.descendants(matching: .any).matching(identifier: "file.audio").firstMatch.waitForExistence(timeout: 10), "the player")
        XCTAssertTrue(sound.buttons["file.media.share"].waitForExistence(timeout: 5), "sound offers Share")
        XCTAssertFalse(sound.buttons["file.media.saveVideo"].exists, "sound offers no Photos save")
        keep(sound, "file-audio-light")
        sound.terminate()
        let other: XCUIApplication = XCUIApplication()
        other.launchArguments = ["-DotNextScene", "n2-file", "-DotNextFile", "old.bin", "-AppleLanguages", "(tr)", "-AppleLocale", "tr_TR", "-colorScheme", "light"]
        other.launch()
        XCTAssertTrue(other.navigationBars["old.bin"].waitForExistence(timeout: 20), "the preview of old.bin")
        XCTAssertTrue(other.descendants(matching: .any).matching(identifier: "file.facts").firstMatch.waitForExistence(timeout: 10), "its facts")
        XCTAssertTrue(other.staticTexts["Bu türdeki dosyalar burada gösterilmiyor."].exists, "why, in Turkish")
        keep(other, "file-other-tr")
    }

    /// How long a file's body takes to show after its sheet, and each of ten fast swipes through it, as XCUITest sees
    /// them: a swipe's time is mostly XCUITest's own (the gesture, then the wait for the app to idle, the deceleration
    /// with it), seconds on a simulator whatever the file.
    private func openAndSwipe(_ name: String, _ identifier: String) -> (opened: TimeInterval, swipes: [TimeInterval]) {
        let app: XCUIApplication = openFile(name, dark: false)
        let start: Date = Date()
        let body: XCUIElement = app.descendants(matching: .any).matching(identifier: identifier).firstMatch
        XCTAssertTrue(body.waitForExistence(timeout: 10), name)
        let opened: TimeInterval = Date().timeIntervalSince(start)
        var swipes: [TimeInterval] = []
        for _ in 0..<10 {
            let swiped: Date = Date()
            body.swipeUp(velocity: .fast)
            swipes.append(Date().timeIntervalSince(swiped))
        }
        keep(app, "file-\(name)-scrolled")
        app.terminate()
        return (opened, swipes)
    }

    /// A Markdown report of 200 KB and a CSV of 5,000 rows open and scroll as the small report does, in the same run:
    /// the size adds less than a second to the open, and no swipe through them takes half again as long as the slowest
    /// through the report (a swipe that scrolls the whole way and decelerates). Judged against the small report, not
    /// against a clock: the runner's simulator is two to three times slower than a Mac's, and XCUITest's own share of a
    /// swipe is seconds (measured on a Mac's simulator: every file opens in 1.2 s, the size adding at most 0.1 s; a
    /// swipe through either large file takes 3.1 s on average, as the report's first swipe does). The measures go to
    /// the log and the result.
    func testLargeFilesOpenAndScrollWithoutAHitch() {
        expectChatFreezeBelowIOS27()
        let base: (opened: TimeInterval, swipes: [TimeInterval]) = openAndSwipe("C8.out.md", "file.markdown")
        var measured: [(name: String, opened: TimeInterval, swipes: [TimeInterval])] = [("C8.out.md", base.opened, base.swipes)]
        for (name, identifier) in [("big.md", "file.markdown"), ("big.csv", "file.table")] {
            let big: (opened: TimeInterval, swipes: [TimeInterval]) = openAndSwipe(name, identifier)
            measured.append((name, big.opened, big.swipes))
        }
        let report: [String] = measured.map { file in
            let slowest: TimeInterval = file.swipes.max() ?? 0
            let mean: TimeInterval = file.swipes.reduce(0, +) / Double(file.swipes.count)
            return "\(file.name) open \(Int(file.opened * 1000)) ms, swipes max \(Int(slowest * 1000)) ms mean \(Int(mean * 1000)) ms"
        }
        for file in measured.dropFirst() {
            XCTAssertLessThan(file.opened - base.opened, 1.0, "\(file.name) opens as the small report does: \(report)")
            XCTAssertLessThan(file.swipes.max() ?? 0, (base.swipes.max() ?? 0) * 1.5, "\(file.name) scrolls without a hitch its size causes: \(report)")
        }
        let measures: XCTAttachment = XCTAttachment(string: report.joined(separator: "\n"))
        measures.name = "file-preview-measures"
        measures.lifetime = .keepAlways
        add(measures)
        print("MEASURES file preview\n" + report.joined(separator: "\n"))
    }
}
