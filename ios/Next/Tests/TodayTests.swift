import DotEngine
import XCTest

@testable import DotNext

/// The Today root (items 3604 and 3615): its sections as pure rules over the thread rows — a chat in two sections
/// counted once, an answered wait lowering the count on return, a group chat recent under its group.
final class TodayTests: XCTestCase {
    private func row(
        _ id: String, status: String = "done", asks: Int = 0, updated: Double, source: String = "phone",
        hidden: Bool = false, helpers: Int = 0
    ) throws -> ThreadRow {
        let json: String = """
            {"summary":{"id":"\(id)","title":"\(id)","source":"\(source)","created_at":1,"updated_at":\(updated),
            "pinned_at":null,"hidden_at":\(hidden ? "\(updated)" : "null"),"run_count":1,"latest_run_id":"run_\(id)",
            "latest_status":"\(status)","latest_created_at":\(updated),"unread":false,"actor_id":null,
            "last_message":"last \(id)","last_role":"assistant"},"revision":1,"asks":\(asks),"helpers":\(helpers)}
            """
        return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
    }

    private func bot(_ id: String, _ name: String, _ chats: [ThreadRow]) -> Bot {
        Bot(record: AgentRecord(
                id: id, name: name, role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0,
                updatedAt: 0, look: nil, pausedAt: nil, refuses: nil),
            chats: chats, main: .unread, canStartFresh: true, unread: 0, asks: 0, load: nil)
    }

    private func group(_ chats: [ThreadRow]) throws -> GroupChat {
        GroupChat(
            team: TeamSummary(
                record: try JSONDecoder().decode(NamedRecord.self, from: Data(#"{"id":"team_1","name":"Crew"}"#.utf8)),
                members: nil, home: nil, main: .unread),
            chats: chats, main: .unread, unread: 0, asks: 0)
    }

    /// A chat that waits and is also recent, held by two owners, stands in both sections and is counted once.
    func testAChatInTwoSectionsIsCountedOnce() throws {
        let waiting: ThreadRow = try row("waiting", status: "blocked", asks: 1, updated: 90)
        let other: ThreadRow = try row("other", status: "blocked", asks: 2, updated: 80)
        let day: TodayDay = todayDay(
            bots: [bot("dot", "Dot", [waiting, other])], groups: [try group([waiting])])
        XCTAssertEqual(day.waiting.map(\.id), ["waiting", "other"])
        XCTAssertEqual(day.waitingCount, 2, "the chat two owners hold counts once")
        XCTAssertEqual(day.recent.first?.id, "waiting", "and still stands among the recent chats")
        XCTAssertEqual(day.recent.filter { $0.id == "waiting" }.count, 1)
    }

    /// On return the section is read from the live rows again: the answered wait is gone, the count lowered.
    func testAnAnsweredWaitLowersTheCountOnReturn() throws {
        let before: TodayDay = todayDay(
            bots: [bot("dot", "Dot", [try row("ask", status: "blocked", asks: 1, updated: 90),
                                      try row("still", status: "blocked", asks: 1, updated: 80)])], groups: [])
        XCTAssertEqual(before.waitingCount, 2)
        let after: TodayDay = todayDay(
            bots: [bot("dot", "Dot", [try row("ask", status: "done", asks: 0, updated: 95),
                                      try row("still", status: "blocked", asks: 1, updated: 80)])], groups: [])
        XCTAssertEqual(after.waiting.map(\.id), ["still"])
        XCTAssertEqual(after.waitingCount, before.waitingCount - 1)
    }

    /// A group chat stands recent under its group, wearing its name; hidden chats and Dot's own work stand
    /// aside, and the recent chats cap at three, newest first.
    func testAGroupChatIsRecentUnderItsGroup() throws {
        let day: TodayDay = todayDay(
            bots: [bot("dot", "Dot", [
                try row("schedule", updated: 99, source: "schedule"),
                try row("hidden", updated: 98, hidden: true),
                try row("a", updated: 70), try row("b", updated: 60), try row("c", updated: 50),
            ])],
            groups: [try group([try row("crew", updated: 90, source: "team")])])
        XCTAssertEqual(day.recent.map(\.id), ["crew", "a", "b"], "capped at three, hidden and Dot's work aside")
        XCTAssertEqual(day.recent.first?.owner, "team_1", "the group chat opens under its group")
        XCTAssertEqual(day.recent.first?.ownerName, "Crew", "and wears the group's name")
    }

    /// At work now is the row state alone: working and waiting on helpers, named by its bot where it is not
    /// Dot's own; a waiting or hidden chat is no working row.
    func testAtWorkNowReadsTheRowState() throws {
        let day: TodayDay = todayDay(
            bots: [
                bot("dot", "Dot", [try row("mine", status: "running", updated: 90),
                                   try row("ask", status: "blocked", asks: 1, updated: 95),
                                   try row("hid", status: "running", updated: 96, hidden: true)]),
                bot("agt_1", "Scout", [try row("scout", status: "running", updated: 80, helpers: 2)]),
            ], groups: [])
        XCTAssertEqual(day.working.map(\.id), ["mine", "scout"])
        XCTAssertNil(day.working.first?.ownerName, "Dot's own work wears no name")
        XCTAssertEqual(day.working.last?.ownerName, "Scout")
    }

    /// The faces row is the pinned bots in their pinned order; a pinned group chat wears no face here.
    func testTheFacesRowIsThePinnedBotsInOrder() {
        let bots: [Bot] = [bot("dot", "Dot", []), bot("agt_1", "Scout", []), bot("agt_2", "Writer", [])]
        XCTAssertEqual(todayFaces(pinned: ["agt_2", "team_1", "agt_1", "gone"], bots: bots).map(\.id), ["agt_2", "agt_1"])
        XCTAssertTrue(todayFaces(pinned: [], bots: bots).isEmpty)
    }
}
