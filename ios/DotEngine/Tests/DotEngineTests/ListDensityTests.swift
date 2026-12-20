import XCTest

@testable import DotEngine

/// Item 3554: the phone's list row density, the web's `dot.density` choices, and the row pitches each draws.
final class ListDensityTests: XCTestCase {
    func testTheStoredDensityKeepsTheWebsRawValuesAndFallsBackToComfortable() {
        XCTAssertEqual(ListDensity.comfortable.rawValue, "comfortable")
        XCTAssertEqual(ListDensity.compact.rawValue, "compact")
        XCTAssertEqual(ListDensity.chosen("comfortable"), .comfortable)
        XCTAssertEqual(ListDensity.chosen("compact"), .compact)
        XCTAssertEqual(ListDensity.chosen(""), .comfortable)
        XCTAssertEqual(ListDensity.chosen("unknown"), .comfortable)
        XCTAssertEqual(ListDensity.allCases, [.comfortable, .compact])
    }

    /// Comfortable draws today's phone rows exactly (`Space.s` 10.5, 49, 63 and the 72 pt home pitch); compact sits
    /// them closer (7, 44, 56 and 64). Every row stays at or above the 44 pt hit floor, natural height included.
    func testEachChoiceDrawsItsRowSpacingAndNeverDropsUnderTheHitFloor() {
        let rows: [(density: ListDensity, padding: Double, row: Double, described: Double, home: Double)] = [
            (.comfortable, 10.5, 49, 63, 72),
            (.compact, 7, 44, 56, 64),
        ]
        for row in rows {
            let metrics: ListRowMetrics = listRowMetrics(row.density)
            XCTAssertEqual(metrics.rowPadding, row.padding, "\(row.density)")
            XCTAssertEqual(metrics.rowMinHeight, row.row, "\(row.density)")
            XCTAssertEqual(metrics.describedMinHeight, row.described, "\(row.density)")
            XCTAssertEqual(metrics.homePitch, row.home, "\(row.density)")
        }
        XCTAssertEqual(ListRowMetrics.hit, 44, "the phone's hit floor")
        for density in ListDensity.allCases {
            let metrics: ListRowMetrics = listRowMetrics(density)
            for height in [metrics.rowMinHeight, metrics.describedMinHeight, metrics.homePitch] {
                XCTAssertGreaterThanOrEqual(height, ListRowMetrics.hit, "\(density)")
            }
            // The row a one-line row actually draws (its minHeight over its natural height) stays at the floor too:
            // compact's 7 pt air with a 23 pt line makes 37 pt, which `rowMinHeight` holds at 44.
            XCTAssertGreaterThanOrEqual(max(metrics.rowMinHeight, metrics.rowPadding * 2 + 23), ListRowMetrics.hit, "\(density)")
        }
    }
}
