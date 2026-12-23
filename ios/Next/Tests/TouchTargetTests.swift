import SwiftUI
import UIKit
import XCTest

@testable import DotEngine
@testable import DotNext

/// Item 3895: small controls answer 44 by 44 pt while they are drawn smaller. Each is hosted and measured by the
/// frame of its accessibility element, which follows the shape it takes a tap on.
final class TouchTargetTests: XCTestCase {
    @MainActor func testTheSmallControlsAnswer44By44() throws {
        let chip: SwitcherChip = SwitcherChip(
            target: .main, title: "Parent chat", agentId: nil, look: nil, mark: .working, current: true)

        try assertTargets(of: ChatSwitcher(chips: [chip], select: { _ in }), count: 1)
        try assertTargets(of: SearchChips(scope: .constant(.all)), count: SearchScope.allCases.count)
        try assertTargets(of: LiveMiniPill(surface: .browser, live: true, expand: {}), count: 1)
        try assertTargets(of: Chip(title: "All", systemImage: nil, isSelected: true, action: {}), count: 1)
        try assertTargets(of: WordTarget(title: "Edit") { words in Button {} label: { words } }, count: 1)
        // The cross, up, down and Done (item 3674).
        try assertTargets(
            of: FindBar(words: .constant("dentist"), index: 0, count: 5, step: { _ in }, close: {}, focusesWords: false), count: 4)
    }

    /// A new chat the Mac refused stands its two words one over the other: neither target covers the other.
    @MainActor func testARefusedNewChatsActionsDoNotCoverEachOther() throws {
        let refused: PendingMessage = PendingMessage(
            key: "k", text: "Book the dentist", kind: .run, at: 0, delivery: .rejected(.unreadable))
        let actions: [CGRect] = try assertTargets(of: PendingChatRow(pending: refused, retry: { _ in }, dismiss: { _ in }), count: 2)

        XCTAssertFalse(actions[0].insetBy(dx: 0, dy: 0.5).intersects(actions[1]), "\(actions)")
    }

    /// A chip of the switcher says its chat's title, and how the chat stands as its value.
    @MainActor func testASwitcherChipSaysHowItsChatStands() throws {
        let chip: SwitcherChip = SwitcherChip(
            target: .helper("h"), title: "Read the calendar", agentId: nil, look: nil, mark: .failed, current: false)

        let element: NSObject = try XCTUnwrap(buttons(ChatSwitcher(chips: [chip], select: { _ in })).first)

        XCTAssertEqual(element.accessibilityLabel, "Read the calendar")
        XCTAssertEqual(element.accessibilityValue, ChatStatus.failed.word)
    }

    @discardableResult
    @MainActor private func assertTargets(of view: some View, count: Int) throws -> [CGRect] {
        let frames: [CGRect] = try buttons(view).map(\.accessibilityFrame)
        XCTAssertEqual(frames.count, count, "\(type(of: view))")
        for frame in frames {
            XCTAssertGreaterThanOrEqual(frame.width, 43.99, "\(type(of: view)) \(frame)")
            XCTAssertGreaterThanOrEqual(frame.height, 43.99, "\(type(of: view)) \(frame)")
        }
        return frames
    }

    /// The buttons VoiceOver stops at in `view`, hosted in a window.
    @MainActor private func buttons(_ view: some View) throws -> [NSObject] {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        let host: UIHostingController = UIHostingController(rootView: VStack { view }.frame(maxWidth: .infinity, maxHeight: .infinity))
        window.rootViewController = host
        window.makeKeyAndVisible()
        host.view.layoutIfNeeded()
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.5))
        return elements(host.view).filter { $0.accessibilityTraits.contains(.button) }
    }

    @MainActor private func elements(_ element: NSObject) -> [NSObject] {
        if element.isAccessibilityElement { return [element] }
        if element.accessibilityElementsHidden { return [] }
        let inside: [NSObject] = (element.accessibilityElements as? [NSObject]) ?? (element as? UIView)?.subviews ?? []
        return inside.flatMap(elements)
    }
}
