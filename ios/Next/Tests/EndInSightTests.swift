import SwiftUI
import XCTest

@testable import DotNext

/// A message's answer is not timed once the end of its chat went out of the owner's sight (item 3890): the chat says so as
/// it happens, since a row far below what the owner reads is made only when they come back.
final class EndInSightTests: XCTestCase {
    @MainActor @Observable final class Seen {
        var pinned: Bool = true
        var isCovered: Bool = false
        var told: [Bool] = []
        var pushed: [Int] = []
    }

    private struct Chat: View {
        @Bindable var seen: Seen

        var body: some View {
            NavigationStack(path: $seen.pushed) {
                Color.clear
                    .modifier(EndInSight(
                        pinned: $seen.pinned, isCovered: seen.isCovered, left: { seen.told.append(false) },
                        cameBack: { seen.told.append(true) }))
                    .navigationDestination(for: Int.self) { _ in Color.clear }
            }
        }
    }

    @MainActor func testScrollingUpOrASheetEndsTheWaitBeforeTheOwnerComesBack() throws {
        let seen: Seen = Seen()
        let window: UIWindow = try shown(seen)
        defer { window.isHidden = true }
        XCTAssertEqual(seen.told, [true], "a chat opens at its end")

        seen.pinned = false
        settle()
        XCTAssertEqual(seen.told, [true, false], "scrolled up")
        seen.pinned = true
        settle()
        XCTAssertEqual(seen.told, [true, false, true], "back at the end")

        seen.isCovered = true
        settle()
        XCTAssertEqual(seen.told, [true, false, true, false], "under a sheet")
    }

    @MainActor func testAChatUnderAPushedScreenIsInSightAgainAsTheScreenGoes() throws {
        let seen: Seen = Seen()
        let window: UIWindow = try shown(seen)
        defer { window.isHidden = true }
        XCTAssertEqual(seen.told, [true])

        seen.pushed = [1]
        settle(1.5)
        seen.pushed = []
        settle(1.5)
        XCTAssertEqual(seen.told, [true, true], "back from a task, or a bot's page")

        seen.pushed = [1]
        settle(1.5)
        seen.pinned = false
        settle()
        seen.pushed = []
        settle(1.5)
        XCTAssertEqual(seen.told, [true, true, false], "back, scrolled up")
    }

    @MainActor private func shown(_ seen: Seen) throws -> UIWindow {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: Chat(seen: seen))
        window.makeKeyAndVisible()
        settle()
        return window
    }

    @MainActor private func settle(_ seconds: TimeInterval = 0.2) { RunLoop.main.run(until: Date(timeIntervalSinceNow: seconds)) }
}
