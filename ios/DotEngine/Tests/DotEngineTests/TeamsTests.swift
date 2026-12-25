import Foundation
import XCTest

@testable import DotEngine

/// The group chats and the bots to start from (PLAN §27's "+"): a team the daemon takes, the answers a template's Use
/// sends, and the daemon's answers as the phone reads them.
final class TeamsTests: XCTestCase {
    func testThePairedPhoneReadsTodaysHandoffsInTheMacsOrder() async throws {
        let daemon = FakeDaemon(version: "1")
        let handoffs = try await daemon.api().teamHandoffs()
        XCTAssertEqual(handoffs.map(\.id), ["run_a", "run_b"])
        XCTAssertEqual(handoffs.map(\.parentRunId), ["lead_a", "lead_b"])
        XCTAssertEqual(handoffs.map(\.fromId), ["dot", "scout"])
        XCTAssertEqual(handoffs.map(\.toId), ["scout", "writer"])
        XCTAssertEqual(handoffs.map(\.fromName), ["Dot", "Scout"])
        XCTAssertEqual(handoffs.map(\.toName), ["Scout", "Writer"])
        XCTAssertEqual(handoffs.map(\.message), ["Find the note", "Summarise the note"])
        XCTAssertEqual(handoffs.map(\.status), ["done", "blocked"])
        XCTAssertEqual(handoffs.map(\.reply), ["Found it", nil])
        XCTAssertEqual(handoffs.map(\.ts), [100.5, 120])
        XCTAssertEqual(handoffs.map(\.finishedAt), [110, nil])
        let reads = daemon.requests.filter { $0.path == "/api/team" }
        XCTAssertEqual(reads.map(\.method), ["GET"])
        XCTAssertEqual(reads.first?.authorization, "Bearer \(FakeDaemon.key)")
    }

    func testATeamIsCheckedAsTheDaemonChecksIt() {
        XCTAssertEqual(
            TeamEdit.checked(name: "  Launch  ", purpose: " Ship it ", agents: ["a", "b", "a"]),
            TeamEdit(name: "Launch", purpose: "Ship it", agents: ["a", "b"]), "trimmed, each bot once, in order")
        XCTAssertNil(TeamEdit.checked(name: " ", purpose: "", agents: ["a"]), "a name is needed")
        XCTAssertNil(TeamEdit.checked(name: "Launch", purpose: "", agents: []), "a bot is needed")
        XCTAssertNil(TeamEdit.checked(name: String(repeating: "x", count: 61), purpose: "", agents: ["a"]), "60 characters at most")
        XCTAssertNil(TeamEdit.checked(name: "Launch", purpose: String(repeating: "x", count: 501), agents: ["a"]), "a purpose of 500 at most")
        XCTAssertNil(TeamEdit.checked(name: "Launch", purpose: "", agents: (0...50).map(String.init)), "50 bots at most")
    }

    func testATemplatesAnswersGoOnlyWhenOneWasGiven() {
        XCTAssertNil(templateAnswers(["", "  "]), "no body: the template's own instructions")
        XCTAssertNil(templateAnswers([]))
        XCTAssertEqual(templateAnswers([" Oulu ", ""]), ["Oulu", ""], "in order, an empty answer kept in its place")
    }

    func testTheDaemonsTemplatesAndTeamPageRead() throws {
        let templates: Data = Data(
            #"""
            [{"id":"inbox","name":"Inbox keeper","role":"Reads your mail","instructions":"…","tools":["apple_script"],
              "look":{"shape":"blob","expression":"calm","colour":"teal"},"needs":"Mail on this Mac",
              "schedule":"Every morning at 8","cron":"0 8 * * *","task":"Read the inbox","refuses":[],"questions":["Which account?"]}]
            """#.utf8)
        let read: [BotTemplate] = try JSONDecoder().decode([BotTemplate].self, from: templates)
        XCTAssertEqual(read.first?.questions, ["Which account?"])
        XCTAssertEqual(read.first?.cron, "0 8 * * *")

        let page: Data = Data(
            #"""
            {"record":{"id":"t1","name":"Launch","purpose":"Ship it","agents":["a1"],"created_at":1,"ready_team":null},
             "members":[{"id":"a1","name":"Scout","role":"Looks","instructions":"","effort":null,"approvals":null,
               "tools":[],"created_at":1,"updated_at":1,"look":null,"paused_at":null,"refuses":null}],
             "chats":[]}
            """#.utf8)
        let team: TeamDetail = try JSONDecoder().decode(TeamDetail.self, from: page)
        XCTAssertEqual(team.record.agents, ["a1"])
        XCTAssertEqual(team.members.first?.name, "Scout")
    }

    /// Item 4201: a page lists a team's newest chats, and names all of them for its Routines.
    func testATeamsChatsAreAllTheMacNames() throws {
        func page(_ extra: String) throws -> TeamDetail {
            let data: Data = Data(
                #"""
                {"record":{"id":"t1","name":"Launch","purpose":"Ship it","agents":["a1"],"created_at":1,"ready_team":null},
                 "members":[],"chats":[{"id":"thr_new","title":"New","source":"ui","created_at":1,"updated_at":2,"run_count":1,
                  "latest_run_id":"r1","latest_status":"done","latest_created_at":2,"unread":false,"actor_id":null,"last_message":"","last_role":""}]\#(extra)}
                """#.utf8)
            return try JSONDecoder().decode(TeamDetail.self, from: data)
        }
        XCTAssertEqual(try page(#","chat_ids":["thr_new","thr_old"]"#).everyChatId, ["thr_new", "thr_old"])
        XCTAssertEqual(try page("").everyChatId, ["thr_new"], "a Mac from before names the listed ones alone")
    }

    /// Item 2286: the gallery shows Dot's own first, then the catalogue by category in its order; a search keeps the
    /// templates whose name, role, category or source holds it, and leaves out a group with none.
    func testTheGalleryGroupsTheCatalogueAndASearchNarrowsIt() throws {
        let data: Data = Data(
            #"""
            [{"id":"copy-editor","name":"Copy Editor","role":"Rewrites a draft","instructions":"…","tools":["read_file"],
              "look":{"shape":"circle","expression":"happy","colour":"cream"},"needs":"","schedule":"","cron":"","task":"",
              "refuses":[],"questions":[]},
             {"id":"gbt-pr-reviewer","name":"PR Reviewer","role":"Risk-first pull request reviewer","instructions":"…",
              "tools":["read_file","web_fetch"],"look":{"shape":"circle","expression":"happy","colour":"ink"},
              "needs":"GitHub connected to Dot","schedule":"","cron":"","task":"","refuses":[],"questions":[],
              "category":"engineering","source":{"collection":"Grok Bot Templates","repo":"cobusgreyling/grok-bot-templates",
              "path":"templates/engineering/pr-reviewer/template.yaml","commit":"4f3f28b4e6578cd227ff7f4b78ec91d15fd091b5",
              "author":"Cobus Greyling","licence":"MIT","url":"https://github.com/x"}},
             {"id":"agb-daily-brief","name":"Daily Brief","role":"Morning briefing","instructions":"…","tools":["read_file"],
              "look":{"shape":"circle","expression":"happy","colour":"blue"},"needs":"","schedule":"","cron":"","task":"",
              "refuses":[],"questions":[],"category":"productivity","source":{"collection":"Awesome Grok Bot",
              "repo":"mergisi/awesome-grokbot","path":"bots/productivity/daily-brief/PROFILE.md",
              "commit":"6210f2034c5737d1be100e227c8d308d9757ecf4","author":"mergisi","licence":"CC0-1.0","url":"https://github.com/y"}}]
            """#.utf8)
        let read: [BotTemplate] = try JSONDecoder().decode([BotTemplate].self, from: data)
        XCTAssertNil(read[0].source, "one of Dot's own names no source")
        XCTAssertEqual(read[1].source?.licence, "MIT")
        let shelf: TemplateShelf = TemplateShelf(own: [read[0]], catalogue: [read[1], read[2]])
        let label: (String) -> String = { $0 == "engineering" ? "Yazılım" : $0 }
        let all: [TemplateGroup] = templateGroups(shelf, query: "", label: label, own: "Dot's own")
        XCTAssertEqual(all.map(\.category), [nil, "productivity", "engineering"], "Dot's own, then the catalogue's order")
        XCTAssertEqual(templateGroups(shelf, query: " yazılım ", label: label, own: "Dot's own").map(\.id), ["engineering"])
        XCTAssertEqual(templateGroups(shelf, query: "mergisi", label: label, own: "Dot's own").flatMap(\.templates).map(\.id), ["agb-daily-brief"])
        XCTAssertEqual(templateGroups(shelf, query: "dot's own", label: label, own: "Dot's own").map(\.id), [""])
        XCTAssertTrue(templateGroups(shelf, query: "nothing like it", label: label, own: "Dot's own").isEmpty)
    }

    /// Item 2287: an import's draft is read as the daemon writes it, and the bot made from it names the draft's actions
    /// (or none, every action, when the owner gave it every one) and keeps where its words came from.
    func testAnImportsDraftMakesABotWithItsActionsAndItsSource() throws {
        let data: Data = Data(
            #"""
            {"name":"Brand Pulse","role":"Reads mentions","instructions":"You are Brand Pulse.","refuses":["Reply to anyone","Post"],
             "tools":["read_file","web_fetch"],"needs":"The web","source":"https://raw.githubusercontent.com/a/b/main/PROFILE.md"}
            """#.utf8)
        let draft: BotDraft = try JSONDecoder().decode(BotDraft.self, from: data)
        let request: AgentRequest = try XCTUnwrap(
            AgentRequest.drafted(name: draft.name, does: draft.role, instructions: draft.instructions, refuses: draft.refuses, tools: draft.tools, source: draft.source))
        let sent: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(request)) as? [String: Any])
        XCTAssertEqual(sent["tools"] as? [String], ["read_file", "web_fetch"])
        XCTAssertEqual(sent["refuses"] as? String, "Reply to anyone\nPost")
        XCTAssertEqual(sent["source"] as? String, draft.source)
        let every: AgentRequest = try XCTUnwrap(
            AgentRequest.drafted(name: draft.name, does: draft.role, instructions: draft.instructions, refuses: [], tools: nil, source: ""))
        let open: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(every)) as? [String: Any])
        XCTAssertNil(open["tools"], "every action: none named")
        XCTAssertNil(open["source"], "pasted text has no address")
        XCTAssertNil(AgentRequest.drafted(name: " ", does: "", instructions: "", refuses: [], tools: nil, source: ""))
    }
}
