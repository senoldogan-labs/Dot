import DotEngine
import SwiftUI
import XCTest

@testable import DotNext

/// What VoiceOver reads of a sent message (item 3801). A UI test cannot tell: its tree holds elements VoiceOver skips.
final class MentionVoiceOverTests: XCTestCase {
    /// SwiftUI builds its accessibility elements only while something reads them. The simulator's own switch for UI
    /// tests says so; no public call does.
    override func setUpWithError() throws {
        let library: UnsafeMutableRawPointer = try XCTUnwrap(dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW))
        let symbol: UnsafeMutableRawPointer = try XCTUnwrap(dlsym(library, "_AXSSetAutomationEnabled"))
        unsafeBitCast(symbol, to: (@convention(c) (Int32) -> Void).self)(1)
    }

    @MainActor func testAMentionsTagsAreNotReadBesideTheWordsThatNameThem() throws {
        let model: AppModel = AppModel()
        let scout: AgentRecord = AgentRecord(
            id: "ag_scout", name: "Scout", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0,
            look: nil, pausedAt: nil, refuses: nil)
        model.agents = [AgentSummary(record: scout, home: nil, load: nil)]

        let read: [String] = try spoken(UserBubble(text: "@Scout check the leads").environment(model))

        XCTAssertEqual(read, [String(localized: "You: \("@Scout check the leads")")])
    }

    /// The tags are drawn over the words (item 3778): the same words stand a tag higher once the name is a bot's. A UI
    /// test cannot ask for a tag, which XCUITest's tree leaves out with VoiceOver's (item 4038).
    @MainActor func testASentMessageDrawsItsMentionsTagsOverItsWords() {
        let plain: AppModel = AppModel()
        plain.agents = []
        let known: AppModel = AppModel()
        let scout: AgentRecord = AgentRecord(
            id: "ag_scout", name: "Scout", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0,
            look: nil, pausedAt: nil, refuses: nil)
        known.agents = [AgentSummary(record: scout, home: nil, load: nil)]

        XCTAssertGreaterThanOrEqual(height(of: known) - height(of: plain), 16, "a row of tags, at least as high as its face")
    }

    @MainActor private func height(of model: AppModel) -> CGFloat {
        let host: UIHostingController = UIHostingController(rootView: UserBubble(text: "@Scout check the leads").environment(model))
        return host.sizeThatFits(in: CGSize(width: 370, height: 2000)).height
    }

    /// The labels VoiceOver stops at in `view`, in its order.
    @MainActor private func spoken(_ view: some View) throws -> [String] {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        let host: UIHostingController = UIHostingController(rootView: view)
        window.rootViewController = host
        window.makeKeyAndVisible()
        host.view.layoutIfNeeded()
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.5))
        return labels(host.view)
    }

    @MainActor private func labels(_ element: NSObject) -> [String] {
        if element.isAccessibilityElement { return [element.accessibilityLabel ?? ""] }
        if element.accessibilityElementsHidden { return [] }
        let inside: [NSObject] = (element.accessibilityElements as? [NSObject]) ?? (element as? UIView)?.subviews ?? []
        return inside.flatMap(labels)
    }
}
