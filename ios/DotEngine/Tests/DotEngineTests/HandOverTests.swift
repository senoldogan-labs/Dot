import Foundation
import XCTest

@testable import DotEngine

/// What stands in a chat of the work it handed to helpers (item 4407): a row at its foot for each helper at work, and on
/// the step of the call that asked, how the helper stands, never Dot's note to the model nor an end that has not come.
final class HandOverTests: XCTestCase {
    private func helper(
        _ run: String, agent: String?, title: String, status: String, parent: String, at start: Double, ended: Double?
    ) -> HelperView {
        HelperView(
            runId: run, parentRunId: parent, threadId: "thr_\(run)", agentId: agent.map { _ in "agt_\(run)" }, agentName: agent, title: title,
            status: status, startedAt: start, finishedAt: ended, provider: "dot", model: "m", effort: nil, step: nil, blocking: false,
            stop: "/api/runs/\(run)/cancel")
    }

    private func call(_ id: Int, _ tool: String, _ args: [String: String]) -> EventRecord {
        EventRecord(
            id: id, runId: "run_a", ts: Double(id), kind: "tool_call",
            data: ["call_id": .string("c\(id)"), "tool": .string(tool), "args": .object(args.mapValues(JSONValue.string))])
    }

    private func result(_ id: Int, of call: Int, ok: Bool, _ text: String) -> EventRecord {
        EventRecord(
            id: id, runId: "run_a", ts: Double(id), kind: "tool_result",
            data: ["call_id": .string("c\(call)"), "ok": .bool(ok), "text": .string(text)])
    }

    /// The hand-overs of the calls of a run, in their order.
    private func handOvers(_ events: [EventRecord], helpers: [HelperView], runStatus: String) -> [HandOver?] {
        let run: RunRecord = RunRecord(
            id: "run_a", threadId: "thr_1", goal: "Book the dentist", mode: "task", model: "m", status: runStatus, createdAt: 1, finishedAt: nil,
            result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: helpers, background: [],
            reactions: [], drafts: [])
        for event in events { chat.runs["run_a"] = (chat.runs["run_a"] ?? RunTimeline()).adding(event) }
        chat.freshness = .live
        return DotEngine.transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none).flatMap { item -> [ToolEntry] in
            switch item {
            case .tool(let entry): [entry]
            case .work(let fold): fold.items.compactMap { if case .tool(let entry) = $0 { entry } else { nil } }
            default: []
            }
        }.map(\.handOver)
    }

    private let released: String = """
        Delegated run run_h1 on claude_code:opus keeps working in the background.
        You asked for no wait. It was not stopped. Its report will reach this chat as a note from Dot when it ends: do not poll for it.
        """

    /// The call comes back within a second while the helper works on: its row says the helper's state and time, then how it
    /// ended. A helper the phone no longer has is said to be handed over, never done.
    func testACallThatDidNotWaitStandsAsItsHelperDoes() {
        let events: [EventRecord] = [call(10, "delegate", ["goal": "Check the free slots. Then say which suit."]), result(11, of: 10, ok: true, released)]
        let stands: (String, Double?) -> HandOver? = { status, ended in
            self.handOvers(
                events, helpers: [self.helper("run_h1", agent: nil, title: "Check the free slots.", status: status, parent: "run_a", at: 10.5, ended: ended)],
                runStatus: "running")[0]
        }
        XCTAssertEqual(
            stands("running", nil),
            HandOver(name: nil, job: "Check the free slots", run: "run_h1", phase: .working, startedAt: 10.5, endedAt: nil, report: ""))
        XCTAssertEqual(stands("blocked", nil)?.phase, .waitingOnYou)
        XCTAssertEqual(stands("done", 400)?.phase, .done)
        XCTAssertEqual(stands("done", 400)?.endedAt, 400)
        XCTAssertEqual(stands("cancelled", 90)?.phase, .stopped)
        XCTAssertEqual(
            handOvers(events, helpers: [], runStatus: "done")[0],
            HandOver(name: nil, job: "Check the free slots", run: "run_h1", phase: nil, startedAt: nil, endedAt: nil, report: ""))
    }

    /// The heads as the Mac writes them, read without a pattern: how it ended may hold brackets and an "after" of its own.
    func testTheHeadOfWhatCameBackIsReadAsTheMacWritesIt() {
        func read(_ text: String) -> [String?]? { HandOverHead(text).map { [$0.run, $0.name, $0.ended] } }
        XCTAssertEqual(read(released), ["run_h1", nil, nil])
        XCTAssertEqual(read("Delegated run run_h2 on claude_code:opus ended as done after 41 steps.\nThe report."), ["run_h2", nil, "done"])
        XCTAssertEqual(read("Plan step 2 is closed.\nResearch Desk (run run_h3) ended as failed after 2 steps. Its report:"), ["run_h3", "Research Desk", "failed"])
        let unsure: String = "not verified (its work may stand: look after 3 acts before you send it again)"
        XCTAssertEqual(read("Scout (run run_h4) ended as \(unsure) after 12 steps."), ["run_h4", "Scout", unsure])
        XCTAssertEqual(read("Scout (run run_h5) is still working on its part."), ["run_h5", "Scout", nil])
        for other in ["", "started run_h6", "Scout (run run_h7) said hello", "Delegated run run_h8 was refused", " (run run_h9) started on its part"] {
            XCTAssertNil(read(other), other)
        }
    }

    func testABotAskedIsNamedAndItsReportStandsWithoutDotsNote() {
        let part: [String: String] = ["agent": "scout", "message": "Read the three reviews"]
        let sent: String = "Scout (run run_h1) started on its part and works at the same time as the other agents. Its reply will reach this chat."
        let bot: HelperView = helper("run_h1", agent: "Scout", title: "Read the three reviews", status: "running", parent: "run_a", at: 10, ended: nil)
        let working: HandOver? = handOvers([call(10, "message_agent", part), result(11, of: 10, ok: true, sent)], helpers: [bot], runStatus: "done")[0]
        XCTAssertEqual(working, HandOver(name: "Scout", job: "Read the three reviews", run: "run_h1", phase: .working, startedAt: 10, endedAt: nil, report: ""))
        let owner: String = "Scout (run run_h1) is still working on its part. The owner wrote to you while you waited, so the wait ended."
        XCTAssertEqual(handOvers([call(10, "message_agent", part), result(60, of: 10, ok: true, owner)], helpers: [bot], runStatus: "running")[0]?.phase, .working)
        let replied: String = "Scout (run run_h1) ended as done after 3 steps.\nTwo of three recommend it."
        XCTAssertEqual(
            handOvers([call(10, "message_agent", part), result(70, of: 10, ok: true, replied)], helpers: [], runStatus: "done")[0],
            HandOver(name: "Scout", job: "Read the three reviews", run: "run_h1", phase: .done, startedAt: 10, endedAt: 70, report: "Two of three recommend it."))
        let note: String = "Delivered to Scout, who reads it before its next step."
        let told: HandOver? = handOvers([call(10, "message_agent", part), result(11, of: 10, ok: true, note)], helpers: [], runStatus: "running")[0]
        XCTAssertEqual(told?.name, "scout")
        XCTAssertNil(told?.phase, "a note to a bot at work has no end of its own")
    }

    /// The words round a report are Dot's, to the model: the plan step's note before the head, the missing verification, the
    /// need to ask and the proposed status after it. A part handed back is not done, though its run ended done.
    func testAReportIsTheHelpersWordsAlone() {
        let text: String = """
            Step 7 is not in the plan (the plan has 3 steps); the delegated run ran, nothing was marked.
            Delegated run run_h1 on claude_code:opus ended as handed back (the goal not reached in whole; it says why) after 12 steps.
            The page wants a code.

            Needs from the user: the code
            No Verification section was reported; treat the report as a claim and check the work before you rely on it.
            It could not ask the user for what it needs from them, and they have not seen it. If the work needs it, ask now: ask_secret for a password, key or token, ask_user for the rest.
            Plan step 2: proposed status is failed.
            """
        let done: HelperView = helper("run_h1", agent: nil, title: "Book it", status: "done", parent: "run_a", at: 10, ended: 50)
        let back: HandOver? = handOvers([call(10, "delegate", ["goal": "Book it"]), result(50, of: 10, ok: false, text)], helpers: [done], runStatus: "done")[0]
        XCTAssertEqual(back?.phase, .failed)
        XCTAssertEqual(back?.report, "The page wants a code.\n\nNeeds from the user: the code")
        let empty: String = "Delegated run run_h1 on claude_code:opus ended as done after 1 steps.\n(the run reported nothing)"
        XCTAssertEqual(handOvers([call(10, "delegate", ["goal": "Book it"]), result(50, of: 10, ok: true, empty)], helpers: [], runStatus: "done")[0]?.report, "")
    }

    /// While a call waits it names no run: it is matched by who was asked and what for, so that a helper that stands at the
    /// chat's foot is known to be this one.
    func testACallThatWaitsFindsItsHelper() {
        let events: [EventRecord] = [
            call(10, "delegate", ["goal": "Read the calendar"]), call(11, "delegate", ["goal": "Compare the prices"]),
            call(12, "message_agent", ["agent": "Scout", "message": "Read the reviews"]),
        ]
        let older: HelperView = helper("run_old", agent: "Scout", title: "Read the reviews", status: "running", parent: "run_a", at: 5, ended: nil)
        let helpers: [HelperView] = [
            helper("run_s", agent: "Scout", title: "Read the reviews", status: "running", parent: "run_a", at: 13, ended: nil),
            helper("run_p", agent: nil, title: "Compare the prices", status: "blocked", parent: "run_a", at: 12, ended: nil),
            helper("run_c", agent: nil, title: "Read the calendar", status: "running", parent: "run_a", at: 12, ended: nil), older,
        ]
        let found: [HandOver?] = handOvers(events, helpers: helpers, runStatus: "running")
        XCTAssertEqual(found.map { $0?.run }, ["run_c", "run_p", "run_s"])
        XCTAssertEqual(found.map { $0?.phase }, [.working, .waitingOnYou, .working])
        let alone: HandOver? = handOvers([events[0]], helpers: [], runStatus: "running")[0]
        XCTAssertEqual(alone?.phase, .working, "the run waits for a helper the phone has not heard of yet")
        XCTAssertEqual(alone?.startedAt, 10)
        XCTAssertNil(handOvers([events[0]], helpers: [], runStatus: "cancelled")[0]?.phase, "nothing waits in a run that ended")
    }

    /// A coding CLI's own helper has no run of Dot's: its call is its work. A call Dot's rule sent another way handed nothing
    /// over, and a tool that only has "agent" in its name is no hand-over.
    func testOnlyACallThatHandedWorkOverIsOne() {
        let events: [EventRecord] = [
            call(10, "Task", ["name": "Read the tests"]), result(20, of: 10, ok: true, "All green."),
            call(21, "agents_now", [:]), result(22, of: 21, ok: true, "Scout works"),
            call(23, "delegate", ["goal": "Book it"]),
            EventRecord(id: 24, runId: "run_a", ts: 24, kind: "tool_result", data: [
                "call_id": .string("c23"), "ok": .bool(false), "steered": .bool(true), "text": .string("the team may have an agent for this")]),
        ]
        let found: [HandOver?] = handOvers(events, helpers: [], runStatus: "running")
        XCTAssertEqual(found[0], HandOver(name: nil, job: "Read the tests", run: nil, phase: .done, startedAt: 10, endedAt: 20, report: "All green."))
        XCTAssertNil(found[1])
        XCTAssertNil(found[2])
    }

    /// Every helper of the chat that works stands at its foot, whichever run asked for it and whether or not one works now;
    /// a chat with many shows the three that began first and the count of all.
    func testTheHelpersAtWorkStandWhicheverRunAsked() {
        let old: HelperView = helper("run_h1", agent: nil, title: "One", status: "running", parent: "run_a", at: 1, ended: nil)
        let done: HelperView = helper("run_h2", agent: nil, title: "Two", status: "done", parent: "run_b", at: 2, ended: 3)
        let new: HelperView = helper("run_h3", agent: "Scout", title: "Three", status: "blocked", parent: "run_b", at: 4, ended: nil)
        XCTAssertEqual(helpersAtWork([new, done, old], stopsAsked: []), HelpersAtWork(rows: [old, new], count: 2))
        let team: [HelperView] = (1...6).map { helper("run_\($0)", agent: "Bot \($0)", title: "Part", status: "queued", parent: "run_a", at: Double(7 - $0), ended: nil) }
        XCTAssertEqual(helpersAtWork(team, stopsAsked: []).rows.map(\.runId), ["run_6", "run_5", "run_4"])
        XCTAssertEqual(helpersAtWork(team, stopsAsked: []).count, 6)
        XCTAssertEqual(helpersAtWork([done], stopsAsked: []).count, 0)
        XCTAssertEqual(helpersAtWork([new, old], stopsAsked: ["run_h1"]), HelpersAtWork(rows: [old, new], count: 1), "one being stopped no longer works")
        XCTAssertEqual(
            helpersAtWork(team, stopsAsked: ["run_6", "run_5", "run_4"]).rows.map(\.runId), ["run_3", "run_2", "run_1"],
            "those at work stand before those being stopped")
    }

    /// A plain helper's headline is its job, which is not said a second time under it; a bot's is its name over its job.
    func testAPlainHelpersHeadlineIsItsJob() {
        let plain: HelperRowFacts = helperRowFacts(helper("run_h", agent: nil, title: "Read the calendar", status: "running", parent: "run_a", at: 1, ended: nil), stopsAsked: [])
        XCTAssertEqual([plain.headline, plain.job], ["Read the calendar", nil])
        let bot: HelperRowFacts = helperRowFacts(helper("run_h", agent: "Scout", title: "Read the calendar", status: "running", parent: "run_a", at: 1, ended: nil), stopsAsked: [])
        XCTAssertEqual([bot.headline, bot.job], ["Scout", "Read the calendar"])
    }
}
