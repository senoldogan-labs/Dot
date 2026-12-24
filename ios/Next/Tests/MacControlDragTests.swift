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

    /// How many messages the presses and releases made, those that wait for the next frame included.
    private func told(_ control: MacControl) -> Int { control.queue.sent + control.queue.waiting.count }
}
