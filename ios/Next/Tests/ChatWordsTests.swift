import DotEngine
import XCTest

@testable import DotNext

/// The chat's words (wave N2): one duration shape everywhere (§19), the fold's tally, the tight blocks of tool rows.
final class ChatWordsTests: XCTestCase {
    private let turkish: Locale = Locale(identifier: "tr")
    private let english: Locale = Locale(identifier: "en")

    func testPlanSummaryOnlyLocatesOneExplicitlyWorkingStep() {
        func summary(_ state: PlanRunState, _ marks: [String]) -> PlanProgress {
            PlanProgress(steps: marks.map { PlanStep(text: "Fixture", status: $0) }, runState: state)
        }
        let live = summary(.running, ["failed", "in_progress", "pending", "done"])
        XCTAssertEqual(live.done, 1)
        XCTAssertEqual(live.total, 4)
        XCTAssertEqual(live.activeStep, 2)
        XCTAssertEqual(live.stateWords, String(localized: "Working on step \(2)"))
        XCTAssertEqual(live.detail, "\(live.countWords)\n\(live.stateWords ?? "")")
        for marks in [["pending"], ["failed"], ["failed", "pending"], ["in_progress", "in_progress"], ["done", "skipped"]] {
            let undecided = summary(.running, marks)
            XCTAssertNil(undecided.stateWords)
            XCTAssertEqual(undecided.detail, undecided.countWords)
        }
        XCTAssertEqual(summary(.failed, ["done", "pending"]).stateWords, String(localized: "The task failed"))
        XCTAssertEqual(summary(.failed, ["done", "in_progress"]).stateWords, String(localized: "Failed at step \(2)"))
        XCTAssertEqual(summary(.cancelled, ["in_progress"]).stateWords, String(localized: "Stopped at step \(1)"))
        XCTAssertEqual(summary(.cancelled, ["failed", "pending"]).stateWords, String(localized: "Stopped"))
        XCTAssertNil(summary(.queued, []).stateWords)
        XCTAssertNil(summary(.failed, []).stateWords)
    }

    func testPlanRowsDoNotAnnounceAStaleWorkingStepOrPromoteItToDone() {
        let step = PlanStep(text: "A", status: "in_progress")
        let done = PlanStep(text: "B", status: "done")
        for state: PlanRunState in [.done, .queued, .blocked, .ending, .partial, .unverified, .waiting, .unknown] {
            let progress = PlanProgress(steps: [done, step], runState: state)
            XCTAssertEqual(progress.done, 1)
            XCTAssertEqual(progress.total, 2)
            XCTAssertEqual(progress.mark(for: done, at: 1), "done")
            XCTAssertNil(progress.mark(for: step, at: 2), "Stale live mark for \(state)")
            if state == .unknown { XCTAssertNil(progress.stateWords) }
        }
        let settled: [(PlanRunState, String)] = [(.failed, "failed"), (.cancelled, "stopped"), (.running, "in_progress")]
        for (state, mark) in settled {
            XCTAssertEqual(PlanProgress(steps: [step], runState: state).mark(for: step, at: 1), mark)
            XCTAssertNil(PlanProgress(steps: [step, step], runState: state).mark(for: step, at: 1))
        }
    }

    func testPlanEndWinsOverAStaleRunOrStepWithoutExposingAnUnconfirmedOutcome() {
        let empty = RunTimeline()
        let event = EventRecord(id: 1, runId: "r", ts: 1, kind: "run_finished",
                                data: ["status": .string("failed"), "end_reason": .string("partial")])
        let stray = EventRecord(id: 2, runId: "r", ts: 2, kind: "fixture", data: [:])
        let ended = empty.adding(stray)?.adding(event)
        XCTAssertNil(empty.finishedEvent)
        XCTAssertEqual(ended?.finishedEvent, event)
        XCTAssertEqual(PlanRunState(status: "running", reason: nil, live: true, finished: ended?.finishedEvent, parentRunId: nil), .partial)
        XCTAssertEqual(PlanRunState(status: "cancelled", reason: nil, live: false, finished: event, parentRunId: nil), .cancelled)
        XCTAssertEqual(PlanRunState(status: "running", reason: nil, live: false, finished: nil, parentRunId: nil), .unknown)
        XCTAssertEqual(PlanRunState(status: "future", reason: nil, live: true, finished: nil, parentRunId: nil), .unknown)
        let reasons: [(String, PlanRunState)] = [("unverified", .unverified), ("partial", .partial), ("goal_check_unavailable", .done), ("other", .failed), ("owner_wait", .waiting)]
        for (reason, state) in reasons {
            XCTAssertEqual(PlanRunState(status: "failed", reason: reason, live: false, finished: nil, parentRunId: nil), state)
        }
        let waiting = EventRecord(id: 3, runId: "r", ts: 3, kind: "run_finished", data: ["status": .string("done"), "waiting": .bool(true)])
        XCTAssertEqual(PlanRunState(status: "running", reason: nil, live: true, finished: waiting, parentRunId: nil), .waiting)
        let blank = EventRecord(id: 4, runId: "r", ts: 4, kind: "run_finished", data: ["waiting": .bool(true)])
        XCTAssertEqual(PlanRunState(status: "running", reason: nil, live: true, finished: blank, parentRunId: nil), .unknown)
    }

    func testPlanAndEndAgreeWhenTheFailureNeedsTheOwner() {
        let needed = EventRecord(id: 1, runId: "r", ts: 1, kind: "run_finished",
                                 data: ["status": .string("failed"), "needs": .string("Choose a date.")])
        for state: String in ["running", "failed"] {
            XCTAssertEqual(PlanRunState(status: state, reason: nil, live: true, finished: needed, parentRunId: nil), .waiting)
        }
        XCTAssertEqual(PlanRunState(status: "failed", reason: nil, live: false, finished: needed, parentRunId: nil), .waiting)
        XCTAssertEqual(PlanRunState(status: "cancelled", reason: nil, live: true, finished: needed, parentRunId: nil), .cancelled)
        let stopped = EventRecord(id: 3, runId: "r", ts: 3, kind: "run_finished",
                                  data: ["status": .string("cancelled"), "needs": .string("Choose a date.")])
        XCTAssertEqual(PlanRunState(status: "running", reason: nil, live: true, finished: stopped, parentRunId: nil), .cancelled)
        let ordinary = EventRecord(id: 4, runId: "r", ts: 4, kind: "run_finished", data: ["status": .string("failed")])
        XCTAssertEqual(PlanRunState(status: "running", reason: nil, live: true, finished: ordinary, parentRunId: nil), .failed)
        XCTAssertEqual(PlanRunState(status: "failed", reason: nil, live: true, finished: needed, parentRunId: "parent"), .failed)
        let limit = EventRecord(id: 2, runId: "r", ts: 2, kind: "run_finished",
                                data: ["status": .string("failed"), "needs": .string("Choose a date."),
                                       "error": .object(["kind": .string("plan_limit")])])
        XCTAssertEqual(PlanRunState(status: "failed", reason: nil, live: true, finished: limit, parentRunId: nil), .failed)
    }

    /// The folded line of a helper's report (item 2899): the bot's name when a bot's reply is the report, else "A helper";
    /// never the note's words to the model.
    func testAHelperReportsLineNamesTheBotThatWroteIt() {
        XCTAssertEqual(helperReportHead(HelperReport(report: "Done.", agentId: nil, agentName: nil)), "A helper reported back")
        XCTAssertEqual(helperReportHead(HelperReport(report: "Done.", agentId: "agt_1", agentName: "X Radar")), "X Radar reported back")
    }

    /// A press the owner's own Stop dropped on the phone is not laid at the Mac's door (item 3889).
    func testAPressDroppedByAStopSaysSo() throws {
        let press = OutboxItem(id: "k", action: .resumeQueue(thread: "thr_1"), createdAt: 0)
        XCTAssertEqual(refusedDoingWords(try XCTUnwrap(RefusedDoing(press, failure: .heldByStop))), "That did not go through: you pressed Stop first")
    }

    func testApprovalTargetShowsInvisibleFormatting() {
        XCTAssertEqual(
            reviewedApprovalText("Türkçe\u{202E}中文\u{00AD}\u{E0100}"),
            "Türkçe<U+202E>中文<U+00AD><U+E0100>"
        )
    }

    func testOneDurationShapeWithoutAbbreviationDots() {
        XCTAssertEqual(durationWords(2475, locale: turkish), "41 dk 15 sn")
        XCTAssertEqual(durationWords(134, locale: turkish), "2 dk 14 sn")
        XCTAssertEqual(durationWords(20, locale: turkish), "20 sn")
        XCTAssertEqual(durationWords(6443, locale: turkish), "1 sa 47 dk 23 sn")
        XCTAssertEqual(durationWords(2475, locale: english), "41m 15s")
        XCTAssertFalse(elapsedWords(from: Date(timeIntervalSince1970: 0), to: Date(timeIntervalSince1970: 20)).contains("."), "no abbreviation dot")
    }

    func testTheFoldSaysHowLongAndWhatInTheOwnersLanguage() {
        let fold: WorkFold = WorkFold(id: "f", seconds: 134, tally: WorkTally(counts: [.read: 3, .command: 2], failed: 0), items: [], startsOpen: false)
        XCTAssertEqual(foldWords(fold, locale: turkish), "2 dk 14 sn çalıştı")
        XCTAssertEqual(foldWords(fold, locale: english), "Worked for 2m 14s", "how long only, no counts (item 1904)")
    }

    /// Item 3802: the line under a chat's name says the work, unless the chat below says it better; else who it is.
    func testTheHeadersLineSaysTheWorkElseWhoTheBotIs() throws {
        let writing: MascotAtWork = MascotAtWork(.writing, line: .none)
        let kept: MascotAtWork = MascotAtWork(.waitingForYou, line: .none)
        XCTAssertEqual(headerLine(atWork: writing, team: nil, role: "Finds leads"), writing.words)
        XCTAssertEqual(headerLine(atWork: kept, team: nil, role: "Finds leads"), "Finds leads")
        XCTAssertEqual(headerLine(atWork: nil, team: ["Scout"], role: "Your assistant"), "Scout")
        XCTAssertNil(headerLine(atWork: nil, team: nil, role: ""))
        let bare: TeamSummary = try JSONDecoder().decode(TeamSummary.self, from: Data(#"{"record":{"id":"team_1","name":"Desk","purpose":""},"home":null}"#.utf8))
        XCTAssertNil(headerLine(atWork: nil, team: groupNames(bare), role: "Your assistant"), "a group whose bots are not known is not its lead")
    }

    /// Item 3620: the box names the bot it writes to, in Turkish with the name's own dative suffix — back and front
    /// vowels, the buffer `y` after a vowel, the last word of a longer name, a number by its last spoken word and a
    /// name with no vowel by its letters' names.
    func testTheBoxNamesTheBotWithItsTurkishSuffix() {
        XCTAssertEqual(messagePlaceholder("Dot", locale: turkish), "Dot'a yaz")
        XCTAssertEqual(messagePlaceholder("Scout", locale: turkish), "Scout'a yaz")
        XCTAssertEqual(messagePlaceholder("Vesper", locale: turkish), "Vesper'e yaz")
        XCTAssertEqual(messagePlaceholder("Elif", locale: turkish), "Elif'e yaz")
        XCTAssertEqual(messagePlaceholder("Nova", locale: turkish), "Nova'ya yaz")
        XCTAssertEqual(messagePlaceholder("Ece", locale: turkish), "Ece'ye yaz")
        XCTAssertEqual(messagePlaceholder("İnci", locale: turkish), "İnci'ye yaz")
        XCTAssertEqual(messagePlaceholder("Irmak", locale: turkish), "Irmak'a yaz")
        XCTAssertEqual(messagePlaceholder("X Radar", locale: turkish), "X Radar'a yaz")
        XCTAssertEqual(messagePlaceholder("Research Desk", locale: turkish), "Research Desk'e yaz")
        XCTAssertEqual(messagePlaceholder("Brr", locale: turkish), "Brr'ye yaz", "no vowel: said by its letters, be re re")
        XCTAssertEqual(messagePlaceholder("Ece2", locale: turkish), "Ece2'ye yaz", "a number by its last word, iki")
        XCTAssertEqual(messagePlaceholder("T3", locale: turkish), "T3'e yaz", "te üç")
        XCTAssertEqual(messagePlaceholder("Bot 6", locale: turkish), "Bot 6'ya yaz", "altı")
        XCTAssertEqual(messagePlaceholder("Agent 10", locale: turkish), "Agent 10'a yaz", "on")
        XCTAssertEqual(messagePlaceholder("R2D20", locale: turkish), "R2D20'ye yaz", "yirmi")
        XCTAssertEqual(messagePlaceholder("X100", locale: turkish), "X100'e yaz", "yüz")
        XCTAssertEqual(messagePlaceholder("Bot 100000", locale: turkish), "Bot 100000'e yaz", "yüz bin")
        XCTAssertEqual(messagePlaceholder("Bot 1000000", locale: turkish), "Bot 1000000'a yaz", "bir milyon")
        XCTAssertEqual(messagePlaceholder("Bot 1000001", locale: turkish), "Bot 1000001'e yaz", "bir milyon bir")
        XCTAssertEqual(messagePlaceholder("Bot 1000000000", locale: turkish), "Bot 1000000000'a yaz", "bir milyar")
        XCTAssertEqual(messagePlaceholder("Bot 000", locale: turkish), "Bot 000'a yaz", "sıfır")
        XCTAssertEqual(messagePlaceholder("Box", locale: turkish), "Box'a yaz")
        XCTAssertEqual(messagePlaceholder("Scout", locale: english), "Message Scout")
        XCTAssertEqual(messagePlaceholder("Dot", locale: english), "Message Dot")
    }

    func testFindInChatSearchesTheWordsOfTheChatNotTheToolOutput() {
        let items: [TranscriptItem] = [
            .owner(id: "u:1", text: "Book the garage", delivery: nil, files: []),
            .tool(ToolEntry(id: "t:1", tool: "shell", kind: .command, target: "garage", args: "", output: "garage", state: .done, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)),
            .answer(id: "a:1", text: "The GARAGE is booked", writing: false, endedAt: 2),
        ]
        XCTAssertEqual(findMatches(items, words: "garage"), ["u:1", "a:1"], "case does not matter; a tool's output is not searched")
        XCTAssertEqual(findMatches(items, words: "  "), [], "empty words find nothing")
        let fold: WorkFold = WorkFold(
            id: "f:run_a", seconds: 12, tally: WorkTally(counts: [:], failed: 0), items: [.thought(id: "th:1", text: "Which garage is open on Friday", live: false)], startsOpen: false)
        XCTAssertEqual(findMatches([.work(fold)], words: "friday"), ["f:run_a"], "a finished run's folded thought is found, at its fold")
    }

    /// Item 3577: a message find lands at the block the snippet came from, not merely the first block holding the
    /// search's word; a file find lands at the message carrying it, else at its run's answer or owner message.
    func testAFindLandsAtItsMessageAndAFileAtTheMessageCarryingIt() {
        let items: [TranscriptItem] = [
            .answer(id: "r:1", text: "Your Tuesday and Thursday afternoons are free", writing: false, endedAt: nil),
            .owner(id: "u:2", text: "Book me the dentist for next week, afternoons if you can.", delivery: nil, files: []),
        ]
        XCTAssertEqual(
            findBlock(items, word: "afternoons", snippet: "Book me the dentist for next week, [afternoons] if you can."), "u:2",
            "the snippet picks its own message, not the first block holding the word")
        XCTAssertNil(findBlock(items, word: "afternoons", snippet: "An older message that [afternoons] was in."), "no loaded block holds the message")
        XCTAssertEqual(fileFindAnchors(runId: "run_a", attachmentId: nil, items: items), ["r:run_a", "u:run_a"], "a made file opens at its run's answer")
        let attached: AttachedFile = try! JSONDecoder().decode(AttachedFile.self, from: Data(#"{"id":"att_1","name":"a.pdf","kind":"file","size":5}"#.utf8))
        let withFile: [TranscriptItem] = [
            .answer(id: "r:run_a", text: "Done", writing: false, endedAt: nil),
            .owner(id: "s:7", text: "Here it is", delivery: nil, files: [attached]),
        ]
        XCTAssertEqual(
            fileFindAnchors(runId: "run_a", attachmentId: "att_1", items: withFile), ["s:7", "r:run_a", "u:run_a"],
            "an attachment opens at the message carrying it first")
    }

    func testConsecutiveStepsStackAsOneTightBlock() {
        let tool: (String) -> TranscriptItem = { id in
            .tool(ToolEntry(id: id, tool: "shell", kind: .command, target: "ls", args: "", output: "", state: .done, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil))
        }
        let thought: TranscriptItem = .thought(id: "th:1", text: "Look at the diff first.", live: false)
        let blocks: [TranscriptBlock] = TranscriptBlock.of([thought, tool("t:1"), tool("t:2"), .answer(id: "a:3", text: "x", writing: false, endedAt: nil), tool("t:4")])
        // Item 1769: a thought is a row of the stretch it opens, with no gap of its own (the owner's shot of the gaps).
        XCTAssertEqual(blocks.map(\.id), ["steps:th:1", "a:3", "steps:t:4"])
    }

    func testEveryToolRowStartsWithACapitalAndDotsOwnToolsSayAPhrase() {
        let entry: (String, String) -> ToolEntry = { tool, target in
            ToolEntry(id: "t", tool: tool, kind: ToolKind.of(tool), target: target, args: "", output: "", state: .done, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        }
        // In the simulator's language: the phrases are the web's, English or Turkish.
        XCTAssertEqual(toolLine(entry("finish", "")), dotToolWords("finish"))
        XCTAssertEqual(toolLine(entry("use_tools", "")), dotToolWords("use_tools"))
        XCTAssertEqual(toolLine(entry("schedule_list", "schedules")), (dotToolWords("schedule_list") ?? "") + " · schedules")
        XCTAssertEqual(toolLine(entry("memory_search", "deploy")), (dotToolWords("memory_search") ?? "") + " · deploy", "a note search is Dot's, not a file search")
        for tool in ["finish", "use_tools", "work_orders", "schedule_list", "react", "draft_reply", "mcp__x__y"] {
            let line: String = toolLine(entry(tool, ""))
            XCTAssertEqual(line.first.map { String($0).uppercased() }, line.first.map(String.init), "\(tool) starts with a capital: \(line)")
        }
        XCTAssertEqual(toolLine(entry("draft_reply", "")), "Draft reply", "a name with no phrase reads as a sentence")
        XCTAssertEqual(toolLine(entry("mcp__microsoft-learn__search", "")), "Microsoft Learn · Search")
        XCTAssertTrue(isDotTool(entry("work_orders", "")))
        XCTAssertFalse(isDotTool(entry("delegate", "fix it")), "a delegated task wears the hammer")
        XCTAssertEqual(toolSymbol(.helper), "hammer")
        XCTAssertFalse(isDotTool(entry("shell", "ls")))
    }

    /// Item 2451, in the simulator's language: a work order that came back names its agent and its title, and says how it
    /// ended.
    func testAWorkOrdersReportSaysWhatHappened() {
        let report: (String) -> WorkReport = { ended in
            WorkReport(
                orderId: "wo_1", orderTitle: "How a local voice session can be a Dot chat", agent: "Research Desk", agentId: nil, endedAs: ended,
                report: "x", tainted: true, attemptRunId: nil)
        }
        let heads: [String] = ["done", "failed", "cancelled", "handed_back", "stuck"].map { workReportHead(report($0)) }
        for head in heads {
            XCTAssertTrue(head.hasPrefix("Research Desk "), head)
            XCTAssertTrue(head.contains(shortTitle("How a local voice session can be a Dot chat")), head)
            XCTAssertFalse(head.contains("wo_1") || head.contains("[Note from Dot"), head)
        }
        XCTAssertEqual(Set(heads).count, heads.count, "each ending says itself: \(heads)")
    }

    /// Item 2452, in the simulator's language: a `delegate` Dot's rule sent to the team says another thing than a helper
    /// that failed.
    func testASteeredHelperIsNotAFailedOne() {
        let helper: (DotEngine.ToolState) -> ToolEntry = { state in
            ToolEntry(id: "d", tool: "delegate", kind: .helper, target: "Check the slots", args: "", output: "", state: state, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        }
        XCTAssertTrue(toolLine(helper(.steered)).hasSuffix(": Check the slots"), toolLine(helper(.steered)))
        XCTAssertNotEqual(toolLine(helper(.steered)), toolLine(helper(.failed)))
    }

    func testWordsArriveAtASteadyPaceAndTheNewestFadeIn() {
        // Item 1769: a bunch of 300 characters from the stream spreads over about a second, never in one frame.
        var shown: Int = 0
        var frames: Int = 0
        while shown < 300 {
            shown = revealStep(shown: shown, target: 300, seconds: 1.0 / 60)
            frames += 1
        }
        XCTAssertGreaterThan(frames, 20, "spread over frames")
        XCTAssertLessThan(frames, 90, "caught up within a second and a half")
        XCTAssertEqual(revealStep(shown: 0, target: 1, seconds: 1.0 / 60), 1, "a short text shows within a frame")
        XCTAssertEqual(revealStep(shown: 5, target: 5, seconds: 1.0 / 60), 5, "nothing waits: nothing moves")
        let faded: AttributedString = fadedTail(AttributedString("The words arrive softly"), characters: 8)
        let colored: Int = faded.runs.filter { $0.foregroundColor != nil }.count
        XCTAssertEqual(colored, 4, "the newest eight characters in four steps")
        XCTAssertEqual(String(faded.characters), "The words arrive softly", "the words are kept")
        XCTAssertEqual(fadedTail(AttributedString("x"), characters: 0), AttributedString("x"))
    }

    func testConsecutiveCommandsThatEndedWellReadAsOneLine() {
        let command: (String, DotEngine.ToolState) -> TranscriptItem = { id, state in
            .tool(ToolEntry(id: id, tool: "shell", kind: .command, target: "ls", args: "", output: "", state: state, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil))
        }
        let read: TranscriptItem = .tool(ToolEntry(id: "r", tool: "read_file", kind: .read, target: "/a", args: "", output: "", state: .done, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil))
        let groups: [StepGroup] = StepGroup.of([command("c1", .done), command("c2", .done), read, command("c3", .done), command("c4", .failed), command("c5", .done), command("c6", .running)], alone: [])
        // Item 1909: consecutive calls that ended well are one line, of any kinds ("Ran 3 commands and read 1 file");
        // a failed one and one at work each stand alone, and so does a single one between them.
        XCTAssertEqual(groups.map(\.id), ["tools:c1", "c4", "c5", "c6"])
        guard case .tools(let entries) = groups[0] else { return XCTFail("a group first") }
        XCTAssertEqual(toolGroupWords(entries, locale: english), "Ran 3 commands and read 1 file")
        XCTAssertEqual(toolGroupWords(entries, locale: turkish), "3 komut çalıştırdı ve 1 dosya okudu")
        let search: ToolEntry = ToolEntry(id: "s", tool: "web_search", kind: .search, target: "x", args: "", output: "", state: .done, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        let other: ToolEntry = ToolEntry(id: "o", tool: "notify", kind: .other, target: "", args: "", output: "", state: .done, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        XCTAssertEqual(toolGroupWords([other, search], locale: english), "Used 1 tool and searched the web 1 time")
        XCTAssertEqual(groupSymbol([search, search]), toolSymbol(.search), "a group of one kind wears that kind's symbol")
        XCTAssertEqual(groupSymbol(entries), "hammer")
    }

    /// Item 4096: developer mode's one line of a stretch, and what its live line says.
    func testADeveloperStretchSaysWhatWasDone() {
        let call: (String, String, String, DotEngine.ToolState) -> TranscriptItem = { id, tool, target, state in
            .tool(ToolEntry(id: id, tool: tool, kind: ToolKind.of(tool), target: target, args: "", output: "", state: state, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil))
        }
        let thought: TranscriptItem = .thought(id: "th", text: "**Reading**\nFirst.\n**Checking the dates**\nThe 7th is free.", live: false)
        let commands: [TranscriptItem] = (1...5).map { call("c\($0)", "shell", "ls", .done) }
        let edits: [TranscriptItem] = [call("e1", "write_file", "/a", .done), call("e2", "write_file", "/b", .done), call("e3", "write_file", "/a", .done)]
        let reads: [TranscriptItem] = [call("r1", "read_file", "/x", .done), call("r2", "read_file", "/x", .done), call("o", "notify", "", .done)]
        let all: [TranscriptItem] = [reads[0]] + commands + edits + [reads[1], reads[2], thought]
        XCTAssertEqual(stretchWords(all, locale: english), "Ran 5 commands, edited 2 files and 3 other steps", "the changes first, a file once")
        XCTAssertEqual(stretchWords(all, locale: turkish), "5 komut çalıştırdı, 2 dosya düzenledi ve 3 adım daha")
        XCTAssertEqual(stretchWords(reads, locale: english), "Read 1 file and used 1 tool", "files read once, no rest with two kinds")
        XCTAssertEqual(stretchWords([call("m", "message_agent", "", .done), reads[0]], locale: english), "Handed over 1 job and read 1 file")
        XCTAssertEqual(stretchWords([thought, call("c", "shell", "npm test", .done)], locale: english), "Ran npm test", "one call says its row")
        XCTAssertEqual(stretchWords([thought], locale: english), "Checking the dates", "the newest heading")
        XCTAssertEqual(stretchWords([thought, thought, thought], locale: turkish), "Düşünce (×3)")
        XCTAssertEqual(thoughtHeadline("Compare `the` two dates. Then book."), "Compare the two dates")
        XCTAssertNil(liveThoughtHeadline("Compare the tw"), "half a sentence is not said")
        XCTAssertEqual(liveThoughtHeadline("Compare the two. Then bo"), "Compare the two")
        XCTAssertEqual(liveThoughtHeadline("Which one suits better?"), "Which one suits better?")
    }

    /// Item 4096: the stretch at work is the live line, a helper's call keeps its row, and nothing else stands under them.
    func testADeveloperStretchAtWorkIsTheLiveLine() {
        let call: (String, String, DotEngine.ToolState) -> TranscriptItem = { id, tool, state in
            .tool(ToolEntry(id: id, tool: tool, kind: ToolKind.of(tool), target: "", args: "", output: "", state: state, images: [], startedAt: 0, endedAt: nil, waitsAwayUpTo: nil))
        }
        let rows: [TranscriptItem] = [
            call("f", "read_file", .done), call("d", "delegate", .done), call("s", "shell", .running), call("r", "read_file", .running),
        ]
        let parts: [FlowPart] = FlowPart.of(rows, live: true)
        XCTAssertEqual(parts.map(\.id), ["stretch:f", "d", "stretch:s"], "a helper's call ends the stretch before it, and no row changes its place")
        XCTAssertEqual(parts.map(\.saysACallAtWork), [false, false, true])
        XCTAssertEqual(
            FlowPart.of(rows, live: false).map(\.id), ["stretch:f", "d", "s", "r"],
            "a call that waits for the owner's yes stands alone, and no line counts it as done")
        XCTAssertEqual(FlowStretch(steps: [rows[0], rows[2]]).ended, [rows[0]], "nor does the line of an open stretch")
        XCTAssertEqual(FlowStretch(steps: Array(rows.suffix(2))).atWork?.id, "s", "a read gives way to another running tool")
        let now: WorkNow = .tool(HelperStep(tool: "shell", target: "ls", line: "", at: 0))
        let blocks: [TranscriptBlock] = TranscriptBlock.of(rows)
        XCTAssertEqual(flowWorkLine(now, line: .live, blocks: blocks), .stretch("steps:f"))
        XCTAssertEqual(flowWorkLine(.thinking, line: .live, blocks: blocks), .live)
        XCTAssertEqual(flowWorkLine(now, line: .none, blocks: blocks), .none)
        XCTAssertEqual(flowWorkLine(now, line: .live, blocks: TranscriptBlock.of([call("d", "delegate", .running)])), .none, "the helper's row says it")
        XCTAssertEqual(flowWorkLine(now, line: .live, blocks: []), .live, "Hide all has no stretch")
    }

    /// Item 4096: with no mode picked, developer mode shows the steps and a plain chat hides them; a picked one stands.
    func testDeveloperModeShowsTheStepsUntilAModeIsPicked() {
        XCTAssertEqual(DotEngine.ToolCallMode.picked(nil, developerMode: true), .showAll)
        XCTAssertEqual(DotEngine.ToolCallMode.picked(nil, developerMode: false), .hideAll)
        XCTAssertEqual(DotEngine.ToolCallMode.picked("zen", developerMode: true), .zen)
    }

    /// Item 4096: the run's line and a summary's, in the owner's words.
    func testDeveloperRunAndSummaryLines() {
        let at: Date = Date(timeIntervalSince1970: 180)
        XCTAssertEqual(runLineWords(.working(since: 100), now: at, locale: turkish), "Çalışıyor · 1 dk 20 sn")
        XCTAssertEqual(runLineWords(.worked(seconds: 80), now: at, locale: turkish), "1 dk 20 sn çalıştı")
        XCTAssertEqual(runLineWords(.stopped(seconds: 80), now: at, locale: turkish), "1 dk 20 sn sonra durdurdun")
        XCTAssertEqual(runLineWords(.continued(seconds: 40), now: at, locale: english), "Continued for 40s")
        XCTAssertEqual(compactionWords(before: 182_000, after: 24_000, locale: turkish), "Bağlam özetlendi · 182k → 24k token")
        XCTAssertEqual(compactionWords(before: nil, after: nil, locale: english), "Context compacted")
    }

    /// Item 3999: what the opened work says while the run writes it. A helper stands alone between the groups, a thought
    /// is one line of its words, a picture shows once, and no picture of a strip is too wide or too narrow for a phone.
    func testTheOpenedWorkReadsAsLinesAndShowsItsPictures() {
        let step: (String, String, DotEngine.ToolKind, [String]) -> ToolEntry = { id, tool, kind, images in
            ToolEntry(id: id, tool: tool, kind: kind, target: "x", args: "", output: "", state: .done, images: images, startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        }
        let read: ToolEntry = step("r", "read_file", .read, ["a.png", "b.png"])
        let made: ToolEntry = step("m", generatedPictureTool, .other, ["c.png"])
        let helper: ToolEntry = step("h", "delegate", .helper, [])
        XCTAssertEqual(StepGroup.of([.tool(read), .tool(made), .tool(helper), .tool(read)], alone: []).map(\.id), ["tools:r", "h", "r"])
        // Item 4375: a step the owner opened keeps its own row as the next one ends beside it.
        XCTAssertEqual(StepGroup.of([.tool(read), .tool(made)], alone: ["r"]).map(\.id), ["r", made.id])
        XCTAssertEqual(stepPictures([read, made, read], leavesMade: false), ["a.png", "b.png", "c.png"])
        XCTAssertEqual(stepPictures([read, made], leavesMade: true), ["a.png", "b.png"], "the answer's own strip has the made one")

        XCTAssertEqual(thoughtPreview("\n**The price** is pale.\nI'll darken it.", live: false), "The price is pale.")
        XCTAssertEqual(thoughtPreview("First line.\nSecond line.\nThe thi", live: true), "Second line.", "the newest whole line")
        XCTAssertNil(thoughtPreview("Half a li", live: true))
        // Item 4009: read from the end it needs; the answers are the ones the whole-text read gave.
        XCTAssertEqual(thoughtPreview("First line.\n\n\n", live: true), "First line.", "empty whole lines at the end")
        XCTAssertEqual(thoughtPreview("First line.\nSecond line.\n", live: true), "Second line.")
        XCTAssertNil(thoughtPreview("\n\nHalf a li", live: true))
        XCTAssertNil(thoughtPreview("  \n\n", live: false))
        XCTAssertEqual(thoughtPreview("  \n**Only** this.\nMore.", live: false), "Only this.")

        XCTAssertEqual(ThumbSize.made.width(of: CGSize(width: 3000, height: 1000)), 148 * 1.43, accuracy: 0.01)
        XCTAssertEqual(ThumbSize.made.width(of: CGSize(width: 100, height: 1000)), 74)
        XCTAssertEqual(ThumbSize.made.width(of: CGSize(width: 100, height: 100)), ThumbSize.made.height)
        XCTAssertEqual(ThumbSize.alone.width(of: CGSize(width: 1600, height: 1000)), 192 * 1.6, accuracy: 0.01, "one alone keeps its shape")
    }

    /// Item 3999: a call goes by the few words its model gave it.
    func testACommandGoesByTheWordsItsModelGaveIt() {
        let command: ToolEntry = ToolEntry(
            id: "c", tool: "shell", kind: .command, target: "pytest -q", args: "", output: "", state: .done, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        XCTAssertEqual(toolLine(command.saying(command: "pytest -q", title: "Run the policy tests")), "Run the policy tests")
        XCTAssertNotEqual(toolLine(command), "")
        XCTAssertEqual(workLineWords(.tool(HelperStep(tool: "shell", target: "pytest -q", line: "Run the policy tests", at: 0)), wordsInSight: true), "Run the policy tests")
    }

    /// Item 3999: a command that went well shows what it wrote; one that failed keeps the line that says how.
    func testACommandsCardLeavesOutTheLineOfASuccess() {
        XCTAssertEqual(commandSaid("[exit 0 in 52.0s]\n42 passed"), "42 passed")
        XCTAssertEqual(commandSaid("[exit 0 in 0.1s]"), "")
        XCTAssertEqual(commandSaid("[exit 1 in 0.1s]\nno such file"), "[exit 1 in 0.1s]\nno such file")
    }

    /// Item 1932: a line that waits on the owner or for a stop is still; only work shimmers (the asks scene held the
    /// phone at 100 % CPU redrawing "Waiting for you" thirty to sixty times a second).
    func testOnlyWorkShimmers() {
        XCTAssertFalse(workLineMoves(.waitingForYou))
        XCTAssertFalse(workLineMoves(.stopping))
        XCTAssertTrue(workLineMoves(.thinking))
        XCTAssertTrue(workLineMoves(.typing))
    }

    /// Item 2760 (the owner's shots of 2026-12-07): a helper's row names who works on it, the bot's name or a plain
    /// helper's role word, never its provider or model.
    func testAHelpersRowNamesWhoWorksOnItNeverItsEngine() {
        func helper(_ name: String?) -> HelperView {
            HelperView(
                runId: "a", parentRunId: "r", threadId: "ta", agentId: name == nil ? nil : "agent_scout", agentName: name,
                title: "Work order: Check the launch date", status: "running", startedAt: 0, finishedAt: nil, provider: "anthropic",
                model: "claude-sonnet-5-5", effort: "high", step: nil, blocking: true, stop: "")
        }
        let named: HelperRowFacts = helperRowFacts(helper("Sitcom Writer-Director"), stopsAsked: [])
        XCTAssertEqual(helperName(named), "Sitcom Writer-Director")
        XCTAssertEqual(named.actorId, "agent_scout", "the bot's face")
        let plain: HelperRowFacts = helperRowFacts(helper(nil), stopsAsked: [])
        XCTAssertEqual(helperName(plain), String(localized: "helper.role", defaultValue: "Helper", comment: "Helper row: who works on a helper that is no bot of the owner's"))
        XCTAssertEqual(plain.actorId, "a", "a plain helper wears its run's face")
        for facts in [named, plain] {
            let said: String = [helperName(facts), facts.title].joined(separator: " ")
            XCTAssertFalse(said.contains("anthropic") || said.contains("Anthropic") || said.contains("claude-sonnet"), said)
        }
    }

    /// Item 2896: the Agents sheet of a group chat says how many members work at once, only while two or more do; a member
    /// that ended, or whose Stop was pressed, is not one of them.
    func testAGroupChatsAgentsSheetSaysHowManyMembersWorkAtOnce() {
        func member(_ run: String, _ status: String) -> HelperView {
            HelperView(
                runId: run, parentRunId: "lead", threadId: "t\(run)", agentId: "agent_\(run)", agentName: run, title: "Part \(run)", status: status,
                startedAt: 0, finishedAt: nil, provider: "anthropic", model: "claude-sonnet-5-5", effort: nil, step: nil, blocking: false, stop: "")
        }
        XCTAssertNil(membersTogetherWords([]))
        XCTAssertNil(membersTogetherWords([member("a", "running")]), "one member at work needs no such line")
        XCTAssertNil(membersTogetherWords([member("a", "running"), member("b", "done")]), "an ended member is not at work")
        let three: [HelperView] = [member("a", "running"), member("b", "running"), member("c", "queued")]
        let count: Int = three.count
        XCTAssertEqual(membersTogetherWords(three), String(localized: "\(count) members are working at the same time", comment: "Agents sheet of a group chat: over the rows, how many of the team's members work at once; the argument is how many"))
        XCTAssertNil(membersTogetherWords(three, stopsAsked: ["a", "b"]), "members being stopped no longer work")
    }

    /// Item 1931 and the owner's report of 2026-11-27: only a lasting problem is told, never a reconnection that mends or
    /// a chat being brought up to date.
    func testTheCapsulesLinkLineIsALastingProblemOnly() {
        let known: LinkLine = LinkLine(lastContact: 1_700_000_000)
        XCTAssertEqual(linkLine(transport: .offline, lastContact: known.lastContact), known)
        XCTAssertEqual(linkLine(transport: .reconnecting(attempt: 2), lastContact: known.lastContact), known)
        XCTAssertNil(linkLine(transport: .up, lastContact: known.lastContact))
        XCTAssertNil(linkLine(transport: .connecting, lastContact: known.lastContact))
        XCTAssertNil(linkLine(transport: .keyRefused, lastContact: known.lastContact))
        XCTAssertEqual(linkLine(transport: .offline, lastContact: nil), LinkLine(lastContact: nil))
        XCTAssertEqual(linkLineDelay, .seconds(5), "a problem shows once it lasted a few seconds")
    }

    /// Item 3593: Home's line shows while the Mac is out of reach. With no failure it follows the link line itself
    /// (offline or reconnecting, past the delay); an unreachable failure while offline or reconnecting puts the
    /// line in the failure banner's place at once, and any other failure keeps the banner and hides the line.
    func testHomesLinkLineShowsOnlyWhileTheMacIsOutOfReach() {
        let link: LinkLine = LinkLine(lastContact: nil)
        let rest: String = String(
            localized: "Saved chats open, and what you write waits here. Check that your Mac is awake and Dot is running.",
            comment: "Home, while the Mac is unreachable: what still works and the one next step, after the unreachable words")
        let words: String = link.words + ". " + rest
        XCTAssertEqual(
            homeLinkLine(transport: .offline, visibleLink: link, lastContact: nil, failure: nil),
            HomeLinkLine(words: words, bannerShows: false))
        XCTAssertEqual(
            homeLinkLine(transport: .reconnecting(attempt: 2), visibleLink: link, lastContact: nil, failure: nil),
            HomeLinkLine(words: words, bannerShows: false))
        XCTAssertEqual(
            homeLinkLine(transport: .reconnecting(attempt: 1), visibleLink: nil, lastContact: nil, failure: nil),
            HomeLinkLine(words: nil, bannerShows: false), "within the delay, nothing shows")
        XCTAssertEqual(
            homeLinkLine(transport: .offline, visibleLink: nil, lastContact: nil, failure: nil),
            HomeLinkLine(words: nil, bannerShows: false))
        XCTAssertEqual(
            homeLinkLine(transport: .up, visibleLink: link, lastContact: nil, failure: nil),
            HomeLinkLine(words: nil, bannerShows: false), "the link back takes the line away")
        XCTAssertEqual(
            homeLinkLine(transport: .connecting, visibleLink: link, lastContact: nil, failure: nil),
            HomeLinkLine(words: nil, bannerShows: false))
        // The banner's place: an unreachable Mac is the line's own case, delay or no delay.
        XCTAssertEqual(
            homeLinkLine(transport: .offline, visibleLink: nil, lastContact: nil, failure: .unreachable),
            HomeLinkLine(words: words, bannerShows: false), "the line takes the banner's place")
        XCTAssertEqual(
            homeLinkLine(transport: .reconnecting(attempt: 1), visibleLink: nil, lastContact: nil, failure: .notDotsAnswer),
            HomeLinkLine(words: words, bannerShows: false))
        XCTAssertEqual(
            homeLinkLine(transport: .offline, visibleLink: link, lastContact: nil, failure: .unreachable),
            HomeLinkLine(words: words, bannerShows: false))
        // Any other failure keeps the banner, and the line stands back.
        XCTAssertEqual(
            homeLinkLine(transport: .offline, visibleLink: link, lastContact: nil, failure: .keyRefused),
            HomeLinkLine(words: nil, bannerShows: true), "a refused key keeps the banner")
        XCTAssertEqual(
            homeLinkLine(transport: .offline, visibleLink: link, lastContact: nil, failure: .other("HTTP 500")),
            HomeLinkLine(words: nil, bannerShows: true), "a server error keeps the banner")
        XCTAssertEqual(
            homeLinkLine(transport: .up, visibleLink: nil, lastContact: nil, failure: .unreachable),
            HomeLinkLine(words: nil, bannerShows: true), "reachable transport, failed read: the banner says it")
    }

    /// Item 1996: the live picture's caption says a call with the work log's mark and words.
    func testTheLiveCaptionSaysACallAsTheWorkLogDoes() {
        let call: HelperStep = HelperStep(tool: "browser_open", target: "https://dentist.example/booking", line: "", at: 0)
        let row: ToolEntry = ToolEntry(
            id: "t:1", tool: "browser_open", kind: .web, target: "https://dentist.example/booking", args: "", output: "", state: .running, images: [],
            startedAt: 0, endedAt: nil, waitsAwayUpTo: nil)
        XCTAssertEqual(toolLine(captionEntry(call)), toolLine(row))
        XCTAssertEqual(toolSymbol(captionEntry(call).kind), toolSymbol(row.kind))
        XCTAssertEqual(toolSymbol(captionEntry(HelperStep(tool: "desktop_act", target: "", line: "", at: 0)).kind), "cursorarrow.click")
    }

    /// Item 2659: a desktop batch that waits for the owner to step away from the Mac says why on its row, in minutes,
    /// while it waits; a finished one says what it was again.
    func testADesktopBatchThatWaitsForTheOwnerSaysSoOnItsRow() {
        let waiting: ToolEntry = ToolEntry(
            id: "t:d1", tool: "desktop_act", kind: .screen, target: "Relay Chat", args: "", output: "", state: .running, images: [], startedAt: 0,
            endedAt: nil, waitsAwayUpTo: 119.6)
        // In the simulator's language, as the app's other rows: English "Waiting until you leave the Mac (up to 2 min)".
        let upTo: (Int) -> String = { minutes in
            String(localized: "Waiting until you leave the Mac (up to \(minutes) min)", comment: "Tool row: a desktop step needs the Mac's own pointer or keyboard and waits until the owner leaves the Mac; the argument is the most minutes it waits")
        }
        XCTAssertEqual(toolLine(waiting), upTo(2))
        XCTAssertEqual(toolLine(waiting.waitingAway(20)), upTo(1), "never 0 minutes")
        XCTAssertEqual(toolLine(waiting.waitingAway(nil)), toolLine(captionEntry(HelperStep(tool: "desktop_act", target: "Relay Chat", line: "", at: 0))))
    }

    /// Item 3559 (issue #2879): the waiting line names what the wait checks. A step's own meaningful line stands; a
    /// generic one ("Working") or none falls to the call's target, cut to 90 characters from the middle; with neither
    /// the line says it waits for a condition.
    func testAWaitNamesWhatItWaitsOnNeverJustWorking() {
        let line: (String) -> String = { String(localized: "Waiting · \($0)", comment: "Waiting line: the run waits on something; the argument says on what") }
        let working: String = String(localized: "Working", comment: "Status word: a run is at work")
        for generic in ["", working, working + "…", "Working", "Working…"] {
            let step: HelperStep = HelperStep(tool: "wait_until", target: "test -f /tmp/export.done", line: generic, at: 0)
            XCTAssertEqual(waitingWords(step), line("test -f /tmp/export.done"), "a generic line (\(generic)) names its command")
        }
        let named: HelperStep = HelperStep(tool: "wait_until", target: "test -f /tmp/export.done", line: "Watching pull request #554", at: 0)
        XCTAssertEqual(waitingWords(named), line("Watching pull request #554"), "the step's own line stands when it says what it waits on")
        let condition: String = String(localized: "Waiting for a condition", comment: "Tool row: a wait_until step at work")
        XCTAssertEqual(
            waitingWords(HelperStep(tool: "wait_until", target: "", line: "", at: 0)), condition,
            "with nothing to name it says it waits for a condition, once")
        XCTAssertNil(waitingWords(HelperStep(tool: "shell", target: "ls", line: "", at: 0)), "only a wait puts the waiting line")
        let long: String = String(repeating: "a", count: 120)
        XCTAssertEqual(waitingWords(HelperStep(tool: "wait_until", target: long, line: working, at: 0)), line(middleCut(long, 90)))
    }

    func testCompactWorkLineKeepsTheCommandInTheSteps() {
        let step = HelperStep(tool: "shell", target: "sleep 20", line: "", at: 0)
        XCTAssertEqual(
            workLineWords(.tool(step), wordsInSight: true),
            String(localized: "Working", comment: "Status word: a run is at work"))
        let row: ToolEntry = ToolEntry(
            id: "t:1", tool: "shell", kind: .command, target: step.target, args: "", output: "",
            state: .running, images: [], startedAt: 0, endedAt: nil, waitsAwayUpTo: nil)
        XCTAssertTrue(toolLine(row).contains("sleep 20"))
    }

    /// Item 2002: work handed to a helper is said in plain words with the helper's title, in the phone's language;
    /// never "delegate", "child" or "subagent".
    func testHandedWorkIsSaidInPlainWords() {
        let banned: [String] = ["delegat", "subagent", "child", "alt ajan", "devret"]
        let goal: String = "Check the dentist's free slots. Then say which suit."
        let line: String = callPhrase(HelperStep(tool: "delegate", target: goal, line: "", at: 0))
        XCTAssertTrue(line.contains("Check the dentist's free slots"), line)
        XCTAssertFalse(line.contains("Then say"), "the helper's short title, not its whole goal: \(line)")
        let rows: [String] = [
            toolLine(ToolEntry(id: "d", tool: "delegate", kind: .helper, target: goal, args: "", output: "", state: .running, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)),
            toolLine(ToolEntry(id: "d", tool: "delegate", kind: .helper, target: goal, args: "", output: "", state: .done, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)),
            toolLine(ToolEntry(id: "d", tool: "delegate", kind: .helper, target: goal, args: "", output: "", state: .failed, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)),
        ]
        for words in [line, callPhrase(HelperStep(tool: "delegate", target: "", line: "", at: 0)), dotToolWords("delegate") ?? ""] + rows {
            for word in banned { XCTAssertFalse(words.lowercased().contains(word), "\(word) in \(words)") }
        }
        XCTAssertFalse(BackgroundKind.subagent.word.lowercased().contains("subagent"))
    }

    /// Item 2025: a new chat's outbox key is never opened as a stream (the daemon would answer 404 and the chat read as
    /// deleted before it is named); the thread the daemon names is.
    func testANewChatsKeyOpensNoStream() {
        let starting: [String: String] = ["key-1": "Say hello"]
        XCTAssertFalse(chatHasStream("key-1", starting: starting))
        XCTAssertTrue(chatHasStream("thr_named", starting: starting))
    }

    /// Item 4370: a step the owner allowed leaves no line in the chat; a refusal, a lapse, an answer, a hand-off done, a
    /// secret given and what the reviewer approved (its own switch) keep theirs.
    func testAStepTheOwnerAllowedLeavesNoLine() {
        let drawn: (String, String, AskDecider) -> Int = { status, severity, decider in
            let anchor = AskAnchor(
                id: "apr_1", approvalId: "apr_1", severity: severity, summary: "click 'Reply'", status: status, decider: decider,
                note: "", choices: [], decidedBy: "ui")
            return streamItems([.decision(anchor)]).count
        }
        XCTAssertEqual(drawn("approved", "high", .thisPhone), 0)
        XCTAssertEqual(drawn("approved", "medium", .elsewhere), 0)
        XCTAssertEqual(drawn("denied", "high", .thisPhone), 1)
        XCTAssertEqual(drawn("expired", "high", .nobody), 1)
        XCTAssertEqual(drawn("approved", "low", .automatic("review")), 1)
        for severity in ["question", "handoff", "secret"] { XCTAssertEqual(drawn("approved", severity, .thisPhone), 1, severity) }
    }

    /// Item 2689: the line a question leaves in the transcript says how its card ended, from the same state the card
    /// folds with. While it waits the box over the composer holds it, and the chat has no line of it (item 4269).
    func testAQuestionLineInTheTranscriptSaysHowItEnded() {
        let anchor: (String, String?, String) -> AskAnchor = { status, decidedBy, note in
            AskAnchor(
                id: "apr_1", approvalId: "apr_1", severity: "question", summary: "Which garage?", status: status,
                decider: nil, note: note, choices: [], decidedBy: decidedBy)
        }
        for status in ["pending", "left"] {
            XCTAssertTrue(streamItems([.decision(anchor(status, nil, ""))]).isEmpty, status)
        }
        XCTAssertEqual(streamItems([.decision(anchor("denied", nil, ""))]).count, 1)
        XCTAssertTrue(streamItems([.ended(id: "e:1", status: waitingEnd, detail: "")]).isEmpty, "a wait that names no need")
        XCTAssertEqual(streamItems([.ended(id: "e:1", status: waitingEnd, detail: "A day")]).count, 1)
        XCTAssertEqual(anchorWords(anchor("approved", "chat", "Research Dot")), "Answered in the chat: Which garage? → Research Dot")
        XCTAssertEqual(anchorWords(anchor("expired", "replaced", "")), "Replaced by the same question below: Which garage?")
        XCTAssertEqual(anchorWords(anchor("expired", "agent", "The run found it")), "No longer needed: Which garage? — The run found it")
        XCTAssertEqual(anchorWords(anchor("expired", "agent", "")), "No longer needed: Which garage?")
        XCTAssertEqual(anchorWords(anchor("expired", nil, "")), "No longer open: Which garage?")
        XCTAssertEqual(anchorWords(anchor("denied", nil, "")), "Skipped: Which garage?")
    }

    /// Item 3996: the experimental badge follows docs/maturity.md — `show_cards` is still unproven there,
    /// and the removed tools this once listed are not experimental, prefix kin included.
    func testOnlyStillUnprovenToolsAreExperimental() {
        XCTAssertTrue(isExperimentalTool("show_cards"))
        XCTAssertTrue(isExperimentalTool("safari_open"), "Safari is back (item 4093) and still unproven")
        for removed in ["add_proof", "browser_extension_load", "search_flights", "objective_lines", "theme_set"] {
            XCTAssertFalse(isExperimentalTool(removed), "\(removed) no longer exists")
        }
        XCTAssertFalse(isExperimentalTool("shell"))
    }
}
