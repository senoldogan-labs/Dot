import XCTest

@testable import DotNext

/// Item 3647: a chat pushed from outside the home opens under its bot's (or its team's) header, and the owner
/// is resolved once at the tap (`routedOwner`).
final class RoutedOwnerTests: XCTestCase {
    private func owner(known: String?, botOf: String? = nil, groupOf: String? = nil) -> String {
        routedOwner(
            thread: "thr_a", known: known, bots: ["dot", "ag_scout"], groups: ["team_desk"],
            botOf: { _ in botOf }, groupOf: { _ in groupOf })
    }

    func testTheOwnerTheEntryKnowsStandsWhileItStands() {
        XCTAssertEqual(owner(known: "ag_scout", botOf: "dot"), "ag_scout", "the agent's page opens its own bot's chat")
        XCTAssertEqual(owner(known: "team_desk"), "team_desk", "a team's page opens the group chat")
    }

    func testAGoneKnownOwnerFallsToTheChatItself() {
        XCTAssertEqual(owner(known: "ag_gone", botOf: "dot"), "dot", "a deleted bot's chats are Dot's")
        XCTAssertEqual(owner(known: "ag_gone", groupOf: "team_desk"), "team_desk")
    }

    func testWithoutAKnownOwnerTheTeamThenTheBotThenDot() {
        XCTAssertEqual(owner(known: nil, botOf: "ag_scout", groupOf: "team_desk"), "team_desk", "the team leads its chat")
        XCTAssertEqual(owner(known: nil, botOf: "ag_scout"), "ag_scout")
        XCTAssertEqual(owner(known: nil), "dot", "a chat no list holds opens as Dot's, never as a gone bot")
    }
}
