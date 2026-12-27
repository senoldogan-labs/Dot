import DotEngine
import XCTest

@testable import DotNext

/// What the phone holds down on the Mac is let go when its picture stops (item 4028): the Mac hears the phone go on, so
/// it would keep the button down and turn the next slide into a drag.
@MainActor
final class MacControlDragTests: XCTestCase {
    func testADragEndsWithThePictureAndOnlyOnce() {
        let control: MacControl = MacControl()
        control.holdSample()
        control.pictureIsLive = true
        control.pad([.dragBegan])
        XCTAssertEqual(told(control), 1, "the press")
        control.pictureIsLive = false
        XCTAssertEqual(told(control), 2, "the release, though the picture is gone")
        control.pad([.move(dx: 40, dy: 0, seconds: 0.016), .dragEnded])
        XCTAssertEqual(told(control), 2, "a finger on a picture that stopped does nothing more")
    }

    /// Item 4330: **Finish** keeps the Mac until what was typed before it is answered, and takes nothing more meanwhile.
    func testFinishWaitsForTheAnswerAndTakesNothingNew() {
        let control: MacControl = MacControl()
        control.holdSample()
        control.pictureIsLive = true
        control.type("a")
        control.giveBack()
        XCTAssertTrue(control.holding, "the Mac has not answered the text")
        XCTAssertTrue(control.givingBack)
        control.type("b")
        XCTAssertEqual(told(control), 1)
        control.release()
        XCTAssertFalse(control.holding)
        XCTAssertFalse(control.givingBack)
    }

    /// Item 4330: a link that breaks meanwhile gives the Mac back too, and takes it no second time.
    func testALinkThatBreaksDuringFinishGivesTheMacBack() {
        let control: MacControl = MacControl()
        control.holdSample()
        control.pictureIsLive = true
        control.type("a")
        control.giveBack()
        XCTAssertTrue(control.holding)
        XCTAssertFalse(control.linkBroke(), "no second try")
        XCTAssertFalse(control.holding)
        XCTAssertEqual(control.phase, .off)
    }

    /// How many messages the presses and releases made, those that wait for the next frame included.
    private func told(_ control: MacControl) -> Int { control.queue.sent + control.queue.waiting.count }
}
