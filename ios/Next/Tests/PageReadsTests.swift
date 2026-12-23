import XCTest

@testable import DotNext

/// Item 3990: a page takes only the answer of the newest read it asked for, whichever answer comes last. A pull's
/// read is never cancelled, so this count, not cancellation, is what keeps an older answer off the page.
final class PageReadsTests: XCTestCase {
    func testAnOlderAnswerIsDroppedOnceANewerReadIsAskedFor() {
        var reads = PageReads()
        let first: Int = reads.begin()
        XCTAssertTrue(reads.accepts(first), "the only read asked for is taken")
        let second: Int = reads.begin()
        XCTAssertFalse(reads.accepts(first), "a second pull leaves the first answer with nothing to write")
        XCTAssertTrue(reads.accepts(second))
    }

    func testAnswersInOrderAreEachTaken() {
        var reads = PageReads()
        let first: Int = reads.begin()
        XCTAssertTrue(reads.accepts(first))
        let second: Int = reads.begin()
        XCTAssertTrue(reads.accepts(second), "a read begun after the last answer landed is the newest")
    }
}
