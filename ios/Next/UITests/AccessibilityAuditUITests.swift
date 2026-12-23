import XCTest

/// The system's own accessibility audit of the app's main screens (item 3916), on the debug build's fixtures: touch areas,
/// labels, traits, contrast and text that does not grow with the chosen size. Every issue of a screen is named in one
/// failure, so that a run says all there is to do.
///
/// Three kinds of finding are left out, because they are true of a screen that is right: a small "touch area" of words
/// nobody taps, a weak contrast in the bands of the floating bars, where rows scroll under the glass, and text that the
/// system calls partly growing, as it does at each limit of ours. So the bars' own words are not checked for contrast
/// here, nor is a limit set by mistake. Clipped text is not asked at all: a row's title is one line on purpose.
final class AccessibilityAuditUITests: XCTestCase {
    /// One kind at a time: the audit of all kinds at once does not end within the system's own limit on a full chat.
    private static let kinds: [XCUIAccessibilityAuditType] = [.hitRegion, .sufficientElementDescription, .trait, .contrast, .dynamicType]
    private static let tapped: Set<XCUIElement.ElementType> = [.button, .link, .switch, .textField, .secureTextField, .textView, .cell]
    /// The heights that the header with its fade, and the floating bar with the capsule over it, may cover.
    private static let coveredTop: CGFloat = 140
    private static let coveredBottom: CGFloat = 130

    @MainActor
    private func counts(_ issue: XCUIAccessibilityAuditIssue, in screen: CGRect) -> Bool {
        // The system does not always name the element: what is told by its kind or its place cannot be told then.
        if issue.auditType == .dynamicType { return !issue.compactDescription.contains("partially") }
        guard let element = issue.element else { return issue.auditType != .contrast && issue.auditType != .hitRegion }
        switch issue.auditType {
        case .hitRegion: return Self.tapped.contains(element.elementType)
        case .contrast: return element.frame.minY >= Self.coveredTop && element.frame.maxY <= screen.maxY - Self.coveredBottom
        default: return true
        }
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
                guard self.counts(issue, in: screen) else { return true }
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
    func testTasks() throws { try audit("n2-tasks-root", language: "tr", dark: true) }

    @MainActor
    func testSettings() throws { try audit("settings-home", language: "tr", dark: false) }

    @MainActor
    func testAChat() throws { try audit("n2-chat", language: "tr", dark: true) }

    @MainActor
    func testAGroupChat() throws { try audit("n2-group", language: "tr", dark: false) }
}
