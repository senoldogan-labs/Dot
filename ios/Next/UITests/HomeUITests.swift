import XCTest

/// Home's filters (item 3562, issue #2882): a filter with no chats shows one empty state, centred, with the app's own
/// glyph in the quiet ink, a short title and one calm sentence, read by VoiceOver as a single element.
@MainActor
final class HomeUITests: XCTestCase {
    private func launch(_ scene: String, defaults: [String] = []) -> XCUIApplication {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", scene, "-AppleLanguages", "(en)", "-AppleLocale", "en_US"] + defaults
        app.launch()
        return app
    }

    func testBranchesOfferChatActionsAndUnfoldInPlace() {
        continueAfterFailure = false
        let app: XCUIApplication = launch("n2-home-at-work")
        let all: XCUIElement = app.buttons["home.filter.all"]
        XCTAssertTrue(all.waitForExistence(timeout: 15))
        all.tap()
        let waiting: XCUIElement = app.buttons["home.waiting.thr_today_wait"].firstMatch
        XCTAssertTrue(waiting.waitForExistence(timeout: 5))
        waiting.press(forDuration: 0.8)
        XCTAssertTrue(app.buttons["Rename"].firstMatch.waitForExistence(timeout: 4))
        for action in ["Pin", "Select", "Hide", "Delete…"] {
            XCTAssertTrue(app.buttons[action].firstMatch.exists, action)
        }
        XCTAssertTrue(app.buttons["chats.copyLink"].firstMatch.exists)
        app.buttons["Rename"].firstMatch.tap()
        XCTAssertTrue(app.alerts.firstMatch.waitForExistence(timeout: 4))
        XCTAssertEqual(app.alerts.textFields.firstMatch.value as? String, "Dentist and the website")
        app.alerts.buttons["Cancel"].tap()

        let more: XCUIElement = app.buttons["home.moreChats"].firstMatch
        let older: XCUIElement = app.buttons["home.branch.thr_today_recent"].firstMatch
        XCTAssertFalse(older.exists)
        more.tap()
        XCTAssertTrue(older.waitForExistence(timeout: 4))
        XCTAssertTrue(waiting.isHittable)
        XCTAssertFalse(app.buttons["home.branch.thr_today_older"].firstMatch.exists, "Scout stays folded")
        more.tap()
        XCTAssertTrue(older.waitForNonExistence(timeout: 4))
        more.tap()
        older.press(forDuration: 0.8)
        XCTAssertTrue(app.buttons["Mark as unread"].firstMatch.waitForExistence(timeout: 4))
        app.buttons["Select"].firstMatch.tap()
        let picked: XCUIElement = app.buttons["chats.row.thr_today_recent"].firstMatch
        XCTAssertTrue(picked.waitForExistence(timeout: 5))
        XCTAssertTrue(picked.isSelected)
    }

    /// Item 4405: the search's own chips take the place of the filters, and no filter narrows the list unseen.
    func testTheSearchTakesThePlaceOfTheFiltersAndGivesThemBack() {
        continueAfterFailure = false
        let app: XCUIApplication = launch("n2-home-at-work")
        let working: XCUIElement = app.buttons["home.filter.working"]
        XCTAssertTrue(working.waitForExistence(timeout: 15))
        app.buttons["home.filter.all"].tap()
        let every: XCUIElement = app.buttons["home.moreChats"].firstMatch
        XCTAssertTrue(every.waitForExistence(timeout: 5))
        working.tap()
        XCTAssertTrue(every.waitForNonExistence(timeout: 5))
        app.buttons["home.searchButton"].tap()
        XCTAssertTrue(app.buttons["search.chip.all"].waitForExistence(timeout: 5))
        XCTAssertFalse(working.exists, "one row of chips")
        XCTAssertTrue(every.exists, "the list is every chat")
        app.buttons["home.search.close"].tap()
        XCTAssertTrue(working.waitForExistence(timeout: 5))
        XCTAssertTrue(working.isSelected)
    }

    func testHidingABranchNamesTheOwnersHiddenChats() {
        continueAfterFailure = false
        let app: XCUIApplication = launch("n2-home-at-work")
        let all: XCUIElement = app.buttons["home.filter.all"]
        XCTAssertTrue(all.waitForExistence(timeout: 15))
        all.tap()
        app.buttons["home.moreChats"].firstMatch.tap()
        app.buttons["home.branch.thr_today_recent"].firstMatch.press(forDuration: 0.8)
        app.buttons["Hide"].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Chat hidden. Find it in Dot › Chats › Hidden."].firstMatch.waitForExistence(timeout: 4))
        app.buttons["Undo"].firstMatch.tap()
    }

    /// Item 3781: the profile has the Gallery its chat menu offers; the row opens the same sheet, and an item's Show in
    /// chat goes back to the chat at the message that carries it.
    func testTheProfileGalleryRowOpensTheChatsGalleryAndShowsAnItemInItsChat() {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = ["-DotNextScene", "n2-search-finds", "-AppleLanguages", "(tr)", "-AppleLocale", "tr_TR"]
        app.launch()
        let message: XCUIElement = app.buttons["search.message"]
        XCTAssertTrue(message.waitForExistence(timeout: 15), "the find that opens the chat")
        message.tap()
        let pill: XCUIElement = app.buttons["botChat.pill"]
        XCTAssertTrue(pill.waitForExistence(timeout: 10))
        app.openProfileFromName()
        let gallery: XCUIElement = app.buttons["profile.gallery"]
        XCTAssertTrue(gallery.waitForExistence(timeout: 10), "the profile's Gallery row")
        for _ in 0..<8 where !gallery.isHittable { app.swipeUp() }
        XCTAssertEqual(gallery.label, "Galeri")
        gallery.tap()
        XCTAssertTrue(app.buttons["Fotoğraflar"].waitForExistence(timeout: 10), "the gallery's Photos tab")
        app.buttons["Dosyalar"].firstMatch.tap()
        let menu: XCUIElement = app.buttons["ci-notes.md"].firstMatch
        XCTAssertTrue(menu.waitForExistence(timeout: 10), "the chat's file, with its menu")
        menu.tap()
        let show: XCUIElement = app.buttons["Sohbette göster"]
        XCTAssertTrue(show.waitForExistence(timeout: 5))
        show.tap()
        let answer: XCUIElement = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "ci-notes.md")).firstMatch
        XCTAssertTrue(answer.waitForExistence(timeout: 10), "the chat is back, the profile gone")
        let shown: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isHittable == true"), object: answer)
        XCTAssertEqual(XCTWaiter.wait(for: [shown], timeout: 10), .completed, "the message that carries the file is on screen")
        XCTAssertTrue(app.keyboards.firstMatch.waitForNonExistence(timeout: 5), "the search's find is not opened again over it")
    }

    /// Item 3648: each root stands as it was left: the open page of Settings, and the search of Chats. A tap on Settings
    /// while it stands goes to its own page.
    func testEachRootStandsWhereItWasLeft() {
        let app: XCUIApplication = launch("n2-home-write")
        let settings: XCUIElement = app.buttons["home.tab.settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 15))
        settings.tap()
        let access: XCUIElement = app.buttons["settings.access"]
        XCTAssertTrue(access.waitForExistence(timeout: 10))
        access.tap()
        XCTAssertTrue(app.navigationBars["Access"].waitForExistence(timeout: 5))
        app.buttons["home.tab.chats"].tap()
        XCTAssertTrue(app.buttons["home.tab.chats"].isSelected)
        XCTAssertFalse(app.navigationBars["Access"].exists, "the page left the screen")
        app.buttons["home.tab.settings"].tap()
        XCTAssertTrue(app.navigationBars["Access"].waitForExistence(timeout: 5), "the page stands as it was left")
        app.buttons["home.tab.settings"].tap()
        XCTAssertTrue(access.waitForExistence(timeout: 5), "a second tap goes to Settings' own page")
        app.buttons["home.tab.chats"].tap()
        XCTAssertTrue(app.buttons["home.bot.dot"].waitForExistence(timeout: 5))
    }

    /// Item 4131: the bar's middle place opens the Mac's screen over the page that stands, and closing it returns there.
    func testTheMacOpensOverAPageAndClosesBackToIt() {
        let app: XCUIApplication = launch("n2-home-write")
        let mac: XCUIElement = app.buttons["home.mac"]
        XCTAssertTrue(mac.waitForExistence(timeout: 15))
        app.buttons["home.tab.settings"].tap()
        let access: XCUIElement = app.buttons["settings.access"]
        XCTAssertTrue(access.waitForExistence(timeout: 10))
        access.tap()
        XCTAssertTrue(app.navigationBars["Access"].waitForExistence(timeout: 5))
        mac.tap()
        let take: XCUIElement = app.buttons["mac.take"].firstMatch
        XCTAssertTrue(take.waitForExistence(timeout: 10), "the Mac's screen, only watched")
        app.buttons["Close"].firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Access"].waitForExistence(timeout: 10), "the page it was opened from")
        XCTAssertTrue(app.buttons["home.tab.settings"].isSelected)
    }

    /// On a Turkish phone the last Settings row clears the floating bar and opens; a scrolled
    /// profile has neither a contrasting full-width band nor a one-pixel divider around its back button.
    func testTurkishRootEndAndPushedChromeInBothSchemes() {
        for scheme in ["light", "dark"] {
            let app: XCUIApplication = XCUIApplication()
            app.launchArguments = ["-DotNextScene", "n2-home-write", "-AppleLanguages", "(tr)", "-AppleLocale", "tr_TR",
                                   "-colorScheme", scheme, "-theme", "ocean", "-themeDark", "nord"]
            app.launch()
            let settings: XCUIElement = app.buttons["home.tab.settings"]
            XCTAssertTrue(settings.waitForExistence(timeout: 15))
            settings.tap()
            let last: XCUIElement = app.buttons["settings.gallery"]
            let bar: XCUIElement = app.descendants(matching: .any)["home.tabBar"].firstMatch
            XCTAssertTrue(bar.waitForExistence(timeout: 10))
            for _ in 0..<12 where !last.isHittable || last.frame.maxY + 10 > bar.frame.minY { app.swipeUp() }
            XCTAssertTrue(last.isHittable)
            XCTAssertLessThanOrEqual(last.frame.maxY + 10, bar.frame.minY, "the whole last row clears the bar: \(scheme)")
            last.tap()
            XCTAssertTrue(app.navigationBars["Galeri"].waitForExistence(timeout: 5), "the last row opens the gallery")
            let back: XCUIElement = app.navigationBars.buttons.firstMatch
            XCTAssertTrue(back.waitForExistence(timeout: 5))
            back.tap()
            XCTAssertTrue(last.waitForExistence(timeout: 5), "the native back button returns to Settings")
            app.buttons["home.tab.chats"].tap()
            app.buttons["home.bot.dot"].tap()
            let pill: XCUIElement = app.buttons["botChat.pill"]
            XCTAssertTrue(pill.waitForExistence(timeout: 10))
            app.openProfileFromName()
            let routines: XCUIElement = app.buttons["profile.routines"]
            XCTAssertTrue(routines.waitForExistence(timeout: 10))
            let before: CGFloat = routines.frame.midY
            app.swipeUp()
            XCTAssertLessThan(routines.frame.midY, before, "the page actually scrolled under its navigation bar")
            checkPushedEdge(app, name: "profile", scheme: scheme)
            for _ in 0..<8 where !routines.isHittable {
                if routines.frame.midY < app.windows.firstMatch.frame.midY { app.swipeDown() } else { app.swipeUp() }
            }
            routines.tap()
            let schedules: XCUIElement = app.navigationBars["Zamanlanmış görevler"]
            XCTAssertTrue(schedules.waitForExistence(timeout: 5), "the profile's direct row actually pushed Routines")
            app.scrollViews.firstMatch.swipeUp()
            checkPushedEdge(app, name: "profile-routines", scheme: scheme)
            schedules.buttons.firstMatch.tap()
            XCTAssertTrue(routines.waitForExistence(timeout: 5), "Routines returns to its profile, not to the chat")
            XCTAssertTrue(back.isHittable)
            back.tap()
            XCTAssertTrue(pill.waitForExistence(timeout: 5), "the profile returns to its chat")
            app.terminate()
        }
    }

    private func checkPushedEdge(_ app: XCUIApplication, name: String, scheme: String) {
        let nav: CGRect = app.navigationBars.firstMatch.frame
        let shot: XCUIScreenshot = app.screenshot()
        let attachment: XCTAttachment = XCTAttachment(screenshot: shot)
        attachment.name = "tr-pushed-\(name)-\(scheme)"
        attachment.lifetime = .keepAlways
        add(attachment)
        let pixels: RowMeasure.Pixels = RowMeasure.Pixels(shot.image, pointsWide: app.windows.firstMatch.frame.width)
        // The 4 pt outer gutter is ground, outside controls and cards. Sample every physical
        // pixel through the bar's lower edge, so a one-pixel hairline cannot fall between points.
        let x: Int = Int(4 * pixels.scale)
        let first: Int = Int(nav.midY * pixels.scale)
        let last: Int = Int((nav.maxY + 3) * pixels.scale)
        let below: Int = Int((nav.maxY + 20) * pixels.scale)
        guard first >= 0, last >= first, below < pixels.height else { return XCTFail("navigation bar outside the screenshot: \(nav)") }
        let ground = pixels.pixel(x, below)
        let contrast: Int = (first...last).map { y in
            let ink = pixels.pixel(x, y)
            return max(abs(ink.0 - ground.0), abs(ink.1 - ground.1), abs(ink.2 - ground.2))
        }.max() ?? 0
        XCTAssertLessThanOrEqual(contrast, 5, "a band or separator crosses the \(name) gutter in \(scheme)")
    }

    /// The scene opens on Working with no chats: one empty state stands below the filter words. All, chosen next, shows
    /// the bots there are, which need no chat to stand there, and no empty state.
    func testAFilterWithNoChatsShowsOneEmptyState() {
        let app: XCUIApplication = launch("n2-home-filters-empty")
        let working: XCUIElement = app.buttons["home.filter.working"]
        XCTAssertTrue(working.waitForExistence(timeout: 15))
        XCTAssertTrue(working.isSelected, "the scene opens Home on Working")
        let empty: XCUIElement = app.descendants(matching: .any)["home.filter.empty"].firstMatch
        XCTAssertTrue(empty.waitForExistence(timeout: 5))
        XCTAssertTrue(empty.label.contains("No chats are working."), empty.label)
        XCTAssertTrue(empty.label.contains("Chats that are running show here while Dot works."), empty.label)
        XCTAssertEqual(app.descendants(matching: .any).matching(identifier: "home.filter.empty").count, 1, "one element")
        XCTAssertEqual(empty.frame.midX, app.windows.firstMatch.frame.midX, accuracy: 2, "centred across the page")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "home-filter-working-empty"
        shot.lifetime = .keepAlways
        add(shot)

        app.buttons["home.filter.all"].tap()
        XCTAssertTrue(app.buttons["home.bot.ag_scout"].waitForExistence(timeout: 5), "All shows a bot with no chat yet")
        XCTAssertTrue(app.buttons["home.bot.dot"].exists, "and Dot, the way into a chat with Dot")
        XCTAssertFalse(empty.exists, "no empty state beside rows")
    }

    /// A section with more than three rows shows three at rest with a quiet "Show more (N)" row; a tap shows every
    /// row and reads "Show less", and the open choice stays after a relaunch (item 3572). The one running chat and the
    /// one unread chat count first and never fold behind the cap.
    func testASectionShowsThreeRowsAndRemembersShowMore() {
        let app: XCUIApplication = launch("n2-chats-fold")
        let rows: NSPredicate = NSPredicate(format: "identifier BEGINSWITH 'chats.row.'")
        let more: XCUIElement = app.buttons["chats.recent.more"]
        XCTAssertTrue(more.waitForExistence(timeout: 15), "the section's Show more row")
        // A section left open by an earlier run is folded first, so every run starts from the three rows.
        if more.label == "Show less" { more.tap() }
        let folded: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Show more (5)"), object: more)
        XCTAssertEqual(XCTWaiter.wait(for: [folded], timeout: 5), .completed, "the row names the hidden count: \(more.label)")
        XCTAssertEqual(app.descendants(matching: .any).matching(rows).count, 3, "three rows at rest")
        XCTAssertTrue(app.descendants(matching: .any)["chats.row.thr_fold_work"].exists, "the running chat counts first and never folds")
        XCTAssertTrue(app.descendants(matching: .any)["chats.row.thr_fold_unread"].exists, "the unread chat counts first and never folds")
        XCTAssertFalse(app.descendants(matching: .any)["chats.row.thr_fold_rest4"].exists, "the fourth chat at rest stands behind Show more")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "chats-section-folded"
        shot.lifetime = .keepAlways
        add(shot)

        more.tap()
        let open: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Show less"), object: more)
        XCTAssertEqual(XCTWaiter.wait(for: [open], timeout: 5), .completed, "open, the row reads Show less: \(more.label)")
        let fourth: XCUIElement = app.descendants(matching: .any)["chats.row.thr_fold_rest4"]
        if !fourth.waitForExistence(timeout: 3) { app.swipeUp() }
        XCTAssertTrue(fourth.exists, "the rows behind Show more show")

        app.terminate()
        let again: XCUIApplication = launch("n2-chats-fold")
        let againMore: XCUIElement = again.buttons["chats.recent.more"]
        XCTAssertTrue(againMore.waitForExistence(timeout: 15), "the section's row after a relaunch")
        let kept: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Show less"), object: againMore)
        XCTAssertEqual(XCTWaiter.wait(for: [kept], timeout: 5), .completed, "the open section is remembered: \(againMore.label)")
        let againFourth: XCUIElement = again.descendants(matching: .any)["chats.row.thr_fold_rest4"]
        if !againFourth.waitForExistence(timeout: 3) { again.swipeUp() }
        XCTAssertTrue(againFourth.exists, "the row behind Show more shows after a relaunch")
    }

    /// Two held rewind notes for chats that are not open, recovered into their drafts at launch (item 3578).
    func testRecoveredRewindDraftsMarkTheirChatRows() {
        let app: XCUIApplication = launch("n2-recovered-all")
        for (id, words) in [
            ("thr_rec_a", "Draft · Recovered words for the harbour chat"),
            ("thr_rec_b", "Draft · Recovered words for the tickets chat"),
        ] {
            let row: XCUIElement = app.descendants(matching: .any)["chats.row." + id]
            XCTAssertTrue(row.waitForExistence(timeout: 15), "the row of \(id)")
            XCTAssertTrue(row.label.contains(words), "its recovered draft marked: \(row.label)")
        }
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "recovered-rewind-drafts"
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// Item 3583: the scene opens on a search only hidden chats match, over a full window, and the list ends with
    /// Hidden (5) and Show more chats. Opened from the search, Hidden shows its matches with Unhide; opened without one it
    /// folds its five rows to three (the unread one kept). Older chats are read from its end both times.
    func testTheChatsListsEndAndHiddenInASearch() {
        let app: XCUIApplication = launch("n2-chats-end", defaults: ["-sectionOpened.chats.recent", "NO"])
        let hidden: XCUIElement = app.buttons["chats.hidden"]
        XCTAssertTrue(hidden.waitForExistence(timeout: 15), "the Hidden row at the list's end")
        XCTAssertEqual(hidden.label, "Hidden (5)")
        let showMore: XCUIElement = app.buttons["chats.showMore"]
        XCTAssertTrue(showMore.exists, "Show more chats under it, the window full")
        XCTAssertEqual(showMore.label, "Show more chats")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "chats-end"
        shot.lifetime = .keepAlways
        add(shot)

        hidden.tap()
        let fourth: XCUIElement = app.descendants(matching: .any)["hidden.row.thr_hidden_harbour4"]
        XCTAssertTrue(fourth.waitForExistence(timeout: 10), "the search's hidden matches, unfolded")
        XCTAssertTrue(app.buttons["hidden.unhide.thr_hidden_harbour1"].exists, "Unhide on a match")
        let hiddenMore: XCUIElement = app.buttons["hidden.showMore"]
        if !hiddenMore.waitForExistence(timeout: 3) { app.swipeUp() }
        XCTAssertTrue(hiddenMore.exists, "older hidden chats still read from here")
        app.navigationBars.buttons.element(boundBy: 0).tap()

        let search: XCUIElement = app.searchFields.firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 10), "the list's search, still on harbour")
        XCTAssertTrue(hidden.waitForExistence(timeout: 10), "Hidden stands in a search only hidden chats match")
        XCTAssertEqual(hidden.label, "Hidden (5)", "counting the search's matches")
        XCTAssertTrue(showMore.exists, "Show more chats stands in the search too")
        search.tap()
        search.buttons["Clear text"].tap()
        for _ in 0..<6 where !hidden.isHittable { app.swipeUp() }
        hidden.tap()
        let fold: XCUIElement = app.buttons["chats.hidden.more"]
        XCTAssertTrue(fold.waitForExistence(timeout: 10), "Hidden's own Show more row")
        if fold.label == "Show less" { fold.tap() }
        let folded: XCTNSPredicateExpectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "label == %@", "Show more (2)"), object: fold)
        XCTAssertEqual(XCTWaiter.wait(for: [folded], timeout: 5), .completed, "two hidden chats behind the cap: \(fold.label)")
        let rows: NSPredicate = NSPredicate(format: "identifier BEGINSWITH 'hidden.row.'")
        XCTAssertEqual(app.descendants(matching: .any).matching(rows).count, 3, "three hidden rows at rest")
        XCTAssertTrue(app.descendants(matching: .any)["hidden.row.thr_hidden_harbour5"].exists, "the unread hidden chat never folds")
        XCTAssertFalse(fourth.exists, "the fourth stands behind Show more")
        XCTAssertTrue(hiddenMore.exists, "Show more chats at Hidden's end too")
        fold.tap()
        if !fourth.waitForExistence(timeout: 3) { app.swipeUp() }
        XCTAssertTrue(fourth.exists, "open, every hidden chat shows")
    }

    /// Item 3577: the debug search shows one message result and one file result, VoiceOver reads each one's kind, a
    /// message opens its chat at its message with Find in chat open on the search's words, and a file opens its chat
    /// at the message carrying the file.
    func testASearchMessageOpensAtItsMessageAndAFileOpensItsChat() {
        let messageApp: XCUIApplication = launch("n2-search-finds")
        let message: XCUIElement = messageApp.buttons["search.message"]
        let file: XCUIElement = messageApp.buttons["search.file"]
        XCTAssertTrue(message.waitForExistence(timeout: 15), "the message find")
        XCTAssertTrue(file.waitForExistence(timeout: 15), "the file find")
        XCTAssertTrue(message.label.hasPrefix("Message, "), "VoiceOver reads the kind first: \(message.label)")
        XCTAssertTrue(file.label.hasPrefix("File, "), "VoiceOver reads the kind first: \(file.label)")
        let shot: XCTAttachment = XCTAttachment(screenshot: messageApp.screenshot())
        shot.name = "search-finds"
        shot.lifetime = .keepAlways
        add(shot)

        message.tap()
        let words: XCUIElement = messageApp.textFields["find.words"]
        XCTAssertTrue(words.waitForExistence(timeout: 10), "Find in chat opens with the find")
        XCTAssertEqual(words.value as? String, "afternoons", "the search's words fill the find bar")
        let owner: XCUIElement = messageApp.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "You: Book me the dentist for next week, afternoons")).firstMatch
        XCTAssertTrue(owner.waitForExistence(timeout: 10), "the chat opened at the message")
        let window: CGRect = messageApp.windows.firstMatch.frame
        XCTAssertTrue(owner.isHittable && owner.frame.minY > 0 && owner.frame.maxY < window.maxY, "the message is on screen: \(owner.frame) in \(window)")
        let messageShot: XCTAttachment = XCTAttachment(screenshot: messageApp.screenshot())
        messageShot.name = "search-message-find"
        messageShot.lifetime = .keepAlways
        add(messageShot)
        messageApp.terminate()

        let fileApp: XCUIApplication = launch("n2-search-finds")
        let fileResult: XCUIElement = fileApp.buttons["search.file"]
        XCTAssertTrue(fileResult.waitForExistence(timeout: 15), "the file find on the second launch")
        fileResult.tap()
        XCTAssertTrue(fileApp.scrollViews["chat.transcript"].waitForExistence(timeout: 10), "a file opens its chat")
        let answer: XCUIElement = fileApp.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "ci-notes.md")).firstMatch
        XCTAssertTrue(answer.waitForExistence(timeout: 10), "the chat opened at the message carrying the file")
        let fileWindow: CGRect = fileApp.windows.firstMatch.frame
        XCTAssertTrue(answer.isHittable && answer.frame.minY > 0 && answer.frame.maxY < fileWindow.maxY, "its message is on screen: \(answer.frame) in \(fileWindow)")
    }

    /// A tap on Home's write button, level with the bar and as high (item 3948), opens New chat (items 3573, 3951 and
    /// 3966): the tiles New bot and New group chat side by side, then Dot, Scout and Writer, one row each; a tap on
    /// the second bot opens an empty new chat with it, though it has a chat (item 4410).
    func testATapOnWriteOpensNewChatWithNewBotAtItsTop() {
        let app: XCUIApplication = launch("n2-home-write")
        let write: XCUIElement = app.buttons["home.write"]
        XCTAssertTrue(write.waitForExistence(timeout: 15), "Home's write button")
        XCTAssertEqual(write.label, "New chat")
        let tab: XCUIElement = app.buttons["home.tab.chats"]
        XCTAssertEqual(write.frame.midY, tab.frame.midY, accuracy: 1, "level with the bar's roots")
        XCTAssertEqual(write.frame.height, tab.frame.height + 7, accuracy: 1, "as high as the bar, its 3.5 pt inset included")
        write.tap()
        let scout: XCUIElement = app.descendants(matching: .any)["writePicker.bot.ag_scout"].firstMatch
        XCTAssertTrue(scout.waitForExistence(timeout: 5), "the picker lists the second bot once the agents are read")
        let dot: XCUIElement = app.descendants(matching: .any)["writePicker.bot.dot"].firstMatch
        XCTAssertTrue(dot.exists, "the picker lists Dot first")
        XCTAssertTrue(dot.label.hasPrefix("Dot"), dot.label)
        XCTAssertEqual(scout.label, "Scout, Finds leads and checks them", "a row says who the bot is and what it is for")
        let writer: XCUIElement = app.descendants(matching: .any)["writePicker.bot.ag_writer"].firstMatch
        XCTAssertTrue(writer.exists, "the third bot stands in the picker")
        XCTAssertEqual(writer.label, "Writer, Drafts the mails")
        XCTAssertLessThan(dot.frame.minY, scout.frame.minY, "Dot first, then the other bots")
        XCTAssertLessThan(scout.frame.minY, writer.frame.minY, "Scout before Writer")
        let newBot: XCUIElement = app.buttons["home.newBot"]
        XCTAssertTrue(newBot.isHittable, "New bot is in sight as the sheet opens")
        let newTeam: XCUIElement = app.buttons["home.newTeam"]
        XCTAssertTrue(newTeam.isHittable, "and so is New group chat")
        XCTAssertEqual(newBot.frame.midY, newTeam.frame.midY, accuracy: 1, "the two tiles stand side by side")
        XCTAssertEqual(newBot.frame.width, newTeam.frame.width, accuracy: 1, "and share the width")
        XCTAssertLessThan(newBot.frame.minY, dot.frame.minY, "both stand over the bots")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "home-write-picker"
        shot.lifetime = .keepAlways
        add(shot)

        scout.tap()
        let empty: XCUIElement = app.descendants(matching: .any)["botNewChat"].firstMatch
        XCTAssertTrue(empty.waitForExistence(timeout: 5), "Scout's empty new chat opens")
        let pill: XCUIElement = app.buttons["botChat.pill"]
        XCTAssertTrue(pill.waitForExistence(timeout: 5), "the new chat stands under Scout's header")
        XCTAssertEqual(pill.label, "Scout")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(write.waitForExistence(timeout: 5), "back leads to Chats: no older chat stands between")
    }

    /// Item 3593: with no link, one quiet line stands above the filter words — what is unreachable, what still
    /// works, one next step — in every filter state, once the link line's delay has passed.
    func testHomeSaysOneQuietLineWhileTheMacIsOutOfReach() {
        let app: XCUIApplication = launch("n2-home-offline")
        let line: XCUIElement = app.descendants(matching: .any)["home.linkLine"].firstMatch
        XCTAssertTrue(line.waitForExistence(timeout: 15), "the line shows once the delay has passed")
        XCTAssertTrue(line.label.hasPrefix("Mac asleep or unreachable since "), line.label)
        XCTAssertTrue(
            line.label.contains("Saved chats open, and what you write waits here. Check that your Mac is awake and Dot is running."),
            line.label)
        XCTAssertEqual(app.descendants(matching: .any).matching(identifier: "home.linkLine").count, 1, "one line, no pile-up")
        XCTAssertFalse(app.staticTexts["Your Mac could not be reached."].exists, "the banner stands back behind the line")
        XCTAssertTrue(app.buttons["home.linkLine.retry"].exists, "the line keeps the banner's Try again")
        let all: XCUIElement = app.buttons["home.filter.all"]
        XCTAssertTrue(all.exists)
        XCTAssertLessThanOrEqual(line.frame.maxY, all.frame.minY + 0.5, "above the filter words: \(line.frame) over \(all.frame)")
        let waiting: XCUIElement = app.descendants(matching: .any)["home.waiting.thr_fixture"].firstMatch
        XCTAssertTrue(waiting.exists, "the waiting row shows under the line (item 3624)")
        XCTAssertLessThanOrEqual(line.frame.maxY, waiting.frame.minY + 0.5, "the line over the waiting row: \(line.frame) over \(waiting.frame)")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "home-offline"
        shot.lifetime = .keepAlways
        add(shot)

        app.buttons["home.filter.working"].tap()
        XCTAssertTrue(line.exists, "the line stands in a narrower filter too")
    }

    /// Item 3597: a linked home scene shows no failure banner. Home's first reads can run before the fixture
    /// daemon stands and fail as unreachable; the fixture reads once more, so no false "could not be reached"
    /// stands over a scene whose link is up (the offline scene above keeps its line and Try again).
    func testALinkedHomeSceneShowsNoFailureBanner() {
        let app: XCUIApplication = launch("n2-home-waiting")
        let waiting: XCUIElement = app.descendants(matching: .any)["home.waiting.thr_fixture"].firstMatch
        XCTAssertTrue(waiting.waitForExistence(timeout: 15), "the waiting row shows (item 3624)")
        let dot: XCUIElement = app.descendants(matching: .any)["home.bot.dot"].firstMatch
        XCTAssertTrue(dot.waitForExistence(timeout: 5), "Dot's plain row stands pinned at the top of All (item 3625)")
        XCTAssertLessThanOrEqual(dot.frame.maxY, waiting.frame.minY + 0.5, "the waiting row stands directly under Dot's row: \(dot.frame) over \(waiting.frame)")
        let banner: XCUIElement = app.staticTexts["Your Mac could not be reached."]
        let gone: XCTNSPredicateExpectation = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: banner)
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 5), .completed, "no false banner on a linked scene")
        XCTAssertFalse(app.buttons["Diagnose"].exists, "no Diagnose under a banner that is not there")
        XCTAssertFalse(app.descendants(matching: .any)["home.linkLine"].firstMatch.exists, "no quiet line while linked")
        XCTAssertFalse(app.buttons["home.linkLine.retry"].exists, "no Try again while linked")
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "home-waiting-linked"
        shot.lifetime = .keepAlways
        add(shot)
    }

    /// The empty state follows the chosen text size.
    func testTheEmptyStateFollowsTheChosenTextSize() {
        var heights: [CGFloat] = []
        for size in ["xSmall", "xxxLarge"] {
            let app: XCUIApplication = launch("n2-home-filters-empty", defaults: ["-textSize", size])
            let empty: XCUIElement = app.descendants(matching: .any)["home.filter.empty"].firstMatch
            XCTAssertTrue(empty.waitForExistence(timeout: 15))
            XCTAssertLessThanOrEqual(empty.frame.maxX, app.windows.firstMatch.frame.maxX + 0.5, "\(size): \(empty.frame)")
            heights.append(empty.frame.height)
            app.terminate()
        }
        XCTAssertGreaterThan(heights[1], heights[0] * 1.3, "the empty state grows with the chosen text size: \(heights)")
    }
}
