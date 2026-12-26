import DotEngine
import XCTest

@testable import DotNext

/// The chat list's pure rules (item 1800): its sections, which chats the daemon would refuse to delete, a bot's scope.
final class ChatListTests: XCTestCase {
    private func row(_ id: String, status: String, asks: Int, pinned: Bool, actor: String?) throws -> ThreadRow {
        let actorJSON: String = actor.map { "\"\($0)\"" } ?? "null"
        let json: String = """
            {"summary":{"id":"\(id)","title":"\(id)","source":"ui","created_at":1,"updated_at":1,"pinned_at":\(pinned ? "5" : "null"),
            "run_count":1,"latest_run_id":"run_\(id)","latest_status":"\(status)","latest_created_at":1,"unread":false,
            "actor_id":\(actorJSON),"last_message":"","last_role":"assistant"},"revision":1,"asks":\(asks)}
            """
        return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
    }

    @MainActor func testMarkingATaskOnlyBotReadReportsTheRefusedWrite() async throws {
        let json = """
            {"summary":{"id":"chat","title":"Chat","source":"ui","created_at":1,"updated_at":1,
            "run_count":1,"latest_run_id":"run","latest_status":"done","latest_created_at":1,"unread":false,
            "unread_tasks":["task"],"last_message":"Done","last_role":"assistant"},"revision":1,"asks":0}
            """
        let chat = try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
        let bot = try XCTUnwrap(DotEngine.bots(
            agents: [], rows: [chat], pinned: [], fallbackDot: AppModel.fallbackDot, gone: [], teams: []).first)
        XCTAssertEqual(bot.unread, 1)
        let model = AppModel() // No paired Mac: no seen write can succeed.
        let refusal = await model.markRead(bot)
        XCTAssertEqual(refusal, .unreachable, "the bot's task needs a write even when its parent is read")
    }

    @MainActor func testTheNewChatSheetFindsABotByItsNameOrPurposeWhateverTheCaseAndAccents() {
        let records: [AgentRecord] = [("dot", "Dot", ""), ("ag_1", "Copy Editor", "Yazıları düzeltir"), ("ag_2", "Scout", "Finds new pages")].map {
            AgentRecord(
                id: $0.0, name: $0.1, role: $0.2, instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
                pausedAt: nil, refuses: nil)
        }
        let bots: [Bot] = DotEngine.bots(
            agents: records.map { AgentSummary(record: $0, home: nil, load: nil) }, rows: [], pinned: [], fallbackDot: AppModel.fallbackDot, gone: [], teams: [])
        XCTAssertEqual(pickerBots(bots, matching: "").count, bots.count)
        XCTAssertEqual(pickerBots(bots, matching: "  editor copy").map(\.id), ["ag_1"])
        XCTAssertEqual(pickerBots(bots, matching: "duzelt").map(\.id), ["ag_1"])
        XCTAssertEqual(pickerBots(bots, matching: "PAGES").map(\.id), ["ag_2"])
        XCTAssertEqual(pickerBots(bots, matching: "pages editor").map(\.id), [])
    }

    func testWorkingHomeKeepsPinnedChatsAndDoesNotIncludeWaitingOrFinishedChats() throws {
        let pinned = try row("pinned", status: "running", asks: 0, pinned: true, actor: nil)
        let queued = try row("queued", status: "queued", asks: 0, pinned: false, actor: nil)
        let asking = try row("asking", status: "running", asks: 1, pinned: false, actor: nil)
        let finished = try row("finished", status: "done", asks: 0, pinned: false, actor: nil)
        let dot: AgentRecord = AgentRecord(
            id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let built: [Bot] = DotEngine.bots(
            agents: [], rows: [queued, asking, finished, pinned], pinned: [], fallbackDot: dot, gone: [], teams: [])
        XCTAssertEqual(homeChatsAtWork(bots: built, groups: []).map(\.id), ["pinned", "queued"])
        XCTAssertEqual(needsOwnerChats(bots: built, groups: [], except: nil).map(\.id), ["asking"])
    }

    /// Item 3891: a chat with only background work, or only helpers, is at work, and one two owners hold counts once.
    func testWorkInTheBackgroundOrByHelpersIsAtWorkOnce() throws {
        func atWork(_ id: String, helpers: Int, background: String) throws -> ThreadRow {
            let json: String = """
                {"summary":{"id":"\(id)","title":"\(id)","source":"phone","created_at":1,"updated_at":1,"pinned_at":null,
                "run_count":1,"latest_run_id":"run_\(id)","latest_status":"done","latest_created_at":1,"unread":false,
                "actor_id":null,"last_message":"","last_role":"assistant"},"revision":1,"asks":0,"helpers":\(helpers),
                "background":\(background)}
                """
            return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
        }
        let background: ThreadRow = try atWork("background", helpers: 0, background: #"[{"kind":"command","id":"bg","title":"npm run dev","started_at":1}]"#)
        let helped: ThreadRow = try atWork("helped", helpers: 1, background: "[]")
        let dot: AgentRecord = AgentRecord(
            id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let built: [Bot] = DotEngine.bots(
            agents: [], rows: [background, helped], pinned: [], fallbackDot: dot, gone: [], teams: [])
        let group: GroupChat = GroupChat(
            team: TeamSummary(
                record: try JSONDecoder().decode(NamedRecord.self, from: Data(#"{"id":"team_1","name":"Crew"}"#.utf8)),
                members: nil, home: nil, main: .unread),
            chats: [background], main: .unread, unread: 0, asks: 0)
        XCTAssertEqual(homeChatsAtWork(bots: built, groups: [group]).map(\.id).sorted(), ["background", "helped"])
        XCTAssertEqual(homeFilterCount(.working, bots: built, groups: [group], muted: []), 2)
    }

    /// Item 3127: one Unread list. The chip opens the chats that need the owner and the ordinarily unread
    /// together, each once.
    func testTheOneUnreadListHoldsNeedsYouAndUnreadTogether() throws {
        func unreadRow(_ id: String, asks: Int, unread: Bool) throws -> ThreadRow {
            let json: String = """
                {"summary":{"id":"\(id)","title":"\(id)","source":"ui","created_at":1,"updated_at":1,"pinned_at":null,
                "run_count":1,"latest_run_id":"run_\(id)","latest_status":"done","latest_created_at":1,"unread":\(unread),
                "actor_id":null,"last_message":"","last_role":"assistant"},"revision":1,"asks":\(asks)}
                """
            return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
        }
        let dot: AgentRecord = AgentRecord(
            id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let built: [Bot] = DotEngine.bots(
            agents: [], rows: [try unreadRow("asking", asks: 1, unread: false), try unreadRow("unread", asks: 0, unread: true),
                               try unreadRow("both", asks: 1, unread: true), try unreadRow("quiet", asks: 0, unread: false)],
            pinned: [], fallbackDot: dot, gone: [], teams: [])
        XCTAssertEqual(Set(homeFilteredChats(.unread, bots: built, groups: [], muted: [])?.map(\.id) ?? []), ["asking", "unread", "both"])
        XCTAssertEqual(homeFilteredChats(.unread, bots: built, groups: [], muted: [])?.map(\.id),
                       unreadChats(bots: built, groups: [], muted: [], except: nil).map(\.id),
                       "the chip's list is the pill's list")
        XCTAssertNil(homeFilteredChats(.all, bots: built, groups: [], muted: []))
    }

    /// Item 3519 slice 2: the home's filter words carry their counts. A narrower word counts the chats its list
    /// holds (the same list a tap opens); All lists bots and
    /// group chats, not chats, so it carries no count, and a count of none is not written.
    func testTheHomeFilterWordsCountTheChatsTheirListsHold() throws {
        func chat(_ id: String, status: String, asks: Int, unread: Bool) throws -> ThreadRow {
            let json: String = """
                {"summary":{"id":"\(id)","title":"\(id)","source":"phone","created_at":1,"updated_at":1,"pinned_at":null,
                "run_count":1,"latest_run_id":"run_\(id)","latest_status":"\(status)","latest_created_at":1,"unread":\(unread),
                "actor_id":null,"last_message":"","last_role":"assistant"},"revision":1,"asks":\(asks)}
                """
            return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
        }
        let dot: AgentRecord = AgentRecord(
            id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let built: [Bot] = DotEngine.bots(
            agents: [],
            rows: [try chat("asking", status: "blocked", asks: 1, unread: false), try chat("working", status: "running", asks: 0, unread: false),
                   try chat("unread", status: "done", asks: 0, unread: true), try chat("quiet", status: "done", asks: 0, unread: false)],
            pinned: [], fallbackDot: dot, gone: [], teams: [])
        XCTAssertNil(homeFilterCount(.all, bots: built, groups: [], muted: []))
        XCTAssertEqual(homeFilterCount(.needsYou, bots: built, groups: [], muted: []), 1)
        XCTAssertEqual(homeFilterCount(.working, bots: built, groups: [], muted: []), 1)
        XCTAssertEqual(homeFilterCount(.unread, bots: built, groups: [], muted: []), 2, "needs-you and unread together, as the pill counts")
        XCTAssertEqual(homeFilterLabel(title: "Needs you", count: 2), "Needs you 2")
        XCTAssertEqual(homeFilterLabel(title: "Working", count: 0), "Working", "none is not written")
        XCTAssertEqual(homeFilterLabel(title: "All", count: nil), "All")
        XCTAssertEqual(homeNoBotHint(button: "New chat"), "Tap New chat to create a bot.", "the hint names the button as VoiceOver says it (item 3990)")
    }

    /// Item 2096: a chat whose newest run ended not verified says so in amber, not Failed in red; any other failure is
    /// still Failed.
    func testAChatWhoseRunEndedNotVerifiedSaysSo() throws {
        func ended(_ reason: String?) throws -> ThreadRow {
            let reasonJSON: String = reason.map { ",\"latest_end_reason\":\"\($0)\"" } ?? ""
            let json: String = """
                {"summary":{"id":"v","title":"v","source":"ui","created_at":1,"updated_at":1,"pinned_at":null,
                "run_count":1,"latest_run_id":"run_v","latest_status":"failed","latest_created_at":1,"unread":true,
                "actor_id":null,"last_message":"","last_role":"assistant"\(reasonJSON)},"revision":1,"asks":0}
                """
            return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
        }
        XCTAssertEqual(chatStatus(of: try ended("unverified")), .notVerified)
        XCTAssertEqual(ChatStatus.notVerified.tone, .warn)
        XCTAssertFalse(endedUnread(state: .rest, latest: try ended("unverified"), unread: true), "Home row: never Done")
        XCTAssertEqual(chatStatus(of: try ended(nil)), .failed)
        // An end the goal check did not accept is not verified too (item 2249), as the web says it.
        XCTAssertEqual(chatStatus(of: try ended("goal_check_refused")), .notVerified)
        XCTAssertEqual(chatStatus(of: try ended("stopped")), .failed)
        // A run that ended partly done (item 2581) says so, in amber, as the web does.
        XCTAssertEqual(chatStatus(of: try ended("partial")), .partlyDone)
        XCTAssertEqual(ChatStatus.partlyDone.tone, .warn)
    }

    /// Item 1914: words half-written to a new chat with one bot never open in a new chat with another.
    @MainActor func testEachBotKeepsItsOwnNewChatDraft() {
        XCTAssertEqual(AppModel.newChatDraft(agent: nil), AppModel.newChatDraft, "Dot's is the draft a reset fills")
        XCTAssertNotEqual(AppModel.newChatDraft(agent: "agt_scout"), AppModel.newChatDraft(agent: nil))
        XCTAssertNotEqual(AppModel.newChatDraft(agent: "agt_scout"), AppModel.newChatDraft(agent: "agt_writer"))
    }

    /// Item 1966: the app's own language, as iOS keeps it.
    func testTheAppsLanguageIsReadFromWhatIOSKeepsForIt() {
        XCTAssertEqual(AppLanguage.chosen(kept: []), .iPhone)
        XCTAssertEqual(AppLanguage.chosen(kept: ["tr"]), .turkish)
        XCTAssertEqual(AppLanguage.chosen(kept: ["en-FI"]), .english, "a region after the language")
        XCTAssertEqual(AppLanguage.chosen(kept: ["fi"]), .iPhone, "a language the app does not speak")
        XCTAssertTrue(AppLanguage.turkish.isSpoken(running: "tr"))
        XCTAssertFalse(AppLanguage.turkish.isSpoken(running: "en"), "the page says it applies from the next start")
        XCTAssertTrue(AppLanguage.iPhone.isSpoken(running: "en"))
        let suite: String = "item1966-\(UUID().uuidString)"
        let defaults: UserDefaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        AppLanguage.turkish.keep(defaults)
        XCTAssertEqual(defaults.stringArray(forKey: "AppleLanguages"), ["tr"])
        AppLanguage.iPhone.keep(defaults)
        XCTAssertNil(defaults.stringArray(forKey: "AppleLanguages").flatMap { $0 == ["tr"] ? $0 : nil }, "the iPhone's again")
    }

    /// Item 1923: Dot's own work (a code review, a schedule's chat) stands last, apart from the owner's chats; one that
    /// waits on the owner stands under Needs you.
    func testDotsOwnWorkStandsApartFromTheOwnersChats() throws {
        func chat(_ id: String, source: String, status: String, asks: Int) throws -> ThreadRow {
            let json: String = """
                {"summary":{"id":"\(id)","title":"\(id)","source":"\(source)","created_at":1,"updated_at":1,"pinned_at":null,
                "run_count":1,"latest_run_id":"run_\(id)","latest_status":"\(status)","latest_created_at":1,"unread":true,
                "actor_id":null,"last_message":"","last_role":"assistant"},"revision":1,"asks":\(asks)}
                """
            return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
        }
        let sections: ChatListSections = chatListSections([
            try chat("review", source: "review", status: "running", asks: 0), try chat("talk", source: "phone", status: "done", asks: 0),
            try chat("daily", source: "schedule", status: "done", asks: 0), try chat("asks", source: "schedule", status: "blocked", asks: 1),
        ], groups: [])
        XCTAssertEqual(sections.recent.map(\.summary.id), ["talk"])
        XCTAssertEqual(sections.working.map(\.summary.id), [], "a code review at work is not the owner's work in progress")
        XCTAssertEqual(sections.dotsWork.map(\.summary.id), ["review", "daily"])
        XCTAssertEqual(sections.needsYou.map(\.summary.id), ["asks"])
    }

    func testAPinnedChatStaysUnderPinnedWhateverItsState() throws {
        let waiting: ThreadRow = try row("a", status: "blocked", asks: 1, pinned: true, actor: nil)
        let working: ThreadRow = try row("b", status: "running", asks: 0, pinned: false, actor: nil)
        let asking: ThreadRow = try row("c", status: "blocked", asks: 1, pinned: false, actor: nil)
        let done: ThreadRow = try row("d", status: "done", asks: 0, pinned: false, actor: nil)
        let sections: ChatListSections = chatListSections([waiting, working, asking, done], groups: [])
        XCTAssertEqual(sections.pinned.map(\.summary.id), ["a"], "pinned on top, though it waits on the owner")
        XCTAssertEqual(sections.needsYou.map(\.summary.id), ["c"])
        XCTAssertEqual(sections.working.map(\.summary.id), ["b"])
        XCTAssertEqual(sections.recent.map(\.summary.id), ["d"])
    }

    func testAChatWaitingOnTheOwnerHoldsWorkAsTheDaemonSaysIt() throws {
        XCTAssertTrue(chatHoldsWork(try row("a", status: "blocked", asks: 0, pinned: false, actor: nil)), "the daemon refuses a blocked chat")
        XCTAssertTrue(chatHoldsWork(try row("b", status: "queued", asks: 0, pinned: false, actor: nil)))
        XCTAssertTrue(chatHoldsWork(try row("c", status: "ending", asks: 0, pinned: false, actor: nil)))
        XCTAssertFalse(chatHoldsWork(try row("d", status: "done", asks: 1, pinned: false, actor: nil)), "an ask a run left goes with its chat")
        XCTAssertFalse(chatHoldsWork(try row("e", status: "failed", asks: 0, pinned: false, actor: nil)))
    }

    func testABotsScopeHoldsItsOwnChatsOnly() throws {
        let dots: ThreadRow = try row("a", status: "done", asks: 0, pinned: false, actor: nil)
        let agents: ThreadRow = try row("b", status: "done", asks: 0, pinned: false, actor: "agt_1")
        XCTAssertTrue(ChatListScope.all.holds(agents, bots: []))
        XCTAssertTrue(ChatListScope.bot(agent: nil).holds(dots, bots: []))
        XCTAssertFalse(ChatListScope.bot(agent: nil).holds(agents, bots: []))
        XCTAssertTrue(ChatListScope.bot(agent: "agt_1").holds(agents, bots: []))
        let unknown: ThreadRow = try row("c", status: "done", asks: 0, pinned: false, actor: "gone_1")
        let dot: AgentRecord = AgentRecord(
            id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let agent: AgentRecord = AgentRecord(
            id: "agt_1", name: "Scout", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let built: [Bot] = DotEngine.bots(
            agents: [AgentSummary(record: dot, home: nil, load: nil), AgentSummary(record: agent, home: nil, load: nil)], rows: [dots, agents, unknown], pinned: [],
            fallbackDot: dot, gone: [], teams: [])
        let dotsAsTheHomeCounts: ChatListScope = .botChats(bot: "dot", agent: nil)
        XCTAssertTrue(dotsAsTheHomeCounts.holds(unknown, bots: built), "a chat no known bot wears is Dot's, as on the home")
        XCTAssertFalse(dotsAsTheHomeCounts.holds(agents, bots: built))
        XCTAssertNil(dotsAsTheHomeCounts.agent)
        XCTAssertEqual(ChatListScope.botChats(bot: "agt_1", agent: "agt_1").agent, "agt_1", "the list holds the bot's chats")
        let newer: ThreadRow = try row("d", status: "done", asks: 0, pinned: false, actor: nil)
        let later: [Bot] = DotEngine.bots(
            agents: [AgentSummary(record: dot, home: nil, load: nil)], rows: [dots, newer], pinned: [], fallbackDot: dot, gone: [], teams: [])
        XCTAssertTrue(dotsAsTheHomeCounts.holds(newer, bots: later), "item 1965: a chat made after the page opened is there")
    }

    /// Item 4323: every row wears a face, its bot's or group's own in their list; the whole list goes by the chat.
    func testARowWearsTheFaceOfTheListItIsIn() throws {
        let chat: ThreadRow = try row("a", status: "done", asks: 0, pinned: false, actor: "gone_1")
        XCTAssertEqual(ChatListScope.bot(agent: nil).owner(of: chat, groups: []), dotAgentId)
        XCTAssertEqual(ChatListScope.botChats(bot: dotAgentId, agent: nil).owner(of: chat, groups: []), dotAgentId, "a chat no known bot wears is Dot's")
        XCTAssertEqual(ChatListScope.botChats(bot: "agt_1", agent: "agt_1").owner(of: chat, groups: []), "agt_1")
        XCTAssertEqual(ChatListScope.groupChats(team: "team_1").owner(of: chat, groups: []), "team_1")
        XCTAssertNil(ChatListScope.all.owner(of: chat, groups: []), "the whole list asks the chat's own actor")
    }

    /// Item 4323: what the mark on the way to the list counted stands first among the chats at rest and is marked on its
    /// row, a task's unread and a group's own work among it; Dot's own work is neither.
    func testUnreadChatsStandFirstAndAreMarked() throws {
        func chat(_ id: String, source: String, unread: Bool, tasks: String, actor: String) throws -> ThreadRow {
            let json: String = """
                {"summary":{"id":"\(id)","title":"\(id)","source":"\(source)","created_at":1,"updated_at":1,"pinned_at":null,
                "run_count":1,"latest_run_id":"run_\(id)","latest_status":"done","latest_created_at":1,"unread":\(unread),
                "unread_tasks":\(tasks),"actor_id":\(actor),"last_message":"","last_role":"assistant"},"revision":1,"asks":0}
                """
            return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
        }
        let rows: [ThreadRow] = [
            try chat("read", source: "phone", unread: false, tasks: "[]", actor: "null"),
            try chat("task", source: "phone", unread: false, tasks: "[\"thr_lane\"]", actor: "null"),
            try chat("read2", source: "phone", unread: false, tasks: "[]", actor: "null"),
            try chat("own", source: "cli", unread: true, tasks: "[]", actor: "null"),
            try chat("daily", source: "schedule", unread: true, tasks: "[]", actor: "null"),
            try chat("teams", source: "schedule", unread: true, tasks: "[]", actor: "\"team_1\""),
        ]
        let team: TeamSummary = TeamSummary(
            record: try JSONDecoder().decode(NamedRecord.self, from: Data(#"{"id": "team_1", "name": "Crew"}"#.utf8)), members: nil, home: nil,
            main: .unread)
        let groups: [GroupChat] = [GroupChat(team: team, chats: [rows[5]], main: .unread, unread: 1, asks: 0)]
        let sections: ChatListSections = chatListSections(rows, groups: ["team_1"])
        XCTAssertEqual(sections.recent.map(\.summary.id), ["task", "own", "teams", "read", "read2"])
        XCTAssertEqual(sections.dotsWork.map(\.summary.id), ["daily"], "a group's schedule is the owner's conversation")
        XCTAssertEqual(
            rows.filter { ChatRowModel(row: $0, now: .now, bots: [], groups: groups).unread }.map(\.summary.id), ["task", "own", "teams"],
            "Dot's own work is not counted")
    }

    /// Item 2983: a group chat's chats list holds the chats the group leads, read from the groups as they stand.
    func testAGroupChatsScopeHoldsTheChatsItLeadsOnly() throws {
        let led: ThreadRow = try row("a", status: "done", asks: 0, pinned: false, actor: "team_1")
        let other: ThreadRow = try row("b", status: "done", asks: 0, pinned: false, actor: nil)
        let team: TeamSummary = TeamSummary(
            record: try JSONDecoder().decode(NamedRecord.self, from: Data(#"{"id": "team_1", "name": "Crew"}"#.utf8)), members: nil, home: nil,
            main: .unread)
        let groups: [GroupChat] = [GroupChat(team: team, chats: [led], main: .unread, unread: 0, asks: 0)]
        let scope: ChatListScope = .groupChats(team: "team_1")
        XCTAssertTrue(scope.holds(led, bots: [], groups: groups))
        XCTAssertFalse(scope.holds(other, bots: [], groups: groups))
        XCTAssertFalse(scope.holds(led, bots: [], groups: []), "a group that is gone holds nothing")
        XCTAssertNil(scope.agent)
    }

    /// Item 2129: every chat row wears a face that lives while its chat works: Dot's, a bot's in its look, or the neutral
    /// avatar of a team (a bot's row stood still before, as a still avatar).
    func testEveryRowWearsAFaceThatCanLive() throws {
        let agent: AgentRecord = AgentRecord(
            id: "agt_1", name: "Scout", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let bots: [Bot] = [Bot(record: agent, chats: [], main: .unread, canStartFresh: true, unread: 0, asks: 0, load: nil)]
        XCTAssertEqual(rowFace(actor: nil, bots: bots), .dot)
        XCTAssertEqual(rowFace(actor: "dot", bots: bots), .dot)
        XCTAssertEqual(rowFace(actor: "agt_1", bots: bots), .bot(id: "agt_1", look: nil))
        XCTAssertEqual(rowFace(actor: "camp_1", bots: bots), .other)
        let working: ChatRowModel = ChatRowModel(row: try row("w", status: "running", asks: 0, pinned: false, actor: "agt_1"), now: .now, bots: bots)
        XCTAssertTrue(working.state.isLive, "its face lives")
        XCTAssertEqual(working.face, .bot(id: "agt_1", look: nil))
    }

    /// Item 3272: a filtered home row (Unread, Needs you, Working) wears its owner's face, as the owner's row in
    /// the whole list does — not its chat's actor's, which for a group chat is the team's id no bot wears (the
    /// neutral person glyph stood there) and for a bot's chat may be another agent entirely.
    func testAFilteredHomeRowWearsItsOwnersFace() throws {
        let agent: AgentRecord = AgentRecord(
            id: "agt_1", name: "Scout", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let bots: [Bot] = [Bot(record: agent, chats: [], main: .unread, canStartFresh: true, unread: 0, asks: 0, load: nil)]
        let member: TeamMember = TeamMember(id: "agt_1", name: "Scout", look: nil)
        let team: TeamSummary = TeamSummary(
            record: try JSONDecoder().decode(NamedRecord.self, from: Data(#"{"id": "team_1", "name": "Crew"}"#.utf8)), members: [member], home: nil,
            main: .unread)
        let groups: [GroupChat] = [GroupChat(team: team, chats: [], main: .unread, unread: 0, asks: 0)]
        XCTAssertEqual(ownerFace(owner: "team_1", bots: bots, groups: groups), .team(members: [member]))
        XCTAssertEqual(ownerFace(owner: "agt_1", bots: bots, groups: groups), .bot(id: "agt_1", look: nil))
        XCTAssertEqual(ownerFace(owner: "dot", bots: bots, groups: groups), .dot)
        XCTAssertEqual(ownerFace(owner: "gone", bots: bots, groups: groups), .other)
        let groupChat: ChatRowModel = ChatRowModel(
            row: try row("g", status: "done", asks: 0, pinned: false, actor: "team_1"), now: .now, bots: bots, owner: "team_1", groups: groups)
        XCTAssertEqual(groupChat.face, .team(members: [member]), "the team's bots, not the person glyph its actor read as")
        let botChat: ChatRowModel = ChatRowModel(
            row: try row("b", status: "done", asks: 0, pinned: false, actor: nil), now: .now, bots: bots, owner: "agt_1", groups: groups)
        XCTAssertEqual(botChat.face, .bot(id: "agt_1", look: nil), "the bot's face, though no actor names it")
    }

    /// Item 3572: a section shows three rows at rest and puts the rest behind "Show more (N)". Rows running, waiting
    /// or unread count first and never fold, and so does the row open on screen; open, every row shows.
    func testASectionFoldsToThreeRowsKeepingAttentionRows() {
        let plain: [Int] = Array(0..<8)
        let closed = foldedSection(plain, open: false, kept: { _ in false }, current: { _ in false })
        XCTAssertEqual(closed.shown, [0, 1, 2], "the first three rows while folded")
        XCTAssertEqual(closed.hidden, 5, "the other five stand behind Show more")
        let opened = foldedSection(plain, open: true, kept: { _ in false }, current: { _ in false })
        XCTAssertEqual(opened.shown, plain, "open, every row shows")
        XCTAssertEqual(opened.hidden, 0)
        let attention = foldedSection(plain, open: false, kept: { $0 == 5 }, current: { _ in false })
        XCTAssertEqual(attention.shown, [0, 1, 5], "the row running, waiting or unread counts first and never folds")
        XCTAssertEqual(attention.hidden, 5)
        let fourKept = foldedSection(Array(0..<5), open: false, kept: { $0 < 4 }, current: { _ in false })
        XCTAssertEqual(fourKept.shown, [0, 1, 2, 3], "four attention rows never fold behind three")
        XCTAssertEqual(fourKept.hidden, 1)
        XCTAssertEqual(foldedSection(Array(0..<5), open: false, kept: { _ in false }, current: { $0 == 4 }).shown, [0, 1, 4], "the row open on screen stays")
        let short = foldedSection(Array(0..<3), open: false, kept: { _ in false }, current: { _ in false })
        XCTAssertEqual(short.shown, [0, 1, 2], "three rows have no Show more")
        XCTAssertEqual(short.hidden, 0)
    }

    /// Item 3583: the list's end in and out of a search. Hidden counts every hidden chat, or a search's matches
    /// alone; Show more chats stands while the window came back full and can grow, a search notwithstanding; at
    /// the Mac's most the cap's note stands instead. Select mode shows none of it.
    func testTheChatsListsEndInAndOutOfASearch() {
        func footer(query: String = "", matches: Int = 0, shown: Int = 100, limit: Int = 100, selecting: Bool = false) -> ChatListFooter {
            chatListFooter(query: query, hidden: 5, hiddenMatches: matches, shown: shown, limit: limit, selecting: selecting)
        }
        XCTAssertEqual(footer(), ChatListFooter(hiddenCount: 5, showsMoreChats: true, showsCapNote: false))
        XCTAssertEqual(footer(query: "  "), footer(), "spaces are no search")
        XCTAssertEqual(footer(query: "harbour", matches: 2), ChatListFooter(hiddenCount: 2, showsMoreChats: true, showsCapNote: false),
                       "a search's Hidden counts its matches, and older chats still read")
        XCTAssertEqual(footer(query: "harbour"), ChatListFooter(hiddenCount: nil, showsMoreChats: true, showsCapNote: false),
                       "no hidden match, no Hidden row; Show more may find one among older chats")
        XCTAssertEqual(footer(shown: 37), ChatListFooter(hiddenCount: 5, showsMoreChats: false, showsCapNote: false),
                       "a list that came back short holds every chat")
        XCTAssertEqual(footer(query: "harbour", matches: 2, shown: 500, limit: 500),
                       ChatListFooter(hiddenCount: 2, showsMoreChats: false, showsCapNote: true), "at the most, the note stands")
        XCTAssertEqual(footer(shown: 499, limit: 500).showsCapNote, false, "short of a full window at the most, no note")
        XCTAssertEqual(footer(selecting: true), ChatListFooter(hiddenCount: nil, showsMoreChats: false, showsCapNote: false))
    }

    /// Items 3590 and 3624: the waiting and unread counts are one pure rule each; Needs you word and badge share the
    /// waiting count, Unread filter and pill the unread count; the waiting rows come first, each once, newest first,
    /// and no preview shows kind and count.
    func testWaitingAndUnreadCountsComeFromOnePureRule() throws {
        func chat(_ id: String, status: String, asks: Int, unread: Bool, ask: String = "") throws -> ThreadRow {
            let preview: String = ask.isEmpty ? "" : ",\"ask\":\(ask)"
            let json: String = """
                {"summary":{"id":"\(id)","title":"\(id)","source":"phone","created_at":1,"updated_at":1,"pinned_at":null,
                "run_count":1,"latest_run_id":"run_\(id)","latest_status":"\(status)","latest_created_at":1,"unread":\(unread),
                "actor_id":null,"last_message":"","last_role":"assistant"},"revision":1,"asks":\(asks)\(preview)}
                """
            return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
        }
        let rows: [ThreadRow] = [
            try chat("approval", status: "blocked", asks: 1, unread: false, ask: #"{"kind":"approval","topic":""}"#),
            try chat("question", status: "running", asks: 2, unread: false, ask: #"{"kind":"question","topic":"Pick a day"}"#),
            try chat("old", status: "blocked", asks: 3, unread: false),
            try chat("working", status: "running", asks: 0, unread: false), try chat("unread", status: "done", asks: 0, unread: true),
        ]
        let dot: AgentRecord = AgentRecord(
            id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        let built: [Bot] = DotEngine.bots(agents: [], rows: rows, pinned: [], fallbackDot: dot, gone: [], teams: [])
        XCTAssertEqual(waitingCount(bots: built, groups: []), 3)
        XCTAssertEqual(homeFilterCount(.needsYou, bots: built, groups: [], muted: []), 3)
        XCTAssertEqual(ListProjection.drawn(rows: rows).needsYou, 3, "the badge")
        let mixed: [UnreadChat] = [
            UnreadChat(owner: "dot", row: rows[3]), UnreadChat(owner: "dot", row: rows[1]), UnreadChat(owner: "dot", row: rows[4]),
        ]
        XCTAssertEqual(homeRowsWaitingFirst(mixed).map(\.id), ["question", "working", "unread"], "the waiting row first, then the rest in order")
        XCTAssertEqual(homeRowsWaitingFirst(mixed + [mixed[1]]).map(\.id), ["question", "working", "unread"], "each chat once")
        XCTAssertEqual(unreadCount(bots: built, groups: [], muted: []), 4)
        XCTAssertEqual(homeFilterCount(.unread, bots: built, groups: [], muted: []), 4, "the pill's one list")
        XCTAssertEqual(waitingWords(rows[0]), String(localized: "Approval needed", comment: "Ask dock title: an approval"))
        XCTAssertEqual(
            waitingWords(rows[1]), String(localized: "Question", comment: "Status word: Dot asked the owner a question") + " · Pick a day")
        XCTAssertTrue(waitingWords(rows[2]).hasSuffix("· 3"), "no preview: the kind and how many asks")
        let quiet: [Bot] = DotEngine.bots(agents: [], rows: Array(rows.suffix(2)), pinned: [], fallbackDot: dot, gone: [], teams: [])
        XCTAssertTrue(homeRowsWaitingFirst(waitingChats(bots: quiet, groups: [])).isEmpty, "nothing waiting draws no waiting row")
    }

    /// Item 3595: the first steps card shows only for a fresh Dot with a step left and not hidden; rows keep
    /// their fixed order and an unnamed step is left out.
    func testFirstStepsShowOnlyFreshWithAStepLeft() {
        func view(fresh: Bool, done: [String]) -> FirstStepsView {
            FirstStepsView(fresh: fresh, steps: ["chat", "name", "phone", "later"].map {
                .init(id: $0, done: done.contains($0))
            })
        }
        XCTAssertEqual(firstStepRows(view(fresh: true, done: ["name"])).map(\.id), ["name", "phone", "chat"])
        XCTAssertTrue(showsFirstSteps(view(fresh: true, done: ["name"]), hidden: false))
        XCTAssertFalse(showsFirstSteps(view(fresh: true, done: ["name"]), hidden: true), "hidden for good")
        XCTAssertFalse(showsFirstSteps(view(fresh: false, done: []), hidden: false), "not fresh")
        XCTAssertFalse(showsFirstSteps(view(fresh: true, done: ["name", "phone", "chat"]), hidden: false), "all done")
    }

    func testNothingFoundIsSaidOnlyOnceTheMacAnswered() {
        XCTAssertEqual(searchFoot(found: false, searching: true, failed: false), .searching)
        XCTAssertEqual(searchFoot(found: true, searching: true, failed: false), .searching)
        XCTAssertEqual(searchFoot(found: false, searching: false, failed: true), .none, "a failed search did not look")
        XCTAssertEqual(searchFoot(found: true, searching: false, failed: false), .none)
        XCTAssertEqual(searchFoot(found: false, searching: false, failed: false), .nothing)
    }
}
