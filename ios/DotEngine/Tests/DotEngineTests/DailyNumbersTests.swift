import XCTest

@testable import DotEngine

/// The daily numbers of Settings › Maintenance › Speed (item 2305), read as the web's `dailyrules.js` reads them.
final class DailyNumbersTests: XCTestCase {
    private let view: DailyView = DailyView(
        days: ["2026-11-29", "2026-11-30", "2026-12-01"], today: "2026-12-01",
        rows: [
            DailyRow(day: "2026-11-30", name: "runs", dim: "", value: 5, n: 5),
            DailyRow(day: "2026-12-01", name: "runs", dim: "", value: 2, n: 2),
            DailyRow(day: "2026-11-30", name: "ending", dim: "stopped", value: 3, n: 3),
            DailyRow(day: "2026-11-30", name: "tool_errors", dim: "", value: 2, n: 40),
            DailyRow(day: "2026-12-01", name: "tool_errors", dim: "", value: 1, n: 10),
            DailyRow(day: "2026-11-30", name: "first_text_p50", dim: "", value: 4.2, n: 7),
        ])

    private func line(_ id: String) throws -> DailyLine { try XCTUnwrap(dailyLines.first { $0.id == id }) }

    func testACountIsZeroOnADayThatWasReadAndARateIsItsValueOverItsCount() throws {
        XCTAssertEqual(dailySeries(view, try line("stopped")), [nil, 3, 0])
        XCTAssertEqual(dailySeries(view, try line("toolErrors")), [nil, 0.05, 0.1])
        XCTAssertEqual(dailySeries(view, try line("firstText")), [nil, 4.2, nil])
    }

    func testTodayStandsAgainstYesterdayByTheLinesOwnWay() {
        XCTAssertEqual(dailyChange([nil, 3, 0], lowerIsBetter: true), DailyChange(now: 0, before: 3, delta: -3, verdict: .better))
        XCTAssertEqual(dailyChange([0.6, 0.5], lowerIsBetter: false).verdict, .worse)
        XCTAssertEqual(dailyChange([2, 2], lowerIsBetter: true).verdict, .same)
        XCTAssertNil(dailyChange([4.2, nil], lowerIsBetter: true).verdict)
        XCTAssertNil(dailyChange([], lowerIsBetter: true).now)
    }

    func testTheBarsAreSharesOfTheLargestAndTheLinesMatchTheWebs() {
        XCTAssertEqual(dailyBars([nil, 2, 4]), [nil, 0.5, 1])
        XCTAssertEqual(dailyBars([0, 0]), [0, 0])
        XCTAssertEqual(dailyLines.map(\.id), [
            "firstText", "firstToken", "runDone", "gap", "ready", "achieved", "stopped", "retries", "steers", "questions", "stalls", "toolErrors",
            "perDone", "cache",
        ])
    }

    func testTheViewDecodesAsTheDaemonSendsIt() throws {
        let json: Data = Data(#"{"days":["2026-12-01"],"today":"2026-12-01","rows":[{"day":"2026-12-01","name":"runs","dim":"","value":2.0,"n":2}]}"#.utf8)
        let decoded: DailyView = try JSONDecoder().decode(DailyView.self, from: json)
        XCTAssertEqual(decoded.rows.first?.n, 2)
    }
}
