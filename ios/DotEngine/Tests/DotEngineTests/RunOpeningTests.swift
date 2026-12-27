import Foundation
import XCTest

@testable import DotEngine

/// Item 2845 (issue 1958): a push, a link and a row of Activity open a run through one resolver, which prefers the chat at
/// the top of the run's delegations. This is its pure part; `AppModel.resolveRun` reads the runs from the Mac.
final class RunOpeningTests: XCTestCase {
    /// Every `#/runs` link shape the daemon writes into push payloads, owner tells and `/api/activity` rows (item 3396;
    /// `tests/unit/test_runs_link_contract.py` checks `src/dotagent` against this list).
    static let enginePushAndActivityShapes: [String] = ["#/runs/<id>", "#/runs"]

    private func run(_ id: String, thread: String, parent: String? = nil, agent: String? = nil) -> RunRecord {
        var record: RunRecord = RunRecord(
            id: id, threadId: thread, goal: "g", mode: "task", model: "m", status: "done", createdAt: 1, finishedAt: 2, result: "", parentRunId: parent,
            source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        record.agentId = agent
        return record
    }

    private func activityRow(
        href: String, runId: String?, rootThreadId: String? = nil, threadId: String? = nil, parentRunId: String? = nil,
        kind: String = "run", section: String = "recent"
    ) -> ActivityRow {
        ActivityRow(
            id: runId ?? "row", section: section, kind: kind, title: "T", detail: "", since: 1, href: href, runId: runId, status: "done",
            minutes: nil, tokens: nil, steps: nil, parentRunId: parentRunId, rootThreadId: rootThreadId, actorId: nil, threadId: threadId)
    }

    func testARootThreadIsTheChatAndNothingIsRead() {
        XCTAssertEqual(runTarget(rootThread: "thr_root", chain: []), RunTarget(thread: "thr_root", agent: nil))
        // Even with the run read, the named root wins.
        XCTAssertEqual(runTarget(rootThread: "thr_root", chain: [run("run_a", thread: "thr_own")])?.thread, "thr_root")
    }

    func testAHelpersRunOpensTheChatThatStartedIt() {
        // run_c was delegated by run_b, which run_a (the chat's own run, of the bot "scribe") delegated.
        let chain: [RunRecord] = [
            run("run_c", thread: "thr_c", parent: "run_b", agent: "helper"),
            run("run_b", thread: "thr_b", parent: "run_a", agent: "helper"),
            run("run_a", thread: "thr_chat", agent: "scribe"),
        ]
        XCTAssertEqual(runTarget(rootThread: nil, chain: chain), RunTarget(thread: "thr_chat", agent: "scribe"), "the top run's chat and bot")
    }

    func testAClimbThatStoppedShortOpensTheLastRunRead() {
        // The run above run_b could not be read (gone): its own chat is the best that is known.
        let chain: [RunRecord] = [run("run_c", thread: "thr_c", parent: "run_b"), run("run_b", thread: "thr_b", parent: "run_gone")]
        XCTAssertEqual(runTarget(rootThread: nil, chain: chain)?.thread, "thr_b")
    }

    /// Item 4334: a tap on the lock-screen card names a run alone, and a chat of the list whose latest run it is opens with
    /// no read of the Mac.
    func testAChatsLatestRunNamesTheChatWithoutTheMac() {
        let row: ThreadRow = ThreadRow(
            summary: ThreadSummary(
                id: "thr_chat", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, pinnedAt: nil, runCount: 2, latestRunId: "run_b",
                latestStatus: "running", latestCreatedAt: 1, unread: false, actorId: nil, lastMessage: "", lastRole: "assistant", hiddenAt: nil),
            revision: 1, asks: 0, helpers: 0, background: [])
        XCTAssertEqual(listedChat(of: "run_b", in: [row]), "thr_chat")
        XCTAssertNil(listedChat(of: "run_a", in: [row]), "an earlier run, a helper's or a task's: the Mac is asked")
        XCTAssertNil(listedChat(of: "run_b", in: []))
    }

    /// Item 4046: a task's run opens the chat it is a task of, at its line; a chat's run stays where it is.
    func testATasksRunOpensItsChatAtTheTasksLine() {
        let tasks: TasksView = TasksView(chatId: "thr_chat", chatTitle: "Chat", cap: 3, tasks: [])
        let target: RunTarget = RunTarget(thread: "thr_t", agent: "scribe").inItsChat(tasks, run: "run_t")
        XCTAssertEqual(target.thread, "thr_chat")
        XCTAssertNil(target.agent, "the chat's bot is found by the chat, not by who worked on the task")
        XCTAssertEqual(target.task, TaskArrival(thread: "thr_t", run: "run_t"))
        let own: RunTarget = RunTarget(thread: "thr_chat", agent: "scribe")
        XCTAssertEqual(own.inItsChat(tasks, run: "run_a"), own)
    }

    func testAnOlderPayloadWithOnlyARunIdStillNamesTheRun() {
        // A push before this item carries "#/runs/<id>" alone, a link "dotnext://run/<id>": the run's id is all they name.
        XCTAssertEqual(PhoneRunLink.run(inRoute: "#/runs/run_abc123"), "run_abc123")
        XCTAssertEqual(PhoneRunLink.run(inURL: URL(string: "dotnext://run/run_abc123")!), "run_abc123")
        XCTAssertNil(PhoneRunLink.run(inRoute: "#/chat/thr_1"), "a route that names no run is not one")
    }

    /// Item 3450: the link a chat's menu copies is this app's own, and the phone opens it (and the links an older Dot
    /// wrote) on the paired Mac; another Mac's link is told apart, so Home can say so instead of asking this Mac for
    /// its run.
    func testAChatLinkOpensOnThePairedMacAndAnotherMacsIsToldApart() throws {
        XCTAssertEqual(PhoneRunLink.url(forRun: "run_abc123")?.absoluteString, "dotnext://run/run_abc123", "the copied link")
        XCTAssertNil(PhoneRunLink.url(forRun: "thr_1"), "no link for an id that is not a run's")
        let paired: String = "mac.tail0a1b2.ts.net"
        func route(_ link: String) throws -> ChatLinkRoute {
            PhoneRunLink.route(url: try XCTUnwrap(URL(string: link)), pairedHost: paired)
        }
        XCTAssertEqual(try route("https://mac.tail0a1b2.ts.net/#/runs/run_abc123"), .open(run: "run_abc123"), "an older link")
        XCTAssertEqual(try route("https://mac.tail0a1b2.ts.net/#/runs/run_abc123?thread=thr_1"), .open(run: "run_abc123"), "an older link's query")
        XCTAssertEqual(try route("dotnext://run/run_abc123"), .open(run: "run_abc123"), "this app's own link, as copied")
        XCTAssertEqual(try route("https://other.tail0a1b2.ts.net/#/runs/run_abc123"), .anotherMac)
        XCTAssertEqual(
            PhoneRunLink.route(url: try XCTUnwrap(URL(string: "https://mac.tail0a1b2.ts.net/#/runs/run_abc123")), pairedHost: nil),
            .anotherMac, "no Mac paired: the link's Mac is not this phone's")
        for link: String in [
            "https://mac.tail0a1b2.ts.net/#/runs", "https://mac.tail0a1b2.ts.net/#/runs/thr_1",
            "https://mac.tail0a1b2.ts.net/#/runs/run_abc123/more", "https://mac.tail0a1b2.ts.net/settings#/runs/run_abc123",
            "http://mac.tail0a1b2.ts.net/#/runs/run_abc123", "https://mac.tail0a1b2.ts.net:8443/#/runs/run_abc123",
            "dotnext://pair?host=https://mac.tail0a1b2.ts.net&code=7KQ2M9XD",
        ] {
            XCTAssertEqual(try route(link), .notALink, link)
        }
    }

    /// Item 3396: every `#/runs` route shape the daemon writes into push payloads and owner tells keeps opening the right
    /// run and chat when the web interface is gone.
    func testEveryEnginePushAndTellLinkShapeOpensTheRightRunAndChat() throws {
        let dotId: String = "run_mf3k2w9z_a1b2c3"
        let botId: String = "run_mf3k2wa0_d4e5f6"
        let helperId: String = "run_mf3k2wa1_7890ab"
        let runRouteShape: String = Self.enginePushAndActivityShapes[0]
        let bareRunsShape: String = Self.enginePushAndActivityShapes[1]

        let dotRoute: String = runRouteShape.replacingOccurrences(of: "<id>", with: dotId)
        XCTAssertEqual(PhoneRunLink.run(inRoute: dotRoute), dotId)
        XCTAssertEqual(PhoneRunLink.run(inURL: try XCTUnwrap(PhoneRunLink.url(forRun: dotId))), dotId)
        XCTAssertEqual(runTarget(rootThread: nil, chain: [run(dotId, thread: "thr_dot")]), RunTarget(thread: "thr_dot", agent: nil))

        let botRoute: String = runRouteShape.replacingOccurrences(of: "<id>", with: botId)
        XCTAssertEqual(PhoneRunLink.run(inRoute: botRoute), botId)
        XCTAssertEqual(
            runTarget(rootThread: nil, chain: [run(botId, thread: "thr_scribe", agent: "agt_scribe")]),
            RunTarget(thread: "thr_scribe", agent: "agt_scribe"))

        // Approval, handoff, stuck-run and `notify` tells on a delegated run emit `#/runs/<helper id>` and climb to the root chat.
        let helperRoute: String = runRouteShape.replacingOccurrences(of: "<id>", with: helperId)
        let helperChain: [RunRecord] = [
            run(helperId, thread: "thr_helper", parent: botId, agent: "agt_helper"),
            run(botId, thread: "thr_scribe", agent: "agt_scribe"),
        ]
        XCTAssertEqual(PhoneRunLink.run(inRoute: helperRoute), helperId)
        XCTAssertEqual(runTarget(rootThread: nil, chain: helperChain), RunTarget(thread: "thr_scribe", agent: "agt_scribe"))

        // `DAEMON_RESTARTED_EVENT` emits bare `#/runs`, which names no single run or chat.
        XCTAssertNil(PhoneRunLink.run(inRoute: bareRunsShape))
        XCTAssertNil(runTarget(rootThread: nil, chain: []))

        let nonRunRoutes: [String] = [
            "#/", "#/memory", "#/agents", "#/settings", "#/settings/schedules", "#/settings/diagnostics",
            "#/settings/keys", "#/settings/plugins", "#/settings/repair", "#/settings/phone",
        ]
        for route in nonRunRoutes {
            XCTAssertNil(PhoneRunLink.run(inRoute: route), route)
        }
        // The web link an older Dot wrote into a channel's text is no route of the phone.
        let channelLink: String = "https://mac.example.ts.net/#/runs/\(dotId)"
        XCTAssertNil(PhoneRunLink.run(inRoute: channelLink))
        XCTAssertNil(PhoneRunLink.run(inURL: try XCTUnwrap(URL(string: channelLink))))
    }

    /// Item 3396: every `/api/activity` row shape (`_run_row`, `_working_row`, `_approval_row`, due schedules and older
    /// `href`-only rows) opens the right run and chat through `runOpened(by:)` and `runTarget`.
    func testEveryEngineActivityLinkShapeOpensTheRightRunAndChat() {
        let dotId: String = "run_mf3k2w9z_a1b2c3"
        let botId: String = "run_mf3k2wa0_d4e5f6"
        let helperId: String = "run_mf3k2wa1_7890ab"

        let topRow: ActivityRow = activityRow(href: "#/runs/\(dotId)", runId: dotId, threadId: "thr_dot")
        XCTAssertEqual(runOpened(by: topRow), dotId)
        XCTAssertEqual(
            runTarget(rootThread: topRow.rootThreadId, chain: [run(dotId, thread: "thr_dot")]),
            RunTarget(thread: "thr_dot", agent: nil))

        let delegatedRow: ActivityRow = activityRow(
            href: "#/runs/\(helperId)", runId: helperId, rootThreadId: "thr_scribe", threadId: "thr_helper",
            parentRunId: botId, kind: "delegated", section: "working")
        XCTAssertEqual(runOpened(by: delegatedRow), helperId)
        XCTAssertEqual(runTarget(rootThread: delegatedRow.rootThreadId, chain: []), RunTarget(thread: "thr_scribe", agent: nil))

        let approvalRow: ActivityRow = activityRow(
            href: "#/runs/\(helperId)", runId: helperId, rootThreadId: nil, threadId: "thr_helper",
            kind: "approval", section: "waiting")
        let helperChain: [RunRecord] = [
            run(helperId, thread: "thr_helper", parent: botId, agent: "agt_helper"),
            run(botId, thread: "thr_scribe", agent: "agt_scribe"),
        ]
        XCTAssertEqual(runOpened(by: approvalRow), helperId)
        XCTAssertEqual(
            runTarget(rootThread: approvalRow.rootThreadId, chain: helperChain),
            RunTarget(thread: "thr_scribe", agent: "agt_scribe"))

        // Older or stripped rows where only `href` carries `#/runs/<id>` still open that run, while sub-routes and `#/runs` do not.
        XCTAssertEqual(runOpened(by: activityRow(href: "#/runs/\(dotId)", runId: nil)), dotId)
        XCTAssertEqual(runOpened(by: activityRow(href: "#/runs/\(dotId)", runId: "")), dotId)
        XCTAssertNil(runOpened(by: activityRow(href: "#/settings/schedules", runId: nil, kind: "schedule", section: "due")))
        XCTAssertNil(runOpened(by: activityRow(href: "#/runs", runId: nil)))
        XCTAssertNil(runOpened(by: activityRow(href: "#/runs/", runId: nil)))
        XCTAssertNil(runOpened(by: activityRow(href: "#/runs/\(dotId)/steps", runId: nil)))
        XCTAssertNil(runOpened(by: activityRow(href: "#/runs/\(dotId)?x=1", runId: nil)))
        XCTAssertNil(runOpened(by: activityRow(href: "#/runs/not_a_run", runId: nil)))
    }
}
