import SwiftUI
import UIKit
import XCTest

@testable import DotNext

/// Item 4468: a long chat's lazy rows are measured for seconds after it opened. A small drag in that time blanked the page:
/// the height above changed by hundreds of points, and the scroll view stayed at its offset.
@MainActor
final class KeepsPlaceBelowTests: XCTestCase {
    @Observable
    final class Page {
        /// The height of the rows above, which a lazy stack estimates.
        var above: CGFloat = 6_000
        var written: CGFloat = 2_100
        var first: String = "u:run_a"
        var endIsHeld: Bool = false
        var position: ScrollPosition = ScrollPosition()
    }

    private struct Transcript: View {
        @Bindable var page: Page

        var body: some View {
            ScrollView {
                VStack(spacing: 0) {
                    Color.gray.frame(height: page.above)
                        .background { KeepsPlaceBelow(below: page.first, endIsHeld: { page.endIsHeld }) }
                    Color.blue.frame(height: page.written)
                }
            }
            .scrollPosition($page.position)
        }
    }

    func testWhatIsReadStaysWhereItIsAsTheRowsAboveAreMeasured() throws {
        let page: Page = Page()
        let (window, scroll) = try shown(page)
        defer { window.isHidden = true }
        let read: CGFloat = scroll.contentSize.height - scroll.contentOffset.y
        // As the chat of the report was measured: far taller at first, then shorter.
        for height in [13_300.0, 12_735, 6_200] {
            page.above = height
            laidOut(scroll, height + page.written)
            XCTAssertEqual(scroll.contentSize.height - scroll.contentOffset.y, read, accuracy: 1, "measured at \(height)")
        }
    }

    /// Words written below move nothing (item 2110). Nor do rows that went over to the stack below, a change in a stack that
    /// has a row on the screen, or one while the scroll view holds its end itself.
    func testNothingElseMovesWhatIsRead() throws {
        let page: Page = Page()
        let (window, scroll) = try shown(page)
        defer { window.isHidden = true }
        func stays(_ why: String, _ change: () -> Void) {
            let offset: CGFloat = scroll.contentOffset.y
            change()
            laidOut(scroll, page.above + page.written)
            XCTAssertEqual(scroll.contentOffset.y, offset, accuracy: 1, why)
        }
        stays("words written below") { page.written += 300 }
        stays("rows that went over") {
            page.first = "u:run_b"
            page.above -= 400
        }
        page.endIsHeld = true
        stays("the end held by the scroll view") { page.above += 500 }
        page.endIsHeld = false
        scroll.contentOffset.y = 3_000
        stays("a row of the stack on the screen") { page.above += 500 }
    }

    /// Find in chat draws every row and scrolls to a match in one go: the scroll is what the owner asked for.
    func testAScrollMadeAsTheRowsChangeIsNotTakenBack() throws {
        let page: Page = Page()
        let (window, scroll) = try shown(page)
        defer { window.isHidden = true }
        page.above += 9_000
        page.position.scrollTo(y: 2_000)
        laidOut(scroll, page.above + page.written)
        XCTAssertEqual(scroll.contentOffset.y, 2_000 - scroll.adjustedContentInset.top, accuracy: 1)
    }

    private func shown(_ page: Page) throws -> (UIWindow, UIScrollView) {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: Transcript(page: page))
        window.makeKeyAndVisible()
        window.layoutIfNeeded()
        func scrolls(in view: UIView) -> [UIScrollView] { ((view as? UIScrollView).map { [$0] } ?? []) + view.subviews.flatMap(scrolls) }
        let scroll: UIScrollView = try XCTUnwrap(scrolls(in: window).first)
        laidOut(scroll, page.above + page.written)
        // A reader in the rows below, those above out of sight. No anchor holds an end here, as none does under a finger.
        scroll.contentOffset.y = page.above + 900
        return (window, scroll)
    }

    /// Runs until the scroll view's content is `height` tall: what follows a change of it is in the same layout pass.
    private func laidOut(_ scroll: UIScrollView, _ height: CGFloat) {
        let deadline: Date = Date(timeIntervalSinceNow: 5)
        while abs(scroll.contentSize.height - height) > 1, Date() < deadline { RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.01)) }
        XCTAssertEqual(scroll.contentSize.height, height, accuracy: 1)
    }
}
