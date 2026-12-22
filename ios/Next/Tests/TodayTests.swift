import DotEngine
import XCTest

@testable import DotNext

/// The Tasks root's sections (items 3604, 3615 and 3626; the derivation keeps its Today names) as pure rules
/// over the thread rows — a chat in two sections counted once, an answered wait lowering the count on return,
/// a group chat recent under its group.
final class TodayTests: XCTestCase {
    private func row(
        _ id: String, status: String = "done", asks: Int = 0, updated: Double, source: String = "phone",
        hidden: Bool = false, helpers: Int = 0, background: String? = nil, kind: String = "command"
    ) throws -> ThreadRow {
        let work: String = background.map { #"[{"kind":"\#(kind)","id":"bg","title":"\#($0)","started_at":1}]"# } ?? "[]"
        let json: String = """
            {"summary":{"id":"\(id)","title":"\(id)","source":"\(source)","created_at":1,"updated_at":\(updated),
            "pinned_at":null,"hidden_at":\(hidden ? "\(updated)" : "null"),"run_count":1,"latest_run_id":"run_\(id)",
            "latest_status":"\(status)","latest_created_at":\(updated),"unread":false,"actor_id":null,
            "last_message":"last \(id)","last_role":"assistant"},"revision":1,"asks":\(asks),"helpers":\(helpers),"background":\(work)}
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

    /// Item 3905: Stop stands on a chat whose run or helpers it ends, and not on one that only keeps a command at work.
    func testStopStandsWhereItEndsSomething() throws {
        XCTAssertTrue(stopsFromItsRow(try row("runs", status: "running", updated: 1)))
        XCTAssertTrue(stopsFromItsRow(try row("waits for a place", status: "queued", updated: 1)))
        XCTAssertTrue(stopsFromItsRow(try row("helped", updated: 1, helpers: 1)))
        XCTAssertTrue(stopsFromItsRow(try row("let go", updated: 1, background: "Read the menu", kind: "helper")))
        XCTAssertFalse(stopsFromItsRow(try row("command", updated: 1, background: "npm run dev")))
        XCTAssertFalse(stopsFromItsRow(try row("rest", updated: 1)))
    }

    /// Item 3891: Tasks and the Working filter count one list. A chat with only background work, or only helpers, is at
    /// work in both and stands once in Tasks; one two owners hold counts once in both.
    func testTasksAndTheWorkingFilterCountTheSameChats() throws {
        let background: ThreadRow = try row("background", updated: 90, background: "npm run dev")
        let helped: ThreadRow = try row("helped", updated: 80, helpers: 1)
        let bots: [Bot] = [bot("dot", "Dot", [background, helped, try row("rest", updated: 70)])]
        let groups: [GroupChat] = [try group([background])]
        let day: TodayDay = todayDay(bots: bots, groups: groups)
        XCTAssertEqual(day.working.map(\.id), ["background", "helped"])
        XCTAssertEqual(day.working.count, homeFilterCount(.working, bots: bots, groups: groups, muted: []))
        XCTAssertEqual(homeFilteredChats(.working, bots: bots, groups: groups, muted: [])?.map(\.id), day.working.map(\.id))
        XCTAssertEqual((day.working + day.recent).map(\.id), ["background", "helped", "rest"], "each chat once")
    }
}
