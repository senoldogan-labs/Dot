import DotEngine
import XCTest

@testable import DotNext

/// Item 3799: a Mac without Screen Recording answered 500, and the screen feed read it again for ever.
final class ScreenFeedRefusalTests: XCTestCase {
    func testAMissingGrantEndsTheRetriesWithTheBlackNoticesWords() {
        let refusal: DaemonRequestError = .status(
            path: "/api/screen/live", code: 403,
            body: #"{"message": "macOS has not granted Screen Recording to the app that runs Dot", "context": {"reason": "permission"}}"#)
        XCTAssertFalse(feedRetries(refusal))
        XCTAssertEqual(feedReason(refusal), blackWords(.permission))
    }
}
