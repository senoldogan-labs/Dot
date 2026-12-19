import XCTest

@testable import DotEngine

final class ScheduleEditTimingTests: XCTestCase {
    func testExistingRhythmsSelectOnlyEquivalentPresets() {
        let expected: [(String, ScheduleRhythm)] = [
            ("0 * * * *", .hourly),
            ("3 8 * * *", .daily(hour: 8, minute: 3)),
            ("45 23 * * 1-5", .weekdays(hour: 23, minute: 45)),
            ("4 6 * * 0", .weekly(weekday: 0, hour: 6, minute: 4)),
            ("5 10,15 * * 1-5", .custom("5 10,15 * * 1-5")),
        ]
        for (cron, rhythm) in expected {
            XCTAssertEqual(ScheduleEditTiming(cron: cron, runAt: nil).original, rhythm)
        }
    }

    func testTitleOnlyKeepsCronAndExactOneOffInstants() throws {
        let rawCron = "05  8 * * *"
        let repeatTiming = ScheduleEditTiming(cron: rawCron, runAt: nil)
        let repeating = repeatTiming.values(for: repeatTiming.original, in: .gmt)
        XCTAssertEqual(repeating.cron, rawCron)
        XCTAssertNil(repeating.at)

        // Helsinki repeats 03:30; the schedule form's minute-only display loses both the offset and seconds.
        let zone = try XCTUnwrap(TimeZone(identifier: "Europe/Helsinki"))
        for (epoch, expected) in [(1_824_942_627.0, "00:30:27Z"), (1_824_946_227.0, "01:30:27Z"), (1_824_946_227.123456, "01:30:27.123456Z")] {
            let timing = ScheduleEditTiming(cron: nil, runAt: epoch)
            let once = timing.values(for: timing.original, in: zone)
            XCTAssertNil(once.cron)
            XCTAssertEqual(once.at, "2027-10-31T\(expected)")
        }
    }

    func testTransitionsSendExactlyOneNonNullTimingField() throws {
        let instant = try XCTUnwrap(PhoneTimes.moment("2027-01-15T12:00:00Z"))
        let zone = try XCTUnwrap(TimeZone(identifier: "Europe/Istanbul"))
        let repeatTiming = ScheduleEditTiming(cron: "0 8 * * *", runAt: nil)
        let onceTiming = ScheduleEditTiming(cron: nil, runAt: instant.timeIntervalSince1970)
        let once = repeatTiming.values(for: .once(instant), in: zone)
        let weekly = onceTiming.values(for: .weekly(weekday: 6, hour: 23, minute: 4), in: zone)
        XCTAssertNil(once.cron)
        XCTAssertEqual(once.at, "2027-01-15T15:00")
        XCTAssertEqual(weekly.cron, "4 23 * * 6")
        XCTAssertNil(weekly.at)
    }
}
