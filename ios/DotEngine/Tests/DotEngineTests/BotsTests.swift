import Foundation
import XCTest

@testable import DotEngine

/// The home's bots (PLAN §27, items 1881 and 1882): which chat belongs to which bot, the unread counts, the pinned order,
/// the search, and the agent shapes as the daemon writes them.
final class BotsTests: XCTestCase {
    private func record(_ id: String, _ name: String, role: String, created: Double) -> AgentRecord {
        AgentRecord(
            id: id, name: name, role: role, instructions: "", effort: nil, approvals: nil, tools: [], createdAt: created, updatedAt: created,
            look: nil, pausedAt: nil, refuses: nil)
    }

    private func row(_ id: String, actor: String?, updated: Double, unread: Bool, asks: Int, title: String, last: String, status: String = "done") -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: id, title: title, source: "ui", createdAt: updated, updatedAt: updated, pinnedAt: nil, runCount: 1, latestRunId: "r-\(id)",
                latestStatus: status, latestCreatedAt: updated, unread: unread, actorId: actor, lastMessage: last, lastRole: "assistant"),
            revision: 1, asks: asks, helpers: 0, background: [])
    }

    private var agents: [AgentSummary] {
        [
            AgentSummary(record: record("dot", "Dot", role: "", created: 0), home: nil, load: nil),
            AgentSummary(record: record("a1", "Researcher", role: "Finds sources", created: 10), home: nil, load: nil),
            AgentSummary(record: record("a2", "Writer", role: "Drafts posts", created: 20), home: nil, load: nil),
        ]
    }

    private var rows: [ThreadRow] {
        [
            row("t1", actor: nil, updated: 100, unread: false, asks: 0, title: "Morning brief", last: "Three meetings today"),
            row("t2", actor: "a1", updated: 300, unread: true, asks: 1, title: "Sources", last: "Which of these should I read?"),
            row("t3", actor: "gone-1", updated: 400, unread: true, asks: 0, title: "Old helper", last: "Report written"),
            row("t4", actor: "a1", updated: 200, unread: false, asks: 0, title: "Older", last: "Done"),
        ]
    }

    func testAChatBelongsToItsAgentAndEveryOtherChatToDot() {
        let built: [Bot] = bots(agents: agents, rows: rows, pinned: [], fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])
        XCTAssertEqual(built.map(\.id), ["dot", "a1", "a2"], "Dot first, then the one that moved last, then one with no chat")
        XCTAssertEqual(built[0].chats.map(\.summary.id), ["t3", "t1"], "a chat no known bot wears is Dot's")
        XCTAssertEqual(built[1].chats.map(\.summary.id), ["t2", "t4"], "the chat that moved last first")
        XCTAssertEqual(built[1].latest?.summary.id, "t2")
        XCTAssertEqual(built[1].unread, 1)
        XCTAssertEqual(built[1].asks, 1)
        XCTAssertNil(built[2].latest)
    }

    private func team(_ id: String, _ name: String, created: Double? = nil) -> TeamSummary {
        TeamSummary(
            record: NamedRecord(id: id, name: name, role: nil, purpose: nil, createdAt: created),
            members: [TeamMember(id: "a1", name: "Researcher", look: nil), TeamMember(id: "a2", name: "Writer", look: nil)], home: nil, main: .unread)
    }

    /// Item 2277: a chat a team leads wears the team as its actor. It stood among Dot's chats, so a group chat opened
    /// under Dot's name, Dot said Working for it, and the team's own row said nothing (the owner's report of
    /// 2026-11-30).
    func testAChatATeamLeadsIsTheTeamsAndNotDots() {
        let desk: TeamSummary = team("team-1", "Content team")
        let idle: TeamSummary = team("team-2", "Growth team")
        var led: [ThreadRow] = rows
        led.append(row("g1", actor: "team-1", updated: 500, unread: true, asks: 0, title: "Launch post", last: "Draft ready"))
        led.append(row("g2", actor: "team-1", updated: 450, unread: false, asks: 2, title: "Newsletter", last: "Which list?"))
        let built: [Bot] = bots(
            agents: agents, rows: led, pinned: [], fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: ["team-1", "team-2"])
        XCTAssertEqual(built[0].chats.map(\.summary.id), ["t3", "t1"], "Dot keeps its own and the one no bot wears, not the team's")
        XCTAssertEqual(built[0].unread, 1, "the team's unread chat is not Dot's")
        let groups: [GroupChat] = groupChats(teams: [desk, idle], rows: led, gone: [], pinned: [])
        XCTAssertEqual(groups.map(\.id), ["team-1", "team-2"], "in the teams' own order")
        XCTAssertEqual(
            groupChats(teams: [desk, idle], rows: led, gone: [], pinned: ["team-2"]).map(\.id), ["team-2", "team-1"],
            "a pinned group chat first (item 2326)")
        XCTAssertEqual(groups[0].chats.map(\.summary.id), ["g1", "g2"], "the chat that moved last first")
        XCTAssertEqual(groups[0].latest?.summary.id, "g1")
        XCTAssertEqual(groups[0].unread, 1)
        XCTAssertEqual(groups[0].asks, 2)
        XCTAssertNil(groups[1].latest, "a team with no chat yet")
        XCTAssertEqual(groupChats(teams: [desk], rows: led, gone: ["g1"], pinned: [])[0].chats.map(\.summary.id), ["g2"], "a chat being deleted is gone")
        // What waits on the owner in any of its chats is the group's state; with none, the strongest of its chats.
        XCTAssertEqual(groupState(groups[0]), .needsYou)
        XCTAssertEqual(groupState(groups[1]), .rest)
        // The other group chats with something unread count in a chat's "‹ N" beside the bots.
        XCTAssertEqual(unreadGroups(groups, except: nil, muted: []), 1)
        XCTAssertEqual(unreadGroups(groups, except: "team-1", muted: []), 0)
        // A muted group chat's unread is not counted (item 2289), an ask in it is (item 2843): its "Newsletter" waits.
        XCTAssertEqual(unreadGroups(groups, except: nil, muted: ["team-1"]), 1, "a muted group chat's ask still counts (item 2843)")
        // A group chat's own chats are found by their titles, as a bot's are.
        XCTAssertEqual(homeFinds("newsletter", bots: built, groups: groups, hits: [], files: []).chats.map(\.summary.id), ["g2"])
        XCTAssertEqual(homeFinds("content", bots: built, groups: groups, hits: [], files: []).groups.map(\.id), ["team-1"], "a group chat is found by its name")
        XCTAssertEqual(homeFinds("newsletter", bots: built, groups: [], hits: [], files: []).chats.map(\.summary.id), [])
    }

    // The same cases as "one list puts Dot first" in sidebotwords.test.js.
    func testOneChatOrder() {
        let fixtures: [(id: String, group: Bool, status: String, at: Double)] = [
            ("pin-bot", false, "done", 2),
            ("unread-bot", false, "done", 45),
            ("waiting-bot", false, "done", 25),
            ("rest-bot", false, "done", 90),
            ("tie-z", false, "done", 10),
            ("pin-group", true, "done", 1),
            ("work-group", true, "running", 35),
            ("rest-group", true, "done", 80),
            ("tie-a", true, "done", 10),
        ]
        let dot = record("dot", "Dot", role: "", created: 0)
        // An idle bot and a newer group, neither with a chat: each stands where it was made.
        let idle = AgentSummary(record: record("idle-bot", "idle-bot", role: "", created: 55), home: nil, load: nil)
        let agents = [AgentSummary(record: dot, home: nil, load: nil)] + fixtures.filter { !$0.group }.map {
            AgentSummary(record: record($0.id, $0.id, role: "", created: 0), home: nil, load: nil)
        } + [idle]
        let teams = fixtures.filter { $0.group }.map { team($0.id, $0.id) } + [team("new-group", "new-group", created: 60)]
        let chats = fixtures.map {
            row(
                "chat-\($0.id)", actor: $0.id, updated: $0.at, unread: $0.id == "unread-bot",
                asks: $0.id == "waiting-bot" ? 1 : 0, title: "", last: "", status: $0.status)
        }
        let pins = ["pin-group", "pin-bot"]
        let built = bots(agents: agents, rows: chats, pinned: pins, fallbackDot: dot, gone: [], teams: Set(teams.map(\.record.id)))
        let groups = groupChats(teams: teams, rows: chats, gone: [], pinned: pins)
        XCTAssertEqual(
            orderedChatIDs(bots: built, groups: groups, pinned: pins),
            ["dot", "pin-group", "pin-bot", "unread-bot", "work-group", "waiting-bot", "rest-bot", "rest-group", "new-group",
             "idle-bot", "tie-a", "tie-z"])
    }

    func testPinnedBotsComeFirstInTheirOrderAndDotWithoutARecordKeepsItsChats() {
        let built: [Bot] = bots(agents: Array(agents.dropFirst()), rows: rows, pinned: ["a2"], fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])
        XCTAssertEqual(built.map(\.id), ["dot", "a2", "a1"])
        XCTAssertEqual(built[0].record.name, "Dot")
        XCTAssertEqual(built[0].chats.count, 2)
    }

    func testABotWhoseChatsAreOutsideTheListsWindowOpensItsHomeChat() throws {
        let home: ThreadSummary = row("t9", actor: "a2", updated: 5, unread: true, asks: 0, title: "Writer", last: "Draft ready").summary
        let withHome: [AgentSummary] = [agents[0], agents[1], AgentSummary(record: agents[2].record, home: home, load: nil)]
        let built: [Bot] = bots(agents: withHome, rows: rows, pinned: [], fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])
        let writer: Bot = try XCTUnwrap(built.first { $0.id == "a2" })
        XCTAssertEqual(writer.latest?.summary.id, "t9", "the daemon's home chat, though the list's newest chats leave it out")
        XCTAssertEqual(writer.unread, 1)
        let again: [Bot] = bots(
            agents: [agents[0], AgentSummary(record: agents[1].record, home: rows[1].summary, load: nil), agents[2]], rows: rows, pinned: [],
            fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])
        XCTAssertEqual(again.first { $0.id == "a1" }?.chats.map(\.summary.id), ["t2", "t4"], "a home already listed is not added twice")
        let seen: ThreadSummary = row("t9", actor: "a2", updated: 5, unread: false, asks: 0, title: "Writer", last: "Draft ready").summary
        let reread: [Bot] = bots(
            agents: [agents[0], agents[1], AgentSummary(record: agents[2].record, home: seen, load: nil)], rows: rows, pinned: [],
            fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])
        XCTAssertEqual(reread.first { $0.id == "a2" }?.unread, 0, "the home read again once seen stops counting")
        let deleted: [Bot] = bots(agents: withHome, rows: rows, pinned: [], fallbackDot: record("dot", "Dot", role: "", created: 0), gone: ["t9"], teams: [])
        XCTAssertEqual(deleted.first { $0.id == "a2" }?.chats.count, 0, "item 1965: a home deleted or being deleted is not shown")
    }

    /// The owner's build 6 (item 1912): the pre-push hook writes a code review chat on every push, and Dot's schedules
    /// one a day, all Dot's; its face wore the unread mark for ever and a tap on it opened the newest review.
    func testDotsOwnWorkNeitherMarksItUnreadNorIsWhatATapOpens() {
        func chat(_ id: String, source: String, updated: Double, unread: Bool, asks: Int) -> ThreadRow {
            ThreadRow(
                summary: ThreadSummary(
                    id: id, title: id, source: source, createdAt: updated, updatedAt: updated, pinnedAt: nil, runCount: 1, latestRunId: "r-\(id)",
                    latestStatus: "done", latestCreatedAt: updated, unread: unread, actorId: nil, lastMessage: "", lastRole: "assistant"),
                revision: 1, asks: asks, helpers: 0, background: [])
        }
        let work: [ThreadRow] = [
            chat("review", source: "review", updated: 900, unread: true, asks: 0),
            chat("daily", source: "schedule", updated: 800, unread: true, asks: 0),
            chat("idle", source: "initiative", updated: 700, unread: true, asks: 0),
            chat("sent", source: "team", updated: 600, unread: true, asks: 0),
        ]
        let talk: ThreadRow = chat("talk", source: "phone", updated: 100, unread: false, asks: 0)
        let dot: Bot = bots(agents: [agents[0]], rows: work + [talk], pinned: [], fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])[0]
        XCTAssertEqual(dot.unread, 0, "Dot's own work is no unread conversation")
        XCTAssertEqual(dot.latest?.summary.id, "talk", "a tap opens the owner's own chat, not the newest review")
        XCTAssertEqual(dot.chats.count, 5, "the work stays among Dot's chats")

        let asking: Bot = bots(
            agents: [agents[0]], rows: [chat("daily", source: "schedule", updated: 800, unread: true, asks: 1)], pinned: [],
            fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])[0]
        XCTAssertEqual(asking.asks, 1, "work that waits on the owner still marks Dot")
        XCTAssertEqual(asking.latest?.summary.id, "daily", "with no conversation, the newest chat opens")
        let read: Bot = bots(
            agents: [agents[0]], rows: [chat("talk", source: "ui", updated: 100, unread: true, asks: 0)], pinned: [],
            fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])[0]
        XCTAssertEqual(read.unread, 1, "an unread conversation still marks Dot")
    }

    func testTheUnreadCountLeavesOutTheCurrentBotAndTheMutedOnes() {
        let built: [Bot] = bots(agents: agents, rows: rows, pinned: [], fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])
        XCTAssertEqual(unreadBots(built, except: nil, muted: []), 2)
        XCTAssertEqual(unreadBots(built, except: "a1", muted: []), 1)
        XCTAssertEqual(unreadBots(built, except: nil, muted: ["dot"]), 1)
    }

    func testTheSearchFindsBotsChatsAndMessagesEachChatOnce() {
        let built: [Bot] = bots(agents: agents, rows: rows, pinned: [], fallbackDot: record("dot", "Dot", role: "", created: 0), gone: [], teams: [])
        let hits: [ChatHit] = [
            ChatHit(threadId: "t2", seq: 3, kind: "m", ref: "user", snippet: "the [sources] list"),
            ChatHit(threadId: "t1", seq: 1, kind: "m", ref: "user", snippet: "no [sources] today"),
            ChatHit(threadId: "t1", seq: 4, kind: "r", ref: "r-t1", snippet: "[sources] again"),
        ]
        let found: HomeFinds = homeFinds("sources", bots: built, groups: [], hits: hits, files: [])
        XCTAssertEqual(found.bots.map(\.id), ["a1"], "the role holds the word")
        XCTAssertEqual(found.chats.map(\.summary.id), ["t2"])
        XCTAssertEqual(found.messages.map(\.threadId), ["t1"], "a chat found by its title is not named again, nor twice")
        XCTAssertTrue(homeFinds("  ", bots: built, groups: [], hits: hits, files: []).isEmpty)
        XCTAssertEqual(homeFinds("writer xyz", bots: built, groups: [], hits: [], files: []).bots.map(\.id), [], "every word must match")
        XCTAssertEqual(homeFinds("drafts posts", bots: built, groups: [], hits: [], files: []).bots.map(\.id), ["a2"])
    }

    func testANewBotIsItsNameWhatItDoesAndItsEditedInstructionsAndARenameKeepsEverythingElse() throws {
        let request: AgentRequest = try XCTUnwrap(
            AgentRequest.newBot(name: "  Scout ", does: "Watch the market\nand tell me each morning", instructions: "\n## Role\nYou watch the market.\n"))
        XCTAssertEqual(request.name, "Scout")
        XCTAssertEqual(request.role, "Watch the market")
        XCTAssertEqual(request.instructions, "## Role\nYou watch the market.", "the text the owner edited is what is saved")
        XCTAssertNil(request.tools, "the daemon gives a new agent its own set")
        XCTAssertNil(AgentRequest.newBot(name: " ", does: "x", instructions: "y"))
        XCTAssertEqual(AgentRequest.newBot(name: String(repeating: "n", count: 90), does: String(repeating: "r", count: 200), instructions: "z")?.role.count, 120)
        let body: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(request)) as? [String: Any])
        XCTAssertNil(body["model"], "a bot has no model of its own (item 2734)")
        XCTAssertTrue(body["effort"] is NSNull, "the daemon requires effort and approvals, null for the configured ones")
        XCTAssertTrue(body["approvals"] is NSNull)
        XCTAssertNil(body["tools"])
        let saved: AgentRecord = AgentRecord(
            id: "a1", name: "Old", role: "R", instructions: "I", effort: "high", approvals: "ask", tools: ["web_fetch"], createdAt: 1,
            updatedAt: 1, look: AgentLook(shape: "pebble", expression: "happy", colour: "teal"), pausedAt: nil, refuses: "Never pays")
        let renamed: AgentRequest = try XCTUnwrap(AgentRequest.renamed(saved, to: " New "))
        XCTAssertEqual(renamed.name, "New")
        XCTAssertEqual(renamed.tools, ["web_fetch"])
        XCTAssertEqual(renamed.look, saved.look)
        XCTAssertEqual(renamed.refuses, "Never pays")
        // The edit page (item 3515): role and instructions as written, the rest carried as saved.
        let edited: AgentRequest = try XCTUnwrap(AgentRequest.edited(
            saved, name: " Scout ", role: " Watch the market ", instructions: "\nWatch it.\nTell me.\n",
            refuses: " Never pays\nNever posts\n", look: AgentLook(shape: "cloud", expression: "happy", colour: "teal")))
        XCTAssertEqual(edited.name, "Scout")
        XCTAssertEqual(edited.role, "Watch the market")
        XCTAssertEqual(edited.instructions, "Watch it.\nTell me.")
        XCTAssertEqual(edited.effort, "high")
        XCTAssertEqual(edited.approvals, "ask")
        XCTAssertEqual(edited.tools, ["web_fetch"])
        XCTAssertEqual(edited.refuses, "Never pays\nNever posts", "a line each (item 3857)")
        let long: AgentRequest = try XCTUnwrap(AgentRequest.edited(
            saved, name: "Scout", role: String(repeating: "r", count: 200),
            instructions: String(repeating: "i", count: 60_000), refuses: String(repeating: "n", count: 3_000), look: saved.look))
        XCTAssertEqual(long.role.count, AgentRequest.roleLimit)
        XCTAssertEqual(long.instructions.count, AgentRequest.instructionsLimit)
        XCTAssertEqual(long.refuses?.count, AgentRequest.refusesLimit)
        let emptied: AgentRequest = try XCTUnwrap(AgentRequest.edited(saved, name: "Scout", role: "R", instructions: "I", refuses: " ", look: saved.look))
        XCTAssertEqual(emptied.refuses, "", "sent empty: left out, the Mac would keep the saved lines")
        // Item 4485: the phone's own copy has no instructions, so nothing is written back from it.
        XCTAssertNil(AgentRequest.renamed(saved.face, to: "New"))
        XCTAssertNil(AgentRequest.edited(saved.face, name: "Scout", role: "R", instructions: "", refuses: "", look: saved.look))
    }

    /// Item 4485: what the phone keeps of a bot and a group for its next start is what their rows and a chat's head draw, and they
    /// stand in the same order with it.
    func testTheFacesAPhoneKeepsHoldNothingOfWhatABotIsToldAndStandInTheSameOrder() throws {
        var told: AgentRecord = AgentRecord(
            id: "a1", name: "Scout", role: "Watches", instructions: "SECRET ORDERS", effort: "high", approvals: "ask", tools: ["SECRET TOOL"], createdAt: 10,
            updatedAt: 20, look: AgentLook(shape: "pebble", expression: "happy", colour: "teal"), pausedAt: 30, refuses: "SECRET EDGE")
        told.hiddenAt = 40
        let load: BotLoad = BotLoad(openOrders: 1, activeRoutines: 2, objectives: 3, runs: 4, doneShare: nil, steps: nil, reasons: [])
        let rows: [ThreadRow] = [
            row("thr_a1", actor: "a1", updated: 50, unread: false, asks: 0, title: "One", last: "Done"),
            row("thr_2", actor: "a2", updated: 60, unread: true, asks: 0, title: "Two", last: "Hello"),
        ]
        var main: ThreadSummary = rows[0].summary
        main.mainOf = "a1"
        let agents: [AgentSummary] = self.agents + [
            AgentSummary(record: told, home: main, load: load), AgentSummary(record: record("a9", "Alone", role: "", created: 5), home: nil, load: nil, teamOnly: true),
        ]
        let team: TeamSummary = TeamSummary(
            record: NamedRecord(id: "team_1", name: "Garden", role: nil, purpose: "SECRET PLAN", createdAt: 7), members: [TeamMember(id: "a1", name: "Scout", look: told.look)],
            home: nil, main: .none)
        let words: Data = try JSONEncoder().encode(KeptBots(agents: agents, teams: [team]))
        XCTAssertFalse(String(decoding: words, as: UTF8.self).contains("SECRET"))
        let kept: KeptBots = try JSONDecoder().decode(KeptBots.self, from: words)

        XCTAssertTrue(kept.agents.allSatisfy(\.record.isFace))
        XCTAssertEqual(kept.agents.map(\.mainChat), agents.map(\.mainChat))
        XCTAssertEqual(kept.teams.map(\.main), [.none])
        func drawn(_ agents: [AgentSummary]) -> [[String]] {
            bots(agents: agents, rows: rows, pinned: [], fallbackDot: agents[0].record, gone: [], teams: [])
                .map { [$0.id, $0.record.name, $0.record.role, $0.record.look?.shape ?? "-", $0.opens?.summary.id ?? "-", "\($0.record.hiddenAt ?? 0)", "\($0.teamOnly)"] }
        }
        XCTAssertEqual(drawn(kept.agents), drawn(agents))
    }

    func testChangingApprovalsLeavesEveryOtherFieldByteIdentical() throws {
        let saved: AgentRecordView = AgentRecordView(
            id: "a1", name: "Scout", role: "Watch", instructions: "Watch it.", effort: "high", approvals: "ask",
            tools: ["web_fetch", "message_agent"], madeBy: "owner", pausedAt: nil, refuses: "Never pays\nNever posts",
            look: AgentLook(shape: "pebble", expression: "happy", colour: "teal"))
        let unchanged: AgentRequest = AgentRequest.changing(saved, approvals: saved.approvals, effort: saved.effort)
        let changed: AgentRequest = AgentRequest.changing(saved, approvals: "auto", effort: saved.effort)
        XCTAssertEqual(changed.approvals, "auto")
        XCTAssertEqual(changed.effort, "high")
        XCTAssertEqual(changed.tools, ["web_fetch", "message_agent"], "tools go back verbatim, never nil")
        XCTAssertEqual(changed.refuses, saved.refuses)
        // Byte-identical but for approvals: the encoded bodies, sorted, differ only in that one field.
        func body(_ request: AgentRequest) throws -> [String: Any] {
            try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(request)) as? [String: Any])
        }
        var before: [String: Any] = try body(unchanged)
        var after: [String: Any] = try body(changed)
        XCTAssertEqual(before["approvals"] as? String, "ask")
        XCTAssertEqual(after["approvals"] as? String, "auto")
        before["approvals"] = nil
        after["approvals"] = nil
        XCTAssertEqual(
            try JSONSerialization.data(withJSONObject: before, options: [.sortedKeys]),
            try JSONSerialization.data(withJSONObject: after, options: [.sortedKeys]))
        // Default is nil for both, written as null; an empty tool list goes back empty, keeping every action.
        let every: AgentRecordView = AgentRecordView(
            id: "a1", name: "Scout", role: "Watch", instructions: "Watch it.", effort: "high", approvals: "ask",
            tools: [], madeBy: "owner", pausedAt: nil, refuses: "", look: nil)
        let cleared: [String: Any] = try body(AgentRequest.changing(every, approvals: nil, effort: nil))
        XCTAssertTrue(cleared["approvals"] is NSNull)
        XCTAssertTrue(cleared["effort"] is NSNull)
        XCTAssertEqual(cleared["tools"] as? [String], [], "never nil: nil would name every tool anew")
    }

    func testTheAgentsListDecodesAsTheDaemonWritesIt() throws {
        let json: String = """
            [{"record":{"id":"dot","name":"Dot","role":"","instructions":"","effort":null,"approvals":null,"tools":[],
              "created_at":0,"updated_at":0,"made_by":null,"look":null,"paused_at":null,"refuses":""},"latest":null,"latest_title":null,"home":null},
             {"record":{"id":"a1","name":"Scout","role":"Watch","instructions":"Watch it","effort":"high","approvals":"ask",
              "tools":["web_fetch"],"created_at":5,"updated_at":6,"made_by":"owner","look":{"shape":"hexagon","expression":"neutral","colour":"teal"},
              "paused_at":null,"refuses":""},"latest":null,"latest_title":null,
              "home":{"id":"t1","title":"Scout","source":"ui","created_at":5,"updated_at":6,"pinned_at":null,"run_count":1,"latest_run_id":"r1",
              "latest_status":"blocked","latest_mode":"chat","latest_created_at":5,"unread":false,"actor_id":"a1","last_message":"Hi",
              "last_role":"assistant","loop_cron":null,"loop_next_at":null,"team":null}}]
            """
        let decoded: [AgentSummary] = try JSONDecoder().decode([AgentSummary].self, from: Data(json.utf8))
        XCTAssertEqual(decoded.map(\.record.name), ["Dot", "Scout"])
        XCTAssertEqual(decoded[1].record.look?.colour, "teal")
        XCTAssertEqual(decoded[1].home?.id, "t1")
        let hits: [ChatHit] = try JSONDecoder().decode(
            [ChatHit].self, from: Data(#"[{"thread_id":"t1","seq":2,"kind":"m","ref":"user","snippet":"the [car]"}]"#.utf8))
        XCTAssertEqual(hits.first?.threadId, "t1")
    }

    func testANewChatWithAnAgentNamesItAndOneWithDotLeavesItOut() throws {
        let withAgent: [String: Any] = try XCTUnwrap(
            JSONSerialization.jsonObject(with: JSONEncoder().encode(NewChatMessage(goal: "Hi", key: "k", attachments: [], start: .daemons, agentId: "a1"))) as? [String: Any])
        XCTAssertEqual(withAgent["agent_id"] as? String, "a1")
        let withDot: [String: Any] = try XCTUnwrap(
            JSONSerialization.jsonObject(with: JSONEncoder().encode(NewChatMessage(goal: "Hi", key: "k", attachments: [], start: .daemons, agentId: nil))) as? [String: Any])
        XCTAssertNil(withDot["agent_id"])
        // A new chat kept on disk before the agent was added reads back as Dot's.
        let old: Data = Data(#"{"newChat":{"text":"Hi","images":[],"uploaded":[]}}"#.utf8)
        XCTAssertEqual(try JSONDecoder().decode(OutboxItem.Action.self, from: old), .newChat(text: "Hi", images: [], uploaded: [], start: nil, agent: nil))
    }

    /// A chat's choices are sent whole, `null` for the daemon's (item 2169): the daemon's `ChatChoices` requires every
    /// field, and a body without `effort`, `approvals` or `goal_mode` was refused, so a model with no levels (Zen's
    /// big-pickle) picked on the phone was never kept.
    func testAChatsChoicesAreSentWithEveryFieldNullForTheDaemons() throws {
        let picked: ChatChoices = ChatChoices.daemons.with(model: "opencode:big-pickle", effort: nil)
        let body: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(picked)) as? [String: Any])
        XCTAssertEqual(Set(body.keys), ["mode", "model", "effort", "speed", "approvals", "goal_mode"])
        XCTAssertEqual(body["model"] as? String, "opencode:big-pickle")
        for name in ["effort", "approvals", "goal_mode"] { XCTAssertTrue(body[name] is NSNull, "\(name) is sent as null") }
        XCTAssertEqual(try JSONDecoder().decode(ChatChoices.self, from: JSONEncoder().encode(picked)), picked)
    }

    /// What a bot carries (item 2067) as `GET /api/agents` writes it, and a daemon from before it that sends none.
    func testABotsLoadIsReadAndMarksItOverloaded() throws {
        let json: String = """
            {"record": {"id": "a1", "name": "Researcher", "role": "", "instructions": "", "model": "", "effort": null,
             "approvals": null, "tools": [], "created_at": 1, "updated_at": 1, "look": null, "paused_at": null},
             "latest": null, "latest_title": null, "home": null,
             "load": {"open_orders": 7, "active_routines": 2, "objectives": 1, "runs": 12, "done_share": 0.5, "steps": 30.5,
                      "reasons": [{"kind": "orders", "count": 7, "limit": 5}]}}
            """
        let summary: AgentSummary = try JSONDecoder().decode(AgentSummary.self, from: Data(json.utf8))
        XCTAssertEqual(summary.load?.reasons, [OverloadReason(kind: "orders", count: 7, limit: 5)])
        let found: [Bot] = bots(agents: [agents[0], summary], rows: [], pinned: [], fallbackDot: agents[0].record, gone: [], teams: [])
        XCTAssertEqual(found.map(\.overloaded), [false, true])
        let old: AgentSummary = try JSONDecoder().decode(AgentSummary.self, from: Data(json.replacingOccurrences(of: "\"load\":", with: "\"unused\":").utf8))
        XCTAssertNil(old.load)
    }
}
