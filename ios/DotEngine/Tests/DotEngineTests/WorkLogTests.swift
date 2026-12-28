import XCTest

@testable import DotEngine

/// The work log of a chat (wave N2): the four tool modes as the table on `ToolCallMode` says, the fold of a finished
/// run, the asks left in place with who answered, the plan, the helpers and how a run ended.
final class WorkLogTests: XCTestCase {
    private func event(_ id: Int, _ kind: String, _ data: [String: JSONValue], run: String = "run_a") -> EventRecord {
        EventRecord(id: id, runId: run, ts: Double(id), kind: kind, data: data)
    }

    private func run(_ id: String, status: String, at: Double = 1, source: String = "ui") -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal of \(id)", mode: "task", model: "m", status: status, createdAt: at, finishedAt: nil,
            result: "", parentRunId: nil, source: source, effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    /// A chat holding `runs` and their `events`, with `helpers`.
    private func chat(_ runs: [RunRecord], _ events: [EventRecord], helpers: [HelperView] = []) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: runs, older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: helpers, background: [],
            reactions: [], drafts: [])
        for event in events {
            chat.runs[event.runId] = (chat.runs[event.runId] ?? RunTimeline()).adding(event) ?? chat.runs[event.runId]
        }
        chat.freshness = .live
        return chat
    }

    private func call(_ id: Int, _ call: String, _ tool: String) -> EventRecord {
        event(id, "tool_call", ["call_id": .string(call), "tool": .string(tool), "args": .object(["path": .string("/tmp/\(call)")])])
    }

    private func result(_ id: Int, _ call: String, ok: Bool) -> EventRecord {
        event(id, "tool_result", ["call_id": .string(call), "ok": .bool(ok), "text": .string("out \(call)")])
    }

    /// A working run with one of each kind of row the table names.
    private var working: ChatProjection {
        chat(
            [run("run_a", status: "running")],
            [
                call(10, "ok", "read_file"), result(11, "ok", ok: true),
                event(12, "assistant", ["text": .string("Looking"), "thinking": .string("Which file first?"), "step": .int(1)]),
                call(13, "bad", "shell"), result(14, "bad", ok: false),
                call(15, "open", "wait_until"),
                event(16, "plan", ["steps": .array([.object(["text": .string("Read"), "status": .string("done")])])]),
                event(17, "approval_requested", ["approval_id": .string("apr_1"), "severity": .string("medium"), "summary": .string("Run rm -rf build")]),
            ])
    }

    func testEveryCellOfTheModeTable() {
        let ids: (ToolCallMode) -> [String] = { transcript(of: self.working, pending: [], mode: $0, streaming: true, context: .none).map(\.id) }
        XCTAssertEqual(ids(.showAll), ["u:run_a", "t:ok", "th:run_a:1", "a:12", "t:bad", "t:open", "plan:run_a", "ask:apr_1"])
        XCTAssertEqual(ids(.hideSuccessful), ["u:run_a", "th:run_a:1", "a:12", "t:bad", "t:open", "plan:run_a", "ask:apr_1"], "running and failed stay")
        XCTAssertEqual(ids(.hideAll), ["u:run_a", "a:12", "plan:run_a", "ask:apr_1"], "the live line replaces the tool rows")
        XCTAssertEqual(ids(.zen), ["u:run_a", "ask:apr_1"], "Zen: the owner's words and the asks; the reply may not be the last, no thinking")
    }

    func testAFinishedRunFoldsItsStepsAndTalliesThemWithItsDuration() {
        let finished: ChatProjection = chat(
            [run("run_a", status: "done")],
            [
                call(10, "r1", "read_file"), result(20, "r1", ok: true),
                call(30, "r2", "Read"), result(40, "r2", ok: true),
                call(50, "c1", "shell"), result(144, "c1", ok: true),
                event(150, "run_finished", ["status": .string("done"), "result": .string("All done")]),
            ])
        let items: [TranscriptItem] = transcript(of: finished, pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "f:t:r1", "r:run_a"])
        guard case .work(let fold) = items[1] else { return XCTFail("the steps fold") }
        XCTAssertEqual(fold.seconds, 134, "from the first call to the last result")
        XCTAssertEqual(fold.tally.counts, [.read: 2, .command: 1])
        XCTAssertFalse(fold.hasFailure)
        XCTAssertEqual(fold.items.map(\.id), ["t:r1", "t:r2", "t:c1"])
    }

    func testAFoldWithAFailureSaysSoAndZenDropsTheFoldButKeepsTheAnswer() {
        let finished: ChatProjection = chat(
            [run("run_a", status: "done")],
            [
                call(10, "c1", "shell"), result(11, "c1", ok: false),
                event(12, "assistant", ["text": .string("Trying again"), "step": .int(2)]),
                event(13, "run_finished", ["status": .string("done"), "result": .string("Fixed")]),
            ])
        let items: [TranscriptItem] = transcript(of: finished, pending: [], mode: .showAll, streaming: true, context: .none)
        guard case .work(let fold) = items[1] else { return XCTFail("the steps fold") }
        XCTAssertTrue(fold.hasFailure)
        XCTAssertTrue(fold.startsOpen, "a failed fold is drawn open beside the steps")
        XCTAssertEqual(fold.items.map(\.id), ["t:c1", "a:12"], "the passing words fold with the steps")
        XCTAssertEqual(transcript(of: finished, pending: [], mode: .zen, streaming: true, context: .none).map(\.id), ["u:run_a", "r:run_a"])
    }

    /// Item 2572: Hide all draws no "Worked for" line under a failed run either; the failure that ended it is its end line.
    func testHideAllDrawsNoFoldForAFailedRunAndShowsTheRunFailure() {
        let finished: ChatProjection = chat(
            [run("run_a", status: "failed")],
            [
                call(10, "c1", "shell"), result(11, "c1", ok: false),
                event(12, "run_finished", ["status": .string("failed"),
                    "error": .object(["message": .string("Command failed.")])]),
            ])
        let items: [TranscriptItem] = transcript(of: finished, pending: [], mode: .hideAll, streaming: true, context: .none)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "e:run_a"], "no fold, no failed row")
        XCTAssertEqual(items.last, .ended(id: "e:run_a", status: "failed", detail: "Command failed."))
    }

    func testTheOwnersSteerSplitsTheFoldAndStaysVisible() {
        let finished: ChatProjection = chat(
            [run("run_a", status: "done")],
            [
                call(10, "c1", "shell"), result(11, "c1", ok: true),
                event(12, "steer", ["text": .string("Also the logs")]),
                call(13, "c2", "grep"), result(14, "c2", ok: true),
                event(15, "run_finished", ["status": .string("done"), "result": .string("Done")]),
            ])
        XCTAssertEqual(
            transcript(of: finished, pending: [], mode: .showAll, streaming: true, context: .none).map(\.id), ["u:run_a", "f:t:c1", "s:12", "f:t:c2", "r:run_a"])
    }

    func testAnAskStaysInPlaceWithWhoAnswered() {
        let asked: [EventRecord] = [
            event(10, "approval_requested", ["approval_id": .string("apr_1"), "severity": .string("medium"), "summary": .string("Send the mail")]),
            event(11, "approval_decided", ["approval_id": .string("apr_1"), "status": .string("approved"), "note": .string("")]),
            event(12, "approval_requested", ["approval_id": .string("apr_2"), "severity": .string("question"), "summary": .string("q"),
                "args": .object(["question": .string("Which day?")])]),
            event(13, "approval_decided", ["approval_id": .string("apr_2"), "status": .string("expired"), "note": .string("")]),
            event(14, "approval_auto", ["approval_id": .string("apr_3"), "severity": .string("low"), "summary": .string("Read a file"),
                "status": .string("approved"), "decided_by": .string("review")]),
            event(15, "approval_auto", ["approval_id": .string("apr_4"), "severity": .string("high"), "summary": .string("Delete the backups"),
                "status": .string("denied"), "decided_by": .string("review")]),
        ]
        let items: [TranscriptItem] = transcript(
            of: chat([run("run_a", status: "running")], asked), pending: [], mode: .zen, streaming: true,
            context: TranscriptContext(answeredHere: ["apr_1"]))
        let anchors: [AskAnchor] = items.compactMap { if case .decision(let anchor) = $0 { anchor } else { nil } }
        XCTAssertEqual(anchors.map(\.status), ["approved", "expired", "denied"], "what the policy allowed with nobody asked is not drawn")
        XCTAssertEqual(anchors.map(\.decider), [.thisPhone, .nobody, .automatic("review")])
        for mode in ToolCallMode.allCases {
            let ids: [String] = transcript(of: chat([run("run_a", status: "running")], asked), pending: [], mode: mode, streaming: true, context: .none).map(\.id)
            XCTAssertFalse(ids.contains("ask:apr_3"), "an allowed ask nobody answered is in no mode (\(mode))")
            XCTAssertTrue(ids.contains("ask:apr_4"), "a refusal stays in every mode (\(mode))")
        }
        XCTAssertEqual(anchors[1].summary, "Which day?", "a question's own words")
        let asking: [TranscriptItem] = transcript(
            of: chat([run("run_a", status: "running")], [call(9, "q1", "ask_user")] + asked), pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertFalse(asking.contains { $0.id == "t:q1" }, "the ask's own tool call is not drawn beside its anchor")
        let elsewhere: [TranscriptItem] = transcript(of: chat([run("run_a", status: "running")], asked), pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertTrue(elsewhere.contains { if case .decision(let anchor) = $0 { anchor.decider == .elsewhere } else { false } })
    }

    /// Item 2457: a question ask_user put while its run worked, with options of which one is picked, carries its
    /// options for the choice card, through its answer; a finish's question, one of several to choose and one kept for
    /// the owner keep their one line.
    func testAQuestionAskedWhileTheRunWorksCarriesItsOptionsForTheChoiceCard() {
        let options: JSONValue = .array([.object(["label": .string("Jobs")]), .object(["label": .string("Gistsmith"), "recommended": .bool(true)])])
        let asked: [EventRecord] = [
            event(10, "question_left", ["approval_id": .string("apr_1"), "severity": .string("question"), "summary": .string("What?"),
                "args": .object(["question": .string("What should I research?"), "options": options, "mid_run": .bool(true)])]),
            event(11, "approval_decided", ["approval_id": .string("apr_1"), "status": .string("approved"), "note": .string("Gistsmith")]),
            event(12, "question_left", ["approval_id": .string("apr_2"), "severity": .string("question"), "summary": .string("Which day?"),
                "args": .object(["question": .string("Which day?"), "options": options])]),
            event(13, "question_left", ["approval_id": .string("apr_3"), "severity": .string("question"), "summary": .string("Which pages?"),
                "args": .object(["question": .string("Which pages?"), "options": options, "mid_run": .bool(true), "multiple": .bool(true)])]),
        ]
        let anchors: [AskAnchor] = transcript(of: chat([run("run_a", status: "running")], asked), pending: [], mode: .zen, streaming: true, context: .none)
            .compactMap { if case .decision(let anchor) = $0 { anchor } else { nil } }
        XCTAssertEqual(anchors.map(\.choices.count), [2, 0, 0])
        XCTAssertEqual(anchors[0].choices.map(\.label), ["Jobs", "Gistsmith"])
        XCTAssertEqual(anchors[0].choices.map(\.recommended), [false, true])
        XCTAssertEqual([anchors[0].status, anchors[0].note], ["approved", "Gistsmith"], "its answer keeps its options")
    }

    /// Item 2689: the approval's `approval_decided` says who decided (the daemon's item 2683), so a question card left
    /// while its run worked carries how it ended: answered in the chat, asked again, closed by the run with its reason, or
    /// expired another way.
    func testAQuestionCardCarriesHowItEnded() {
        let options: JSONValue = .array([.string("Jobs"), .string("Gistsmith")])
        func asked(_ id: Int, _ approval: String) -> EventRecord {
            event(
                id, "question_left",
                [
                    "approval_id": .string(approval), "severity": .string("question"), "summary": .string("What?"),
                    "args": .object(["question": .string("What should I research?"), "options": options, "mid_run": .bool(true)]),
                ])
        }
        let cards: [EventRecord] = [
            asked(10, "apr_chat"),
            event(11, "approval_decided", ["approval_id": .string("apr_chat"), "status": .string("approved"),
                "note": .string("Research agent projects like Dot"), "decided_by": .string("chat")]),
            asked(12, "apr_again"),
            event(13, "approval_decided", ["approval_id": .string("apr_again"), "status": .string("expired"), "note": .string(""),
                "decided_by": .string("replaced")]),
            asked(14, "apr_closed"),
            event(15, "approval_decided", ["approval_id": .string("apr_closed"), "status": .string("expired"),
                "note": .string("It found the plan itself"), "decided_by": .string("agent")]),
            asked(16, "apr_expired"),
            event(17, "approval_decided", ["approval_id": .string("apr_expired"), "status": .string("expired"), "note": .string("")]),
        ]
        let anchors: [AskAnchor] = transcript(of: chat([run("run_a", status: "running")], cards), pending: [], mode: .zen, streaming: true, context: .none)
            .compactMap { if case .decision(let anchor) = $0 { anchor } else { nil } }
        XCTAssertEqual(anchors.map(\.decidedBy), ["chat", "replaced", "agent", nil])
        XCTAssertEqual(anchors.compactMap(\.cardState), [.answered, .replaced, .closed, .expired])
        XCTAssertEqual(anchors[0].note, "Research agent projects like Dot", "the message written in the chat is its note")
        XCTAssertEqual(anchors[2].note, "It found the plan itself", "the run's reason stands on the card")
        XCTAssertEqual(anchors[0].choices.count, 2, "its options stay for the card to fold")
    }

    /// The footer (copy, reaction, time) is on the final answer alone, once the run ended: none on the passing words
    /// while it works, none on the last words before it ended.
    func testOnlyTheFinalAnswerOfAnEndedRunHasItsFooter() {
        let steps: [EventRecord] = [
            event(10, "assistant", ["text": .string("Checking the disk"), "step": .int(1)]), call(11, "c1", "shell"), result(12, "c1", ok: true),
            event(13, "assistant", ["text": .string("All clear"), "step": .int(2)]),
        ]
        let ended: (TranscriptItem) -> Double?? = { if case .answer(_, _, _, let at) = $0 { at } else { nil } }
        let working: [TranscriptItem] = transcript(of: chat([run("run_a", status: "running")], steps), pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(working.compactMap(ended), [nil, nil], "no footer while the run works")
        let done: [TranscriptItem] = transcript(
            of: chat([run("run_a", status: "done")], steps + [event(14, "run_finished", ["status": .string("done"), "result": .string("")])]),
            pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(done.last.flatMap(ended), .some(14), "the final answer has the footer with the time the run ended")
        XCTAssertEqual(done.filter { if case .answer(_, _, _, .some) = $0 { true } else { false } }.count, 1)
    }

    /// Item 2835: a multi-line ask reaches the attention block whole, every non-empty line in order with the markdown taken
    /// off, in the transcript and the conversation, both while the run ends under the reader's eyes (its record still
    /// `running` as the end arrives) and in a chat opened afterwards (the record `done`), as the web passes the full request.
    func testTheWholeAskOfAWaitingRunReachesTheEndLiveAndWhenReopened() {
        let needs: String = "**Press Submit** in the four tabs.\n\n- Answer the `Tampere` question.\n  \nEnter the six-digit code."
        let whole: String = "Press Submit in the four tabs.\nAnswer the Tampere question.\nEnter the six-digit code."
        let finished: EventRecord = event(
            10, "run_finished", ["status": .string("done"), "result": .string("Forms filled."), "needs": .string(needs), "waiting": .bool(true)])
        let failed: EventRecord = event(
            10, "run_finished", ["status": .string("failed"), "result": .string("A code is asked."), "needs": .string(needs)])
        for (status, end) in [("running", finished), ("done", finished), ("failed", failed)] {
            let projection: ChatProjection = chat([run("run_a", status: status)], [end])
            let ends: [[TranscriptItem]] = [
                transcript(of: projection, pending: [], mode: .showAll, streaming: true, context: .none),
                conversation(of: projection, pending: [], streaming: true, context: .none),
            ]
            for items in ends {
                XCTAssertEqual(items.last, .ended(id: "e:run_a", status: waitingEnd, detail: whole), "run \(status)")
            }
        }
        let steps: [EventRecord] = [event(9, "assistant", ["text": .string("Filling the forms"), "step": .int(1)]), finished]
        var live: ChatProjection = chat([run("run_a", status: "running")], Array(steps.dropLast()))
        XCTAssertFalse(
            transcript(of: live, pending: [], mode: .showAll, streaming: true, context: .none).contains { if case .ended = $0 { true } else { false } })
        live.runs["run_a"] = live.runs["run_a"]?.adding(finished) ?? live.runs["run_a"]
        XCTAssertEqual(
            transcript(of: live, pending: [], mode: .showAll, streaming: true, context: .none).last,
            .ended(id: "e:run_a", status: waitingEnd, detail: whole), "the end that arrives after the first draw carries the whole ask")
    }

    /// Item 2070: a run done as far as it can go and waiting on the owner (`waiting`), and a failed run that said what it
    /// needs (item 1061), end "Waiting for you" with what it needs, their answer above; never "The run failed".
    func testARunThatWaitsOnTheOwnerEndsWaitingWithWhatItNeeds() {
        let waiting: ChatProjection = chat(
            [run("run_a", status: "done")],
            [event(10, "run_finished", ["status": .string("done"), "result": .string("Four forms are filled."),
                "needs": .string("Press Submit in the four tabs.\nAnswer the Tampere question."), "waiting": .bool(true)])])
        let ended: [TranscriptItem] = transcript(of: waiting, pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(
            ended.last, .ended(id: "e:run_a", status: waitingEnd, detail: "Press Submit in the four tabs.\nAnswer the Tampere question."),
            "the whole ask stands, not its first line (item 2835)")
        XCTAssertTrue(ended.contains { if case .answer(_, "Four forms are filled.", _, _) = $0 { true } else { false } })
        let said: ChatProjection = chat(
            [run("run_a", status: "failed")],
            [event(10, "run_finished", ["status": .string("failed"), "result": .string("The bank asks for a code."),
                "needs": .string("The six-digit code.")])])
        let failedWaiting: [TranscriptItem] = transcript(of: said, pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(failedWaiting.last, .ended(id: "e:run_a", status: waitingEnd, detail: "The six-digit code."))
        XCTAssertTrue(failedWaiting.contains { if case .answer(_, "The bank asks for a code.", _, _) = $0 { true } else { false } })
        let helper: RunRecord = RunRecord(
            id: "run_a", threadId: "thr_1", goal: "goal of run_a", mode: "task", model: "m", status: "failed", createdAt: 1, finishedAt: nil,
            result: "", parentRunId: "run_p", source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        let helped: ChatProjection = chat(
            [helper],
            [event(10, "run_finished", ["status": .string("failed"), "result": .string("No code."), "needs": .string("The code.")])])
        XCTAssertEqual(
            transcript(of: helped, pending: [], mode: .showAll, streaming: true, context: .none).last,
            .ended(id: "e:run_a", status: "failed", detail: "No code."), "a helper's needs are the run's that asked it")
        let done: ChatProjection = chat(
            [run("run_a", status: "done")],
            [event(10, "run_finished", ["status": .string("done"), "result": .string("Done."), "needs": .string("")])])
        XCTAssertFalse(
            transcript(of: done, pending: [], mode: .showAll, streaming: true, context: .none).contains { if case .ended = $0 { true } else { false } })
    }

    func testEndRowsDistinguishOwnerWaitFailureAndStopBeforeAndAfterTheViewRefresh() {
        let cases: [(String, String, String)] = [
            ("failed", "Choose a date.", waitingEnd),
            ("failed", "", "failed"),
            ("cancelled", "Choose a date.", "cancelled"),
        ]
        for (terminal, needs, expected) in cases {
            let finished = event(10, "run_finished", ["status": .string(terminal), "result": .string("The report."),
                                                     "needs": .string(needs)])
            for snapshot in ["running", terminal] {
                let projection = chat([run("run_a", status: snapshot)], [finished])
                for items in [
                    transcript(of: projection, pending: [], mode: .showAll, streaming: true, context: .none),
                    conversation(of: projection, pending: [], streaming: true, context: .none),
                ] {
                    let endStatuses: [String] = items.compactMap { item in
                        if case .ended("e:run_a", let status, _) = item { return status }
                        return nil
                    }
                    XCTAssertEqual(endStatuses, [expected], "snapshot \(snapshot), terminal \(terminal), needs \(needs)")
                }
            }
        }
    }

    func testAUsageLimitIsItsOwnCardAndAFailureSaysItsCauseInOneLine() {
        let limited: ChatProjection = chat(
            [run("run_a", status: "failed")],
            [event(10, "run_finished", ["status": .string("failed"), "result": .string(""),
                "error": .object(["kind": .string("plan_limit"), "message": .string("limit"), "context": .object(["resets_at": .double(1_800_000_000)])])])])
        XCTAssertEqual(transcript(of: limited, pending: [], mode: .showAll, streaming: true, context: .none).last, .limit(id: "e:run_a", resetsAt: 1_800_000_000))
        let failed: ChatProjection = chat(
            [run("run_a", status: "failed")],
            [event(10, "run_finished", ["status": .string("failed"), "result": .string(""),
                "error": .object(["kind": .string("model"), "message": .string("The model answered 500\ntrace…")])])])
        XCTAssertEqual(
            transcript(of: failed, pending: [], mode: .zen, streaming: true, context: .none).last, .ended(id: "e:run_a", status: "failed", detail: "The model answered 500"))
        let worded: ChatProjection = chat(
            [run("run_a", status: "failed")],
            [event(10, "run_finished", ["status": .string("failed"), "result": .string("Internal error: boom")])])
        XCTAssertEqual(
            transcript(of: worded, pending: [], mode: .showAll, streaming: true, context: .none).map(\.id), ["u:run_a", "e:run_a"], "the error's words stand once, in the card")
    }

    /// The goal check's own trouble is no card (item 2981): a run stored failed with a malformed verdict, a refusal of the
    /// provider or a check that could not run ends as a plain finished answer, as a done run does: its words, no end
    /// line and none of what the check wrote under its mark. A check that found the evidence not enough still ends a line.
    func testARunTheGoalChecksOwnTroubleEndedIsAPlainFinishedAnswer() {
        let note: String = "the reviewer returned malformed output (achieved must name in evidence the ids of the steps)"
        func items(_ reason: String) -> [TranscriptItem] {
            let ended: ChatProjection = chat(
                [run("run_a", status: "failed")],
                [event(10, "run_finished", ["status": .string("failed"), "result": .string("Booked the car." + goalCheckMark + note),
                    "end_reason": .string(reason)])])
            return transcript(of: ended, pending: [], mode: .showAll, streaming: true, context: .none)
        }
        for reason in ["malformed_verdict", "provider_refusal", "unavailable", "goal_check_unavailable"] {
            let shown: [TranscriptItem] = items(reason)
            XCTAssertEqual(shown.map(\.id), ["u:run_a", "r:run_a"], reason)
            XCTAssertTrue(
                shown.contains { if case .answer(_, let text, _, _) = $0 { text == "Booked the car." } else { false } },
                "\(reason): the answer stands, with no word of the check")
        }
        XCTAssertEqual(items("unmet_evidence").last, .ended(id: "e:run_a", status: "failed", detail: note), "a check that found the goal not reached is told")
    }

    /// A run the goal check's own trouble ended that asks something of the owner waits on them (item 2981), as the web
    /// reads it: "Waiting for you" with the ask, its answer standing above, not a finished answer.
    func testARunTheGoalChecksOwnTroubleEndedThatAsksTheOwnerWaitsOnThem() {
        let needs: String = "The six-digit code."
        for reason in ["malformed_verdict", "provider_refusal", "unavailable", "goal_check_unavailable"] {
            let ended: ChatProjection = chat(
                [run("run_a", status: "failed")],
                [event(10, "run_finished", ["status": .string("failed"), "result": .string("Booked the car." + goalCheckMark + "the check could not run"),
                    "end_reason": .string(reason), "needs": .string(needs)])])
            let items: [TranscriptItem] = transcript(of: ended, pending: [], mode: .showAll, streaming: true, context: .none)
            XCTAssertEqual(items.last, .ended(id: "e:run_a", status: waitingEnd, detail: askWords(needs)), reason)
        }
    }

    /// The owner's report of 2026-11-30: a run the goal check refused showed its report nowhere on the phone — only its
    /// first heading stood in the line that says the run failed. The report is the answer and stands whole; the line
    /// says why, the check's own note.
    func testAFailedRunsReportStandsAsItsAnswerAndItsLineSaysTheChecksReason() {
        let report: String = "# Nihai Kırmızı Takım (Red Team) ve Para Kazanma Kanıtları Raporu\n\nBu rapor, Finlandiya'nın…"
        let note: String = "the goal is still not reached after 4 rounds of further work."
        let refused: ChatProjection = chat(
            [run("run_a", status: "failed")],
            [event(10, "run_finished", ["status": .string("failed"), "result": .string(report + goalCheckMark + note),
                "end_reason": .string("goal_check_refused")])])
        let items: [TranscriptItem] = transcript(of: refused, pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(items.last, .ended(id: "e:run_a", status: "failed", detail: note))
        XCTAssertTrue(
            items.contains { if case .answer(_, let text, _, _) = $0 { text.contains("Nihai Kırmızı Takım") } else { false } },
            "the run's own report is its answer, whole, not hidden behind its first heading")
        let started: ChatProjection = chat(
            [run("run_a", status: "failed")],
            [event(10, "run_finished", ["status": .string("failed"), "result": .string("The run could not be started.")])])
        XCTAssertEqual(
            transcript(of: started, pending: [], mode: .showAll, streaming: true, context: .none).map(\.id), ["u:run_a", "e:run_a"],
            "the harness's own words still stand once, in the card")
        let service: ChatProjection = chat(
            [run("run_a", status: "failed")],
            [event(10, "run_finished", ["status": .string("failed"), "result": .string("provider answered HTTP 503")])])
        XCTAssertEqual(
            transcript(of: service, pending: [], mode: .showAll, streaming: true, context: .none).map(\.id), ["u:run_a", "e:run_a"],
            "a model service's words are the harness's too, not the run's report")
    }

    /// The helpers a run started are no row of its transcript (item 2677, the owner's shot of 2026-12-05): the
    /// call that delegated stays among the steps, and those at work stand under the chat (item 4407).
    func testTheHelpersOfARunAreNoRowAndAReactionFollowUpDrawsNoOwnersMessage() {
        let helper: HelperView = HelperView(
            runId: "run_h", parentRunId: "run_a", threadId: "thr_h", agentId: nil, title: "Check the tests", status: "running", startedAt: 2,
            finishedAt: nil, provider: "claude", model: "opus", effort: "medium", step: nil, blocking: false, stop: "/api/runs/run_h/cancel")
        let items: [TranscriptItem] = transcript(
            of: chat([run("run_a", status: "running")], [call(10, "d1", "delegate")], helpers: [helper]), pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "t:d1"])
        let follow: RunRecord = RunRecord(
            id: "run_f", threadId: "thr_1", goal: "The owner reacted 👎", mode: "task", model: "m", status: "done", createdAt: 5, finishedAt: 6,
            result: "Sorry, fixed", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: "wrong")
        XCTAssertEqual(transcript(of: chat([follow], []), pending: [], mode: .showAll, streaming: true, context: .none).map(\.id), ["r:run_f"])
        let welcome: RunRecord = RunRecord(
            id: "run_w", threadId: "thr_1", goal: "The owner has just made you (Scout)", mode: "chat", model: "m", status: "done", createdAt: 5, finishedAt: 6,
            result: "Hi, I am Scout", parentRunId: nil, source: "welcome", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        XCTAssertEqual(
            transcript(of: chat([welcome], []), pending: [], mode: .showAll, streaming: true, context: .none).map(\.id), ["r:run_w"],
            "a new agent speaks first: Dot's words to it are not the owner's message")
    }

    func testAToolRowKeepsItsArgumentsOutputAndScreenshots() {
        let shot: ChatProjection = chat(
            [run("run_a", status: "running")],
            [
                event(10, "tool_call", ["call_id": .string("s1"), "tool": .string("browser_click"), "args": .object(["url": .string("https://x.test")])]),
                event(11, "tool_result", ["call_id": .string("s1"), "ok": .bool(true), "text": .string("clicked"), "images": .array([.string("shot_1.png")])]),
            ])
        guard case .tool(let entry) = transcript(of: shot, pending: [], mode: .showAll, streaming: true, context: .none)[1] else { return XCTFail("a tool row") }
        XCTAssertEqual(entry.kind, .web)
        XCTAssertEqual(entry.args, "url: https://x.test")
        XCTAssertEqual(entry.output, "clicked")
        XCTAssertEqual(entry.images, ["shot_1.png"])
        XCTAssertEqual(entry.state, .done)
    }

    func testReactionTargetsNameTheAnswerAndTheStep() {
        let chat: ChatProjection = chat([run("run_a", status: "running")], [event(10, "assistant", ["text": .string("x"), "step": .int(3)])])
        XCTAssertEqual(reactionTarget(of: "a:10", in: chat)?.message, "step-3")
        XCTAssertEqual(reactionTarget(of: "r:run_a", in: chat)?.message, "answer")
        XCTAssertNil(reactionTarget(of: "w:run_a", in: chat))
    }

    func testToolKindsReadDotsAndTheClaudePlansNames() {
        XCTAssertEqual(["read_file", "Read", "shell", "Bash", "edit_file", "Write", "grep", "Glob", "wait_until", "browser_open", "safari_read", "WebFetch",
            "screen_click", "delegate", "Task", "message_agent", "agents_now", "remember"].map { ToolKind.of($0) },
            [.read, .read, .command, .command, .edit, .edit, .search, .search, .wait, .web, .web, .web, .screen, .helper, .helper, .helper, .other, .other])
    }

    /// A run's every interim answer is held against its result (item 4253): splitting both whole each time was most of
    /// a long chat's first open. Held by processor time, one walk against the other, so no machine's speed counts.
    func testATextThatDiffersAtItsFirstWordIsNotReadWhole() {
        let result: String = String(repeating: "Şimdi **kanalları** inceliyorum. ", count: 6_000)
        func seconds(_ interim: String, same: Bool) -> Double {
            let start: UInt64 = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
            XCTAssertEqual(sameWords(interim, result), same)
            return Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - start) / 1e9
        }
        XCTAssertLessThan(seconds("Looking. " + result, same: false) * 10, seconds(result + " ", same: true))
    }

    /// What the word walk and the byte search must go on reading as before: a mark of markdown is a space wherever it
    /// stands, a combining mark makes a letter of its own, and the last word counts.
    func testTheQuickReadingsKeepTheOldAnswersAtTheirEdges() {
        let same: [(String, String)] = [
            ("**İstanbul** [ok](x) 👍", "i\u{307}stanbul ok x 👍"), ("a*\u{301}b", "a b"), ("a\u{600}*b", "a\u{600} b"),
            ("caf\u{E9}\u{A0}|_\r\n", "CAFE\u{301}"), (" *_# ", ""),
        ]
        let differ: [(String, String)] = [
            ("one two", "one twp"), ("one two", "one two three"), ("a\u{600} b", "a\u{600}b"), ("i", "ı"), ("", "x"),
            ("a\u{226F}b", "a>\u{338}b"),
        ]
        for (one, other) in same { XCTAssertTrue(sameWords(one, other), "\(one) / \(other)") }
        for (one, other) in differ { XCTAssertFalse(sameWords(one, other), "\(one) / \(other)") }
        XCTAssertEqual(["read\u{301}", "open_url\u{301}", "mcp__fs__read"].map { ToolKind.of($0) }, [.other, .other, .read])
    }

    // MARK: The live line (item 1769)

    private func now(_ events: [EventRecord], stopping: Bool = false) -> WorkNow? {
        workNow(of: chat([run("run_a", status: "running")], events), run: "run_a", stopping: stopping)
    }

    func testTheLiveLineSaysWhatTheRunDoesFromItsEvents() {
        let started: EventRecord = event(1, "run_started", [:])
        XCTAssertEqual(now([event(1, "run_queued", ["goal": .string("x")])]), .queued, "no run_started yet")
        XCTAssertEqual(now([started]), .typing, "asked its model: the typing dots")
        let shell: EventRecord = event(2, "tool_call", ["call_id": .string("c1"), "tool": .string("shell"), "args": .object(["command": .string("swift test")])])
        guard case .tool(let step)? = now([started, shell]) else { return XCTFail("a call at work") }
        XCTAssertEqual(step.tool, "shell")
        XCTAssertEqual(step.target, "swift test")
        XCTAssertEqual(now([started, shell, result(3, "c1", ok: true)]), .typing, "its result back: the model is asked again")
        let handoff: EventRecord = event(4, "tool_call", ["call_id": .string("c2"), "tool": .string("delegate"), "args": .object(["agent": .string("Ada"), "goal": .string("g")])])
        XCTAssertEqual(now([started, handoff]), .handoff(agent: "Ada"))
        let part: EventRecord = event(4, "tool_call", ["call_id": .string("c2"), "tool": .string("delegate"), "args": .object(["goal": .string("Read the calendar")])])
        guard case .tool(let job)? = now([started, part]) else { return XCTFail("a plain helper has no name: the line says its job") }
        XCTAssertEqual(job.target, "Read the calendar")
        let finish: EventRecord = event(5, "tool_call", ["call_id": .string("c3"), "tool": .string("finish"), "args": .object([:])])
        XCTAssertEqual(now([started, finish]), .typing, "finish is said by the answer, not the line")
        let ask: EventRecord = event(6, "approval_requested", ["approval_id": .string("apr_1")])
        XCTAssertEqual(now([started, ask]), .waitingForYou)
        XCTAssertEqual(now([started, ask, event(7, "approval_decided", ["approval_id": .string("apr_1"), "status": .string("approved")])]), .typing)
        let stays: EventRecord = event(7, "question_left", ["approval_id": .string("apr_1"), "stays": .bool(true)])
        XCTAssertEqual(now([started, ask, stays]), .typing, "a card that stays on the chat is waited for no more")
        XCTAssertEqual(now([started, shell], stopping: true), .stopping)
        XCTAssertNil(now([started, event(8, "run_finished", ["status": .string("done")])]), "an ended run has no line")
    }

    /// Item 3762: a summary under way is said until it is kept, a message cuts it short, or the run goes on.
    func testASummaryUnderWayIsSaidUntilTheRunGoesOn() {
        let told: EventRecord = event(1, "assistant", ["text": .string("Next the tests."), "tool_calls": .array([.string("shell")])])
        let writing: EventRecord = event(2, "compacting", ["summarised_messages": .int(40)])
        XCTAssertEqual(now([told, writing]), .compacting, "never the words of the step before it")
        XCTAssertEqual(now([told, writing, event(3, "work_words", ["text": .string("Testler")])]), .compacting)
        XCTAssertEqual(now([writing], stopping: true), .stopping)
        for kind in ["compacted", "steer", "assistant", "model_waiting"] {
            XCTAssertNotEqual(now([writing, event(3, kind, [:])]), .compacting, kind)
        }
        XCTAssertFalse(summarySays(.compacting), "the fast model's words are of the step before")
    }

    /// Item 4008: the model writing a call is said until the call or anything after it comes, also when the sign's own end
    /// is lost; a late one of a step already stored says nothing.
    func testACallBeingWrittenIsSaidUntilTheRunGoesOn() {
        func told(_ step: Int, _ preparing: Bool) -> StreamFrame {
            .live(event(0, "tool_preparation", ["step": .int(step), "preparing": .bool(preparing)]))
        }
        func after(_ frames: [StreamFrame]) -> WorkNow? {
            var held: ChatProjection = chat([run("run_a", status: "running")], [event(1, "run_started", [:])])
            for frame in frames { held = ChatReducer.frame(held, frame, connection: held.marks.connection).0 }
            return workNow(of: held, run: "run_a", stopping: false)
        }
        let shell: StreamFrame = .event(
            event(5, "tool_call", ["call_id": .string("c1"), "tool": .string("shell"), "args": .object(["command": .string("ls")])]))
        XCTAssertEqual(after([told(1, true)]), .preparing)
        XCTAssertEqual(after([told(1, true), told(1, false)]), .typing)
        XCTAssertEqual(after([told(2, true), told(1, false)]), .preparing, "the end of an older step is late")
        guard case .tool? = after([told(1, true), shell]) else { return XCTFail("the call itself ends it") }
        XCTAssertEqual(after([told(1, true), .event(event(5, "assistant", ["step": .int(1), "text": .string("")]))]), .typing)
        XCTAssertEqual(after([.event(event(5, "assistant", ["step": .int(1), "text": .string("")])), told(1, true)]), .typing, "its step is stored")
        XCTAssertEqual(after([told(1, true), .event(event(5, "work_words", ["text": .string("Testler")]))]), .preparing)
        XCTAssertEqual(after([told(1, true), .resync]), .typing, "its end may be in the gap")
        XCTAssertEqual(after([told(1, true), .defect(id: 5, kind: nil)]), .typing, "it may have been its end")
    }

    /// Item 3892: a step whose call waits for its turn or for its next try is said so, live only, until that same
    /// step's end or whatever the run does next; a stale end ends nothing, and no other run's sign is this one's.
    func testACallWaitingIsSaidUntilThatStepOrTheRunGoesOn() {
        func told(_ step: Int, _ waiting: JSONValue, run: String = "run_a") -> StreamFrame {
            .live(event(0, "model_call_wait", ["step": .int(step), "waiting": waiting], run: run))
        }
        func after(_ frames: [StreamFrame]) -> WorkNow? {
            var held: ChatProjection = chat([run("run_a", status: "running")], [event(1, "run_started", [:])])
            for frame in frames { held = ChatReducer.frame(held, frame, connection: held.marks.connection).0 }
            return workNow(of: held, run: "run_a", stopping: false)
        }
        let shell: StreamFrame = .event(
            event(5, "tool_call", ["call_id": .string("c1"), "tool": .string("shell"), "args": .object(["command": .string("ls")])]))
        XCTAssertEqual(after([told(1, .string("turn"))]), .callWait(.turn))
        XCTAssertEqual(after([told(1, .string("retry"))]), .callWait(.retry))
        XCTAssertEqual(after([told(1, .string("turn")), told(1, .null)]), .typing, "its own end")
        XCTAssertEqual(after([told(2, .string("turn")), told(1, .null)]), .callWait(.turn), "the end of an older step is stale")
        XCTAssertEqual(after([told(1, .string("turn")), told(2, .null)]), .callWait(.turn), "an end whose beginning was lost is stale")
        XCTAssertEqual(after([told(1, .string("turn"), run: "run_b")]), .typing, "another run's wait is not this one's")
        XCTAssertEqual(after([told(1, .string("private words"))]), .typing, "only the fixed reasons are said")
        XCTAssertEqual(after([told(1, .string("retry")), told(1, .string("turn"))]), .callWait(.turn), "the newer sign of the step stands")
        guard case .tool? = after([told(1, .string("turn")), shell]) else { return XCTFail("the call itself ends it") }
        XCTAssertEqual(after([told(1, .string("retry")), .event(event(5, "assistant", ["step": .int(1), "text": .string("")]))]), .typing)
        XCTAssertEqual(after([told(1, .string("retry")), .event(event(5, "run_finished", ["status": .string("cancelled")]))]), nil, "a stop ends it")
        XCTAssertEqual(after([.event(event(5, "assistant", ["step": .int(1), "text": .string("")])), told(1, .string("turn"))]), .typing, "its step is stored")
        XCTAssertEqual(after([told(1, .string("turn")), .event(event(5, "work_words", ["text": .string("Testler")]))]), .callWait(.turn))
        XCTAssertEqual(after([told(1, .string("turn")), .resync]), .typing, "its end may be in the gap")
        XCTAssertEqual(after([told(1, .string("turn")), .defect(id: 5, kind: nil)]), .typing, "it may have been its end")
        XCTAssertFalse(summarySays(.callWait(.turn)), "the fast model's words are of the step before")
        XCTAssertFalse(summarySays(.callWait(.retry)))
    }

    /// Item 3892: the wait stands over the words the last try left, ends when that step's next try streams, and is
    /// not kept over a lost connection or in the cache: a chat opened during a wait sees nothing until the next sign.
    func testACallWaitingEndsWhenItsStepStreamsAgainAndIsNeverKept() throws {
        var state = chat([run("run_a", status: "running")], [event(1, "run_started", [:])])
        func feed(_ frame: StreamFrame) { state = ChatReducer.frame(state, frame, connection: state.marks.connection).0 }
        func delta(_ kind: String, _ piece: String = "", step: Int = 1) -> StreamFrame {
            .delta(EventRecord(id: 0, runId: "run_a", ts: 2, kind: "delta",
                data: ["kind": .string(kind), "text": .string(piece), "step": .int(step)]))
        }
        feed(delta("text", "partial"))
        feed(.live(event(0, "model_call_wait", ["step": .int(1), "waiting": .string("retry")])))
        XCTAssertEqual(workNow(of: state, run: "run_a", stopping: false), .callWait(.retry), "not the last try's words")
        feed(delta("text", "another step's", step: 2))
        XCTAssertEqual(workNow(of: state, run: "run_a", stopping: false), .callWait(.retry), "another step ends nothing")
        feed(delta("reset"))
        XCTAssertEqual(workNow(of: state, run: "run_a", stopping: false), .typing, "the next try is under way")
        feed(.live(event(0, "model_call_wait", ["step": .int(1), "waiting": .string("turn")])))
        XCTAssertEqual(workNow(of: ChatReducer.broke(state, connection: state.marks.connection), run: "run_a", stopping: false), .typing)
        let saved = try JSONDecoder().decode(ChatProjection.self, from: JSONEncoder().encode(state))
        XCTAssertEqual(saved.callWait, [:], "never cached")
        XCTAssertEqual(workNow(of: state, run: "run_a", stopping: true), .stopping)
    }

    /// What a command at work printed so far (item 4021) stands on its own row, the newest in place of the one before,
    /// until its result brings the whole; it is not kept over a lost connection, a gap or the run's end.
    func testWhatACommandPrintsStandsOnItsRowUntilItsResult() throws {
        func told(_ call: String, _ text: String) -> StreamFrame {
            .live(event(0, "tool_output", ["call_id": .string(call), "text": .string(text)]))
        }
        func began(_ id: Int, _ call: String) -> EventRecord {
            event(id, "tool_call", ["call_id": .string(call), "tool": .string("shell"), "args": .object(["command": .string("make")])])
        }
        func after(_ frames: [StreamFrame]) -> ChatProjection {
            var held: ChatProjection = chat([run("run_a", status: "running")], [event(1, "run_started", [:]), began(2, "c1"), began(3, "c2")])
            for frame in frames { held = ChatReducer.frame(held, frame, connection: held.marks.connection).0 }
            return held
        }
        func rows(_ held: ChatProjection, memo: TranscriptMemo = TranscriptMemo()) -> [ToolEntry] {
            transcript(of: held, pending: [], mode: .showAll, streaming: false, context: .none, memo: memo)
                .compactMap { if case .tool(let entry) = $0 { entry } else { nil } }
        }
        let memo: TranscriptMemo = TranscriptMemo()
        XCTAssertEqual(rows(after([]), memo: memo).map(\.printed), ["", ""])
        XCTAssertEqual(rows(after([told("c2", "one")]), memo: memo).map(\.printed), ["", "one"], "its row is built again")
        XCTAssertEqual(rows(after([told("c2", "one"), told("c2", "one\ntwo")]), memo: memo).map(\.printed), ["", "one\ntwo"])
        XCTAssertEqual(rows(after([told("c9", "of no row")])).map(\.printed), ["", ""])

        let result: StreamFrame = .event(event(4, "tool_result", ["call_id": .string("c2"), "ok": .bool(true), "text": .string("all of it")]))
        let ended: ChatProjection = after([told("c1", "still"), told("c2", "one"), result])
        XCTAssertEqual(rows(ended).map(\.printed), ["still", ""])
        XCTAssertEqual(rows(ended).map(\.output), ["", "all of it"])
        XCTAssertEqual(ended.printing, ["run_a": ["c1": "still"]])
        XCTAssertEqual(after([told("c2", "one"), told("c2", "")]).printing["run_a"], [:], "an empty text takes back the one before")
        XCTAssertEqual(after([result, told("c2", "late")]).printing, [:], "a text that comes after the result says nothing")
        let again: ChatProjection = after([
            .event(event(4, "tool_result", ["call_id": .string("c1"), "ok": .bool(true), "text": .string("done")])),
            .event(began(5, "c1")), told("c1", "new"),
        ])
        XCTAssertEqual(rows(again).map(\.printed), ["", "", "new"], "a call that began again prints on its new row")

        XCTAssertEqual(after([told("c1", "one"), .event(event(4, "run_finished", ["status": .string("stopped")]))]).printing, [:])
        XCTAssertEqual(after([.event(event(4, "run_finished", ["status": .string("stopped")])), told("c1", "late")]).printing, [:])
        XCTAssertEqual(after([told("c1", "one"), .resync]).printing, [:])
        let live: ChatProjection = after([told("c1", "one")])
        XCTAssertEqual(ChatReducer.broke(live, connection: live.marks.connection).printing, [:])
        XCTAssertEqual(try JSONDecoder().decode(ChatProjection.self, from: JSONEncoder().encode(live)).printing, [:], "never cached")
    }

    func testModelWaitComesFromTheLastEventOfThisRunAndSurvivesReopening() throws {
        let earlier = event(2, "model_waiting", ["spent": .string("rate limited"), "retry_in_s": .int(600)])
        let back = event(3, "model_back", [:])
        let repeated = event(4, "model_waiting", ["spent": .string("usage window spent"), "retry_in_s": .double(10.5)])
        let other = event(5, "model_back", [:], run: "run_b")
        let live = chat([run("run_a", status: "running")], [repeated, other, back, earlier])
        let saved = try JSONDecoder().decode(ChatProjection.self, from: JSONEncoder().encode(live))
        XCTAssertEqual(workNowBesideMessages(of: saved, run: "run_a", stopping: false), .modelWait(.usageWindow, retryAt: 14.5))
        XCTAssertEqual(now([earlier]), .modelWait(.rateLimit, retryAt: 602))
        XCTAssertEqual(now([back, earlier]), .typing, "late delivery of an older wait must not restore it")
        for kind in ["model_reconnected", "model_switched"] {
            XCTAssertEqual(now([earlier, event(6, kind, [:])]), .typing, "no longer waiting for that connection or model")
        }
        let offline = event(2, "model_waiting", ["offline": .string("private-host"), "retry_in_s": .null])
        XCTAssertEqual(now([offline]), .modelWait(.offline, retryAt: nil))
        let opaque = event(2, "model_waiting", ["error": .string("private"), "spent": .string("private"), "retry_in_s": .int(-1)])
        XCTAssertEqual(now([opaque]), .modelWait(.unavailable, retryAt: nil), "untrusted details never become display text")
    }

    func testFreshStreamActivitySupersedesOnlyItsOwnLatestModelWait() throws {
        let kinds: [(String, WorkNow)] = [("text", .writing), ("thinking", .thinking)]
        for (kind, active) in kinds {
            var state = chat([run("run_a", status: "running")], [])
            func feed(_ frame: StreamFrame) { state = ChatReducer.frame(state, frame, connection: 0).0 }
            func delta(_ ts: Double, _ kind: String, _ piece: String = "", run: String = "run_a", step: Int = 1) -> StreamFrame {
                .delta(EventRecord(id: 0, runId: run, ts: ts, kind: "delta",
                    data: ["kind": .string(kind), "text": .string(piece), "step": .int(step)]))
            }
            func wait(_ id: Int) { feed(.event(event(id, "model_waiting", ["step": .int(1)]))) }
            func now() -> WorkNow? { workNow(of: state, run: "run_a", stopping: false) }
            let waiting = WorkNow.modelWait(.unavailable, retryAt: nil)
            feed(delta(9, "text", "partial"))
            wait(10)
            XCTAssertEqual(now(), waiting, "the failed attempt's words are not the retry")
            feed(delta(11, "reset"))
            feed(delta(12, kind, "helper", run: "run_b"))
            feed(.event(event(13, "model_back", [:], run: "run_b")))
            feed(delta(13.5, kind, "different step", step: 0))
            feed(delta(14, kind, "  "))
            XCTAssertEqual(now(), waiting, "no new output from this run")
            feed(delta(15, kind, "fresh"))
            feed(delta(14.5, "reset"))
            XCTAssertEqual(now(), active, "the retry is streaming before the durable model_back")
            XCTAssertEqual(workNow(of: state, run: "run_a", stopping: true), .stopping)
            let saved = try JSONDecoder().decode(ChatProjection.self, from: JSONEncoder().encode(state))
            XCTAssertEqual(workNow(of: ChatReducer.restored(saved), run: "run_a", stopping: false), waiting)
            XCTAssertEqual(workNow(of: ChatReducer.broke(state, connection: 0), run: "run_a", stopping: false), waiting)
            wait(16)
            feed(delta(15.5, kind, "late"))
            feed(delta(16, kind, "same timestamp"))
            XCTAssertEqual(now(), waiting, "a repeat wait wins over delayed output")
            feed(delta(17, "reset"))
            feed(delta(16.5, kind, "from before reset"))
            XCTAssertEqual(now(), waiting)
            feed(delta(18, kind, "another attempt"))
            XCTAssertEqual(now(), active)
            feed(.event(event(19, "model_back", [:])))
            XCTAssertEqual(now(), active)
            feed(.event(event(20, "assistant", ["step": .int(1)])))
            wait(21)
            feed(delta(22, kind, "closed step"))
            XCTAssertEqual(now(), waiting)
            feed(.event(event(23, "run_finished", [:])))
            XCTAssertNil(now())
        }
    }

    func testClockRollbackDoesNotDropLiveTextThoughtsOrReset() {
        var state = chat([run("run_a", status: "running")], [])
        func feed(_ ts: Double, _ kind: String, _ text: String = "") {
            let frame = EventRecord(id: 0, runId: "run_a", ts: ts, kind: "delta",
                data: ["kind": .string(kind), "text": .string(text), "step": .int(1)])
            state = ChatReducer.frame(state, .delta(frame), connection: 0).0
        }
        feed(100, "text", "old")
        feed(101, "thinking", "old thought")
        feed(50, "reset")
        XCTAssertNil(state.writing["run_a"])
        XCTAssertNil(state.thinking["run_a"])
        feed(49, "text", "current")
        feed(48, "thinking", "current thought")
        feed(47, "text", " answer")
        XCTAssertEqual(state.writing["run_a"], "current answer")
        XCTAssertEqual(state.thinking["run_a"]?.text, "current thought")
    }

    func testModelWaitCannotHideOwnerActionsOrOutliveTheRun() {
        let wait = event(3, "model_waiting", ["retry_in_s": .double(10)])
        let ask = event(1, "approval_requested", ["approval_id": .string("apr")])
        XCTAssertEqual(now([ask, wait]), .waitingForYou)
        var snapshot = chat([run("run_a", status: "running")], [wait])
        let pendingAsk = ApprovalRecord(id: "apr", runId: "run_a", createdAt: 1, status: "pending",
            tool: "ask_user", summary: "Which date?", severity: "question", args: nil, note: nil, keptUntil: nil, decidedBy: nil)
        snapshot.view = snapshot.view?.with(asks: [pendingAsk])
        XCTAssertEqual(workNow(of: snapshot, run: "run_a", stopping: false), .waitingForYou)
        XCTAssertEqual(now([wait], stopping: true), .stopping)
        XCTAssertNil(now([wait, event(4, "run_finished", [:])]))
        let closed = chat([run("run_a", status: "cancelled")], [wait])
        XCTAssertNil(workNow(of: closed, run: "run_a", stopping: false), "terminal snapshot can arrive before the end event")
        let pending = chat([run("run_a", status: "running")], [wait]).writing("Partial text", run: "run_a")
        XCTAssertEqual(workNow(of: pending, run: "run_a", stopping: false), .modelWait(.unavailable, retryAt: 13))
    }

    func testTheLiveLineSaysThatADesktopStepWaitsForTheOwnerToStepAway() {
        // Item 2222: "Working on the Mac" for minutes read as a step that hung; the wait of item 1890 is said.
        let started: EventRecord = event(1, "run_started", [:])
        let told: EventRecord = event(
            2, "assistant", ["step": .int(1), "text": .string("Chrome'da tıklıyorum."), "tool_calls": .array([.string("desktop_act")])])
        let act: EventRecord = event(3, "tool_call", ["call_id": .string("c1"), "tool": .string("desktop_act"), "args": .object(["app": .string("Google Chrome")])])
        let waits: EventRecord = event(4, "desktop_waiting_away", ["step": .int(1), "came_back": .bool(false)])
        XCTAssertEqual(now([started, told, act, waits]), .waitingAway, "the wait is said over what the message told")
        let gone: EventRecord = event(5, "desktop_away", ["step": .int(1), "end": .string("away")])
        XCTAssertEqual(now([started, told, act, waits, gone]), .told("Chrome'da tıklıyorum"), "the wait over, the work again")
    }

    func testADesktopBatchRowSaysItWaitsForTheOwnerToStepAwayUntilTheWaitEnds() {
        // Item 2659, the owner's screenshot of 2026-12-05: "Desktop act" spun for two minutes with no reason; its row
        // carries the wait (the most seconds it lasts) until `desktop_away`, and a finished call carries none.
        let act: EventRecord = event(
            3, "tool_call", ["call_id": .string("d1"), "tool": .string("desktop_act"), "args": .object(["app": .string("Relay Chat")])])
        let waits: EventRecord = event(4, "desktop_waiting_away", ["step": .int(2), "came_back": .bool(false), "until": .double(124)])
        let gone: EventRecord = event(5, "desktop_away", ["step": .int(2), "end": .string("limit")])
        func row(_ events: [EventRecord]) -> ToolEntry? {
            let items: [TranscriptItem] = transcript(
                of: chat([run("run_a", status: "running")], events), pending: [], mode: .showAll, streaming: true, context: .none)
            for item in items { if case .tool(let entry) = item, entry.tool == "desktop_act" { return entry } }
            return nil
        }
        XCTAssertNil(row([act])?.waitsAwayUpTo)
        XCTAssertEqual(row([act, waits])?.waitsAwayUpTo, 120)
        XCTAssertEqual(row([act, waits])?.state, .running)
        XCTAssertNil(row([act, waits, gone])?.waitsAwayUpTo, "the wait over, the row says the step again")
        XCTAssertNil(row([act, waits, result(6, "d1", ok: true)])?.waitsAwayUpTo, "a call that came back waits for nothing")
        // A wait with no desktop batch at work marks no other row.
        let shell: EventRecord = call(3, "s1", "shell")
        let items: [TranscriptItem] = transcript(
            of: chat([run("run_a", status: "running")], [shell, waits]), pending: [], mode: .showAll, streaming: true, context: .none)
        XCTAssertTrue(items.allSatisfy { if case .tool(let entry) = $0 { entry.waitsAwayUpTo == nil } else { true } })
    }

    func testTheLiveLineSaysWhatTheMessageToldWhileItsCallsRun() {
        let step: EventRecord = event(
            2, "assistant", ["step": .int(1), "text": .string("**Kanıt netleşti.** Son bir kontrol yapıyorum."), "tool_calls": .array([.string("shell")])])
        XCTAssertEqual(now([event(1, "run_started", [:]), step]), .told("Kanıt netleşti. Son bir kontrol yapıyorum"))
        let quiet: EventRecord = event(3, "assistant", ["step": .int(2), "text": .string("Done."), "tool_calls": .array([.string("finish")])])
        XCTAssertEqual(now([event(1, "run_started", [:]), step, quiet]), .typing, "a message that only finishes tells nothing next")
    }

    func testBesideTheMessagesTheLineSaysTheCallNotTheWordsAboveIt() {
        // Item 2472: with the messages in sight the step's words stand right above the line; Grok Bot's line under its
        // message says the work at hand, never the same sentence twice.
        let started: EventRecord = event(1, "run_started", [:])
        let step: EventRecord = event(
            2, "assistant",
            ["step": .int(1), "text": .string("Gistsmith için kanalları araştırmaya başlıyorum."), "tool_calls": .array([.string("web_search")])])
        let search: EventRecord = event(
            3, "tool_call", ["call_id": .string("c1"), "tool": .string("web_search"), "args": .object(["query": .string("Gistsmith kanalları")])])
        let live: ChatProjection = chat([run("run_a", status: "running")], [started, step, search])
        guard case .tool(let call)? = workNowBesideMessages(of: live, run: "run_a", stopping: false) else { return XCTFail("the call at hand") }
        XCTAssertEqual(call.tool, "web_search")
        XCTAssertEqual(call.target, "Gistsmith kanalları")
        XCTAssertEqual(
            workNow(of: live, run: "run_a", stopping: false), .told("Gistsmith için kanalları araştırmaya başlıyorum"),
            "with the messages folded the line says what the message told")
        let back: ChatProjection = chat([run("run_a", status: "running")], [started, step, search, result(4, "c1", ok: true)])
        XCTAssertEqual(workNowBesideMessages(of: back, run: "run_a", stopping: false), .typing, "the call back: the model types")
        let ask: ChatProjection = chat(
            [run("run_a", status: "running")], [started, step, search, event(5, "approval_requested", ["approval_id": .string("apr_1")])])
        XCTAssertEqual(workNowBesideMessages(of: ask, run: "run_a", stopping: false), .waitingForYou, "the other states as before")
    }

    func testTheFastModelsWordsAreTheNewestAndSayOnlyTheRunsOwnWork() {
        // Item 2556: the fast model's words (item 2555) say what the run is doing while it is at its own work; a wait,
        // its stop and words in sight keep their own.
        let started: EventRecord = event(1, "run_started", [:])
        let search: EventRecord = event(
            2, "tool_call", ["call_id": .string("c1"), "tool": .string("web_search"), "args": .object(["query": .string("Gistsmith")])])
        XCTAssertNil(workSummary(of: chat([run("run_a", status: "running")], [started, search]), run: "run_a"), "none written yet")
        let first: EventRecord = event(3, "work_words", ["text": .string(" Kanal araştırıyor "), "model": .string("fast")])
        let second: EventRecord = event(4, "work_words", ["text": .string("Gistsmith için kanal araştırıyor"), "model": .string("fast")])
        let live: ChatProjection = chat([run("run_a", status: "running")], [started, search, first, second])
        XCTAssertEqual(workSummary(of: live, run: "run_a"), "Gistsmith için kanal araştırıyor", "the newest")
        XCTAssertEqual(workSummary(of: chat([run("run_a", status: "running")], [started, first]), run: "run_a"), "Kanal araştırıyor")
        let blank: EventRecord = event(5, "work_words", ["text": .string("  "), "model": .string("fast")])
        XCTAssertNil(workSummary(of: chat([run("run_a", status: "running")], [started, blank]), run: "run_a"))
        let call: HelperStep = HelperStep(tool: "web_search", target: "Gistsmith", line: "", at: 2)
        for now: WorkNow in [.typing, .thinking, .tool(call), .handoff(agent: "Ada"), .told("Bakıyorum")] {
            XCTAssertTrue(summarySays(now), "at its own work: \(now)")
        }
        for now: WorkNow in [.queued, .writing, .waitingForYou, .waitingAway, .stopping] {
            XCTAssertFalse(summarySays(now), "said as before: \(now)")
        }
    }

    func testTheLiveThinkingAndWordsComeBeforeTheSteps() {
        var live: ChatProjection = chat([run("run_a", status: "running")], [event(1, "run_started", [:])])
        live.thinking["run_a"] = LiveThought(step: 1, text: "Which test fails?")
        XCTAssertEqual(workNow(of: live, run: "run_a", stopping: false), .thinking)
        live.writing["run_a"] = "The test"
        XCTAssertEqual(workNow(of: live, run: "run_a", stopping: false), .writing, "words in sight: the line steps aside")
    }

    /// Item 2572, the owner's ask of 2026-12-03: with the steps hidden (Hide all) a finished run draws no "Worked for"
    /// line; what it said on the way stays a message, as it stood while the run worked. Show all still folds the steps.
    func testHideAllDrawsNoWorkedForLineOnceTheRunEnded() {
        let finished: ChatProjection = chat(
            [run("run_a", status: "done")],
            [
                event(9, "assistant", ["text": .string(""), "thinking": .string("Read the hosts file first."), "step": .int(1)]),
                call(10, "r1", "read_file"), result(20, "r1", ok: true),
                event(30, "assistant", ["text": .string("The hosts file is fine; now the logs."), "step": .int(2)]),
                call(40, "r2", "read_file"), result(50, "r2", ok: true),
                event(150, "run_finished", ["status": .string("done"), "result": .string("All done")]),
            ])
        let items: [TranscriptItem] = transcript(of: finished, pending: [], mode: .hideAll, streaming: true, context: .none)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "a:30", "r:run_a"], "no fold: the words on the way, then the answer")
        XCTAssertFalse(items.contains { if case .work = $0 { true } else { false } })
        XCTAssertEqual(
            transcript(of: finished, pending: [], mode: .showAll, streaming: true, context: .none).map(\.id), ["u:run_a", "f:th:run_a:1", "r:run_a"],
            "Show all keeps its fold")
        XCTAssertEqual(transcript(of: finished, pending: [], mode: .zen, streaming: true, context: .none).map(\.id), ["u:run_a", "r:run_a"], "Zen: the answer alone")
    }

    /// Item 3541: the approved-lines switch (off as it starts) draws a line for each action the reviewer approved, in
    /// every mode and the conversation, as a refusal already shows; a yolo step draws none either way.
    func testApprovedAutomaticDecisionsShowOnlyWithTheirSwitchOn() {
        let decided: [EventRecord] = [
            event(10, "approval_auto", ["approval_id": .string("apr_ok"), "severity": .string("low"), "summary": .string("Read a file"),
                "status": .string("approved"), "decided_by": .string("review")]),
            event(11, "approval_auto", ["approval_id": .string("apr_no"), "severity": .string("high"), "summary": .string("Delete the backups"),
                "status": .string("denied"), "decided_by": .string("review")]),
            event(12, "approval_auto", ["approval_id": .string("apr_yolo"), "severity": .string("low"), "summary": .string("List the files"),
                "status": .string("approved"), "decided_by": .string("yolo")]),
            event(13, "approval_auto", ["approval_id": .string("apr_kept"), "severity": .string("low"), "summary": .string("Send the mail"),
                "status": .string("approved"), "decided_by": .string("permit")]),
        ]
        let projection: ChatProjection = chat([run("run_a", status: "running")], decided)
        for mode in ToolCallMode.allCases {
            let off: [String] = transcript(of: projection, pending: [], mode: mode, streaming: true, context: .none).map(\.id)
            XCTAssertEqual(off, ["u:run_a", "ask:apr_no"], "off: the refusal alone (\(mode))")
            let on: [TranscriptItem] = transcript(
                of: projection, pending: [], mode: mode, streaming: true, context: .none,
                lines: TranscriptLines(autoLines: true, workTime: false, foldSteps: true))
            XCTAssertEqual(on.map(\.id), ["u:run_a", "ask:apr_ok", "ask:apr_no", "ask:apr_kept"], "on: approved and refused, no yolo (\(mode))")
            let anchors: [AskAnchor] = on.compactMap { if case .decision(let anchor) = $0 { anchor } else { nil } }
            XCTAssertEqual(anchors.map(\.status), ["approved", "denied", "approved"])
            XCTAssertEqual(anchors.map(\.decider), [.automatic("review"), .automatic("review"), .automatic("permit")])
        }
        let talked: [String] = conversation(
            of: projection, pending: [], streaming: true, context: .none, lines: TranscriptLines(autoLines: true, workTime: true, foldSteps: true)
        ).map(\.id)
        XCTAssertEqual(talked, ["u:run_a", "ask:apr_ok", "ask:apr_no", "ask:apr_kept"], "the conversation follows the switch too")
    }

    /// Item 3541: the working-time switch (off as it starts) only adds the "Worked for" line, as a closed fold of the
    /// hidden steps, to a finished run in Hide all. Show all keeps its fold either way; Zen, the conversation and a
    /// run still working never draw the line.
    func testWorkingTimeSwitchAddsTheLineOnlyToAFinishedRunInHideAll() {
        let finished: ChatProjection = chat(
            [run("run_a", status: "done")],
            [
                call(10, "r1", "read_file"), result(20, "r1", ok: true),
                event(30, "assistant", ["text": .string("The hosts file is fine."), "step": .int(2)]),
                call(40, "r2", "read_file"), result(50, "r2", ok: true),
                event(150, "run_finished", ["status": .string("done"), "result": .string("All done")]),
            ])
        let on: TranscriptLines = TranscriptLines(autoLines: false, workTime: true, foldSteps: true)
        let items: [TranscriptItem] = transcript(of: finished, pending: [], mode: .hideAll, streaming: true, context: .none, lines: on)
        XCTAssertEqual(items.map(\.id), ["u:run_a", "f:t:r1", "a:30", "f:t:r2", "r:run_a"], "the line where the steps stood, the words as they were")
        let folds: [WorkFold] = items.compactMap { if case .work(let fold) = $0 { fold } else { nil } }
        XCTAssertEqual(folds.map(\.seconds), [10, 10])
        XCTAssertEqual(folds.map { $0.items.map(\.id) }, [["t:r1"], ["t:r2"]], "the fold opens on the steps Hide all hid")
        XCTAssertTrue(folds.allSatisfy { !$0.startsOpen }, "closed, as Hide all hid them")
        XCTAssertFalse(
            transcript(of: finished, pending: [], mode: .hideAll, streaming: true, context: .none).contains { if case .work = $0 { true } else { false } },
            "off: no line, as before")
        XCTAssertTrue(
            transcript(of: finished, pending: [], mode: .showAll, streaming: true, context: .none).contains { if case .work = $0 { true } else { false } },
            "Show all keeps its fold with the switch off")
        XCTAssertFalse(
            transcript(of: finished, pending: [], mode: .zen, streaming: true, context: .none, lines: on).contains { if case .work = $0 { true } else { false } },
            "Zen never draws it")
        XCTAssertFalse(
            conversation(of: finished, pending: [], streaming: true, context: .none, lines: on).contains { if case .work = $0 { true } else { false } },
            "Show steps off never draws it")
        let working: ChatProjection = chat([run("run_a", status: "running")], [call(10, "r1", "read_file"), result(20, "r1", ok: true)])
        XCTAssertFalse(
            transcript(of: working, pending: [], mode: .hideAll, streaming: true, context: .none, lines: on).contains { if case .work = $0 { true } else { false } },
            "a run still working keeps its live line alone")
        // The memo tells the switches apart: the same chat built again with the switch flipped shows the flip.
        let memo: TranscriptMemo = TranscriptMemo()
        let before: [String] = transcript(of: finished, pending: [], mode: .hideAll, streaming: true, context: .none, memo: memo).map(\.id)
        let after: [String] = transcript(of: finished, pending: [], mode: .hideAll, streaming: true, context: .none, lines: on, memo: memo).map(\.id)
        XCTAssertEqual(before, ["u:run_a", "a:30", "r:run_a"])
        XCTAssertEqual(after, items.map(\.id))
    }

    /// Item 3575: Fold steps (on until turned off, as on the web) says whether a finished run's fold starts closed,
    /// in every mode that draws one; off, it starts open. A stretch with a failed step starts open either way in Show
    /// all and Hide successful, and Zen and the conversation (Show steps off, a chat's own choice included) draw no
    /// fold for the switch to open.
    func testFoldStepsSaysWhetherAFinishedRunsFoldStartsClosed() {
        let finished: ChatProjection = chat(
            [run("run_a", status: "done")],
            [
                call(10, "r1", "read_file"), result(20, "r1", ok: true),
                event(30, "assistant", ["text": .string("The hosts file is fine."), "thinking": .string("Now the logs."), "step": .int(2)]),
                call(40, "r2", "read_file"), result(50, "r2", ok: true),
                event(150, "run_finished", ["status": .string("done"), "result": .string("All done")]),
            ])
        func startsOpen(_ mode: ToolCallMode, _ lines: TranscriptLines, memo: TranscriptMemo? = nil) -> [Bool] {
            let items: [TranscriptItem] =
                if let memo {
                    transcript(of: finished, pending: [], mode: mode, streaming: true, context: .none, lines: lines, memo: memo)
                } else {
                    transcript(of: finished, pending: [], mode: mode, streaming: true, context: .none, lines: lines)
                }
            return items.compactMap { if case .work(let fold) = $0 { fold.startsOpen } else { nil } }
        }
        let on: TranscriptLines = TranscriptLines(autoLines: false, workTime: true, foldSteps: true)
        let off: TranscriptLines = TranscriptLines(autoLines: false, workTime: true, foldSteps: false)
        for mode in [ToolCallMode.showAll, .hideSuccessful] {
            XCTAssertEqual(startsOpen(mode, on), [false], "on: the fold starts folded (\(mode))")
            XCTAssertEqual(startsOpen(mode, off), [true], "off: the fold starts open (\(mode))")
        }
        XCTAssertEqual(startsOpen(.hideAll, on), [false, false], "Hide all's working-time folds follow the switch")
        XCTAssertEqual(startsOpen(.hideAll, off), [true, true])
        XCTAssertTrue(startsOpen(.zen, off).isEmpty, "Zen draws no fold")
        XCTAssertFalse(
            conversation(of: finished, pending: [], streaming: true, context: .none, lines: off)
                .contains { if case .work = $0 { true } else { false } },
            "Show steps off draws no fold, whatever Fold steps says")
        // A failed step's stretch starts open either way, as before the switch.
        let failed: ChatProjection = chat(
            [run("run_a", status: "done")],
            [call(10, "c1", "shell"), result(20, "c1", ok: false), event(30, "run_finished", ["status": .string("done"), "result": .string("Fixed")])])
        for lines in [on, off] {
            let folds: [WorkFold] = transcript(of: failed, pending: [], mode: .showAll, streaming: true, context: .none, lines: lines)
                .compactMap { if case .work(let fold) = $0 { fold } else { nil } }
            XCTAssertEqual(folds.map(\.startsOpen), [true], "the failed stretch is drawn open")
        }
        // The memo tells the switch apart: the same chat built again with it flipped shows the flip.
        let memo: TranscriptMemo = TranscriptMemo()
        XCTAssertEqual(startsOpen(.showAll, on, memo: memo), [false])
        XCTAssertEqual(startsOpen(.showAll, off, memo: memo), [true])
    }

    // MARK: Working or waiting on helpers (the owner's report of 2026-11-27)

    private func delegate(_ id: Int, _ call: String, wait: Bool?) -> EventRecord {
        var args: [String: JSONValue] = ["goal": .string("part \(call)")]
        if let wait { args["wait"] = .bool(wait) }
        return event(id, "tool_call", ["call_id": .string(call), "tool": .string("delegate"), "args": .object(args)])
    }

    // MARK: What the steps show and leave in sight (item 3999)

    private func shot(_ id: Int, _ call: String, images: [String]) -> EventRecord {
        event(id, "tool_result", ["call_id": .string(call), "ok": .bool(true), "text": .string(""), "images": .array(images.map(JSONValue.string))])
    }

    /// Hidden steps never hide a picture: it stands where its step stood, hidden steps in a row share one strip, a
    /// picture shows once, and drawn steps keep their own.
    func testAPictureStaysInSightWithoutItsStep() {
        let chat: ChatProjection = chat(
            [run("run_a", status: "running")],
            [
                call(10, "one", "browser_screenshot"), shot(11, "one", images: ["a.png"]), call(12, "two", "read_file"), shot(13, "two", images: ["a.png", "b.png"]),
                event(14, "assistant", ["text": .string("Looking"), "step": .int(1)]),
                call(15, "three", "browser_screenshot"), shot(16, "three", images: ["c.png"]),
            ])
        let strips: ([TranscriptItem]) -> [[String]] = { items in items.compactMap { if case .seen(_, let names) = $0 { names } else { nil } } }
        let told: [TranscriptItem] = conversation(of: chat, pending: [], streaming: true, context: .none)
        XCTAssertEqual(strips(told), [["a.png", "b.png"], ["c.png"]])
        XCTAssertEqual(told.map(\.id), ["u:run_a", "seen:t:one", "a:14", "seen:t:three"])
        XCTAssertEqual(strips(transcript(of: chat, pending: [], mode: .hideAll, streaming: true, context: .none)), [["a.png", "b.png"], ["c.png"]])
        XCTAssertEqual(strips(transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none)), [])
    }

    /// A finished run is one fold: the picture of a step it hides stands under it and does not cut it in two.
    func testAHiddenStepsPictureDoesNotCutTheFoldOfAFinishedRun() {
        let chat: ChatProjection = chat(
            [run("run_a", status: "done")],
            [
                call(10, "one", "read_file"), result(11, "one", ok: false), call(12, "two", "browser_screenshot"), shot(13, "two", images: ["a.png"]),
                call(14, "three", "read_file"), result(15, "three", ok: false),
            ])
        let rows: [TranscriptItem] = transcript(of: chat, pending: [], mode: .hideSuccessful, streaming: false, context: .none)
        let kinds: [String] = rows.compactMap { row in
            switch row {
            case .work(let fold): "fold of \(fold.items.count)"
            case .seen(_, let names): names.joined(separator: ",")
            default: nil
            }
        }
        XCTAssertEqual(kinds, ["fold of 2", "a.png"])
    }

    /// A command keeps its whole line and the words its model gave it, after its result came too; another tool has neither.
    func testACommandCarriesItsLineAndItsTitle() {
        let asked: ([String: JSONValue]) -> EventRecord = { args in
            self.event(10, "tool_call", ["call_id": .string("c"), "tool": .string("shell"), "args": .object(args)])
        }
        let entry: (EventRecord) -> ToolEntry? = { call in
            transcript(
                of: self.chat([self.run("run_a", status: "running")], [call, self.result(11, "c", ok: true)]), pending: [], mode: .showAll,
                streaming: true, context: .none
            ).compactMap { if case .tool(let entry) = $0 { entry } else { nil } }.first
        }
        let named: ToolEntry? = entry(asked(["command": .string("cd /tmp\nls"), "title": .string("List the folder\nmore")]))
        XCTAssertEqual(named?.command, "cd /tmp\nls")
        XCTAssertEqual(named?.title, "List the folder")
        XCTAssertEqual(entry(asked(["command": .string("ls"), "description": .string("List files")]))?.title, "List files", "a coding agent's word for it")
        XCTAssertEqual(callTitle(.object(["title": .string("A page"), "path": .string("/a")])), "", "only a command has one")
    }

    // MARK: What the wait at work was asked, for the waiting line (item 3559)

    func testTheOpenWaitCallSaysItsCommandAndItsOtherArguments() {
        let wait: EventRecord = event(21, "tool_call", [
            "call_id": .string("w1"), "tool": .string("wait_until"),
            "args": .object(["command": .string("test -f /tmp/export.done"), "every_s": .int(15), "within_minutes": .int(20)]),
        ])
        let step: EventRecord = event(19, "assistant", ["text": .string("Waiting for the export"), "step": .int(1)])
        let running: ChatProjection = chat([run("run_a", status: "running")], [step, wait])
        XCTAssertEqual(
            waitAsked(of: running, run: "run_a"), WaitAsked(call: "w1", command: "test -f /tmp/export.done", rest: "every_s: 15\nwithin_minutes: 20"))
        let ended: ChatProjection = chat(
            [run("run_a", status: "done")],
            [step, wait, event(22, "tool_result", ["call_id": .string("w1"), "ok": .bool(true), "text": .string("held")]),
             event(23, "run_finished", ["status": .string("done")])])
        XCTAssertNil(waitAsked(of: ended, run: "run_a"), "a wait that ended asks nothing")
        let other: ChatProjection = chat([run("run_a", status: "running")], [step, call(20, "s1", "shell")])
        XCTAssertNil(waitAsked(of: other, run: "run_a"), "a call that is no wait asks nothing here")
    }
}
