import SwiftUI
import UIKit
import XCTest

@testable import DotNext

/// Items 4468 and 4469: a long chat's rows are measured for seconds after it opened and as a scroll comes to them, and older
/// ones join above. What is on the screen stayed at the scroll view's offset then, and leapt by the whole change.
@MainActor
final class TranscriptPlaceTests: XCTestCase {
    @Observable
    final class Page {
        /// The rows' heights, by their ids in their order.
        var rows: [Row]
        var endIsHeld: Bool = false
        var position: ScrollPosition = ScrollPosition()
        let place: TranscriptPlace = TranscriptPlace()

        init(_ heights: [CGFloat]) { rows = heights.enumerated().map { Row(id: 100 + $0.offset, height: $0.element) } }
    }

    struct Row: Identifiable {
        let id: Int
        var height: CGFloat
    }

    private struct Transcript<Stack: View>: View {
        @Bindable var page: Page
        @ViewBuilder let stack: (AnyView) -> Stack

        var body: some View {
            ScrollView {
                stack(AnyView(ForEach(page.rows) { row in Color.gray.frame(height: row.height).stands(in: page.place, as: String(row.id)).id(row.id) }))
                    .background { HoldsTranscriptPlace(place: page.place, endIsHeld: { page.endIsHeld }) }
                    .coordinateSpace(.named(TranscriptPlace.space))
                    .onChange(of: page.rows.first.map { String($0.id) }) { before, _ in page.place.first(was: before, of: page.rows.map { String($0.id) }) }
            }
            .scrollPosition($page.position)
        }
    }

    /// Rows above the screen measured far taller, then shorter, as the chat of the report's were: the row read stays.
    func testWhatIsReadStaysAsRowsAboveAreMeasured() throws {
        let page: Page = Page([3_000, 3_000] + Array(repeating: 200, count: 12))
        let (window, scroll) = try shown(page) { rows in VStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        scroll.contentOffset.y -= 150
        let read: CGFloat = scroll.contentSize.height - scroll.contentOffset.y
        for height in [10_300.0, 9_735, 3_200] {
            page.rows[1].height = height
            laidOut(page, scroll)
            XCTAssertEqual(scroll.contentSize.height - scroll.contentOffset.y, read, accuracy: 1, "measured at \(height)")
        }
    }

    /// Words written on the screen or below it move nothing that stands above them (item 2110), a row opened on the screen opens
    /// downward (item 4375), and the scroll view that holds its end is left to it.
    func testARowThatGrowsOnTheScreenMovesOnlyWhatIsBelowIt() throws {
        let page: Page = Page([3_000, 3_000] + Array(repeating: 200, count: 12))
        let (window, scroll) = try shown(page) { rows in VStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        scroll.contentOffset.y -= 150
        func stays(_ why: String, _ change: () -> Void) {
            let offset: CGFloat = scroll.contentOffset.y
            change()
            laidOut(page, scroll)
            XCTAssertEqual(scroll.contentOffset.y, offset, accuracy: 1, why)
        }
        stays("words written in the last row") { page.rows[13].height += 300 }
        stays("a row opened in the middle of the screen") { page.rows[11].height += 250 }
        page.endIsHeld = true
        stays("the scroll view's to hold") { page.rows[0].height += 500 }
    }

    /// The scroll view holds its end itself, and misses a second change in one pass (this one has no anchor and misses each): the
    /// end is on the screen all the same.
    func testTheEndStaysOnTheScreenWhereItsAnchorMissesAChange() throws {
        let page: Page = Page([3_000, 3_000] + Array(repeating: 200, count: 12))
        let (window, scroll) = try shown(page) { rows in VStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        page.endIsHeld = true
        page.rows[1].height += 21_135
        laidOut(page, scroll)
        XCTAssertEqual(scroll.contentOffset.y, scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height, accuracy: 1)
    }

    /// Older rows join a lazy stack above the first one, which is on the screen: it stays where it stood, also as the last row,
    /// on the screen with it, gets longer in that moment.
    func testWhatIsReadStaysAsOlderRowsJoin() throws {
        let page: Page = Page(Array(repeating: 90, count: 30))
        let (window, scroll) = try shown(page) { rows in LazyVStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        scroll.contentOffset.y = 40
        laidOut(page, scroll)
        let read: CGFloat = scroll.contentSize.height - scroll.contentOffset.y
        page.rows.insert(contentsOf: (60..<100).map { Row(id: $0, height: 90) }, at: 0)
        laidOut(page, scroll)
        XCTAssertEqual(scroll.contentSize.height - scroll.contentOffset.y, read, accuracy: 1)
    }

    /// Find in chat draws every row and scrolls to a match in one go: the scroll is what the owner asked for.
    func testAScrollMadeAsRowsJoinIsNotTakenBack() throws {
        let page: Page = Page(Array(repeating: 90, count: 30))
        let (window, scroll) = try shown(page) { rows in LazyVStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        page.rows.insert(contentsOf: (0..<100).map { Row(id: $0, height: 90) }, at: 0)
        page.position.scrollTo(y: 2_000)
        laidOut(page, scroll)
        XCTAssertEqual(scroll.contentOffset.y, 2_000 - scroll.adjustedContentInset.top, accuracy: 1)
    }

    /// Find in chat draws every row, and closing it the newest alone: rows that left above a match the owner went to are no join,
    /// which would take the page to the top of those that are left. The scroll view pulls it back to their end, as it did.
    func testRowsThatLeaveTheTopAreNoJoin() throws {
        let page: Page = Page(Array(repeating: 90, count: 130))
        let (window, scroll) = try shown(page) { rows in LazyVStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        scroll.contentOffset.y = 2_000
        laidOut(page, scroll)
        page.rows.removeFirst(100)
        laidOut(page, scroll)
        XCTAssertEqual(scroll.contentOffset.y, scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height, accuracy: 1)
    }

    private func shown(_ page: Page, @ViewBuilder stack: @escaping (AnyView) -> some View) throws -> (UIWindow, UIScrollView) {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: Transcript(page: page, stack: stack))
        window.makeKeyAndVisible()
        window.layoutIfNeeded()
        func scrolls(in view: UIView) -> [UIScrollView] { ((view as? UIScrollView).map { [$0] } ?? []) + view.subviews.flatMap(scrolls) }
        let scroll: UIScrollView = try XCTUnwrap(scrolls(in: window).first)
        laidOut(page, scroll)
        // At its end, which no anchor holds here, as none does under a finger.
        scroll.contentOffset.y = scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height
        return (window, scroll)
    }

    /// Runs until the content is as tall as the page's rows: what follows a change of it is in the same layout pass.
    private func laidOut(_ page: Page, _ scroll: UIScrollView) {
        let height: CGFloat = page.rows.map(\.height).reduce(0, +)
        let deadline: Date = Date(timeIntervalSinceNow: 5)
        repeat { RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.02)) } while abs(scroll.contentSize.height - height) > 1 && Date() < deadline
        XCTAssertEqual(scroll.contentSize.height, height, accuracy: 1)
    }
}
