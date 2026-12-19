import DotEngine
import XCTest

@testable import DotNext

/// The composer's `@` rows wear their own faces (item 3508): an agent row names its bot and a group row its group, so
/// `pickerMark` draws Dot's face for Dot, the bot's coloured face in its own look for another bot, and the group's
/// bots' faces for a group, as a chat row already did (item 2755) — never the kind's generic symbol.
final class PickerFaceTests: XCTestCase {
    private func agent(_ id: String, _ name: String) -> AgentSummary {
        AgentSummary(
            record: AgentRecord(
                id: id, name: name, role: "Reads sources", instructions: "", effort: nil, approvals: nil, tools: [],
                createdAt: 1, updatedAt: 1, look: nil, pausedAt: nil, refuses: nil),
            home: nil, load: nil)
    }

    func testAnAgentRowNamesItsBotSoItWearsItsFace() {
        let items: [PickerItem] = botPickerItems([agent(dotAgentId, "Dot"), agent("agt_1", "Brand Pulse")])
        XCTAssertEqual(items.map(\.owner), [.bot(id: dotAgentId), .bot(id: "agt_1")])
        XCTAssertEqual(items.map(\.token), ["@Dot", "@Brand-Pulse"], "the token a pick puts in the text is unchanged")
    }

    func testAGroupRowNamesItsGroupSoItWearsItsBotsFaces() throws {
        let json: String = """
            {"record":{"id":"team_1","name":"Expedition","purpose":"Plans the trip"},"members":[{"id":"agt_1","name":"Brand Pulse","look":null}],"home":null}
            """
        let team: TeamSummary = try JSONDecoder().decode(TeamSummary.self, from: Data(json.utf8))
        let items: [PickerItem] = groupPickerItems([team])
        XCTAssertEqual(items.map(\.owner), [.group(id: "team_1")])
        XCTAssertEqual(items.map(\.token), ["@Expedition"])
    }
}
