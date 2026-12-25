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

/// A watcher list may not paint over a row write in flight, or show a later GET and then a delayed PATCH receipt.
final class WatcherPageReadsTests: XCTestCase {
    func testReadsAreFencedUntilTheWriteReceiptArrives() throws {
        var gate = WatcherPageReads()
        let old = try XCTUnwrap(gate.beginRead())
        XCTAssertTrue(gate.accepts(old))
        XCTAssertTrue(gate.beginWrite("watcher"))
        XCTAssertTrue(gate.busy("watcher"))
        XCTAssertFalse(gate.beginWrite("watcher"), "the same row admits only one write")
        XCTAssertFalse(gate.accepts(old), "a GET begun before the write cannot repaint the row")
        XCTAssertNil(gate.beginRead(), "no GET can paint a later row while a possible older PATCH receipt is pending")
        XCTAssertTrue(gate.finishWrite("watcher"), "the last completion asks for a fresh read")
        XCTAssertFalse(gate.busy("watcher"))
        XCTAssertFalse(gate.accepts(old))
        let fresh = try XCTUnwrap(gate.beginRead())
        XCTAssertTrue(gate.accepts(fresh), "a read after the receipt can show intervening edits")
    }

    func testOtherPendingWritesAlsoFenceTheList() throws {
        var gate = WatcherPageReads()
        XCTAssertTrue(gate.beginWrite("first"))
        XCTAssertTrue(gate.beginWrite("second"))
        XCTAssertTrue(gate.beginWrite(nil), "the new watcher's form is a separate write")
        XCTAssertFalse(gate.finishWrite("first"))
        XCTAssertFalse(gate.finishWrite(nil))
        XCTAssertNil(gate.beginRead(), "the second row's write is still pending")
        XCTAssertTrue(gate.finishWrite("second"), "even a failed last write must make the suppressed read possible")
        let current = try XCTUnwrap(gate.beginRead())
        XCTAssertTrue(gate.accepts(current))
    }
}
