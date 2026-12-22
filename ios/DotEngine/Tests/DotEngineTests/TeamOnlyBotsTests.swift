import Foundation
import XCTest

@testable import DotEngine

/// A bot that exists only as a member of its team has no row of its own in the home's list (item 2892): the Mac says so
/// with `team_only`, and the phone's list leaves it out; a bot with a chat of its own or in no team (the Mac says
/// `team_only: false` for both) keeps its row.
final class TeamOnlyBotsTests: XCTestCase {
    private func record(_ id: String, _ name: String) -> AgentRecord {
        AgentRecord(
            id: id, name: name, role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 10, updatedAt: 10,
            look: nil, pausedAt: nil, refuses: nil)
    }

    private func home(of bot: String, id: String) -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: id, title: "Chat", source: "ui", createdAt: 50, updatedAt: 50, pinnedAt: nil, runCount: 1, latestRunId: "r-\(id)",
                latestStatus: "done", latestCreatedAt: 50, unread: false, actorId: bot, lastMessage: "Hi", lastRole: "assistant"),
            revision: 1, asks: 0, helpers: 0, background: [])
    }

    private func built(_ agents: [AgentSummary], rows: [ThreadRow] = []) -> [Bot] {
        bots(agents: agents, rows: rows, pinned: [], fallbackDot: record("dot", "Dot"), gone: [], teams: [])
    }

    func testTheTeamOnlyBotsAreLeftOutOfTheListAndNoOtherIs() {
        let agents: [AgentSummary] = [
            AgentSummary(record: record("dot", "Dot"), home: nil, load: nil),
            AgentSummary(record: record("editor", "X Editor"), home: nil, load: nil, teamOnly: true),
            AgentSummary(record: record("radar", "X Radar"), home: nil, load: nil, teamOnly: true),
            // One in no team, and one the owner chats with: the Mac says `team_only: false`.
            AgentSummary(record: record("solo", "Solo"), home: nil, load: nil),
            AgentSummary(record: record("writer", "X Reply Writer"), home: nil, load: nil),
        ]
        let all: [Bot] = built(agents, rows: [home(of: "writer", id: "t-writer")])
        XCTAssertEqual(all.filter(\.teamOnly).map(\.id).sorted(), ["editor", "radar"])
        XCTAssertEqual(all.filter { listsAsRow($0, pinned: []) }.map(\.id).sorted(), ["dot", "solo", "writer"])
        XCTAssertEqual(orderedChatIDs(bots: all.filter { listsAsRow($0, pinned: []) }, groups: [], pinned: []).sorted(), ["dot", "solo", "writer"])
    }

    func testATeamOnlyBotWithSomethingWaitingOnTheOwnerStaysInSight() {
        let agents: [AgentSummary] = [
            AgentSummary(record: record("dot", "Dot"), home: nil, load: nil),
            AgentSummary(record: record("editor", "X Editor"), home: nil, load: nil, teamOnly: true),
        ]
        let asking: ThreadRow = ThreadRow(
            summary: home(of: "editor", id: "t-ask").summary, revision: 1, asks: 1, helpers: 0, background: [])
        XCTAssertEqual(built(agents).filter { listsAsRow($0, pinned: []) }.map(\.id), ["dot"])
        XCTAssertEqual(built(agents, rows: [asking]).filter { listsAsRow($0, pinned: []) }.map(\.id).sorted(), ["dot", "editor"])
    }

    /// Item 3808: the owner's own pin and an unread answer keep the row, so nothing they chose or missed goes with it.
    func testATeamOnlyBotTheOwnerPinnedOrHasSomethingUnreadStaysInSight() {
        let agents: [AgentSummary] = [
            AgentSummary(record: record("dot", "Dot"), home: nil, load: nil),
            AgentSummary(record: record("editor", "X Editor"), home: nil, load: nil, teamOnly: true),
            AgentSummary(record: record("radar", "X Radar"), home: nil, load: nil, teamOnly: true),
        ]
        XCTAssertEqual(built(agents).filter { listsAsRow($0, pinned: ["radar"]) }.map(\.id).sorted(), ["dot", "radar"])
        let unread: ThreadRow = ThreadRow(
            summary: ThreadSummary(
                id: "t-new", title: "Chat", source: "ui", createdAt: 50, updatedAt: 50, pinnedAt: nil, runCount: 1, latestRunId: "r-new",
                latestStatus: "done", latestCreatedAt: 50, unread: true, actorId: "editor", lastMessage: "Hi", lastRole: "assistant"),
            revision: 1, asks: 0, helpers: 0, background: [])
        XCTAssertEqual(built(agents, rows: [unread]).filter { listsAsRow($0, pinned: []) }.map(\.id).sorted(), ["dot", "editor"])
    }

    func testTeamOnlyIsReadFromTheMacAndKeptThroughTheCache() throws {
        let json: String = """
            {"record": {"id": "editor", "name": "X Editor", "role": "", "instructions": "", "tools": [], "created_at": 1, "updated_at": 1},
             "latest": null, "latest_title": null, "home": null, "team_only": true}
            """
        let decoded: AgentSummary = try JSONDecoder().decode(AgentSummary.self, from: Data(json.utf8))
        XCTAssertTrue(decoded.teamOnly)
        let again: AgentSummary = try JSONDecoder().decode(AgentSummary.self, from: try JSONEncoder().encode(decoded))
        XCTAssertTrue(again.teamOnly)
        // A Mac from before item 2892 says nothing: every bot keeps its row.
        let older: String = json.replacingOccurrences(of: ", \"team_only\": true", with: "")
        XCTAssertFalse(try JSONDecoder().decode(AgentSummary.self, from: Data(older.utf8)).teamOnly)
    }
}
