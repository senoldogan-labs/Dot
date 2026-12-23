import XCTest

@testable import DotNext

/// Item 3645: when a question that comes leaves the box to the owner.
final class StillWritingTests: XCTestCase {
    func testTheCursorOrDictationIsWriting() {
        XCTAssertTrue(stillWriting(before: false, focused: true, dictating: false, hasContent: false))
        XCTAssertTrue(stillWriting(before: false, focused: false, dictating: true, hasContent: false))
    }

    func testWordsLeftInTheBoxAreStillWrittenUntilTheyGo() {
        XCTAssertTrue(stillWriting(before: true, focused: false, dictating: false, hasContent: true))
        XCTAssertFalse(stillWriting(before: true, focused: false, dictating: false, hasContent: false), "sent, or taken out")
    }

    func testWordsKeptFromAnEarlierVisitDoNotHoldAQuestionBack() {
        XCTAssertFalse(stillWriting(before: false, focused: false, dictating: false, hasContent: true))
    }
}
