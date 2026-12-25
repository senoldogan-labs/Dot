import DotEngine
import XCTest

final class ScheduleDraftWriteTests: XCTestCase {
    func testOneWriteUntilTheReplyAndNoSecondWriteWhileClosing() {
        var phase = ScheduleDraftWrite.editing
        var writes = 0
        for _ in 0..<3 where phase.begin() { writes += 1 }
        XCTAssertEqual(writes, 1)
        XCTAssertEqual(phase, .saving)
        XCTAssertFalse(phase.canChange)
        phase.finish(nil)
        XCTAssertEqual(phase, .saved)
        XCTAssertFalse(phase.canChange)
        XCTAssertFalse(phase.begin(), "the confirmation is not another invitation to submit")
    }

    func testRefusalReopensEditingWithoutSendingAgain() {
        var phase = ScheduleDraftWrite.editing
        XCTAssertTrue(phase.begin())
        XCTAssertFalse(phase.begin(), "a second Save before the Mac replies must not send")
        phase.finish(.other("Not saved"))
        XCTAssertEqual(phase, .failed(.other("Not saved")))
        XCTAssertTrue(phase.canChange)
        XCTAssertTrue(phase.begin(), "only an explicit new Save retries")
        XCTAssertEqual(phase, .saving)
    }
}
