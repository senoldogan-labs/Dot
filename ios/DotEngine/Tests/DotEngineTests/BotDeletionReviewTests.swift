import Foundation
import XCTest

@testable import DotEngine

final class BotDeletionReviewTests: XCTestCase {
    func testEveryMessageCountsButOnlyItsExactWordsAreCopied() throws {
        let wire = #"{"revision":"fixture","messages":[{"id":"a","text":"  İyi\n  günler","attachments":0},{"id":"b","text":"","attachments":2},{"id":"c","text":"  İyi\n  günler","attachments":0}]}"#
        let review = try JSONDecoder().decode(BotDeletionReview.self, from: Data(wire.utf8))
        XCTAssertEqual(review.messages.map(\.id), ["a", "b", "c"])
        XCTAssertEqual(review.messages.map(\.copyText), ["  İyi\n  günler", nil, "  İyi\n  günler"])
        XCTAssertEqual(review.messages[1].attachments, 2)
        XCTAssertThrowsError(try JSONDecoder().decode(BotDeletionReview.self, from: Data("{}".utf8)))
    }
}
