import XCTest

@testable import DotEngine
@testable import DotNext

/// What VoiceOver is told of an open chat (item 3903): each answer and each card once, and nothing else.
final class ChatNewsTests: XCTestCase {
    private func run(_ id: String, status: String, at: Double, said: String) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr", goal: "g \(id)", mode: "task", model: "fixture:model", status: status, createdAt: at,
            finishedAt: status == "done" ? at + 5 : nil, result: said, parentRunId: nil, source: "ui", effort: "medium",
            inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func chat(_ runs: [RunRecord], asks: [ApprovalRecord], freshness: Freshness) -> ChatProjection {
        let view: ThreadView = ThreadView(
            revision: 1, thread: ThreadRecord(id: "thr", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: runs, older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil), asks: asks, helpers: [],
            background: [], reactions: [], drafts: [])
        return ChatProjection.drawn(view: view, events: [], freshness: freshness)
    }

    private func approval(_ id: String, run: String) -> ApprovalRecord {
        ApprovalRecord(
            id: id, runId: run, createdAt: 30, status: "pending", tool: "shell", summary: "Delete **three** files", severity: "approval",
            args: nil, note: nil, keptUntil: nil, decidedBy: nil)
    }

    private func picture(_ chat: ChatProjection) -> ChatPicture {
        let rows: [TranscriptItem] = transcript(of: chat, pending: [], mode: .showAll, streaming: true, context: .none)
        let asks: [DockEntry] = dockEntries(
            asks: chat.view?.asks ?? [], chatRuns: Set(chat.view?.runs.map(\.id) ?? []), outbox: [], online: true, local: [:], shown: [],
            decided: [:], answeredHere: [])
        return chatPicture(chat: chat, rows: rows, asks: asks)
    }

    /// The chat as each step leaves it, and what each step says.
    private func told(_ steps: [(ChatProjection, ChatEar)], from: ChatHeard) -> [[ChatNews]] {
        var heard: ChatHeard = from
        return steps.map { chat, ear in
            let step = chatNews(heard, picture: picture(chat), ear: ear)
            heard = step.heard
            return step.news
        }
    }

    private var first: RunRecord { run("a", status: "done", at: 10, said: "The first answer.") }
    private var working: RunRecord { run("b", status: "running", at: 20, said: "") }
    private var done: RunRecord { run("b", status: "done", at: 20, said: "## Trains\n\nThe **13:22** is [the best](https://example.com/x).") }

    func testAFinishedAnswerIsSaidOnceInPlainWords() {
        let open: ChatProjection = chat([first, working], asks: [], freshness: .live)
        let writing: ChatProjection = open.writing("The 13:2", run: "b")
        let finished: ChatProjection = chat([first, done], asks: [], freshness: .live)
        let news: [[ChatNews]] = told([(open, .here), (writing, .here), (finished, .here), (finished, .here)], from: .opening)
        XCTAssertEqual(news, [[], [], [.answer(start: "Trains\nThe 13:22 is the best.")], []])
    }

    func testOpeningAChatSaysNothingUntilItIsCurrent() {
        let cached: ChatProjection = chat([first], asks: [approval("ap", run: "a")], freshness: .cached)
        let live: ChatProjection = chat([first, done], asks: [approval("ap", run: "a")], freshness: .live)
        XCTAssertEqual(told([(cached, .here), (live, .here)], from: .opening), [[], []])
    }

    func testOlderMessagesComingInAreNoNews() {
        let newest: ChatProjection = chat([done], asks: [], freshness: .live)
        var older: ChatProjection = newest
        older.earlier = [first]
        XCTAssertEqual(told([(newest, .here), (older, .here)], from: .opening), [[], []])
    }

    func testAReconnectOrARebuildSaysNothingAgain() {
        let open: ChatProjection = chat([first], asks: [], freshness: .live)
        let finished: ChatProjection = chat([first, done], asks: [approval("ap", run: "b")], freshness: .live)
        let lost: ChatProjection = chat([first, done], asks: [approval("ap", run: "b")], freshness: .cached)
        let news: [[ChatNews]] = told([(open, .here), (finished, .here), (lost, .here), (finished, .here)], from: .opening)
        XCTAssertEqual(news.map(\.count), [0, 2, 0, 0])
    }

    func testACardIsSaidOnceWithWhatItAsks() {
        let open: ChatProjection = chat([working], asks: [], freshness: .live)
        let asking: ChatProjection = chat([working], asks: [approval("ap", run: "b")], freshness: .live)
        let news: [[ChatNews]] = told([(open, .here), (asking, .here), (asking, .here)], from: .opening)
        XCTAssertEqual(news.map(\.count), [0, 1, 0])
        guard case .ask(let ask) = news[1].first else { return XCTFail("the card was not told") }
        let words: String = spokenWords(.ask(ask), actor: "Dot")
        XCTAssertEqual(words, askTitle(ask) + "\nDelete three files")
    }

    func testAnAppNotInFrontSaysNothingAndTellsItOnceBack() {
        let open: ChatProjection = chat([first], asks: [], freshness: .live)
        let finished: ChatProjection = chat([first, done], asks: [], freshness: .live)
        let news: [[ChatNews]] = told([(open, .here), (finished, .away), (finished, .here), (finished, .here)], from: .opening)
        XCTAssertEqual(news.map(\.count), [0, 0, 1, 0])
    }

    func testWhatTalkSaysItselfIsNotSaidAgain() {
        let open: ChatProjection = chat([first], asks: [], freshness: .live)
        let finished: ChatProjection = chat([first, done], asks: [], freshness: .live)
        XCTAssertEqual(told([(open, .here), (finished, .talking), (finished, .here)], from: .opening), [[], [], []])
    }

    func testAChatBegunHereSaysItsFirstAnswer() {
        let finished: ChatProjection = chat([done], asks: [], freshness: .syncing)
        XCTAssertEqual(told([(finished, .here)], from: .newChat).map(\.count), [1])
    }

    /// Item 4337: a call waited for the check of an answer (2.8 s) before it said it.
    func testACallSaysAnAnswerAsItStandsReadyAndAgainOnlyWhenTheCheckChangedIt() {
        func at(_ ready: [String: String], _ ended: [FinishedAnswer]) -> ChatPicture {
            ChatPicture(current: true, answers: ended, asks: [], newest: 5, ready: ready, atWork: [])
        }
        func said(_ before: [String: CallSaid], _ picture: ChatPicture, _ answers: [FinishedAnswer] = [], opened: Bool = true) -> (said: [String: CallSaid], words: [String]) {
            let next = callAnswers(before, picture: picture, answers: answers, opened: opened, quiet: false)
            return (next.said, next.lines.map(\.markdown))
        }
        let early = said([:], at(["b": "The **13:22**."], []))
        XCTAssertEqual(early.words, ["The **13:22**."])
        XCTAssertEqual(said(early.said, at(["b": "The **13:22**."], [])).words, [], "said once")
        let same: [FinishedAnswer] = [FinishedAnswer(key: "b", markdown: "The 13:22.", ended: 9)]
        XCTAssertEqual(said(early.said, at([:], same), same).words, [], "the end brings the same words")
        let other: [FinishedAnswer] = [FinishedAnswer(key: "b", markdown: "The 14:05.", ended: 9)]
        XCTAssertEqual(said(early.said, at([:], other), other).words, ["The 14:05."])
        let longer: [FinishedAnswer] = [FinishedAnswer(key: "b", markdown: "The 13:22.\n\nFast mode was off.", ended: 9)]
        XCTAssertEqual(said(early.said, at([:], longer), longer).words, ["Fast mode was off."], "only what was added")
        XCTAssertEqual(said([:], at(["b": "The 13:22."], []), opened: false).words, [], "the chat is not read yet")
    }

    /// Item 4345: what a call says of a run that writes, sentence by sentence, and that nothing is said twice.
    func testACallSaysAReplyWhileItIsWritten() {
        func at(_ replies: [String], ready: String? = nil) -> ChatPicture {
            ChatPicture(
                current: true, answers: [], asks: [], newest: 5, ready: ready.map { ["b": $0] } ?? [:], atWork: ["b"],
                replies: ["b": replies.enumerated().map { SpokenReply(step: $0, markdown: $1) }])
        }
        var said: [String: CallSaid] = [:]
        func says(_ picture: ChatPicture, opened: Bool = true, quiet: Bool = false) -> [String] {
            let next = callAnswers(said, picture: picture, answers: [], opened: opened, quiet: quiet)
            said = next.said
            return next.lines.map(\.markdown)
        }
        XCTAssertEqual(says(at(["Looking."])), ["Looking."])
        XCTAssertEqual(says(at(["Looking.", "One file."])), [], "a task of many steps does not talk without a pause")
        XCTAssertEqual(says(at(["Looking.", "One file.", "The **13:22**."]), quiet: true), ["The **13:22**."])
        XCTAssertEqual(says(at(["Looking.", "One file.", "The **13:22**. It is on time."])), ["It is on time."])
        XCTAssertEqual(says(at(["Looking.", "One file."], ready: "The 13:22. It is on time. Platform 4.")), ["Platform 4."], "the answer goes on where the reply stood")
        XCTAssertEqual(says(at([], ready: "The 13:22. It is on time. Platform 4.")), [])
        said = [:]
        XCTAssertEqual(says(at(["Looking."]), opened: false), [])
        XCTAssertEqual(says(at(["Looking."])), [], "the run was at work as the call began")
        XCTAssertNil(wordsLeft(of: "The 14:05.", after: "The 13:22."))
        XCTAssertNil(wordsLeft(of: "Nothing was found.", after: "No."), "a word is whole")
    }

    /// What the check changed is read though the first answer took all that is read of one, or a tap cut it (item 4345).
    func testAChangedAnswerIsReadUnderAPartOfItsOwn() {
        func at(_ ready: String, _ replies: [String]) -> ChatPicture {
            ChatPicture(
                current: true, answers: [], asks: [], newest: 5, ready: ["b": ready], atWork: ["b"],
                replies: ["b": replies.enumerated().map { SpokenReply(step: $0, markdown: $1) }])
        }
        func next(_ said: [String: CallSaid], _ picture: ChatPicture) -> (said: [String: CallSaid], lines: [CallLine], answered: Bool) {
            callAnswers(said, picture: picture, answers: [], opened: true, quiet: false)
        }
        let writing = callAnswers([:], picture: ChatPicture(
            current: true, answers: [], asks: [], newest: 5, ready: [:], atWork: ["b"], replies: ["b": [SpokenReply(step: 0, markdown: "One.")]]),
            answers: [], opened: true, quiet: false)
        let whole = next(writing.said, at("One. Two.", []))
        XCTAssertEqual(whole.lines.map(\.part), writing.lines.map(\.part), "one answer, one measure")
        let added = next(whole.said, at("One. Two.\n\nNot confirmed.", []))
        XCTAssertEqual(added.lines.map(\.markdown), ["Not confirmed."])
        let other = next(added.said, at("Three.", []))
        XCTAssertEqual(other.lines.map(\.markdown), ["Three."])
        XCTAssertEqual(Set((whole.lines + added.lines + other.lines).map(\.part)).count, 3)
    }

    /// Item 4337: a silent call goes on for an answer still checked, and ends beside a card or another task.
    func testOnlyASaidAnswerWhoseRunIsAtWorkIsStillChecked() {
        let said: [String: CallSaid] = ["b": CallSaid(answer: "The 13:22.")]
        XCTAssertTrue(answerChecked(said, picture: picture(chat([first, working], asks: [], freshness: .live))))
        XCTAssertFalse(answerChecked([:], picture: picture(chat([first, working], asks: [], freshness: .live))), "another task's work")
        let waits: RunRecord = run("b", status: "blocked", at: 20, said: "")
        XCTAssertFalse(
            answerChecked(said, picture: picture(chat([first, waits], asks: [approval("ap", run: "b")], freshness: .live))),
            "it waits for the owner, who may have walked away")
        XCTAssertFalse(answerChecked(said, picture: picture(chat([first, done], asks: [], freshness: .live))), "checked")
    }

    func testALongAnswerIsCutAtAWord() {
        let start: String = spokenStart(String(repeating: "word ", count: 200)) ?? ""
        XCTAssertLessThanOrEqual(start.count, spokenLimit + 1)
        XCTAssertTrue(start.hasSuffix("word\u{2026}"), start)
        XCTAssertNil(spokenStart("---"))
    }
}
