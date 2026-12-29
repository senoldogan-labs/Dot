import XCTest

@testable import DotEngine

/// The chat told as a conversation, "Show steps" off (items 1915, 1976 and 2128): Dot's words, the asks and how runs
/// ended, and no step of any kind, while the run works or once it ended.
final class ConversationTests: XCTestCase {
    private func event(_ id: Int, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: "run_a", ts: Double(id), kind: kind, data: data)
    }

    private func chat(status: String, _ events: [EventRecord], pageEvents: [EventRecord]?) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        let run: RunRecord = RunRecord(
            id: "run_a", threadId: "thr_1", goal: "Fill the form", mode: "chat", model: "m", status: status, createdAt: 1, finishedAt: nil,
            result: "Stored result.", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: [run], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [],
            reactions: [], drafts: [], shownEvents: pageEvents)
        for event in events {
            chat.runs[event.runId] = (chat.runs[event.runId] ?? RunTimeline()).adding(event) ?? chat.runs[event.runId]
        }
        chat.freshness = .live
        return chat
    }

    private func step(_ id: Int, _ text: String, _ tools: [String]) -> EventRecord {
        event(id, "assistant", ["step": .int(id), "text": .string(text), "tool_calls": .array(tools.map(JSONValue.string))])
    }

    private func call(_ id: Int, _ tool: String, _ args: [String: JSONValue]) -> [EventRecord] {
        [
            event(id, "tool_call", ["call_id": .string("c\(id)"), "tool": .string(tool), "args": .object(args)]),
            event(id + 1, "narration", ["call_id": .string("c\(id)"), "tool": .string(tool), "args": .object(args)]),
        ]
    }

    private func result(_ id: Int, _ call: Int) -> EventRecord {
        event(id, "tool_result", ["call_id": .string("c\(call)"), "ok": .bool(true), "text": .string("out")])
    }

    /// A run that said what it does first, then searched and opened a page without a word.
    private var events: [EventRecord] {
        [step(10, "First I look at the site.", ["browser_open"])] + call(11, "browser_open", ["url": .string("https://gistsmith.com")])
            + [result(13, 11), step(20, "", ["web_search"])] + call(21, "web_search", ["query": .string("gistsmith contact")]) + [result(23, 21)]
    }

    /// Owner 2026-11-27: a call is never a line of the conversation ("Code run", "Running a command" stacked); the one
    /// live line says what the run does.
    func testAWorkingRunShowsItsWordsAndNoLineOfACallAndNoSteps() {
        let items: [TranscriptItem] = conversation(of: chat(status: "running", events, pageEvents: nil), pending: [], streaming: true, context: .none)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "a:10"])
    }

    /// Item 2128, the owner's test of 2026-11-28: with Show steps off a finished run showed its calls behind "Worked for".
    /// A finished run is its words and its answer: no fold, no call, no thought; its plan stays as the one row the stream
    /// never draws (the capsule's plan segment reads it).
    func testAFinishedRunIsItsWordsAndItsAnswerWithNoFoldAndNoStep() {
        let planned: [EventRecord] = [event(5, "plan", ["steps": .array([.object(["text": .string("Open the site"), "status": .string("done")])])])]
        let finished: [EventRecord] =
            planned + events + [event(25, "assistant", ["step": .int(25), "thinking": .string("Now the form."), "text": .string("")]), step(30, "", ["finish"]),
                event(31, "run_finished", ["status": .string("done"), "result": .string("Two fields.")])]
        let items: [TranscriptItem] = conversation(of: chat(status: "done", finished, pageEvents: nil), pending: [], streaming: true, context: .none)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "plan:run_a", "a:10", "r:run_a"])
    }

    /// Items 1996 and 2128: a failed step is no row while the run works, nor once the run ended.
    func testAFailedStepIsNoRowWhileTheRunWorksNorOnceItEnded() {
        let failing: [EventRecord] =
            events + [event(30, "tool_call", ["call_id": .string("c30"), "tool": .string("shell"), "args": .object([:])]),
                event(31, "tool_result", ["call_id": .string("c30"), "ok": .bool(false), "text": .string("no such command")])]
        let isStep: (TranscriptItem) -> Bool = { item in
            switch item {
            case .tool, .work, .thought: true
            default: false
            }
        }
        let working: [TranscriptItem] = conversation(of: chat(status: "running", failing, pageEvents: nil), pending: [], streaming: true, context: .none)
        XCTAssertFalse(working.contains(where: isStep), "no step row, a failed one neither")
        let ended: [EventRecord] = failing + [event(40, "run_finished", ["status": .string("done"), "result": .string("Two fields.")])]
        let items: [TranscriptItem] = conversation(of: chat(status: "done", ended, pageEvents: nil), pending: [], streaming: true, context: .none)
        XCTAssertFalse(items.contains(where: isStep), "no fold and no step once it ended")
        XCTAssertEqual(items.map(\.id), ["u:run_a", "a:10", "r:run_a"])
    }

    /// Item 1996, the owner's shot of 2026-11-27: the model wrote its answer, then called finish with it in slightly
    /// other words; the daemon named the step restated (`restated: [3]`), and the phone, reading that list as words,
    /// drew both and a "Finish" row between them. The answer stands once, and a finish that was taken has no row.
    func testAnAnswerSaidAgainByTheFinishStandsOnce() {
        let said: [EventRecord] = [
            step(3, "Two parts:\n\n1) the park.\n2) the screen. ", []),
            step(4, "", ["finish"]),
            event(5, "tool_call", ["call_id": .string("f1"), "tool": .string("finish"), "args": .object(["answer": .string("Two parts:\n\n1) the park.\n2) the screen.")])]),
            event(6, "tool_result", ["call_id": .string("f1"), "ok": .bool(true), "text": .string("done")]),
            event(7, "run_finished", ["status": .string("done"), "result": .string("Two parts:\n\n1) the park.\n2) the screen."), "restated": .array([.int(3)])]),
        ]
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: chat(status: "done", said, pageEvents: nil), pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertEqual(items.map(\.id), ["u:run_a", "r:run_a"], "\(mode): the answer once, no Finish row")
        }
        XCTAssertEqual(conversation(of: chat(status: "done", said, pageEvents: nil), pending: [], streaming: true, context: .none).map(\.id), ["u:run_a", "r:run_a"])
    }

    /// Item 4416: a run answered in 4,600 characters, was told to finish, answered again in 3,500 and finished with 1,700.
    /// One device read three answers, another one. Every mode but Zen shows the last, under one line of those before it.
    func testTheAnswersBeforeTheLastAreOneLineInEveryMode() {
        let long: String = String(repeating: "The first answer says it at length. ", count: 40)
        let again: String = String(repeating: "The second says it in other words. ", count: 30)
        let last: String = String(repeating: "The last one is short. ", count: 30).trimmingCharacters(in: .whitespaces)
        let said: [EventRecord] = [step(3, "Let me look.", ["shell"]),
            event(4, "tool_call", ["call_id": .string("c1"), "tool": .string("shell"), "args": .object(["command": .string("ls")])]),
            event(5, "tool_result", ["call_id": .string("c1"), "ok": .bool(true), "text": .string("done")]),
            step(6, long, []), step(7, again, ["finish"])]
            + finish(8, last, ok: true) + [event(10, "run_finished", ["status": .string("done"), "result": .string(last)])]
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: chat(status: "done", said, pageEvents: nil), pending: [], mode: mode, streaming: true, context: .none)
            let versions: [Int] = items.compactMap { if case .work(let fold) = $0, fold.versions > 0 { fold.items.count } else { nil } }
            XCTAssertEqual(versions, mode == .zen ? [] : [2], "\(mode)")
            XCTAssertEqual(items.last?.id, "r:run_a", "\(mode): the last answer ends the turn")
            XCTAssertFalse(items.contains { if case .answer(_, let text, _, _) = $0 { text.hasPrefix("The first") || text.hasPrefix("The second") } else { false } }, "\(mode)")
        }
        // A letter under a word that it is written is no version of that word: it stands, also where the steps fold.
        let letter: [EventRecord] = [step(3, long, [])] + finish(4, "It is written. Shall I send it?", ok: true)
            + [event(6, "run_finished", ["status": .string("done"), "result": .string("It is written. Shall I send it?")])]
        for mode in [ToolCallMode.showAll, .hideSuccessful, .hideAll] {
            let items: [TranscriptItem] = transcript(of: chat(status: "done", letter, pageEvents: nil), pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertEqual(items.map(\.id), ["u:run_a", "a:3", "r:run_a"], "\(mode)")
        }
        let mail: String = String(repeating: "A line of the mail. ", count: 25)
        let ask: String = "The mail to the clinic is written, with both times and your number in it. Shall I send it now, or do you want to change something first?"
        let mailed: [EventRecord] = [step(3, mail, [])] + finish(4, ask, ok: true)
            + [event(6, "run_finished", ["status": .string("done"), "result": .string(ask)])]
        let shown: [TranscriptItem] = transcript(of: chat(status: "done", mailed, pageEvents: nil), pending: [], mode: .hideAll, streaming: true, context: .none)
        XCTAssertEqual(shown.map(\.id), ["u:run_a", "a:3", "r:run_a"], "a short mail stands too")
    }

    private func finish(_ id: Int, _ answer: String, ok: Bool) -> [EventRecord] {
        [
            event(id, "tool_call", ["call_id": .string("f\(id)"), "tool": .string("finish"), "args": .object(["answer": .string(answer), "success": .bool(true)])]),
            event(id + 1, "tool_result", ["call_id": .string("f\(id)"), "ok": .bool(ok), "text": .string("")]),
        ]
    }

    private func answers(status: String, _ events: [EventRecord]) -> [String] {
        transcript(of: chat(status: status, events, pageEvents: nil), pending: [], mode: .hideAll, streaming: false, context: .none).compactMap { item in
            guard case .answer(let id, let text, _, let ended) = item else { return nil }
            return "\(id) \(text)\(ended == nil ? "" : " · ended")"
        }
    }

    /// Item 4300: the answer stood ready 6 s while it was checked against the goal, and the chat showed it after that.
    func testAFinishedAnswerIsReadWhileItIsStillChecked() {
        let ready: [EventRecord] = finish(5, "Tuesday at 14:00.", ok: true)
        XCTAssertEqual(answers(status: "running", ready), ["r:run_a Tuesday at 14:00."])
        // Words that close the turn come behind it; the end tells whether they stay. The row keeps its name.
        let closed: [EventRecord] = ready + [step(8, "Told the owner.", [])]
        XCTAssertEqual(answers(status: "running", closed), ["r:run_a Tuesday at 14:00."])
        let end: EventRecord = event(9, "run_finished", ["status": .string("done"), "result": .string("Tuesday at 14:00."), "restated": .array([.int(8)])])
        XCTAssertEqual(answers(status: "done", closed + [end]), ["r:run_a Tuesday at 14:00. · ended"])
    }

    /// Item 4337: what a call may say before the check of the answer is over.
    func testAnAnswerStandsReadyOnceTheModelDidNothingMore() {
        func reply(_ id: Int, _ text: String, _ finish: String) -> EventRecord {
            event(id, "assistant", ["text": .string(text), "finish": .string(finish), "step": .int(1)])
        }
        XCTAssertEqual(readyAnswer([reply(3, "It is nine.", "stop"), event(4, "goal_check", [:])]), "It is nine.")
        XCTAssertNil(readyAnswer([reply(3, "Let me look.", "tool_calls")]), "the work goes on")
        XCTAssertNil(readyAnswer([reply(3, "It is nine.", "stop"), event(4, "steer", ["text": .string("And in Oulu?")])]), "the owner said more")
        let finished: [EventRecord] = finish(5, "Tuesday at 14:00.", ok: true)
        XCTAssertEqual(readyAnswer(finished), "Tuesday at 14:00.")
        XCTAssertEqual(readyAnswer(finished + [reply(9, "Told the owner.", "stop")]), "Tuesday at 14:00.", "the finish holds the answer")
        XCTAssertNil(readyAnswer(finish(5, "Done.", ok: false)))
        let cut: String = "It is\n...[528 chars omitted]...\nnine."
        XCTAssertNil(readyAnswer(finish(5, cut, ok: true) + [reply(9, "Told the owner.", "stop")]), "stored cut: the end brings it whole")
        XCTAssertNil(readyAnswer([]))
    }

    func testAFinishTheCheckSentBackGivesWayToTheAnswerOfTheEnd() {
        let back: [EventRecord] = finish(5, "Two slots are free.", ok: true) + [event(8, "tool_call", ["call_id": .string("c8"), "tool": .string("browser_open"), "args": .object([:])])]
        XCTAssertEqual(answers(status: "running", back), ["f:8 Two slots are free."])
        let again: [EventRecord] = back + finish(10, "Tuesday at 14:00 is booked.", ok: true)
        XCTAssertEqual(answers(status: "running", again), ["f:8 Two slots are free.", "r:run_a Tuesday at 14:00 is booked."])
        let end: EventRecord = event(14, "run_finished", ["status": .string("done"), "result": .string("Tuesday at 14:00 is booked.\n\n---\nGoal check: achieved.")])
        XCTAssertEqual(answers(status: "done", again + [end]), ["r:run_a Tuesday at 14:00 is booked. · ended"])
    }

    func testAFinishThatIsRefusedCutOrSaidBeforeAddsNoRow() {
        XCTAssertEqual(answers(status: "running", finish(5, "Done.", ok: false)), [])
        // A text of 4,500 characters as the daemon stores it (`truncate_middle` at 4,000): 3,999 with its mark.
        let cut: String = String(repeating: "a", count: 2648) + "\n...[528 chars omitted]...\n" + String(repeating: "b", count: 1324)
        XCTAssertEqual(answers(status: "running", finish(5, cut, ok: true)), [], "stored cut: the end brings it whole")
        XCTAssertEqual(answers(status: "running", [step(3, "Tuesday at 14:00.", [])] + finish(5, "Tuesday at 14:00.", ok: true)), ["a:3 Tuesday at 14:00."])
    }

    /// Item 4312: of 219 finished runs 50 had words of Dot's right before the finish, and 23 of those were the same answer
    /// in other words, which the end alone tells: the two never stand together meanwhile.
    func testAFinishRightAfterDotsWordsWaitsForTheEnd() {
        let said: [EventRecord] = [step(3, "The two slots are Tuesday and Thursday.", [])]
        let ready: [EventRecord] = said + finish(5, "Salı ve perşembe boş.", ok: true)
        XCTAssertEqual(answers(status: "running", ready), ["a:3 The two slots are Tuesday and Thursday."])
        let end: EventRecord = event(8, "run_finished", ["status": .string("done"), "result": .string("Salı ve perşembe boş."), "restated": .array([.int(3)])])
        XCTAssertEqual(answers(status: "done", ready + [end]), ["r:run_a Salı ve perşembe boş. · ended"])
        // A finish that was refused is no step of its own, nor is a notice that the model changed.
        let refused: [EventRecord] = said + finish(5, "Salı ve perşembe boş.", ok: false)
            + [event(7, "model_switched", ["from": .string("a"), "to": .string("b")])] + finish(8, "Salı ve perşembe boş.", ok: true)
        XCTAssertEqual(answers(status: "running", refused), ["a:3 The two slots are Tuesday and Thursday."])
        // A step after the words: the answer is new, and is read at once.
        let worked: [EventRecord] = said + [event(4, "tool_call", ["call_id": .string("c4"), "tool": .string("calendar_events"), "args": .object([:])])]
        XCTAssertEqual(
            answers(status: "running", worked + finish(5, "Tuesday at 14:00.", ok: true)),
            ["a:3 The two slots are Tuesday and Thursday.", "r:run_a Tuesday at 14:00."])
    }

    func testShownPageStaysBetweenItsMessagesInEveryMode() throws {
        let id: String = "page_0123456789ABCDEFGHIJKLMN"
        let shown: EventRecord = event(11, "page_shown", ["page_id": .string(id), "title": .string("Sales")])
        let page: ShownPage = try XCTUnwrap(ShownPage(event: shown))
        let host: DaemonHost = try parseDaemonHost("mac.tailnet.ts.net", buildHost: nil).get()
        XCTAssertEqual(page.url(on: host).absoluteString, "https://mac.tailnet.ts.net/pages/\(id)")
        let malformed: EventRecord = event(12, "page_shown", ["page_id": .string("../api/status"), "title": .string("Invalid")])
        let missingTitle: EventRecord = event(13, "page_shown", ["page_id": .string(id)])
        let projection: ChatProjection = chat(status: "done", [
            step(10, "Here is the chart.", []), shown, malformed, missingTitle,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Sales are up.")]),
        ], pageEvents: [shown])
        let expected: TranscriptItem = .page(id: "page:11", page: page)
        let words: [TranscriptItem] = conversation(of: projection, pending: [], streaming: true, context: .none)
        XCTAssertEqual(words.map(\.id), ["u:run_a", "a:10", expected.id, "r:run_a"])
        XCTAssertEqual(words[2], expected)
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: projection, pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertEqual(items.filter { if case .page = $0 { true } else { false } }, [expected], "\(mode)")
        }
    }

    /// A `show_cards` chart stays where it was shown, in every mode and from the view's shown events after a cold open;
    /// a table, a choice and a malformed chart are not drawn.
    func testAChartCardStaysBetweenItsMessagesAndAMalformedOneIsLeftOut() throws {
        let sales: JSONValue = .object([
            "kind": .string("chart"), "title": .string("Sales"), "chart_type": .string("bar"),
            "x": .array([.string("Jan"), .string("Feb")]),
            "series": .array([.object(["name": .string("2026"), "values": .array([.int(3), .double(4.5)])])]),
            "unit": .string("k€"),
        ])
        let uneven: JSONValue = .object([
            "kind": .string("chart"), "title": .string("Uneven"), "chart_type": .string("line"), "x": .array([.string("Jan")]),
            "series": .array([.object(["name": .string("a"), "values": .array([.int(1), .int(2)])])]),
        ])
        let wordyScatter: JSONValue = .object([
            "kind": .string("chart"), "title": .string("Scatter"), "chart_type": .string("scatter"), "x": .array([.string("Jan")]),
            "series": .array([.object(["name": .string("a"), "values": .array([.int(1)])])]),
        ])
        let table: JSONValue = .object(["kind": .string("table"), "title": .string("Rows")])
        let shown: EventRecord = event(11, "cards_shown", ["version": .int(1), "cards": .array([table, uneven, sales, wordyScatter])])
        let charts: [ShownChart] = ShownChart.charts(of: shown)
        XCTAssertEqual(charts.map(\.title), ["Sales"])
        let chart: ShownChart = try XCTUnwrap(charts.first)
        XCTAssertEqual(chart.kind, .bar)
        XCTAssertEqual(chart.x, [.label("Jan"), .label("Feb")])
        XCTAssertEqual(chart.series, [ShownChart.Series(name: "2026", values: [3, 4.5])])
        XCTAssertEqual(chart.unit, "k€")
        let expected: TranscriptItem = .chart(id: "chart:11:0", chart: chart)
        let live: ChatProjection = chat(status: "done", [
            step(10, "Here is the chart.", []), shown,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Sales are up.")]),
        ], pageEvents: nil)
        XCTAssertEqual(conversation(of: live, pending: [], streaming: true, context: .none).map(\.id), ["u:run_a", "a:10", expected.id, "r:run_a"])
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: live, pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertEqual(items.filter { if case .chart = $0 { true } else { false } }, [expected], "\(mode)")
        }
        let cold: ChatProjection = chat(status: "done", [], pageEvents: [shown])
        XCTAssertEqual(conversation(of: cold, pending: [], streaming: true, context: .none).map(\.id), ["u:run_a", expected.id, "r:run_a"])
    }

    /// Hosts a run's `scope_add` added (item 2215) stand as one line where they were added, in the conversation and in
    /// every way of showing the work; an event without a program or a host is left out.
    func testAScopeAddedLineStaysInItsPlaceAndAnEmptyOneIsLeftOut() {
        let added: EventRecord = event(
            11, "scope_added", ["program": .string("HackerOne · Acme"), "hosts": .array([.string("acme.com"), .string("api.acme-pay.io")]), "created": .bool(true)])
        let empty: EventRecord = event(12, "scope_added", ["program": .string("HackerOne · Acme"), "hosts": .array([])])
        let expected: TranscriptItem = .scopeAdded(id: "scope:11", scope: AddedScope(program: "HackerOne · Acme", hosts: ["acme.com", "api.acme-pay.io"]))
        let live: ChatProjection = chat(status: "done", [
            step(10, "Registered the scope.", []), added, empty,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Testing now.")]),
        ], pageEvents: nil)
        XCTAssertEqual(conversation(of: live, pending: [], streaming: true, context: .none).map(\.id), ["u:run_a", "a:10", expected.id, "r:run_a"])
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: live, pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertEqual(items.filter { if case .scopeAdded = $0 { true } else { false } }, [expected], "\(mode)")
        }
    }

    /// A run whose model could not answer says so where Dot switched (item 2317), in the conversation and in every way of
    /// showing the work: the model chosen, the one now used and why. Before, the phone said nothing, and the chat named
    /// the model chosen while another did the work (the owner's shot of 2026-12-01).
    func testAModelSwitchStandsWhereDotSwitched() {
        let switched: EventRecord = event(
            11, "model_switched",
            ["from": .string("openai:gpt-6.2-sol"), "to": .string("anthropic:claude-sonnet-5-5"), "reason": .string("quota exhausted"), "step": .int(1)])
        let expected: TranscriptItem = .modelSwitched(
            id: "ms:11", from: "openai:gpt-6.2-sol", to: "anthropic:claude-sonnet-5-5", reason: "quota exhausted")
        let live: ChatProjection = chat(status: "done", [
            step(10, "Looking.", []), switched,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Done.")]),
        ], pageEvents: nil)
        XCTAssertEqual(conversation(of: live, pending: [], streaming: true, context: .none).map(\.id), ["u:run_a", "a:10", expected.id, "r:run_a"])
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: live, pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertEqual(items.filter { if case .modelSwitched = $0 { true } else { false } }, [expected], "\(mode)")
        }
    }

    /// Item 3762: a summary of the older messages that may have lost some of them says so where it was made; a clean one
    /// says nothing.
    func testOnlyAFlawedSummaryOfTheOlderMessagesIsTold() {
        let live: ChatProjection = chat(status: "done", [
            event(10, "compacted", ["method": .string("mechanical"), "check": .null]),
            event(11, "compacted", ["method": .string("model"), "check": .object(["ok": .bool(false)])]),
            event(12, "compacted", ["method": .string("model"), "check": .object(["ok": .bool(true)])]),
            event(14, "run_finished", ["status": .string("done"), "result": .string("Done.")]),
        ], pageEvents: nil)
        let expected: [TranscriptItem] = [.condensed(id: "cp:10", flaw: .unwritten), .condensed(id: "cp:11", flaw: .unsure)]
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: live, pending: [], mode: mode, streaming: true, context: .none)
            XCTAssertEqual(items.filter { if case .condensed = $0 { true } else { false } }, expected, "\(mode)")
        }
    }

    /// A helper's report (item 2329) is its own folded row with the report the helper wrote, not the note's words to the
    /// model around it; a note without the marks is kept whole.
    func testAHelpersReportIsItsOwnRowWithTheReportAlone() {
        let note: String = """
            [system note] A helper that kept working in the background ended.
            <delegate_content nonce="15a9" run="run_h">
            Most directories now show Gistsmith live.
            </delegate_content nonce="15a9">
            """
        XCTAssertEqual(helperReportWords(note), "Most directories now show Gistsmith live.")
        XCTAssertEqual(helperReportWords("  A plain note.  "), "A plain note.")
        // Read by the run at work, the report folds as well.
        let read: EventRecord = event(
            11, "steer", ["text": .string(note), "of_dot": .bool(true), "source": .string("helper_report"), "helper_run_id": .string("run_h")])
        let live: ChatProjection = chat(status: "done", [
            step(10, "Looking.", []), read,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Done.")]),
        ], pageEvents: nil)
        let items: [TranscriptItem] = conversation(of: live, pending: [], streaming: true, context: .none)
        XCTAssertTrue(
            items.contains(.helperReport(id: "n:11", report: HelperReport(note: "Most directories now show Gistsmith live."))), "\(items.map(\.id))")
    }

    /// The owner's shot of 2026-12-08 (item 2899, the group chat "X Growth Team"): a late reply of a bot, written before the
    /// report was a field, opened to "[system note] The agent X Radar kept working in the background …" and the fence. The
    /// row's report is the words alone, whatever the note adds around them.
    func testALateRepliesRowNeverShowsTheNotesWordsToTheModel() {
        let note: String = """
            [system note] The agent X Radar kept working in the background and its reply came late. Its report reached you as this note, not as the result of a call, so no plan step was marked by it.
            X Radar (run run_mx9a1_5bd3) ended as done after 12 steps.
            <agent_reply nonce="3fb1f238564eb38e" run="run_mx9a1_5bd3">
            @Dot: three accounts moved this week.

            - @a gained 4k
            </agent_reply nonce="3fb1f238564eb38e">
            Still working in this chat: Writer. Do not write your final message to the owner yet.
            """
        let words: String = "@Dot: three accounts moved this week.\n\n- @a gained 4k"
        XCTAssertEqual(helperReportWords(note), words)
        // Unfenced (the helper read no page), with the plan step's line and the lead's line after the report.
        let unfenced: String = """
            [system note] The agent Scout kept working in the background and its reply came late. Its report reached you as this note, not as the result of a call, so no plan step was marked by it.
            Scout (run run_s1) ended as done after 3 steps.
            Found 12 leads.
            No other agent works in this chat now: put the answers together and end with your one message to the owner.
            It was started for plan step 2, which stays as it is: read the report, check it, and mark the step yourself if it holds.
            """
        XCTAssertEqual(helperReportWords(unfenced), "Found 12 leads.")
        let cut: String = "[system note] A helper that kept working in the background did not fail.\nDelegated run run_h on m ended as cancelled after 2 steps.\nStopped: the daemon shut down."
        XCTAssertEqual(helperReportWords(cut), "Stopped: the daemon shut down.")
        XCTAssertEqual(helperReportWords("[system note] Only a line."), "")
        for text in [helperReportWords(note), helperReportWords(unfenced), helperReportWords(cut)] {
            XCTAssertFalse(text.contains("[system note]") || text.contains("nonce") || text.contains("run_") || text.contains("agent_reply"), text)
        }
        // A steer written before the fields draws the words alone, with no author.
        let before: EventRecord = event(
            11, "steer", ["text": .string(note), "of_dot": .bool(true), "reaction": .string("note"), "source": .string("helper_report"), "helper_run_id": .string("run_mx9a1_5bd3")])
        // One that carries the fields draws them, and the note's words are not looked at.
        let fields: EventRecord = event(
            12, "steer",
            [
                "text": .string(note), "of_dot": .bool(true), "reaction": .string("note"), "source": .string("helper_report"),
                "helper_run_id": .string("run_mx9a1_5bd3"), "report": .string("Fields win."), "agent_id": .string("agt_radar"), "agent_name": .string("X Radar"),
            ])
        let live: ChatProjection = chat(status: "done", [
            step(10, "Looking.", []), before, fields,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Done.")]),
        ], pageEvents: nil)
        let items: [TranscriptItem] = conversation(of: live, pending: [], streaming: true, context: .none)
        XCTAssertTrue(items.contains(.helperReport(id: "n:11", report: HelperReport(report: words, agentId: nil, agentName: nil))), "\(items.map(\.id))")
        XCTAssertTrue(
            items.contains(.helperReport(id: "n:12", report: HelperReport(report: "Fields win.", agentId: "agt_radar", agentName: "X Radar"))),
            "\(items.map(\.id))")
    }

    /// Item 4342: another agent's words in a group chat stood in the chat with the note's words to the model around them.
    func testAnAgentsNoteToAnotherIsItsWordsAndItsName() {
        let fence: String = "<peer_message nonce=\"b7c6\" from=\"X Radar\">\n**8 aday** hazır.\n</peer_message nonce=\"b7c6\">\n"
        let ended: String = "[group chat] X Radar finished its part and said this in the group. It is an agent's answer.\n" + fence + "Use it where your part needs it; do not reply to it."
        XCTAssertEqual(PeerNote(note: ended), PeerNote(sender: "X Radar", words: "**8 aday** hazır.", finished: true))
        let wrote: String = "[group chat] X Radar, an agent of the team, wrote to you in the group while you work.\n" + fence + "Go on with your part."
        XCTAssertEqual(PeerNote(note: wrote)?.finished, false)
        XCTAssertEqual(PeerNote(note: String(ended.prefix(150)))?.sender, "X Radar", "stored cut: the words go to the text's end")
        XCTAssertNil(PeerNote(note: "[system note] The owner reacted."))
        let read: EventRecord = event(11, "steer", ["text": .string(ended), "of_dot": .bool(true), "of_peer": .bool(true), "vouches": .bool(false), "reaction": .string("quiet")])
        let live: ChatProjection = chat(status: "running", [step(10, "Looking.", []), read], pageEvents: nil)
        let items: [TranscriptItem] = conversation(of: live, pending: [], streaming: true, context: .none)
        XCTAssertTrue(items.contains(.peerNote(id: "n:11", note: PeerNote(sender: "X Radar", words: "**8 aday** hazır.", finished: true))), "\(items.map(\.id))")
    }

    /// A steer's fields are the report: `HelperReport(steer:)` reads them, and only for a helper's report; an empty name is
    /// no name.
    func testAHelperReportsFieldsAreReadFromItsSteer() {
        let data: [String: JSONValue] = [
            "source": .string("helper_report"), "report": .string("Done."), "agent_id": .string("agt_1"), "agent_name": .string("Scout"),
        ]
        XCTAssertEqual(HelperReport(steer: data), HelperReport(report: "Done.", agentId: "agt_1", agentName: "Scout"))
        XCTAssertEqual(
            HelperReport(steer: ["source": .string("helper_report"), "report": .string("Found."), "agent_id": .null, "agent_name": .string("")]),
            HelperReport(report: "Found.", agentId: nil, agentName: nil))
        XCTAssertNil(HelperReport(steer: ["source": .string("work_report"), "report": .string("x")]))
        XCTAssertNil(HelperReport(steer: ["source": .string("helper_report"), "text": .string("[system note] x")]))
    }

    /// A member's late reply in a group chat (item 2912): its steer says `group`, and only a named bot with an id is drawn as
    /// the member's own message; the same reply outside a group, and a plain helper's report, stay a folded line.
    func testAMembersLateReplyInAGroupChatIsItsOwnMessage() {
        let fields: [String: JSONValue] = [
            "source": .string("helper_report"), "report": .string("@Dot: done."), "agent_id": .string("agt_radar"), "agent_name": .string("X Radar"),
        ]
        let member: HelperReport? = HelperReport(steer: fields.merging(["group": .bool(true)]) { $1 })
        XCTAssertEqual(member, HelperReport(report: "@Dot: done.", agentId: "agt_radar", agentName: "X Radar", group: true))
        XCTAssertEqual(member?.isMemberMessage, true)
        // Outside a group, written before the field, a plain helper's and an unnamed one's: the folded line.
        XCTAssertEqual(HelperReport(steer: fields)?.isMemberMessage, false)
        XCTAssertEqual(HelperReport(steer: fields.merging(["group": .bool(false)]) { $1 })?.isMemberMessage, false)
        XCTAssertFalse(HelperReport(report: "x", agentId: nil, agentName: nil, group: true).isMemberMessage)
        XCTAssertFalse(HelperReport(report: "x", agentId: "agt_1", agentName: nil, group: true).isMemberMessage)
        XCTAssertFalse(HelperReport(note: "[system note] x\nDelegated run run_h on m ended as done after 1 steps.\nOk.").isMemberMessage)
        // The transcript carries it on the row, in the place the note stood.
        let read: EventRecord = event(
            11, "steer", fields.merging(["group": .bool(true), "of_dot": .bool(true), "reaction": .string("note"), "text": .string("[system note] x")]) { $1 })
        let live: ChatProjection = chat(status: "done", [
            step(10, "Looking.", []), read,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Done.")]),
        ], pageEvents: nil)
        let items: [TranscriptItem] = conversation(of: live, pending: [], streaming: true, context: .none)
        XCTAssertTrue(
            items.contains(.helperReport(id: "n:11", report: HelperReport(report: "@Dot: done.", agentId: "agt_radar", agentName: "X Radar", group: true))),
            "\(items.map(\.id))")
    }

    /// The answer to a question the run left (item 2332) is drawn once, on the question's line, not again as the owner's
    /// message: its steer names the question.
    func testAnAnswerToAQuestionIsNotDrawnAgainAsTheOwnersMessage() {
        let answered: EventRecord = event(
            11, "steer", ["text": .string("Answer to your question “Submit?”: Yes, send"), "question_id": .string("apr_q")])
        let live: ChatProjection = chat(status: "done", [
            step(10, "Asking.", []), answered,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Sent.")]),
        ], pageEvents: nil)
        let ids: [String] = conversation(of: live, pending: [], streaming: true, context: .none).map(\.id)
        XCTAssertFalse(ids.contains("s:11") || ids.contains("n:11"), "\(ids)")
        // An unwatched run's answer vouches for nothing, and is not drawn either.
        let unwatched: EventRecord = event(
            11, "steer",
            ["text": .string("Answer to your question “Submit?”: Yes, send"), "question_id": .string("apr_q"), "vouches": .bool(false)])
        let quiet: ChatProjection = chat(status: "done", [
            step(10, "Asking.", []), unwatched,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Sent.")]),
        ], pageEvents: nil)
        let quietIds: [String] = conversation(of: quiet, pending: [], streaming: true, context: .none).map(\.id)
        XCTAssertFalse(quietIds.contains("s:11") || quietIds.contains("n:11"), "\(quietIds)")
    }

    /// Item 4423: the files of an answer stand in the chat as the owner's, without the words the question's line has.
    func testTheFilesOfAnAnswerAreDrawnAsTheOwners() throws {
        let photo: JSONValue = .object([
            "id": .string("att_1"), "name": .string("Label.jpg"), "kind": .string("image"), "size": .int(3),
        ])
        let answered: EventRecord = event(
            11, "steer", ["text": .string("Answer to your question “Which port?”: This one"), "question_id": .string("apr_q"), "files": .array([photo])])
        let live: ChatProjection = chat(status: "done", [
            step(10, "Asking.", []), answered,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Plugged.")]),
        ], pageEvents: nil)
        let drawn: TranscriptItem = try XCTUnwrap(conversation(of: live, pending: [], streaming: true, context: .none).first { $0.id == "s:11" })
        guard case .owner(_, let text, _, let files) = drawn else { return XCTFail("\(drawn)") }
        XCTAssertEqual(text, "")
        XCTAssertEqual(files.map(\.name), ["Label.jpg"])
    }

    /// A `show_cards` products card (item 2123) stands where it was shown, after a chart of the same event, live and
    /// from the view's shown events after a cold open; an item with a link that is not https, a bad currency or a
    /// foreign image name is left out or loses the name, and the others are numbered again.
    func testAProductsCardStaysInItsPlaceAndItsBadItemsAreLeftOut() throws {
        func product(_ title: String, url: String, currency: String = "EUR", image: JSONValue = .null) -> JSONValue {
            .object([
                "title": .string(title), "price": .int(2709), "currency": .string(currency), "store": .string("Store"),
                "url": .string(url), "image": image, "store_icon": .null, "note": .string("In stock"),
            ])
        }
        let chart: JSONValue = .object([
            "kind": .string("chart"), "title": .string("Sales"), "chart_type": .string("bar"), "x": .array([.string("Jan")]),
            "series": .array([.object(["name": .string("a"), "values": .array([.int(1)])])]),
        ])
        let products: JSONValue = .object([
            "kind": .string("products"), "title": .string("Mini PCs"),
            "items": .array([
                product("Plain http", url: "http://shop.example/p/1"),
                product("Mac mini", url: "https://shop.example/p/2", image: .string("0123456789abcdef01234567.png")),
                product("Lower case", url: "https://shop.example/p/3", currency: "eur"),
                product("With user", url: "https://me:pw@shop.example/p/4"),
                product("Bosgame", url: "https://shop.example/p/5", image: .string("../secret.png")),
            ]),
        ])
        let shown: EventRecord = event(11, "cards_shown", ["version": .int(1), "cards": .array([chart, products])])
        let card: ShownProducts = try XCTUnwrap(ShownProducts.cards(of: shown).first)
        XCTAssertEqual(card.items.map(\.title), ["Mac mini", "Bosgame"])
        XCTAssertEqual(card.items.map(\.id), [0, 1])
        XCTAssertEqual(card.items.map(\.image), ["0123456789abcdef01234567.png", nil])
        XCTAssertEqual(card.items.first?.url.absoluteString, "https://shop.example/p/2")
        let live: ChatProjection = chat(status: "done", [
            step(10, "Options, best value first:", []), shown,
            event(14, "run_finished", ["status": .string("done"), "result": .string("The first is the best value.")]),
        ], pageEvents: nil)
        XCTAssertEqual(
            conversation(of: live, pending: [], streaming: true, context: .none).map(\.id),
            ["u:run_a", "a:10", "chart:11:0", "products:11:0", "r:run_a"])
        let cold: ChatProjection = chat(status: "done", [], pageEvents: [shown])
        XCTAssertEqual(
            conversation(of: cold, pending: [], streaming: true, context: .none).map(\.id), ["u:run_a", "chart:11:0", "products:11:0", "r:run_a"])
    }

    /// An action card (`show_cards`, kind `action`, item 2942) stands where it was shown, in the conversation and after a cold
    /// reopen, one item to a card, in the event's order and numbered among the action cards of its event; a card with an action the daemon does not
    /// know, no target or a setting it does not list is left out, and so is every other kind.
    func testAnActionCardStandsWhereItWasShownAndABadOneIsLeftOut() throws {
        func card(_ action: String, _ target: String?) -> JSONValue {
            var fields: [String: JSONValue] = ["kind": .string("action"), "action": .string(action)]
            if let target { fields["target"] = .string(target) }
            return .object(fields)
        }
        let chart: JSONValue = .object([
            "kind": .string("chart"), "title": .string("Sales"), "chart_type": .string("bar"), "x": .array([.string("Jan")]),
            "series": .array([.object(["name": .string("a"), "values": .array([.int(1)])])]),
        ])
        let cards: [JSONValue] = [
            card("connect_connector", "github"), card("open_url", "github"), card("choose_scope", nil), card("open_setting", "vault"), chart,
            card("choose_scope", "github"), card("open_setting", "schedules"), card("turn_on", "github"), card("turn_on", "exa_free"),
        ]
        let shown: EventRecord = event(11, "cards_shown", ["version": .int(1), "cards": .array(cards)])
        XCTAssertEqual(
            ShownAction.cards(of: shown),
            [
                ShownAction(kind: .connectConnector, target: "github"), ShownAction(kind: .chooseScope, target: "github"),
                ShownAction(kind: .openSetting, target: "schedules"), ShownAction(kind: .turnOn, target: ShownAction.freeSearch),
            ])
        let live: ChatProjection = chat(status: "done", [
            step(10, "Connect GitHub first, then choose the repositories.", []), shown,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Waiting for GitHub.")]),
        ], pageEvents: nil)
        XCTAssertEqual(
            conversation(of: live, pending: [], streaming: true, context: .none).map(\.id),
            ["u:run_a", "a:10", "action:11:0", "chart:11:0", "action:11:1", "action:11:2", "action:11:3", "r:run_a"])
        let cold: ChatProjection = chat(status: "done", [], pageEvents: [shown])
        XCTAssertEqual(
            conversation(of: cold, pending: [], streaming: true, context: .none).map(\.id),
            ["u:run_a", "action:11:0", "chart:11:0", "action:11:1", "action:11:2", "action:11:3", "r:run_a"])
    }

    /// Social posts (`show_cards`, kind `post`, item 2188) next to each other stand as one row where they were shown,
    /// a chart between two posts splitting them in two rows; a malformed post is left out of its row without splitting
    /// it, a link off the platform's own site or on a draft is dropped, and an earlier Dot's `post_draft` is the owner's
    /// draft.
    func testPostsNextToEachOtherAreOneRowAndABadPostIsLeftOut() throws {
        let chart: JSONValue = .object([
            "kind": .string("chart"), "title": .string("Sales"), "chart_type": .string("bar"), "x": .array([.string("Jan")]),
            "series": .array([.object(["name": .string("a"), "values": .array([.int(1)])])]),
        ])
        let posted: JSONValue = .object([
            "kind": .string("post"), "platform": .string("x"), "state": .string("posted"), "text": .string("Shipped.\n\nTry it."),
            "author": .object(["name": .null, "handle": .string("owner_x"), "verified": .bool(false), "avatar": .string("0123456789abcdef01234567.png")]),
            "url": .string("https://x.com/owner_x/status/1"), "in_reply_to": .null, "note": .null, "media": .array([]),
        ])
        let reply: JSONValue = .object([
            "kind": .string("post"), "platform": .string("x"), "state": .string("draft"), "text": .string("@diego agreed."),
            "author": .null, "url": .string("https://x.com/owner_x/status/2"),
            "in_reply_to": .object([
                "author": .object(["name": .string("Diego"), "handle": .string("diego"), "verified": .bool(true), "avatar": .string("../a.png")]),
                "text": .string("A written decision beats raw notes."), "url": .null,
            ]),
            "note": .string("Softer"), "media": .array([]),
        ])
        let offSite: JSONValue = .object([
            "kind": .string("post"), "platform": .string("linkedin"), "state": .string("posted"), "text": .string("Hi"),
            "url": .string("https://x.com/owner_x/status/3"),
        ])
        let unknown: JSONValue = .object(["kind": .string("post"), "platform": .string("pinterest"), "state": .string("draft"), "text": .string("Hi")])
        let earlier: JSONValue = .object([
            "kind": .string("post_draft"), "platform": .string("X"), "account": .string("@owner_x"), "text": .string("Old draft"), "media": .array([]),
        ])
        let shown: EventRecord = event(11, "cards_shown", ["version": .int(1), "cards": .array([posted, unknown, reply, chart, offSite, earlier])])
        let rows: [ShownPosts] = ShownPosts.rows(of: shown)
        XCTAssertEqual(rows.map { $0.posts.map(\.text) }, [["Shipped.\n\nTry it.", "@diego agreed."], ["Hi", "Old draft"]])
        let first: ShownPosts.Post = rows[0].posts[0]
        XCTAssertEqual(first.url?.absoluteString, "https://x.com/owner_x/status/1")
        XCTAssertEqual(first.author.avatar, "0123456789abcdef01234567.png")
        XCTAssertEqual(first.author.handleText, "@owner_x")
        let answer: ShownPosts.Post = rows[0].posts[1]
        // A post is named by its index among the event's cards, not its place in the row.
        XCTAssertEqual(answer.id, 2)
        XCTAssertNil(answer.url)
        XCTAssertEqual(answer.author.handleText, "")
        XCTAssertEqual(answer.inReplyTo?.author.name, "Diego")
        XCTAssertEqual(answer.inReplyTo?.author.verified, true)
        XCTAssertNil(answer.inReplyTo?.author.avatar)
        XCTAssertEqual(answer.note, "Softer")
        XCTAssertNil(rows[1].posts[0].url)
        XCTAssertEqual(rows[1].posts[1].platform, "x")
        XCTAssertEqual(rows[1].posts[1].state, .draft)
        XCTAssertEqual(rows[1].posts[1].author.handle, "owner_x")
        let live: ChatProjection = chat(status: "done", [
            step(10, "Two posts:", []), shown,
            event(14, "run_finished", ["status": .string("done"), "result": .string("Pick one.")]),
        ], pageEvents: nil)
        XCTAssertEqual(
            conversation(of: live, pending: [], streaming: true, context: .none).map(\.id),
            ["u:run_a", "a:10", "posts:11:0", "chart:11:0", "posts:11:1", "r:run_a"])
        XCTAssertNil(postLink("https://x.com.evil.example/a/status/1", platform: "x"))
        XCTAssertNil(postLink("http://x.com/a/status/1", platform: "x"))
        XCTAssertNotNil(postLink("https://www.linkedin.com/feed/update/1", platform: "linkedin"))
    }

    /// The price and the quote a question about a product carries read as the web writes them (`products.js`): the
    /// link's host, never its whole address.
    func testAProductQuoteHasItsTitlePriceStoreNoteAndPage() throws {
        let item: ShownProducts.Item = ShownProducts.Item(
            id: 0, title: "GMKtec  EVO-X3\n128 GB", price: 3599.99, currency: "EUR", store: "GMKtec EU",
            url: try XCTUnwrap(productLink("https://shop.example/evo-x3")), image: nil, storeIcon: nil, note: "-20%")
        let english: Locale = Locale(identifier: "en_GB")
        XCTAssertEqual(productPrice(2709, currency: "EUR", locale: english), "€2,709")
        XCTAssertEqual(productPrice(3599.99, currency: "EUR", locale: english), "€3,599.99")
        XCTAssertEqual(productPrice(2709, currency: "EUR", locale: Locale(identifier: "tr_TR")), "€2.709")
        XCTAssertEqual(
            productQuestion(item, words: " Is it quiet? ", locale: english),
            "> GMKtec EVO-X3 128 GB\n> €3,599.99 · GMKtec EU · -20% · shop.example\n\nIs it quiet?")
        XCTAssertEqual(productQuoteShown(item, locale: english), "GMKtec EVO-X3 128 GB\n€3,599.99 · GMKtec EU · -20% · shop.example")
        XCTAssertNil(productLink("https://shop.example/a b"))
        XCTAssertNil(productLink("javascript:alert(1)"))
        XCTAssertNil(productLink("https:///p"))
    }

    func testACachedViewWithSparsePagesKeepsTheAnswerWithoutMovingTheRunCursor() throws {
        let shown: EventRecord = event(10, "page_shown", ["page_id": .string("page_0123456789ABCDEFGHIJKLMN"), "title": .string("Sales")])
        let cold: ChatProjection = chat(status: "done", [], pageEvents: [shown])
        let data: Data = try JSONEncoder().encode(cold)
        let projection: ChatProjection = ChatReducer.restored(try JSONDecoder().decode(ChatProjection.self, from: data))
        XCTAssertTrue(projection.cursors.isEmpty)
        let items: [TranscriptItem] = conversation(of: projection, pending: [], streaming: true, context: .none)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "page:10", "r:run_a"])
        XCTAssertEqual(items.last, .answer(id: "r:run_a", text: "Stored result.", writing: false, endedAt: 1))
    }

    /// Dot's first words (item 2018): the words said at once, then the fast model's line in their place, one row right
    /// under the owner's words, in the conversation and in every tool mode, while the run has said nothing of its own.
    func testTheFirstWordsAreOneRowFirstInEveryModeAndTheLineTakesThePlaceOfTheWordsSaidAtOnce() {
        let said: [EventRecord] = [event(2, "first_words", ["text": .string(""), "model": .null])]
        let quiet: [EventRecord] = call(11, "browser_open", ["url": .string("https://gistsmith.com")]) + [result(13, 11)]
        let atOnce: [TranscriptItem] = conversation(of: chat(status: "running", said + quiet, pageEvents: nil), pending: [], streaming: true, context: .none)
        XCTAssertEqual(atOnce.map(\.id), ["u:run_a", "fw:run_a"])
        guard case .firstWords(_, let empty) = atOnce[1] else { return XCTFail("the words said at once are a row") }
        XCTAssertEqual(empty, "", "the app says them in its language")
        let lined: [EventRecord] = said + [event(3, "first_words", ["text": .string(" Looking at the site first. "), "model": .string("fast")])] + quiet
        for mode in ToolCallMode.allCases {
            let items: [TranscriptItem] = transcript(of: chat(status: "running", lined, pageEvents: nil), pending: [], mode: mode, streaming: true, context: .none)
            let rows: [String] = items.compactMap { if case .firstWords(_, let text) = $0 { text } else { nil } }
            XCTAssertEqual(rows, ["Looking at the site first."], "\(mode)")
            XCTAssertEqual(items[1].id, "fw:run_a", "\(mode): right under the owner's words")
        }
    }

    /// Item 2573, the owner's chat of 2026-12-03 (`thr_mx7y647j_8efa57`, on Claude Code): "Önce bugüne kadarki konuşmamıza
    /// bakıyorum." stood in one bubble and the answer came in a second. The run's own words take the place of the first
    /// words, as they stream and once stored, in every mode and in the conversation: one bubble of Dot's for the owner's
    /// one message. A run that ended with nothing of its own keeps them.
    func testTheRunsOwnWordsTakeThePlaceOfTheFirstWordsInOneBubble() {
        let lined: [EventRecord] =
            [event(2, "first_words", ["text": .string(""), "model": .null]), event(3, "first_words", ["text": .string("Looking at the chats first."), "model": .string("fast")])]
            + call(11, "chats", ["limit": .int(20)]) + [result(13, 11)]
        func dotSays(_ items: [TranscriptItem]) -> [String] {
            items.compactMap { item in
                switch item {
                case .firstWords(let id, _), .answer(let id, _, _, _): id
                default: nil
                }
            }
        }
        var streaming: ChatProjection = chat(status: "running", lined, pageEvents: nil)
        streaming.writing["run_a"] = "Here is what we did"
        let finished: ChatProjection = chat(
            status: "done", lined + [step(20, "", ["finish"]), event(21, "run_finished", ["status": .string("done"), "result": .string("Here is what we did today.")])],
            pageEvents: nil)
        for mode in ToolCallMode.allCases {
            XCTAssertEqual(dotSays(transcript(of: streaming, pending: [], mode: mode, streaming: true, context: .none)), ["w:run_a"], "\(mode) streaming")
            XCTAssertEqual(dotSays(transcript(of: finished, pending: [], mode: mode, streaming: true, context: .none)), ["r:run_a"], "\(mode) done")
        }
        XCTAssertEqual(dotSays(conversation(of: streaming, pending: [], streaming: true, context: .none)), ["w:run_a"])
        XCTAssertEqual(dotSays(conversation(of: finished, pending: [], streaming: true, context: .none)), ["r:run_a"])
        let failed: ChatProjection = chat(
            status: "failed",
            lined + [event(21, "run_finished", ["status": .string("failed"), "result": .string(""), "error": .object(["message": .string("The model could not be reached.")])])],
            pageEvents: nil)
        XCTAssertEqual(dotSays(conversation(of: failed, pending: [], streaming: true, context: .none)), ["fw:run_a"], "nothing of its own: the first words stay")
    }
}

/// What a call reads aloud of a run at work (item 4345).
final class SpokenRepliesTests: XCTestCase {
    private func event(_ id: Int, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
        EventRecord(id: id, runId: "r", ts: Double(id), kind: kind, data: data)
    }

    func testWordsBeingWrittenAreSaidToTheEndOfASentence() {
        XCTAssertEqual(wholeSentences("Yarın güneş"), "")
        XCTAssertEqual(wholeSentences("Yarın güneşli."), "", "more may come before a space: 13.22")
        XCTAssertEqual(wholeSentences("Yarın güneşli. Akşam ya"), "Yarın güneşli.")
        XCTAssertEqual(wholeSentences("Ayın 3. günü saat 13.22 treni"), "")
        XCTAssertEqual(wholeSentences("**Evet.** Son"), "**Evet.**")
        XCTAssertEqual(wholeSentences("İki dosya:\n- bir\n- ik"), "İki dosya:\n- bir")
        XCTAssertEqual(wholeSentences("Şöyle yap.\n```sh\nls -la\n"), "Şöyle yap.", "a block still open")
        XCTAssertEqual(wholeSentences("Fiyatlar:\n| a | b |\n"), "Fiyatlar:")
    }

    func testRepliesAreToldInOrderAndNoneAfterTheFinish() {
        let looking = event(1, "assistant", ["text": .string("Bakıyorum."), "finish": .string("tool_calls")])
        XCTAssertEqual(spokenReplies([looking], written: "Saat 13. Peron"), [SpokenReply(step: 0, markdown: "Bakıyorum.")])
        XCTAssertEqual(
            spokenReplies([looking], written: "Tren hazır. Peron"),
            [SpokenReply(step: 0, markdown: "Bakıyorum."), SpokenReply(step: 1, markdown: "Tren hazır.")])
        let finish: [EventRecord] = [
            event(2, "tool_call", ["call_id": .string("c"), "tool": .string("finish"), "args": .object(["answer": .string("Tren 13:22'de.")])]),
            event(3, "tool_result", ["call_id": .string("c"), "ok": .bool(true)]),
        ]
        XCTAssertEqual(spokenReplies([looking] + finish, written: "Söylediğim gibi. Tren"), [SpokenReply(step: 0, markdown: "Bakıyorum.")])
    }
}
