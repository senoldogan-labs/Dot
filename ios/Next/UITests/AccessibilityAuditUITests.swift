import XCTest

/// The system's own accessibility audit of the app's main screens (item 3916), on the debug build's fixtures: touch areas,
/// labels, traits, contrast, clipped text and text that does not grow with the chosen size. Every issue of a screen
/// is named in one failure. Small hit areas of words nobody taps and contrast under the floating bars are excluded.
/// For text, an exception names the text itself: a whole row, an unknown element or another kind of finding still
/// fails. The one finding that names nothing and is let pass is bound to its two scenes and its words
/// (`isUnnamedClip`); elsewhere a lack of a name is no evidence for an exception.
final class AccessibilityAuditUITests: XCTestCase {
    /// One kind at a time: the audit of all kinds at once does not end within the system's own limit on a full chat.
    private static let kinds: [XCUIAccessibilityAuditType] = [.hitRegion, .sufficientElementDescription, .trait, .contrast, .textClipped, .dynamicType]
    private static let tapped: Set<XCUIElement.ElementType> = [.button, .link, .switch, .textField, .secureTextField, .textView, .cell]
    /// Only these leaves are one line by design; what they become at the accessibility sizes, wrapped, is not one.
    private static let oneLineTitles: Set<String> = ["home.botRowTitle", "home.teamRowTitle", "chats.oneLineTitle", "home.branchTitle", "helper.oneLine"]
    /// Appearance's small look preview caps its title at AX1 and offers the full name on long press. The system's bar holds
    /// the size of a title in it: the title of Settings, bare in a bar, has this finding and alone on a page none (run
    /// 51872561739).
    private static let cappedTitles: Set<String> = ["appearance.previewTitle", "root.title"]
    /// The names and lines of the two bots at the foot of Home in `n2-home-waiting`.
    private static let lowerBotTexts: Set<[String]> = [
        ["home.botRowTitle", "Scout"], ["home.botRowLine", "Finds leads and checks them"],
        ["home.botRowTitle", "Writer"], ["home.botRowLine", "Drafts the mails"],
    ]
    /// The heights that the header with its fade, and the floating bar with the capsule over it, may cover.
    private static let coveredTop: CGFloat = 140
    private static let coveredBottom: CGFloat = 130

    private typealias Fixture = (scene: String, language: String, dark: Bool)

    /// Run 51853778690 reported this same finding on a bare, unfocused native search field.
    private static func isBareSearchClip(in fixture: Fixture, kind: XCUIAccessibilityAuditType, description: String,
                                         elementType: XCUIElement.ElementType?, identifier: String, label: String) -> Bool {
        fixture == ("settings-home", "tr", false) && kind == .textClipped && description == "Text clipped"
            && elementType == .searchField && identifier.isEmpty && label == "Ayarlarda ara"
    }

    /// The two lowest rows of Home, by their exact words. One view draws them and Dot's row at the top, which has no
    /// finding (run 51860725698), and the same styles in a bare list have none (run 51875571741). That each state of such
    /// a row grows is measured (`AnswerBubbleTests`).
    private static func isLowerBot(in fixture: Fixture, kind: XCUIAccessibilityAuditType, description: String,
                                   elementType: XCUIElement.ElementType?, identifier: String, label: String) -> Bool {
        fixture == ("n2-home-waiting", "tr", false) && kind == .dynamicType
            && description == "Dynamic Type font sizes are partially unsupported" && elementType == .staticText
            && lowerBotTexts.contains([identifier, label])
    }

    /// A message's time: the system's own smallest style, bare in an empty app, has the same finding (run 51856521007).
    /// That a time grows is measured (`AnswerBubbleTests`).
    private static func isMessageTime(in fixture: Fixture, kind: XCUIAccessibilityAuditType, description: String,
                                      elementType: XCUIElement.ElementType?, identifier: String, label: String) -> Bool {
        ["n2-chat", "n2-group"].contains(fixture.scene) && kind == .dynamicType
            && description == "Dynamic Type font sizes are partially unsupported" && elementType == .staticText
            && identifier == "message.time" && label.wholeMatch(of: /[0-9]{2}:[0-9]{2}/) != nil
    }

    /// A text of the two chats that the finding does not name: it holds no element, so nothing says which text or where;
    /// the picture of `n2-chat` at an accessibility size shows none cut (item 4319).
    private static func isUnnamedClip(in fixture: Fixture, kind: XCUIAccessibilityAuditType, description: String) -> Bool {
        ["n2-chat", "n2-group"].contains(fixture.scene) && kind == .textClipped && description == "Text clipped"
    }

    @MainActor
    private func counts(_ issue: XCUIAccessibilityAuditIssue, in screen: CGRect, fixture: Fixture) -> Bool {
        // The system does not always name the element: what is told by its kind or its place cannot be told then.
        guard let element = issue.element else {
            return issue.auditType != .contrast && issue.auditType != .hitRegion 
                && !Self.isUnnamedClip(in: fixture, kind: issue.auditType, description: issue.compactDescription)
        }
        switch issue.auditType {
        case .textClipped, .dynamicType:
            let type = element.elementType
            if type == .searchField {
                return !Self.isBareSearchClip(in: fixture, kind: issue.auditType, description: issue.compactDescription,
                                              elementType: type, identifier: element.identifier, label: element.label)
            }
            for known in [Self.isMessageTime, Self.isLowerBot]
            where known(fixture, issue.auditType, issue.compactDescription, type, element.identifier, element.label) { return false }
            return Self.countsText(issue.auditType, description: issue.compactDescription,
                                   elementType: type, identifier: element.identifier)
        case .hitRegion: return Self.tapped.contains(element.elementType)
        case .contrast: return element.frame.minY >= Self.coveredTop && element.frame.maxY <= screen.maxY - Self.coveredBottom
        default: return true
        }
    }

    private static func countsText(_ kind: XCUIAccessibilityAuditType, description: String,
                                   elementType: XCUIElement.ElementType, identifier: String) -> Bool {
        guard elementType == .staticText else { return true }
        if kind == .textClipped { return !oneLineTitles.contains(identifier) }
        return !(kind == .dynamicType && cappedTitles.contains(identifier)
            && description.localizedCaseInsensitiveContains("partially"))
    }

    func testTextAuditExceptionsAreLimitedToTheirLeafAndFinding() {
        XCTAssertTrue(Self.kinds.contains(.textClipped))
        XCTAssertTrue(Self.kinds.contains(.dynamicType))
        for title in Self.oneLineTitles {
            XCTAssertFalse(Self.countsText(.textClipped, description: "", elementType: .staticText, identifier: title))
            XCTAssertTrue(Self.countsText(.dynamicType, description: "Partially scales", elementType: .staticText, identifier: title))
        }
        for cap in Self.cappedTitles {
            XCTAssertFalse(Self.countsText(.dynamicType, description: "Partially scales", elementType: .staticText, identifier: cap))
            XCTAssertTrue(Self.countsText(.dynamicType, description: "Does not scale", elementType: .staticText, identifier: cap))
            XCTAssertTrue(Self.countsText(.dynamicType, description: "Partially scales", elementType: .button, identifier: cap))
            XCTAssertTrue(Self.countsText(.textClipped, description: "", elementType: .staticText, identifier: cap))
        }
        XCTAssertTrue(Self.countsText(.dynamicType, description: "Partially scales", elementType: .staticText, identifier: ""))
        XCTAssertTrue(Self.countsText(.textClipped, description: "", elementType: .staticText, identifier: "chats.wrappedTitle"))
        for wrapped in ["helper.wrappedLine", "home.branchWrappedTitle", "home.branchState"] {
            XCTAssertTrue(Self.countsText(.textClipped, description: "", elementType: .staticText, identifier: wrapped))
        }

        let lower = Self.isLowerBot
        let home: Fixture = ("n2-home-waiting", "tr", false)
        let partly = "Dynamic Type font sizes are partially unsupported"
        XCTAssertTrue(lower(home, .dynamicType, partly, .staticText, "home.botRowTitle", "Scout"))
        XCTAssertTrue(lower(home, .dynamicType, partly, .staticText, "home.botRowLine", "Drafts the mails"))
        XCTAssertFalse(lower(home, .dynamicType, partly, .staticText, "home.botRowTitle", "Dot"), "the top row")
        XCTAssertFalse(lower(home, .dynamicType, partly, .staticText, "home.botRowLine", "Scout"))
        XCTAssertFalse(lower(home, .dynamicType, partly, .staticText, "", "Drafts the mails"))
        XCTAssertFalse(lower(home, .dynamicType, "Dynamic Type font sizes are unsupported", .staticText, "home.botRowTitle", "Scout"))
        XCTAssertFalse(lower(home, .textClipped, partly, .staticText, "home.botRowTitle", "Scout"))
        XCTAssertFalse(lower(home, .dynamicType, partly, .button, "home.botRowTitle", "Scout"))
        XCTAssertFalse(lower(("n2-home-at-work", "tr", true), .dynamicType, partly, .staticText, "home.botRowTitle", "Scout"))

        let time = Self.isMessageTime
        let chat: Fixture = ("n2-chat", "tr", true)
        XCTAssertTrue(time(chat, .dynamicType, partly, .staticText, "message.time", "20:54"))
        XCTAssertTrue(time(("n2-group", "tr", false), .dynamicType, partly, .staticText, "message.time", "20:54"))
        XCTAssertFalse(time(home, .dynamicType, partly, .staticText, "message.time", "20:54"))
        XCTAssertFalse(time(chat, .textClipped, partly, .staticText, "message.time", "20:54"))
        XCTAssertFalse(time(chat, .dynamicType, "Dynamic Type font sizes are unsupported", .staticText, "message.time", "20:54"))
        XCTAssertFalse(time(chat, .dynamicType, partly, .button, "message.time", "20:54"))
        XCTAssertFalse(time(chat, .dynamicType, partly, .staticText, "", "20:54"), "another time of the chat")
        XCTAssertFalse(time(chat, .dynamicType, partly, .staticText, "message.time", "At 20:54"))

        XCTAssertTrue(Self.isUnnamedClip(in: chat, kind: .textClipped, description: "Text clipped"))
        XCTAssertFalse(Self.isUnnamedClip(in: chat, kind: .textClipped, description: "Different finding"))
        XCTAssertFalse(Self.isUnnamedClip(in: chat, kind: .dynamicType, description: "Text clipped"))
        XCTAssertFalse(Self.isUnnamedClip(in: home, kind: .textClipped, description: "Text clipped"))

        let matches = Self.isBareSearchClip
        let fixture: Fixture = ("settings-home", "tr", false)
        let words = "Text clipped"
        let label = "Ayarlarda ara"
        XCTAssertTrue(matches(fixture, .textClipped, words, .searchField, "", label))
        XCTAssertFalse(matches(("n2-chat", "tr", false), .textClipped, words, .searchField, "", label))
        XCTAssertFalse(matches(("settings-home", "en", false), .textClipped, words, .searchField, "", label))
        XCTAssertFalse(matches(("settings-home", "tr", true), .textClipped, words, .searchField, "", label))
        XCTAssertFalse(matches(fixture, .dynamicType, words, .searchField, "", label))
        XCTAssertFalse(matches(fixture, .textClipped, "Different finding", .searchField, "", label))
        XCTAssertFalse(matches(fixture, .textClipped, words, .textField, "", label))
        XCTAssertFalse(matches(fixture, .textClipped, words, nil, "", label))
        XCTAssertFalse(matches(fixture, .textClipped, words, .searchField, "anotherField", label))
        XCTAssertFalse(matches(fixture, .textClipped, words, .searchField, "", "Another search"))
    }

    @MainActor
    private func audit(_ scene: String, language: String, dark: Bool) throws {
        let app: XCUIApplication = XCUIApplication()
        app.launchArguments = [
            "-DotNextScene", scene, "-AppleLanguages", "(\(language))", "-AppleLocale", language == "tr" ? "tr_TR" : "en_US",
            "-colorScheme", dark ? "dark" : "light",
        ]
        app.launch()
        XCTAssertTrue(app.buttons.firstMatch.waitForExistence(timeout: 20), scene)
        let shot: XCTAttachment = XCTAttachment(screenshot: app.screenshot())
        shot.name = "audit-\(scene)-\(language)-\(dark ? "dark" : "light")"
        shot.lifetime = .keepAlways
        add(shot)
        let screen: CGRect = app.frame
        var found: [String] = []
        for kind in Self.kinds {
            try app.performAccessibilityAudit(for: kind) { issue in
                guard self.counts(issue, in: screen, fixture: (scene, language, dark)) else { return true }
                guard let element = issue.element else {
                    found.append("\(issue.compactDescription) · no element · \(issue.detailedDescription)")
                    return true
                }
                found.append("\(issue.compactDescription) · \(element.identifier) · \(element.label) · \(element.frame)")
                return true
            }
        }
        app.terminate()
        XCTAssertTrue(found.isEmpty, "\(scene) \(language) \(dark ? "dark" : "light"):\n" + found.joined(separator: "\n"))
    }

    @MainActor
    func testChats() throws { try audit("n2-home-waiting", language: "tr", dark: false) }

    @MainActor
    func testChatsAtWork() throws { try audit("n2-home-at-work", language: "tr", dark: true) }

    @MainActor
    func testSettings() throws { try audit("settings-home", language: "tr", dark: false) }

    @MainActor
    func testAChat() throws { try audit("n2-chat", language: "tr", dark: true) }

    @MainActor
    func testAGroupChat() throws { try audit("n2-group", language: "tr", dark: false) }
}
