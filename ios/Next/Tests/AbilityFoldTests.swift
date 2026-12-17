import XCTest

@testable import DotNext

/// Item 3268: the bot profile's connected apps and skills fold to a count instead of one comma-joined line that grew
/// past the screen when an agent had many of them (the owner, 2026-12-17).
final class AbilityFoldTests: XCTestCase {
    func testAClosedListSaysHowManyNamesItHolds() {
        XCTAssertEqual(abilityFoldCount(["Gmail", "Calendar", "Drive"]), "3")
        XCTAssertEqual(abilityFoldCount(["web-research"]), "1")
    }

    func testAnEmptyListSaysSoInsteadOfACount() {
        XCTAssertNotEqual(abilityFoldCount([]), "0")
        XCTAssertFalse(abilityFoldCount([]).isEmpty)
    }
}
