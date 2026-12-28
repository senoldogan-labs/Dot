import XCTest

@testable import DotEngine

/// The chat screen's pure rules (wave N2): durations, the ask dock, the composer's buttons, the queue's edit, markdown.
final class ChatRulesTests: XCTestCase {
    /// Item 3724: a kept payment's yes the Mac could not deliver opens its card again, so the phone takes the answer
    /// again; a card someone else decided does not.
    func testARefusedPaymentYesIsAnsweredAgainOnlyWhileItsCardIsOpen() {
        for open in ["pending", "left"] {
            let phase: AskPhase = phaseAfterConflict(status: open, detail: "busy")
            XCTAssertEqual(phase, .retry("busy"))
            XCTAssertTrue(phase.answerable)
        }
        for closed in ["approved", "denied", "expired"] {
            XCTAssertEqual(phaseAfterConflict(status: closed, detail: "busy"), .answeredElsewhere)
        }
    }

    /// Item 4371: a card offers the site the Mac named on it, and one kept for later or a hand-off none.
    func testACardOffersTheSiteTheMacNamed() {
        let args: [String: JSONValue] = ["target": .string("https://www.linkedin.com/feed"), "site": .string("linkedin.com")]
        XCTAssertEqual(ask(of: record("s", at: 1, args: args), chatRuns: []).site, "linkedin.com")
        XCTAssertNil(ask(of: record("k", at: 1, args: args, kept: 9), chatRuns: []).site)
        XCTAssertNil(ask(of: record("h", at: 1, severity: "handoff", args: args), chatRuns: []).site)
        XCTAssertNil(ask(of: record("n", at: 1, args: ["target": .string("https://linkedin.com/")]), chatRuns: []).site)
        XCTAssertEqual(siteName("linkedin.com"), "LinkedIn")
        XCTAssertEqual(siteName("business.linkedin.com"), "business.linkedin.com", "a part of a site is said whole")
    }

    func testDurationsAreHoursMinutesSecondsWithSecondsDroppedPastTenHours() {
        XCTAssertEqual(DurationParts.of(2475), DurationParts(hours: 0, minutes: 41, seconds: 15, showsSeconds: true))
        XCTAssertEqual(DurationParts.of(6443), DurationParts(hours: 1, minutes: 47, seconds: 23, showsSeconds: true))
        XCTAssertEqual(DurationParts.of(-3), DurationParts(hours: 0, minutes: 0, seconds: 0, showsSeconds: true))
        XCTAssertFalse(DurationParts.of(36_000).showsSeconds)
    }

    private func record(_ id: String, at: Double, severity: String = "medium", run: String = "run_a", args: [String: JSONValue] = [:],
        summary: String = "Run the command", kept: Double? = nil, tool: String = "shell") -> ApprovalRecord
    {
        ApprovalRecord(id: id, runId: run, createdAt: at, status: "pending", tool: tool, summary: summary, severity: severity, args: args, note: nil, keptUntil: kept, decidedBy: nil)
    }

    func testTheDockKeepsAStableOrderAndTellsEachPhase() {
        let asks: [ApprovalRecord] = [record("apr_b", at: 2), record("apr_a", at: 1), record("apr_c", at: 3, run: "run_helper")]
        var offline: OutboxItem = OutboxItem(id: "k1", action: .decision(approval: "apr_b", run: "run_a", thread: "thr_1", approve: true, note: "", remember: false), createdAt: 5)
        offline.phase = .waiting
        let entries: [DockEntry] = dockEntries(
            asks: asks, chatRuns: ["run_a"], outbox: [offline], online: false, local: ["apr_c": .submitting], shown: [], decided: [:], answeredHere: [])
        XCTAssertEqual(entries.map(\.id), ["apr_a", "apr_b", "apr_c"], "oldest first, whatever order the view gave")
        XCTAssertEqual(entries.map(\.phase), [.pending, .queuedOffline, .submitting])
        XCTAssertEqual(entries.map(\.ask.fromHelper), [false, false, true])
    }

    func testAYesAllowsTheOneStepTheOwnerSawAndNothingElse() {
        func entries(_ asks: ApprovalRecord...) -> [DockEntry] {
            dockEntries(asks: asks, chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: [], decided: [:], answeredHere: [])
        }
        let one: [DockEntry] = entries(record("apr_a", at: 1))
        for yes in ["evet", "Evet.", " EVET! ", "yes"] {
            XCTAssertEqual(approvedByWords(yes, entries: one, seen: ["apr_a"])?.id, "apr_a", yes)
        }
        for other in ["evet ama önce sor", "hayır", "", "ok"] { XCTAssertNil(approvedByWords(other, entries: one, seen: ["apr_a"]), other) }
        XCTAssertNil(approvedByWords("evet", entries: one, seen: []), "it came folded, under the words")
        XCTAssertNil(approvedByWords("evet", entries: entries(record("apr_a", at: 1), record("apr_b", at: 2)), seen: ["apr_a", "apr_b"]))
        let question: ApprovalRecord = record("apr_q", at: 2, severity: "question", args: ["question": .string("Go on?"), "mid_run": .bool(true)])
        XCTAssertNil(approvedByWords("evet", entries: entries(record("apr_a", at: 1), question), seen: ["apr_a", "apr_q"]), "it may answer the question")
        for flag in ["financial", "credential", "vault_fill", "self_change"] {
            let asked: [DockEntry] = entries(record("apr_a", at: 1, args: ["flags": .array([.string(flag)])]))
            XCTAssertNil(approvedByWords("evet", entries: asked, seen: ["apr_a"]), flag)
        }
        XCTAssertNil(approvedByWords("evet", entries: entries(record("apr_a", at: 1, kept: 9)), seen: ["apr_a"]))
        XCTAssertNil(approvedByWords("evet", entries: [DockEntry(ask: one[0].ask, phase: .submitting)], seen: ["apr_a"]))
    }

    func testTheLiveBannerNamesTheNewestAskThatWaitsOnTheOwner() {
        let asks: [ApprovalRecord] = [
            record("apr_a", at: 1, summary: "Run the tests"),
            record("apr_b", at: 3, severity: "handoff", summary: "Solve the captcha\non the page"),
            record("apr_c", at: 2, severity: "question", args: ["question": .string("Which account?")]),
        ]
        let entries: [DockEntry] = dockEntries(
            asks: asks, chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: [], decided: [:], answeredHere: [])
        XCTAssertEqual(liveBanner(entries: entries), LiveBanner(id: "apr_b", line: "Solve the captcha", more: 2), "the newest, its first line")
        XCTAssertNil(liveBanner(entries: []), "nothing waits: no banner")
        let answered: [DockEntry] = dockEntries(
            asks: asks, chatRuns: ["run_a"], outbox: [], online: true, local: ["apr_b": .submitting], shown: [], decided: [:], answeredHere: [])
        XCTAssertEqual(liveBanner(entries: answered)?.id, "apr_c", "an ask answered from here waits on nobody")
        let ended: [DockEntry] = entries.map { DockEntry(ask: $0.ask, phase: .expired) }
        XCTAssertNil(liveBanner(entries: ended), "asks that ended give no banner")
    }

    func testTheLiveBannersLineIsOneLineCutToABannersWidth() {
        let long: String = String(repeating: "word ", count: 40)
        let entries: [DockEntry] = dockEntries(
            asks: [record("apr_a", at: 1, summary: "\n  " + long)], chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: [],
            decided: [:], answeredHere: [])
        let line: String = liveBanner(entries: entries)?.line ?? ""
        XCTAssertEqual(line.count, 90)
        XCTAssertTrue(line.hasSuffix("\u{2026}"))
        XCTAssertTrue(line.hasPrefix("word word"))
    }

    func testAnAskThatLeftWithoutAnAnswerFromHereSaysAnsweredElsewhereOrExpired() {
        let shown: [DockEntry] = dockEntries(
            asks: [record("apr_a", at: 1), record("apr_b", at: 2), record("apr_c", at: 3)], chatRuns: ["run_a"], outbox: [], online: true,
            local: ["apr_c": .submitting], shown: [], decided: [:], answeredHere: [])
        let after: [DockEntry] = dockEntries(
            asks: [], chatRuns: ["run_a"], outbox: [], online: true, local: ["apr_c": .submitting], shown: shown, decided: ["apr_b": "expired"], answeredHere: [])
        XCTAssertEqual(after.map(\.id), ["apr_a", "apr_b"], "the one answered here goes at once")
        XCTAssertEqual(after.map(\.phase), [.answeredElsewhere, .expired])
        // Answered on this phone, its outbox item already gone when the new view came (seen end to end).
        let mine: [DockEntry] = dockEntries(
            asks: [], chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: shown, decided: [:], answeredHere: ["apr_a"])
        XCTAssertEqual(mine.map(\.id), ["apr_b"], "never 'answered elsewhere' for an answer of this phone")
    }

    /// Item 2689: a question's card says how it ended, so the dock lets the question go as it ends, whatever ended it;
    /// an approval answered elsewhere keeps its row with Dismiss.
    func testAQuestionThatEndedLeavesTheDockWhileAnApprovalKeepsItsRow() {
        let shown: [DockEntry] = dockEntries(
            asks: [record("q", at: 1, severity: "question", tool: "ask_user"), record("a", at: 2)], chatRuns: ["run_a"], outbox: [],
            online: true, local: [:], shown: [], decided: [:], answeredHere: [])
        let after: [DockEntry] = dockEntries(
            asks: [], chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: shown, decided: ["q": "expired", "a": "expired"],
            answeredHere: [])
        XCTAssertEqual(after.map(\.id), ["a"], "the question is gone; the approval says how it ended")
        XCTAssertEqual(after.map(\.phase), [.expired])
    }

    /// Item 2457: a question asked while its run works, one of whose options is picked, is the transcript's choice card,
    /// not the dock's; a finish's question and one that takes several stay in the dock.
    func testTheChoiceCardsLeaveTheDockAndAnswerFromTheTranscript() {
        let options: JSONValue = .array([.string("Jobs"), .string("Gistsmith")])
        let asks: [ApprovalRecord] = [
            record("apr_a", at: 1, severity: "question", args: ["question": .string("What?"), "options": options, "mid_run": .bool(true)], tool: "ask_user"),
            record("apr_b", at: 2, severity: "question", args: ["question": .string("Which day?"), "options": options], tool: "ask_user"),
            record("apr_c", at: 3, severity: "question", args: ["question": .string("Which?"), "options": options, "mid_run": .bool(true), "multiple": .bool(true)], tool: "ask_user"),
            record("apr_d", at: 4, severity: "question", args: ["question": .string("Anything?"), "mid_run": .bool(true)], tool: "ask_user"),
        ]
        let entries: [DockEntry] = dockEntries(
            asks: asks, chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: [], decided: [:], answeredHere: [])
        XCTAssertEqual(entries.map(\.ask.choiceCard), [true, false, false, false])
        XCTAssertEqual(dockedEntries(entries).map(\.id), ["apr_b", "apr_c", "apr_d"])
        XCTAssertEqual(Array(choiceEntries(entries).keys), ["apr_a"])
    }

    func testARefusedAnswerSaysTheDaemonsWords() {
        var refused: OutboxItem = OutboxItem(id: "k1", action: .decision(approval: "apr_a", run: "run_a", thread: "thr_1", approve: true, note: "", remember: false), createdAt: 5)
        refused.phase = .failed
        refused.failure = .refused(code: 409, detail: "already decided")
        let entries: [DockEntry] = dockEntries(
            asks: [record("apr_a", at: 1)], chatRuns: ["run_a"], outbox: [refused], online: true, local: [:], shown: [], decided: [:], answeredHere: [])
        XCTAssertEqual(entries.first?.phase, .refused("already decided"))
    }

    func testAnAskReadsItsKindTextOptionsAndWhetherAlwaysAllowIsOffered() {
        let question: Ask = ask(
            of: record("q", at: 1, severity: "question", args: [
                "question": .string("Which day?"), "multiple": .bool(true),
                "options": .array([.object(["label": .string("Monday"), "recommended": .bool(true)]), .string("Tuesday")]),
            ]), chatRuns: ["run_a"])
        XCTAssertEqual(question.kind, .question)
        XCTAssertEqual(question.text, "Which day?")
        XCTAssertEqual(question.options.map(\.label), ["Monday", "Tuesday"])
        XCTAssertTrue(question.options[0].recommended)
        XCTAssertTrue(question.multiple)
        XCTAssertFalse(question.rememberable)
        let command: Ask = ask(of: record("a", at: 1, args: ["target": .string("rm -rf build -- --force"), "kind": .string("shell")]), chatRuns: ["run_a"])
        XCTAssertTrue(command.rememberable)
        XCTAssertEqual(command.target, "rm -rf build -- --force", "the whole command, never cut at a dash")
        XCTAssertFalse(ask(of: record("m", at: 1, args: ["flags": .array([.string("financial")])]), chatRuns: []).rememberable)
        XCTAssertFalse(ask(of: record("k", at: 1, kept: 9), chatRuns: []).rememberable, "a kept step is allowed once")
        // Item 4368: in a task started by voice a message may be allowed always, a deletion never.
        for (flag, holds) in [("message_send", true), ("destructive", false)] {
            let asked: ApprovalRecord = record("v", at: 1, args: ["flags": .array([.string(flag)]), "spoken": .bool(true)])
            XCTAssertEqual(ask(of: asked, chatRuns: []).rememberable, holds, flag)
        }
        XCTAssertTrue(ask(of: record("d", at: 1, args: ["flags": .array([.string("destructive")])]), chatRuns: []).rememberable)
        XCTAssertFalse(ask(of: record("t", at: 1, args: ["kind": .string("shell")], tool: "applescript"), chatRuns: []).rememberable)
        let secret: Ask = ask(of: record("s", at: 1, severity: "secret", args: ["label": .string("GitHub token"), "why": .string("To push")]), chatRuns: [])
        XCTAssertEqual(secret.kind, .secret)
        XCTAssertEqual(secret.text, "GitHub token")
        XCTAssertEqual(secret.why, "To push")
        XCTAssertEqual(chosenAnswer(chosen: ["Monday", "Tuesday"], written: " after 5 "), "Monday; Tuesday\nafter 5")
    }

    /// The asks a run left and went on without (`left`, item 2223) come in the chat's view as the daemon writes them and
    /// stand in the dock as waiting ones, each of its kind and answerable: a question with options, one of free text, a
    /// secret's card of one value and of several fields, a step kept for the owner and a hand-off.
    func testTheAsksARunLeftAreDecodedAndOfferedInTheDock() throws {
        let json: String = #"""
            [
              {"id":"q_opts","run_id":"run_a","created_at":1,"status":"left","tool":"ask_user","summary":"Which plan?","severity":"question",
               "args":{"question":"Which plan?","options":[{"label":"Basic","description":"Cheaper","recommended":true},{"label":"Pro","description":""}],"multiple":false},
               "note":"","kept_until":null},
              {"id":"q_free","run_id":"run_a","created_at":2,"status":"left","tool":"ask_user","summary":"What name?","severity":"question",
               "args":{"question":"What name?","options":[],"multiple":false},"note":"","kept_until":null},
              {"id":"s_one","run_id":"run_a","created_at":3,"status":"left","tool":"ask_secret","summary":"The 2FA code","severity":"secret",
               "args":{"label":"The 2FA code","why":"To sign in","name":"CODE","fields":[{"name":"CODE","label":"Code","kind":"secret","min_chars":8,"max_chars":8192}]},
               "note":"","kept_until":null},
              {"id":"s_many","run_id":"run_a","created_at":4,"status":"left","tool":"ask_secret","summary":"The login","severity":"secret",
               "args":{"label":"The login","why":"To sign in","fields":[{"name":"USER","label":"User","kind":"text","min_chars":8,"max_chars":8192},{"name":"PASS","label":"Password","kind":"secret","min_chars":8,"max_chars":8192}]},
               "note":"","kept_until":null},
              {"id":"kept","run_id":"run_a","created_at":5,"status":"left","tool":"shell","summary":"Push the branch","severity":"high",
               "args":{"target":"git push"},"note":"","kept_until":99},
              {"id":"hand","run_id":"run_a","created_at":6,"status":"pending","tool":"handoff","summary":"Solve the captcha","severity":"handoff",
               "args":{},"note":"","kept_until":null}
            ]
            """#
        let records: [ApprovalRecord] = try JSONDecoder().decode([ApprovalRecord].self, from: Data(json.utf8))
        let entries: [DockEntry] = dockEntries(
            asks: records, chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: [], decided: [:], answeredHere: [])
        XCTAssertEqual(entries.map(\.id), ["q_opts", "q_free", "s_one", "s_many", "kept", "hand"])
        XCTAssertEqual(entries.map(\.ask.kind), [.question, .question, .secret, .secret, .approval, .handoff])
        XCTAssertTrue(entries.allSatisfy { $0.phase == .pending && $0.phase.answerable }, "a left ask takes an answer as a waiting one")
        XCTAssertEqual(entries[0].ask.options.map(\.label), ["Basic", "Pro"])
        XCTAssertTrue(entries[0].ask.options[0].recommended)
        XCTAssertEqual(entries[1].ask.text, "What name?")
        XCTAssertTrue(entries[1].ask.options.isEmpty)
        XCTAssertEqual(entries[2].ask.secretFields, [], "a card of one secret keeps its one box")
        XCTAssertEqual(entries[3].ask.secretFields.map(\.name), ["USER", "PASS"])
        XCTAssertTrue(entries[4].ask.kept)
        XCTAssertEqual(
            submittedAnswers(entries, drafts: ["q_opts": QuestionDraft(chosen: ["Pro"], written: ""), "q_free": QuestionDraft(chosen: [], written: "Dot")])
                .map(\.answer), ["Pro", "Dot"])
    }

    /// Item 4080: a human check the run left has its site for its words, whatever language the daemon's summary is in, and
    /// no box with the address; a hand-off with no check is as it was.
    func testAHumanCheckTheRunLeftNamesItsSite() throws {
        let json = #"""
            [
              {"id":"check","run_id":"run_a","created_at":1,"status":"left","tool":"browser_handoff","summary":"shop.example asks","severity":"handoff",
               "args":{"target":"https://shop.example/users/sign_in","human_check":{"url":"https://shop.example/users/sign_in","challenge":null}},
               "note":"","kept_until":99},
              {"id":"hand","run_id":"run_a","created_at":2,"status":"left","tool":"handoff","summary":"File the invoice","severity":"handoff",
               "args":{"target":"file it"},"note":"","kept_until":99}
            ]
            """#
        let records: [ApprovalRecord] = try JSONDecoder().decode([ApprovalRecord].self, from: Data(json.utf8))
        let asks: [Ask] = records.map { ask(of: $0, chatRuns: ["run_a"]) }
        XCTAssertEqual(asks.map(\.checkHost), ["shop.example", nil])
        XCTAssertEqual(asks.map(\.text), ["shop.example", "File the invoice"])
        XCTAssertEqual(asks.map(\.target), ["", "file it"])
        XCTAssertEqual(asks.map(\.kept), [true, true])
    }

    /// Item 2982 (the owner's decision of 2026-12-09): the composer's button is the Stop over an empty box while a run
    /// works, and the Send again as soon as there are words; with no run at work it is the Send, and an edit of a queued
    /// message is confirmed, never a Stop.
    func testTheComposersButtonIsStopOverAnEmptyBoxWhileARunWorksAndSendOnceThereAreWords() {
        XCTAssertEqual(composerButtons(hasContent: false, runActive: true, editing: false), ComposerButtons(primary: .stop, alternate: nil, enabled: true))
        XCTAssertEqual(composerButtons(hasContent: true, runActive: true, editing: false), ComposerButtons(primary: .send, alternate: nil, enabled: true))
        XCTAssertEqual(composerButtons(hasContent: false, runActive: false, editing: false), ComposerButtons(primary: .send, alternate: nil, enabled: false))
        XCTAssertEqual(composerButtons(hasContent: true, runActive: false, editing: false), ComposerButtons(primary: .send, alternate: nil, enabled: true))
        XCTAssertEqual(composerButtons(hasContent: true, runActive: true, editing: true), ComposerButtons(primary: .confirmEdit, alternate: nil, enabled: true))
        XCTAssertEqual(composerButtons(hasContent: false, runActive: true, editing: true), ComposerButtons(primary: .confirmEdit, alternate: nil, enabled: false))
        for runActive: Bool in [false, true] {
            for hasContent: Bool in [false, true] {
                XCTAssertNil(composerButtons(hasContent: hasContent, runActive: runActive, editing: false).alternate, "a message sent while a run works has one way: it steers")
            }
        }
    }

    /// Item 3802: the button beside the box is the microphone while there is nothing to send, stop or confirm.
    func testTheButtonBesideTheBoxIsTheMicrophoneOnlyWithNothingToSendOrStop() {
        XCTAssertTrue(composerDictates(composerButtons(hasContent: false, runActive: false, editing: false)))
        XCTAssertFalse(composerDictates(composerButtons(hasContent: true, runActive: false, editing: false)), "words in the box: Send")
        XCTAssertFalse(composerDictates(composerButtons(hasContent: false, runActive: true, editing: false)), "a task at work: Stop")
        XCTAssertFalse(composerDictates(composerButtons(hasContent: false, runActive: false, editing: true)), "an edit is confirmed")
    }

    /// Item 3645: "Syncing…" stands over an empty transcript only until the chat loads; a loaded empty
    /// chat shows its hero alone, and a deleted chat keeps its notice.
    func testSyncingShowsOnlyWhileTheChatHasNotLoaded() {
        XCTAssertTrue(chatShowsSyncing(loaded: false, hasItems: false, deleted: false), "not loaded yet: the spinner stands")
        XCTAssertFalse(chatShowsSyncing(loaded: true, hasItems: false, deleted: false), "loaded and truly empty: the hero, no spinner")
        XCTAssertFalse(chatShowsSyncing(loaded: false, hasItems: true, deleted: false), "rows on screen: no spinner over them")
        XCTAssertFalse(chatShowsSyncing(loaded: false, hasItems: false, deleted: true), "deleted: its own notice, no spinner")
    }

    func testTheSendSteersTheRunAtWorkAndOnlyThen() {
        XCTAssertTrue(composerSteers(.send, runActive: true), "a message sent while a run works is a steer")
        XCTAssertFalse(composerSteers(.send, runActive: false), "with no run at work it is a message of its own")
        XCTAssertTrue(composerSteers(.steer, runActive: true))
        XCTAssertFalse(composerSteers(.confirmEdit, runActive: true), "an edit of a queued message is kept, not sent on")
        XCTAssertFalse(composerSteers(.queue, runActive: true))
        XCTAssertFalse(composerSteers(.stop, runActive: true))
    }

    /// Item 3542: with a hardware keyboard, Shift+Return always adds a line, Command+Return always sends, and plain
    /// Return sends only with the "enter" choice; a touch keyboard's Return never reaches this rule.
    func testTheHardwareReturnFollowsTheSendKeyChoice() {
        let rows: [(key: ComposerKey, modifiers: ComposerKeyModifiers, choice: SendKey, action: ComposerKeyAction)] = [
            (.returnKey, [], .enter, .send),
            (.returnKey, [], .modEnter, .newLine),
            (.returnKey, .shift, .enter, .newLine),
            (.returnKey, .shift, .modEnter, .newLine),
            (.returnKey, .command, .enter, .send),
            (.returnKey, .command, .modEnter, .send),
            (.returnKey, [.shift, .command], .enter, .newLine),
            (.returnKey, .option, .enter, .ignored),
            (.returnKey, .control, .modEnter, .ignored),
            (.other, [], .enter, .ignored),
            (.other, [], .modEnter, .ignored),
        ]
        for row in rows {
            XCTAssertEqual(composerKeyAction(key: row.key, modifiers: row.modifiers, choice: row.choice), row.action, "\(row)")
        }
    }

    func testTheStoredSendKeyKeepsTheWebsRawValuesAndFallsBackToCommandReturn() {
        XCTAssertEqual(SendKey.enter.rawValue, "enter")
        XCTAssertEqual(SendKey.modEnter.rawValue, "mod-enter")
        XCTAssertEqual(SendKey.chosen("enter"), .enter)
        XCTAssertEqual(SendKey.chosen("mod-enter"), .modEnter)
        XCTAssertEqual(SendKey.chosen(""), .modEnter)
        XCTAssertEqual(SendKey.chosen("unknown"), .modEnter)
    }

    func testSlashAndAtOfferTheWordBeingTyped() {
        XCTAssertEqual(completing("ask @res", with: "@research"), "ask @research ")
    }

    private let queue: QueueView = QueueView(
        held: false,
        messages: [QueuedMessageView(id: "q1", threadId: "thr_1", position: 1, text: "First", createdAt: 1, source: "phone"),
            QueuedMessageView(id: "q2", threadId: "thr_1", position: 2, text: "Second", createdAt: 2, source: "phone")],
        besideRunId: "run_a", besideThreadId: nil)

    func testAQueuedEditSavesKeepsTheLiveDraftAndKnowsWhenTheMessageLeft() {
        var edit: QueueEdit = QueueEdit(message: queue.messages[0], liveDraft: "my half-written words")
        XCTAssertEqual(edit.text, "First")
        XCTAssertEqual(confirm(edit, queue: queue), .unchanged)
        edit.text = "First, but better "
        XCTAssertEqual(confirm(edit, queue: queue), .save(message: "q1", text: "First, but better"))
        XCTAssertEqual(edit.liveDraft, "my half-written words", "Cancel puts it back")
        let started: QueueView = QueueView(held: false, messages: [queue.messages[1]], besideRunId: "run_b", besideThreadId: nil)
        XCTAssertEqual(confirm(edit, queue: started), .gone(text: "First, but better "))
        edit.text = "  "
        XCTAssertEqual(confirm(edit, queue: queue), .empty)
    }

    func testTakingBackANotSentMessageKeepsItUnderTheQueueEdit() throws {
        var open = QueueEdit(message: queue.messages[0], liveDraft: "Already typed")
        open.text = "Changed first message"
        let taken = composerTaking(refused: "İkinci mesaj", box: "Already typed", edit: open)
        let edit = try XCTUnwrap(taken.edit)
        XCTAssertEqual(taken.draft, "Already typed\nİkinci mesaj", "kept before releasing the outbox entry")
        XCTAssertEqual(taken.box, taken.draft)
        XCTAssertEqual(edit.liveDraft, taken.draft, "Cancel puts both back")
        XCTAssertEqual(confirm(edit, queue: queue), .save(message: "q1", text: "Changed first message"), "✓ edits the first row alone")
        let started = QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil)
        XCTAssertEqual(confirm(edit, queue: started), .gone(text: "Already typed\nİkinci mesaj\n\nChanged first message"))
        let another = taken.beginningEdit(of: queue.messages[1])
        XCTAssertEqual(confirm(another, queue: started), .gone(text: "Already typed\nİkinci mesaj\n\nSecond"))
        let empty = composerTaking(refused: "", box: taken.box, edit: edit)
        XCTAssertEqual(empty, taken, "an attachment alone adds no newline")
        XCTAssertEqual(composerTaking(refused: "Second", box: "", edit: nil).draft, "Second")
    }

    func testReorderMovesOneMessageAndKeepsTheRest() {
        XCTAssertEqual(reordered(["a", "b", "c"], moving: "c", to: 0), ["c", "a", "b"])
        XCTAssertEqual(reordered(["a", "b", "c"], moving: "a", to: 9), ["b", "c", "a"])
        XCTAssertEqual(reordered(["a", "b"], moving: "x", to: 0), ["a", "b"])
    }

    func testTheChatsPhaseSaysWaitingOnYouOverWorking() {
        XCTAssertEqual(chatPhase(of: nil), .idle)
        let thread: ThreadRecord = ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil)
        let working: RunRecord = RunRecord(id: "run_a", threadId: "thr_1", goal: "g", mode: "task", model: "m", status: "running", createdAt: 7,
            finishedAt: nil, result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        let view: (Bool) -> ThreadView = { asked in
            ThreadView(revision: 1, thread: thread, summary: nil, runs: [working], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
                queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil),
                asks: asked ? [self.record("apr", at: 1)] : [], helpers: [], background: [], reactions: [], drafts: [])
        }
        XCTAssertEqual(chatPhase(of: view(false)), .working(since: 7))
        XCTAssertEqual(chatPhase(of: view(true)), .waitingOnYou, "an ask is never Working")
        XCTAssertTrue(isAtEnd(distanceFromEnd: 0))
        XCTAssertTrue(isAtEnd(distanceFromEnd: -150))
        XCTAssertFalse(isAtEnd(distanceFromEnd: 120))
        XCTAssertFalse(isAtEnd(distanceFromEnd: 20), "a short scroll up to read is no longer the end (item 2110)")
    }

    /// Item 2110: the owner's scroll up stops the follow at once, even within the end's slack; only the end starts it again.
    func testTheFollowStopsOnTheOwnersMoveUpAndStartsOnlyAtTheEnd() {
        XCTAssertTrue(followsAfterScroll(following: false, atEnd: true, ownerScrolls: false, moved: 0, reading: false), "back at the end it follows again")
        XCTAssertTrue(followsAfterScroll(following: true, atEnd: false, ownerScrolls: false, moved: 0, reading: false), "a height that moved by itself stops nothing")
        XCTAssertTrue(followsAfterScroll(following: true, atEnd: false, ownerScrolls: false, moved: -4, reading: false), "a move up that is not the owner's stops nothing")
        XCTAssertFalse(followsAfterScroll(following: true, atEnd: false, ownerScrolls: true, moved: 0, reading: false), "the owner's scroll away stops it")
        XCTAssertFalse(followsAfterScroll(following: true, atEnd: true, ownerScrolls: true, moved: -4, reading: false), "a drag up a few points from the end stops it")
        XCTAssertTrue(followsAfterScroll(following: false, atEnd: true, ownerScrolls: true, moved: 4, reading: false), "the owner's drag down to the end starts it")
        XCTAssertFalse(followsAfterScroll(following: false, atEnd: false, ownerScrolls: false, moved: 0, reading: false), "away from the end it stays stopped")
        XCTAssertFalse(followsAfterScroll(following: false, atEnd: true, ownerScrolls: true, moved: 0, reading: false), "a height that shrank under the owner's finger is no return to the end (item 4038)")
        XCTAssertTrue(followsAfterScroll(following: true, atEnd: true, ownerScrolls: true, moved: 0, reading: false), "a finger that rests at the end stops nothing")
        XCTAssertFalse(followsAfterScroll(following: false, atEnd: true, ownerScrolls: false, moved: 0, reading: true), "a step opened at the end stays where it is (item 4375)")
        XCTAssertTrue(followsAfterScroll(following: false, atEnd: true, ownerScrolls: true, moved: 4, reading: true), "their own way back to the end starts it")
    }

    func testMarkdownBlocks() {
        let blocks: [MarkdownBlock] = markdownBlocks("""
            # Title
            Some **bold** words
            and more.

            - one
              continued
            - two
            1. first

            | A | B |
            |---|:-:|
            | 1 | 2 |
            | 3 |

            > quoted

            ---
            ```swift
            let x = 1
            """)
        XCTAssertEqual(blocks, [
            .heading(level: 1, text: "Title"),
            .paragraph("Some **bold** words\nand more."),
            .listItem(depth: 0, number: nil, text: "one\ncontinued"),
            .listItem(depth: 0, number: nil, text: "two"),
            .listItem(depth: 0, number: 1, text: "first"),
            .table(header: ["A", "B"], rows: [["1", "2"], ["3", ""]]),
            .quote("quoted"),
            .rule,
            .code(language: "swift", text: "let x = 1"),
        ])
    }

    func testMarkdownHelperBoundariesKeepNestingFencesTablesAndQuoteFlush() {
        let markdown: String = [
            "- top",
            "  * nested",
            "\t+ tabbed",
            "          1) capped",
            "> note",
            "  after quote",
            "- - -",
            "| A | B |",
            "|---|---|",
            "| 1 | 2 | 3 |",
            "~~~",
            "plain",
            "~~~",
        ].joined(separator: "\n")
        XCTAssertEqual(markdownBlocks(markdown), [
            .listItem(depth: 0, number: nil, text: "top"),
            .listItem(depth: 1, number: nil, text: "nested"),
            .listItem(depth: 2, number: nil, text: "tabbed"),
            .listItem(depth: 4, number: 1, text: "capped"),
            .quote("note"),
            .paragraph("after quote"),
            .rule,
            .table(header: ["A", "B"], rows: [["1", "2"]]),
            .code(language: "", text: "plain"),
        ])
    }

    func testAHelpersTitleIsItsFirstSentenceWithoutIdsAndAtMostFortyCharacters() {
        XCTAssertEqual(shortTitle("wait for the test, then say done"), "Wait for the test, then say done")
        XCTAssertEqual(shortTitle("Check run_ab12cd for errors. Then report."), "Check for errors")
        XCTAssertEqual(shortTitle("Read every file under the project folder and list the ones that import the old parser"), "Read every file under the project…")
        XCTAssertLessThanOrEqual(shortTitle(String(repeating: "word ", count: 30)).count, 40)
        XCTAssertEqual(shortTitle("Görev: hafıza notlarını birleştirmek.\n\nGirdi dosyası: C8.md"), "Hafıza notlarını birleştirmek")
        XCTAssertEqual(shortTitle("Fix this: the build"), "Fix this")
    }

    func testAHelpersChatShowsItsStepsAsTheChatThatStartedItUnlessItChoseItself() {
        let parents: [String: String] = ["thr_h": "thr_p", "thr_hh": "thr_h", "thr_a": "thr_b", "thr_b": "thr_a"]
        XCTAssertFalse(showsSteps(of: "thr_h", overrides: ["thr_p": false], parents: parents, everywhere: true))
        XCTAssertFalse(showsSteps(of: "thr_hh", overrides: ["thr_p": false], parents: parents, everywhere: true))
        XCTAssertTrue(showsSteps(of: "thr_h", overrides: ["thr_p": false, "thr_h": true], parents: parents, everywhere: true))
        XCTAssertTrue(showsSteps(of: "thr_h", overrides: [:], parents: parents, everywhere: true))
        XCTAssertFalse(showsSteps(of: "thr_x", overrides: [:], parents: parents, everywhere: false))
        XCTAssertTrue(showsSteps(of: "thr_a", overrides: [:], parents: parents, everywhere: true))
    }

    func testAnAcceptedQueuedMessageFollowsItsEditSoTheOverlayGoesOnceItsRunShows() {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        let thread: ThreadRecord = ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil)
        let view: (QueueView, [RunRecord]) -> ThreadView = { queue, runs in
            ThreadView(revision: 1, thread: thread, summary: nil, runs: runs, older: false, newest: nil, newestEvents: [], newestEventsCut: false,
                queue: queue, asks: [], helpers: [], background: [], reactions: [], drafts: [])
        }
        let sent: AcceptedMessage = AcceptedMessage(key: "k", thread: "thr_1", text: "First", kind: .queue, queuedId: "q1", runId: nil, at: 1, runsBefore: ["run_a"], newestEventBefore: 1)
        chat.view = view(queue, [])
        let edited: QueueView = QueueView(
            held: false, messages: [QueuedMessageView(id: "q1", threadId: "thr_1", position: 1, text: "First, edited", createdAt: 1, source: "phone")],
            besideRunId: "run_a", besideThreadId: nil)
        chat.view = view(edited, [])
        let followed: AcceptedMessage = following(sent, in: chat)
        XCTAssertEqual(followed.text, "First, edited")
        let started: RunRecord = RunRecord(id: "run_b", threadId: "thr_1", goal: "First, edited", mode: "task", model: "m", status: "running",
            createdAt: 2, finishedAt: nil, result: "", parentRunId: nil, source: "phone", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        chat.view = view(QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), [started])
        XCTAssertNil(delivery(of: followed, in: chat), "the run with the edited words shows: the overlay goes")
        XCTAssertEqual(delivery(of: sent, in: chat), .delivered, "with the old words it would have stayed as Sent")
    }

    /// The owner's report of 2026-11-28: a message queued while a run worked and then sent on into that run (the queue's
    /// steer) starts no run of its own, so the overlay that waited for one kept the message under the run's answer,
    /// "Sent" with a "Starting…" line, long after the run ended. Its steer in the run is its place.
    func testAQueuedMessageSteeredIntoTheRunAtWorkLeavesTheOverlayOnceItsSteerShows() {
        let thread: ThreadRecord = ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil)
        let working: RunRecord = RunRecord(id: "run_a", threadId: "thr_1", goal: "Look at X", mode: "task", model: "m", status: "done",
            createdAt: 1, finishedAt: 3, result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        chat.view = ThreadView(revision: 1, thread: thread, summary: nil, runs: [working], older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: [], helpers: [], background: [], reactions: [], drafts: [])
        let sent: AcceptedMessage = AcceptedMessage(key: "k", thread: "thr_1", text: "I will type the password here", kind: .queue, queuedId: "q1", runId: nil, at: 2, runsBefore: ["run_a"], newestEventBefore: 1)
        let started: EventRecord = EventRecord(id: 1, runId: "run_a", ts: 1, kind: "run_started", data: [:])
        chat.runs["run_a"] = RunTimeline().adding(started)
        XCTAssertEqual(delivery(of: sent, in: chat), .delivered, "out of the queue with no run or steer seen yet: Sent")
        let steer: EventRecord = EventRecord(id: 2, runId: "run_a", ts: 2, kind: "steer", data: ["text": .string("I will type the password here"), "files": .array([])])
        chat.runs["run_a"] = chat.runs["run_a"]?.adding(steer)
        XCTAssertNil(delivery(of: sent, in: chat), "steered into the run: the transcript shows it, the overlay goes")
        let other: AcceptedMessage = AcceptedMessage(key: "k2", thread: "thr_1", text: "Something else", kind: .queue, queuedId: "q2", runId: nil, at: 2, runsBefore: ["run_a"], newestEventBefore: 1)
        XCTAssertEqual(delivery(of: other, in: chat), .delivered, "another message's steer is not this one's place")
        let again: AcceptedMessage = AcceptedMessage(key: "k3", thread: "thr_1", text: "I will type the password here", kind: .queue, queuedId: "q3", runId: nil, at: 3, runsBefore: ["run_a"], newestEventBefore: 2)
        XCTAssertEqual(delivery(of: again, in: chat), .delivered, "the same words sent again: the older steer is not this one's place")
    }

    /// Item 3710: of two messages with the same words each is followed by its own name.
    func testTwoMessagesOfTheSameWordsAreFollowedEachByItsOwnName() {
        var chat: ChatProjection = ChatProjection(threadId: "thr_1")
        func sent(_ key: String, _ kind: SendingKind, queued: String?) -> AcceptedMessage {
            AcceptedMessage(key: key, thread: "thr_1", text: "continue", kind: kind, queuedId: queued, runId: kind == .steer ? "run_a" : nil, at: 2,
                runsBefore: ["run_a"], newestEventBefore: 1)
        }
        func steer(_ id: Int, _ name: String?) -> EventRecord {
            EventRecord(id: id, runId: "run_a", ts: Double(id), kind: "steer",
                data: ["text": .string("continue")].merging(name.map { ["sent_as": .string($0)] } ?? [:]) { old, _ in old })
        }
        chat.runs["run_a"] = RunTimeline().adding(steer(2, "k1"))
        XCTAssertNil(delivery(of: sent("k1", .steer, queued: nil), in: chat))
        XCTAssertEqual(delivery(of: sent("k2", .steer, queued: nil), in: chat), .sentToRun, "the second has not reached the task yet")
        XCTAssertEqual(delivery(of: sent("k3", .queue, queued: "q3"), in: chat), .delivered)
        chat.runs["run_a"] = chat.runs["run_a"]?.adding(steer(3, "q3"))
        XCTAssertNil(delivery(of: sent("k3", .queue, queued: "q3"), in: chat), "sent on from the queue, under the name it had there")
        var older: ChatProjection = ChatProjection(threadId: "thr_1")
        older.runs["run_a"] = RunTimeline().adding(steer(1, nil))
        XCTAssertEqual(delivery(of: sent("k4", .steer, queued: nil), in: older), .sentToRun, "an older daemon's steer of before it was sent")
    }

    /// Item 4333: a follow-up sent as its task ended is queued by the Mac and starts the next run, so the ended run never
    /// gets its steer and the overlay stayed under the newest answer as "Sent to the running task".
    func testAFollowUpSentAsItsTaskEndedGoesOnceItIsQueuedOrStartsTheNextRun() {
        let thread: ThreadRecord = ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil)
        func run(_ id: String, goal: String, status: String, at: Double) -> RunRecord {
            RunRecord(id: id, threadId: "thr_1", goal: goal, mode: "task", model: "m", status: status, createdAt: at, finishedAt: nil,
                result: "", parentRunId: nil, source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
        }
        func chat(_ runs: [RunRecord], queued: [QueuedMessageView]) -> ChatProjection {
            var chat: ChatProjection = ChatProjection(threadId: "thr_1")
            chat.view = ThreadView(revision: 1, thread: thread, summary: nil, runs: runs, older: false, newest: nil, newestEvents: [],
                newestEventsCut: false, queue: QueueView(held: false, messages: queued, besideRunId: nil, besideThreadId: nil), asks: [], helpers: [],
                background: [], reactions: [], drafts: [])
            return chat
        }
        func waiting(_ id: String, at: Double) -> QueuedMessageView {
            QueuedMessageView(id: id, threadId: "thr_1", position: 1, text: "continue", createdAt: at, source: "ui")
        }
        // "continue" was also what an earlier run was asked: the chat held that run when this one was sent.
        let earlier: RunRecord = run("run_0", goal: "continue", status: "done", at: 1)
        let working: RunRecord = run("run_a", goal: "Look at X", status: "running", at: 5)
        let ended: RunRecord = run("run_a", goal: "Look at X", status: "done", at: 5)
        let sent: AcceptedMessage = AcceptedMessage(
            key: "k", thread: "thr_1", text: "continue", kind: .steer, queuedId: nil, runId: "run_a", at: 6, runsBefore: ["run_0", "run_a"],
            newestEventBefore: 1)
        XCTAssertEqual(delivery(of: sent, in: chat([earlier, working], queued: [waiting("q0", at: 5.5)])), .sentToRun,
            "while the task works, a queued message of the same words is another one")
        XCTAssertEqual(delivery(of: sent, in: chat([earlier, ended], queued: [waiting("q0", at: 2)])), .sentToRun,
            "queued before the task began: another one")
        XCTAssertNil(delivery(of: sent, in: chat([earlier, ended], queued: [waiting("q1", at: 8)])), "the Mac queued it")
        XCTAssertNil(
            delivery(of: sent, in: chat([earlier, ended, run("run_b", goal: "continue", status: "running", at: 9)], queued: [])),
            "it started the chat's next run")
        XCTAssertEqual(delivery(of: sent, in: chat([earlier, ended], queued: [])), .sentToRun, "neither is seen yet")
    }

    /// Item 3710: the daemon names the queued message a sending made; the newest one of the same words may be another's.
    func testTheQueuedMessageIsTheOneTheDaemonNames() {
        let twin: (String, Int) -> QueuedMessageView = { QueuedMessageView(id: $0, threadId: "thr_1", position: $1, text: "continue", createdAt: 1, source: "phone") }
        var queue: QueueView = QueueView(held: false, messages: [twin("q1", 1), twin("q2", 2)], besideRunId: nil, besideThreadId: nil)
        let item: OutboxItem = OutboxItem(
            id: "k1", action: .message(thread: "thr_1", text: "continue", images: [], uploaded: [], picks: .none), createdAt: 1)
        func queuedId() -> String? { accepted(from: .delivered(item, queue: queue), at: 2, runsBefore: [], newestEventBefore: 0, drawsTasks: false)?.queuedId }
        XCTAssertEqual(queuedId(), "q2", "an older daemon names none")
        queue.messageId = "q1"
        XCTAssertEqual(queuedId(), "q1")
    }

    func testOneSubmitSendsEveryAnsweredQuestionAndTheRecommendedOptionComesFirst() {
        let options: [AskOption] = [AskOption(label: "Keep", detail: "", recommended: false), AskOption(label: "Close both", detail: "", recommended: true)]
        XCTAssertEqual(shownOptions(options).map(\.label), ["Close both", "Keep"])
        let one: QuestionDraft = QuestionDraft.empty.picking("Keep", multiple: false).picking("Close both", multiple: false)
        XCTAssertEqual(one.chosen, ["Close both"], "one answer: the new pick replaces the old")
        let several: QuestionDraft = QuestionDraft.empty.picking("Keep", multiple: true).picking("Close both", multiple: true)
        XCTAssertEqual(several.chosen, ["Keep", "Close both"])
        let asks: [ApprovalRecord] = [
            record("q1", at: 1, severity: "question", args: ["question": .string("A?"), "options": .array([.string("Keep"), .string("Close both")])]),
            record("q2", at: 2, severity: "question", args: ["question": .string("B?")]),
            record("q3", at: 3, severity: "question", args: ["question": .string("C?")]),
            record("a1", at: 4),
        ]
        let entries: [DockEntry] = dockEntries(
            asks: asks, chatRuns: ["run_a"], outbox: [], online: true, local: ["q3": .submitting], shown: [], decided: [:], answeredHere: [])
        let drafts: [String: QuestionDraft] = [
            "q1": QuestionDraft(chosen: ["Close both", "Keep"], written: "today"), "q2": .empty, "q3": QuestionDraft(chosen: [], written: "x"),
            "a1": QuestionDraft(chosen: [], written: "y"),
        ]
        let sent = submittedAnswers(entries, drafts: drafts)
        XCTAssertEqual(sent.map(\.ask.id), ["q1"], "unanswered, already sending and non-questions are left")
        XCTAssertEqual(sent.first?.answer, "Keep; Close both\ntoday", "the labels in Dot's order, then the words")
    }

    /// Item 4269: an answer leads to the next question without one, past answered ones and other asks, round to the first.
    func testAnAnswerLeadsToTheNextQuestionWithoutOne() {
        let entries: [DockEntry] = dockEntries(
            asks: [
                record("q1", at: 1, severity: "question", args: ["question": .string("A?")]), record("a1", at: 2),
                record("q2", at: 3, severity: "question", args: ["question": .string("B?")]),
                record("q3", at: 4, severity: "question", args: ["question": .string("C?")]),
            ],
            chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: [], decided: [:], answeredHere: [])
        let said: QuestionDraft = QuestionDraft(chosen: [], written: "x")
        XCTAssertEqual(nextQuestion(after: "q1", entries: entries, drafts: ["q1": said]), "q2", "past the step to allow")
        XCTAssertEqual(nextQuestion(after: "q1", entries: entries, drafts: ["q1": said, "q2": said]), "q3")
        XCTAssertEqual(nextQuestion(after: "q3", entries: entries, drafts: ["q2": said, "q3": said]), "q1", "one passed over comes last")
        XCTAssertNil(nextQuestion(after: "q3", entries: entries, drafts: ["q1": said, "q2": said, "q3": said]), "all have one: Submit")
        XCTAssertEqual(askShown(afterLeaving: "q2", before: ["q1", "q2", "q3"], now: ["q1", "q3"]), "q3", "skipped: on, not back to the first")
        XCTAssertEqual(askShown(afterLeaving: "q3", before: ["q1", "q2", "q3"], now: ["q1", "q2"]), "q2")
    }

    private func runRecord(_ id: String, parent: String?) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr", goal: "g", mode: "task", model: "m", status: "running", createdAt: 1, finishedAt: nil, result: "", parentRunId: parent,
            source: "ui", effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    func testAChatOwnsTheRunsNoRunOfItStartedAndAHelpersOwnChatOwnsItsRun() {
        let parentChat: [RunRecord] = [runRecord("run_b", parent: nil), runRecord("run_h1", parent: "run_b")]
        XCTAssertEqual(ownRuns(in: parentChat, helperRunIds: []).map(\.id), ["run_b"], "a helper's run is told by the capsule's helpers segment")
        // A window that lost the parent run still hides the helper the view lists.
        XCTAssertEqual(ownRuns(in: [runRecord("run_h1", parent: "run_gone")], helperRunIds: ["run_h1"]).map(\.id), [])
        // The helper's own chat: its parent run is in another chat.
        XCTAssertEqual(ownRuns(in: [runRecord("run_h1", parent: "run_b")], helperRunIds: []).map(\.id), ["run_h1"])
    }

    /// Item 4079: a card offers to keep its values only where the Mac says how long one may be, and says so when one of
    /// its names is kept already.
    func testASecretCardOffersToKeepOnlyWhereTheMacSaysHowLong() {
        func card(_ args: [String: JSONValue]) -> Ask {
            ask(of: record("s", at: 1, severity: "secret", args: args, tool: "ask_secret"), chatRuns: ["run_a"])
        }
        func field(_ saved: Bool) -> JSONValue {
            var made: [String: JSONValue] = ["name": .string("DEMO_TOKEN"), "label": .string("Demo"), "kind": .string("secret")]
            if saved { made["saved"] = .bool(true) }
            return .object(made)
        }
        XCTAssertNil(card(["label": .string("Demo"), "name": .string("DEMO_TOKEN")]).keep, "an older Mac: no switch")
        XCTAssertEqual(
            card(["label": .string("Demo"), "keep_max_chars": .int(2238), "fields": .array([field(false)])]).keep,
            KeepOffer(most: 2238, replaces: false))
        XCTAssertEqual(
            card(["label": .string("Demo"), "keep_max_chars": .int(2238), "fields": .array([field(true)])]).keep,
            KeepOffer(most: 2238, replaces: true), "a card of one field says it too, though it draws one box")
        XCTAssertTrue(keepFits(["abcd", "  abcd \n"], most: 4), "the spaces around a value are not kept")
        XCTAssertFalse(keepFits(["abcd", "abcde"], most: 4))
        XCTAssertFalse(keepFits(["e\u{301}e\u{301}e\u{301}"], most: 4), "counted as the Mac counts: six code points")
    }

    /// Item 4079: the card that lets a chat use a saved key is an ordinary approval in the Mac's words, with no standing yes.
    func testTheUseOfASavedKeyIsAnApprovalThatCannotBeRemembered() {
        let card: Ask = ask(
            of: record("u", at: 1, severity: "high", args: ["kind": .string("meta"), "target": .string(""), "flags": .array([.string("vault_fill")])], tool: "ask_secret"),
            chatRuns: ["run_a"])
        XCTAssertEqual(card.kind, .approval)
        XCTAssertFalse(card.rememberable)
        XCTAssertNil(card.keep)
        XCTAssertEqual(card.target, "")
    }

    /// Item 4378: a website's sign-in card is read from its own argument, its one field too, so that it is drawn as a
    /// sign-in card, with no way to send the password as a message.
    func testASignInCardIsReadFromItsOwnArgument() {
        let card: Ask = ask(
            of: record("s", at: 1, severity: "secret", args: [
                "label": .string("Sign in to shop.example as ada"), "why": .string("Dot types this.\n\nTo read the orders."),
                "dots_line": .string("Dot types this."), "name": .string("PASSWORD"),
                "fields": .array([.object(["name": .string("PASSWORD"), "label": .string("Password for shop.example"), "kind": .string("secret")])]),
                "sign_in": .object(["website": .string("https://shop.example"), "username": .string("ada")]),
            ], tool: "ask_secret"), chatRuns: ["run_a"])
        XCTAssertEqual(card.signIn, SignInAsk(site: "shop.example", username: "ada"))
        XCTAssertEqual(card.why, "To read the orders.", "Dot's own line is said by the app")
        XCTAssertFalse(card.tiedToNoSite)
        XCTAssertEqual(card.secretFields.map(\.name), ["PASSWORD"])
    }

    /// Item 2040: a card of several secrets is read with each field's kind and the daemon's limits; one of one value keeps
    /// its one box. Save waits until every field holds a value long enough and not too long.
    func testACardOfSeveralSecretsIsReadWithItsFieldsAndSaveWaitsForEach() {
        func field(_ name: String, _ label: String, _ kind: String, _ most: Int) -> JSONValue {
            .object(["name": .string(name), "label": .string(label), "kind": .string(kind), "min_chars": .int(4), "max_chars": .int(most)])
        }
        let card: Ask = ask(
            of: record("s", at: 1, severity: "secret", args: [
                "label": .string("App Store Connect API key"), "why": .string("To upload the build."),
                "fields": .array([field("ASC_ISSUER_ID", "Issuer ID", "text", 8192), field("ASC_KEY", "Key file", "file", 16384)]),
            ], tool: "ask_secret"), chatRuns: ["run_a"])
        XCTAssertEqual(card.kind, .secret)
        XCTAssertEqual(card.secretFields.map(\.name), ["ASC_ISSUER_ID", "ASC_KEY"])
        XCTAssertEqual(card.secretFields.map(\.kind), [.text, .file])
        XCTAssertEqual(card.secretFields.map(\.most), [8192, 16384])
        let single: Ask = ask(
            of: record("t", at: 1, severity: "secret", args: [
                "name": .string("DEMO_TOKEN"), "label": .string("Demo"), "fields": .array([field("DEMO_TOKEN", "Demo", "secret", 8192)]),
            ], tool: "ask_secret"), chatRuns: ["run_a"])
        XCTAssertEqual(single.secretFields, [], "a card of one value keeps its one box")
        let fields: [SecretField] = card.secretFields
        XCTAssertEqual(secretLeastCharacters, 4, "a six-character secret fits the card (item 3782)")
        XCTAssertFalse(secretFieldsReady(fields, values: [:]))
        XCTAssertFalse(secretFieldsReady(fields, values: ["ASC_ISSUER_ID": "69a6de70-made-up"]), "a field left empty")
        XCTAssertFalse(secretFieldsReady(fields, values: ["ASC_ISSUER_ID": "abc", "ASC_KEY": String(repeating: "x", count: 40)]))
        XCTAssertFalse(secretFieldsReady(fields, values: ["ASC_ISSUER_ID": "69a6de70-made-up", "ASC_KEY": String(repeating: "x", count: 16385)]))
        XCTAssertTrue(secretFieldsReady(fields, values: ["ASC_ISSUER_ID": "69a6de70-made-up", "ASC_KEY": String(repeating: "x", count: 40)]))
        // Item 3990: Return saves from the last box that takes typing once every field is ready, as Save securely
        // does; this card ends in a file, so its Issuer ID box is that box. Earlier boxes and a card not yet ready
        // never save on Return.
        let ready: [String: String] = ["ASC_ISSUER_ID": "69a6de70-made-up", "ASC_KEY": String(repeating: "x", count: 40)]
        XCTAssertTrue(secretReturnSaves(fields[0], fields: fields, values: ready))
        XCTAssertFalse(secretReturnSaves(fields[0], fields: fields, values: ["ASC_ISSUER_ID": "69a6de70-made-up"]), "the file not yet picked")
        XCTAssertFalse(secretReturnSaves(fields[1], fields: fields, values: ready), "a file field takes no typing")
        let typed: [SecretField] = [
            SecretField(name: "A_ID", label: "ID", kind: .text, least: 4, most: 8192),
            SecretField(name: "A_KEY", label: "Key", kind: .secret, least: 4, most: 8192),
        ]
        let filled: [String: String] = ["A_ID": "made-up-id", "A_KEY": "made-up-key"]
        XCTAssertTrue(secretReturnSaves(typed[1], fields: typed, values: filled))
        XCTAssertFalse(secretReturnSaves(typed[0], fields: typed, values: filled), "not the last box")
        XCTAssertFalse(secretReturnSaves(typed[1], fields: typed, values: ["A_KEY": "made-up-key"]), "a field left empty")
    }

    /// Item 2965: a hand-off of one payment click offers "Allow Dot to do this payment" with what is paid; no other hand-off
    /// does, and the yes that allows says so, with the proof, and no note.
    func testAHandOffOfOnePaymentClickOffersToLetDotMakeIt() throws {
        let json = #"""
            [
              {"id":"pay","run_id":"run_a","created_at":1,"status":"pending","tool":"browser_act","summary":"click e9 'Buy credits'","severity":"handoff",
               "args":{"flags":["financial"],"allowable":true,"pays":{"host":"billing.example.com","button":"click e9 'Buy credits'","amount":"19.90 EUR"}},
               "note":"","kept_until":null},
              {"id":"plain","run_id":"run_a","created_at":2,"status":"pending","tool":"handoff","summary":"Solve the captcha","severity":"handoff",
               "args":{},"note":"","kept_until":null},
              {"id":"kept","run_id":"run_a","created_at":3,"status":"left","tool":"browser_act","summary":"click e9 'Buy credits'","severity":"handoff",
               "args":{"flags":["financial"],"allowable":true,"pays":{"host":"billing.example.com","button":"b","amount":"19.90 EUR"}},"note":"","kept_until":99}
            ]
            """#
        let records: [ApprovalRecord] = try JSONDecoder().decode([ApprovalRecord].self, from: Data(json.utf8))
        let entries: [DockEntry] = dockEntries(
            asks: records, chatRuns: ["run_a"], outbox: [], online: true, local: [:], shown: [], decided: [:], answeredHere: [])
        XCTAssertEqual(entries[0].ask.allowablePayment, AllowablePayment(host: "billing.example.com", button: "click e9 'Buy credits'", amount: "19.90 EUR"))
        XCTAssertNil(entries[1].ask.allowablePayment)
        XCTAssertNil(entries[2].ask.allowablePayment, "a kept hand-off says the owner did it: it never allows a payment")
        let body: [String: JSONValue] = try JSONDecoder().decode(
            [String: JSONValue].self,
            from: DaemonAPI.json(ProvenDecisionBody(approve: true, note: "", proof: PaymentProofBody(phone: "ph_1", signature: "c2ln"), allowPayment: true)))
        XCTAssertEqual(body["allow_payment"], .bool(true))
        let plain: [String: JSONValue] = try JSONDecoder().decode(
            [String: JSONValue].self, from: DaemonAPI.json(ProvenDecisionBody(approve: true, note: "", proof: PaymentProofBody(phone: "ph_1", signature: "c2ln"))))
        XCTAssertNil(plain["allow_payment"])
    }
}
