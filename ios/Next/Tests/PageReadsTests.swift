import XCTest

@testable import DotNext

/// Items 3990 and 3995: a page takes only the answer of the newest read it asked for, whichever answer comes
/// last. A pull's read is never cancelled, so this count, not cancellation alone, is what keeps an older answer
/// off the page; a cancelled ask is still refused, so leaving a page ends its read quietly.
final class PageReadsTests: XCTestCase {
    func testAnOlderAnswerIsDroppedOnceANewerReadIsAskedFor() {
        var reads = PageReads()
        let first: Int = reads.begin()
        XCTAssertTrue(reads.accepts(first), "the only read asked for is taken")
        let second: Int = reads.begin()
        XCTAssertFalse(reads.accepts(first), "a second pull leaves the first answer with nothing to write")
        XCTAssertFalse(reads.isNewest(first))
        XCTAssertTrue(reads.accepts(second))
        XCTAssertTrue(reads.isNewest(second))
    }

    func testAnswersInOrderAreEachTaken() {
        var reads = PageReads()
        let first: Int = reads.begin()
        XCTAssertTrue(reads.accepts(first))
        let second: Int = reads.begin()
        XCTAssertTrue(reads.accepts(second), "a read begun after the last answer landed is the newest")
    }

    func testACancelledAskIsRefusedButStillNewest() async {
        var reads = PageReads()
        let mine: Int = reads.begin()
        let task = Task { () -> (Bool, Bool) in
            while !Task.isCancelled { await Task.yield() }
            return (reads.accepts(mine), reads.isNewest(mine))
        }
        task.cancel()
        let (accepted, newest): (Bool, Bool) = await task.value
        XCTAssertFalse(accepted, "a read of a page that was left does not land")
        XCTAssertTrue(newest, "the plain comparison still names it newest, so a loading flag can clear")
    }
}
