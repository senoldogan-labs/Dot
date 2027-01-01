import XCTest

@testable import DotEngine

/// Where a held message stands (item 2449), as the web's `messagefocus.js` and its tests.
final class MessageFocusPlacementTests: XCTestCase {
    private func place(top: Double, height: Double, bar: Double, menu: Double) -> FocusPlacement {
        focusPlacement(top: top, height: height, bar: bar, menu: menu, gap: 8, viewTop: 12, viewBottom: 832)
    }

    func testAHeldMessageThatFitsStaysWhereItWasItsReactionsOverIt() {
        XCTAssertEqual(place(top: 300, height: 100, bar: 52, menu: 200), FocusPlacement(top: 240, messageHeight: 100))
    }

    func testAMessageNearAnEdgeMovesJustEnough() {
        // 52 + 8 + 100 + 8 + 200 = 368 tall: from 464 it ends at the screen's foot.
        XCTAssertEqual(place(top: 700, height: 100, bar: 52, menu: 200), FocusPlacement(top: 464, messageHeight: 100))
        XCTAssertEqual(place(top: 20, height: 100, bar: 52, menu: 200), FocusPlacement(top: 12, messageHeight: 100))
    }

    func testAMessageTallerThanTheRoomIsShownFromItsStart() {
        XCTAssertEqual(place(top: -400, height: 2000, bar: 52, menu: 200), FocusPlacement(top: 12, messageHeight: 552))
    }

    func testYourMessageHasNoRoomKeptForReactions() {
        XCTAssertEqual(place(top: 300, height: 60, bar: 0, menu: 150), FocusPlacement(top: 300, messageHeight: 60))
    }

    /// Item 4484: a held message at one place in some eleven took the app with it, as the height of its reactions put them where they
    /// measured a pixel more, and that height where they measured a pixel less.
    func testTheGroupComesToRestWhereverTheMessageStands() {
        // As SwiftUI rounds a height to the pixels of the screen, three to a point.
        func measured(_ height: Double, at top: Double) -> Double { (((top + height) * 3).rounded() - (top * 3).rounded()) / 3 }
        func rests(messageAt top: Double, taking: (Double, Double) -> Double) -> Bool {
            var bar: Double = 0
            for _ in 0..<5 {
                let now: Double = taking(measured(51, at: place(top: top, height: 60, bar: bar, menu: 237).top), bar)
                if now == bar { return true }
                bar = now
            }
            return false
        }
        let places: [Double] = (0..<600).map { 120 + Double($0) / 6 }
        XCTAssertFalse(places.allSatisfy { rests(messageAt: $0) { now, _ in now } }, "the screen of this test has the fault")
        XCTAssertEqual(places.filter { !rests(messageAt: $0, taking: { settledHeight($0, was: $1) }) }, [])
    }

    func testAMeasuredHeightGrowsAtOnceAndShrinksFromAPointOn() {
        XCTAssertEqual(settledHeight(120.5, was: 120), 120.5)
        XCTAssertEqual(settledHeight(120, was: 120.5), 120.5)
        XCTAssertEqual(settledHeight(80, was: 120.5), 80)
    }
}
