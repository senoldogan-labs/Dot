import XCTest

@testable import DotEngine

final class WatchToolbarTests: XCTestCase {
    /// Deliver the scheduled deadlines ourselves: no sleep, device, or change to a real accessibility setting.
    func testReadingStartsJustBeforeOrAfterTheHideDeadline() throws {
        for alreadyHidden in [false, true] {
            var bar = WatchToolbar()
            bar.update(live: true, voiceOver: false)
            let first = try XCTUnwrap(bar.deadline)
            if alreadyHidden {
                bar.elapsed(first)
                XCTAssertFalse(bar.shown)
            }
            bar.update(live: true, voiceOver: true)
            XCTAssertTrue(bar.shown)
            XCTAssertNil(bar.deadline)
            bar.elapsed(first)
            bar.tap()
            XCTAssertTrue(bar.shown, "neither an old deadline nor a tap removes the controls while reading")
            bar.update(live: true, voiceOver: false)
            let next = try XCTUnwrap(bar.deadline)
            XCTAssertNotEqual(first, next)
            bar.elapsed(first)
            XCTAssertTrue(bar.shown, "a cancelled timer cannot steal the fresh three seconds")
            bar.elapsed(next)
            XCTAssertFalse(bar.shown)
            bar.tap()
            XCTAssertTrue(bar.shown)
            XCTAssertNotNil(bar.deadline)
        }
    }

    func testAnIdlePictureDoesNotStartANewHideTimer() {
        var bar = WatchToolbar()
        bar.update(live: false, voiceOver: true)
        bar.update(live: false, voiceOver: false)
        XCTAssertTrue(bar.shown)
        XCTAssertNil(bar.deadline)
        bar.tap()
        XCTAssertFalse(bar.shown)
        bar.tap()
        XCTAssertTrue(bar.shown)
        XCTAssertNil(bar.deadline)
    }
}
