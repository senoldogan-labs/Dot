import XCTest

/// The system's own accessibility audit of the app's main screens (item 3916), on the debug build's fixtures: touch areas,
/// labels, traits, contrast, clipped text and text that does not grow with the chosen size. Every issue of a screen
/// is named in one failure. Small hit areas of words nobody taps and contrast under the floating bars are excluded.
/// For text, an exception names the text itself: a whole row, an unknown element or another kind of finding still
/// fails. The first night may identify more deliberate limits; a lack of a name is not evidence for one.
final class AccessibilityAuditUITests: XCTestCase {
    /// One kind at a time: the audit of all kinds at once does not end within the system's own limit on a full chat.
    private static let kinds: [XCUIAccessibilityAuditType] = [.hitRegion, .sufficientElementDescription, .trait, .contrast, .textClipped, .dynamicType]
    private static let tapped: Set<XCUIElement.ElementType> = [.button, .link, .switch, .textField, .secureTextField, .textView, .cell]
    /// Only these title leaves are one line by design; the chat's wrapped accessibility-size title is not one.
    private static let oneLineTitles: Set<String> = ["home.botRowTitle", "home.teamRowTitle", "chats.oneLineTitle"]
    /// Appearance's small look preview caps its title at AX1 and offers the full name on long press.
    private static let cappedTitles: Set<String> = ["appearance.previewTitle"]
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

    @MainActor
    private func counts(_ issue: XCUIAccessibilityAuditIssue, in screen: CGRect, fixture: Fixture) -> Bool {
        // The system does not always name the element: what is told by its kind or its place cannot be told then.
        guard let element = issue.element else { return issue.auditType != .contrast && issue.auditType != .hitRegion }
        switch issue.auditType {
        case .textClipped, .dynamicType:
            let type = element.elementType
            if type == .searchField {
                return !Self.isBareSearchClip(in: fixture, kind: issue.auditType, description: issue.compactDescription,
                                              elementType: type, identifier: element.identifier, label: element.label)
            }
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
        let cap = "appearance.previewTitle"
        XCTAssertFalse(Self.countsText(.dynamicType, description: "Partially scales", elementType: .staticText, identifier: cap))
        XCTAssertTrue(Self.countsText(.dynamicType, description: "Does not scale", elementType: .staticText, identifier: cap))
        XCTAssertTrue(Self.countsText(.textClipped, description: "", elementType: .staticText, identifier: cap))
        XCTAssertTrue(Self.countsText(.dynamicType, description: "Partially scales", elementType: .staticText, identifier: ""))
        XCTAssertTrue(Self.countsText(.dynamicType, description: "Partially scales", elementType: .button, identifier: cap))
        XCTAssertTrue(Self.countsText(.textClipped, description: "", elementType: .staticText, identifier: "chats.wrappedTitle"))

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
                let name: String = issue.element.map { $0.identifier.isEmpty ? $0.label : $0.identifier } ?? "no element"
                found.append("\(issue.compactDescription) · \(name) · \(issue.element?.frame ?? .zero)")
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
