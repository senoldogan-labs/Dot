import Foundation
import XCTest

@testable import DotEngine

/// Item 3778: a mentioned bot or team wears its face and tag colour; an `@word` that names nobody stays plain.
final class MentionTagsTests: XCTestCase {
    private func bot(_ id: String, _ name: String) -> AgentSummary {
        AgentSummary(
            record: AgentRecord(
                id: id, name: name, role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0,
                look: nil, pausedAt: nil, refuses: nil),
            home: nil, load: nil)
    }

    private func team(_ id: String, _ name: String) -> TeamSummary {
        TeamSummary(record: NamedRecord(id: id, name: name, role: nil, purpose: nil), members: nil, home: nil, main: .unread)
    }

    func testABotAndATeamMakeTagsInTheirOrderAndAnUnknownWordStaysPlain() {
        let tags: [MentionTag] = mentionTags(
            in: "@Desk, check the leads with @Scout and @Nobody", agents: [bot("ag_scout", "Scout")], teams: [team("team_desk", "Desk")])
        XCTAssertEqual(tags.map(\.token), ["@Desk", "@Scout"])
        XCTAssertEqual(tags.map(\.kind), [.team, .bot])
    }

    func testPunctuationAndATurkishSuffixEndTheToken() {
        let agents: [AgentSummary] = [bot("ag_scout", "Scout"), bot("ag_writer", "Writer"), bot("ag_desk", "Desk")]
        let tags: [MentionTag] = mentionTags(in: "@Scout'a sor, (@Writer) da baksın. Sonra @Desk.", agents: agents, teams: [])
        XCTAssertEqual(tags.map(\.name), ["Scout", "Writer", "Desk"])
        XCTAssertEqual(mentionTags(in: "@Scout’un listesi", agents: agents, teams: []).map(\.name), ["Scout"])
    }

    func testTheLongestNameThatEndsAWordWins() {
        let agents: [AgentSummary] = [bot("ag_scout", "Scout"), bot("ag_scout_bot", "Scout Bot")]
        XCTAssertEqual(mentionTags(in: "ask @Scout-Bot now", agents: agents, teams: []).map(\.id), ["ag_scout_bot"])
        XCTAssertEqual(mentionTags(in: "ask @Scout-Botany and @Scout", agents: agents, teams: []).map(\.id), ["ag_scout"])
    }

    func testASpacedNameTagsOnceAndNotInsideAnAddressALinkOrALongerWord() {
        let tags: [MentionTag] = mentionTags(
            in: "@Research-Desk and @Research-Desk again, not mail@Research-Desk, x.com/@Research-Desk or @Research-Desks",
            agents: [bot("ag_rd", "Research Desk")], teams: [])
        XCTAssertEqual(tags.map(\.name), ["Research Desk"])
        XCTAssertTrue(
            mentionTags(in: "mail@Research-Desk x.com/@Research-Desk @Research-Desks", agents: [bot("ag_rd", "Research Desk")], teams: [])
                .isEmpty)
    }

    func testABotComesBeforeATeamOfTheSameName() {
        let tags: [MentionTag] = mentionTags(in: "@Desk", agents: [bot("ag_desk", "Desk")], teams: [team("team_desk", "Desk")])
        XCTAssertEqual(tags.map(\.id), ["ag_desk"])
    }

    func testWordsWithNoMentionMakeNoTag() {
        let agents: [AgentSummary] = [bot("ag_scout", "Scout"), bot("ag_blank", "")]
        XCTAssertTrue(mentionTags(in: "plain words, an @ alone", agents: agents, teams: []).isEmpty)
        XCTAssertTrue(mentionTags(in: "Scout without its mark", agents: agents, teams: []).isEmpty)
    }
}
