import XCTest

@testable import DotEngine

/// What VoiceOver is told of a row or a control (item 4204).
final class SpokenWordsTests: XCTestCase {
    func testAPinnedOrMutedRowSaysSoAndSaysNothingOnceCleared() {
        XCTAssertEqual(rowMarks(pinned: true, muted: true), [.pinned, .muted])
        XCTAssertEqual(rowMarks(pinned: true, muted: false), [.pinned])
        XCTAssertEqual(rowMarks(pinned: false, muted: true), [.muted])
        XCTAssertEqual(rowMarks(pinned: false, muted: false), [])
    }

    func testTwoPicturesOfOneNameHaveTheirOwnPlaces() {
        let ids: [String] = ["att_shot_1", "att_shot_2"]
        XCTAssertEqual(photoPlace(of: "att_shot_1", in: ids), PhotoPlace(number: 1, count: 2))
        XCTAssertEqual(photoPlace(of: "att_shot_2", in: ids), PhotoPlace(number: 2, count: 2))
        XCTAssertNil(photoPlace(of: "att_shot_1", in: ["att_shot_1"]), "one alone needs no number")
        XCTAssertNil(photoPlace(of: "att_gone", in: ids))
    }

    func testTheSameWordsForTwoTasksHaveTheirOwnNames() {
        let first: String = namingTarget("Send now", "Compare the flights to Rome, economy")
        let second: String = namingTarget("Send now", "Compare the flights to Rome, business")
        XCTAssertEqual(first, "Send now, Compare the flights to Rome, economy")
        XCTAssertNotEqual(first, second)
        XCTAssertEqual(namingTarget("Send now", nil), "Send now", "the chat's own message names no task")
    }
}
