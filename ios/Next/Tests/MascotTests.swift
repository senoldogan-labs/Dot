import DotEngine
import DotLook
import XCTest

@testable import DotNext

/// Dot's mascot on the iPhone (item 3067): the status word and the typing bubble follow the live line as item 3009
/// had them; the clip follows the engine's state by raw value; a session seeds old history instead of replaying it,
/// shows a reaction once when a run ends or a memory is saved, and holds a state for the dwell before the next.
@MainActor
final class MascotTests: XCTestCase {
    func testTheStatusWordSaysTheKindOfWorkAndATypingBubbleOnlyWhileDotIsAtItsOwnWork() {
        XCTAssertEqual(mascotStatusWords(.thinking), "💭 Thinking")
        XCTAssertEqual(mascotStatusWords(.tool(HelperStep(tool: "web_search", target: "", line: "", at: 0))), "🔎 Searching")
        XCTAssertEqual(mascotStatusWords(.tool(HelperStep(tool: "generate_image", target: "", line: "", at: 0))), "🎨 Drawing")
        XCTAssertEqual(mascotStatusWords(.tool(HelperStep(tool: "browser_click", target: "", line: "", at: 0))), "🌐 Browsing")
        XCTAssertEqual(mascotStatusWords(.tool(HelperStep(tool: "shell", target: "ls", line: "", at: 0))), "⚙️ Working")
        XCTAssertEqual(mascotStatusWords(.waitingForYou), "🙋 Waiting for you")
        let working: WorkNow = .tool(HelperStep(tool: "shell", target: "ls", line: "", at: 0))
        for now: WorkNow in [.queued, .typing, .thinking, working, .handoff(agent: "Ada"), .told("Checking")] {
            XCTAssertFalse(typingShown(now, showsMascot: true, line: .live), "\(now)")
            XCTAssertFalse(typingShown(now, showsMascot: false, line: .live), "\(now)")
            XCTAssertTrue(typingShown(now, showsMascot: true, line: .none), "\(now)")
            XCTAssertFalse(typingShown(now, showsMascot: false, line: .none), "\(now)")
            XCTAssertFalse(typingShown(now, showsMascot: false, line: .fold), "\(now)")
        }
        // Item 3999: with the steps open, a call at work and a helper have a row that moves; the rest has the dots.
        for now: WorkNow in [.queued, .typing, .thinking, .told("Checking")] {
            XCTAssertTrue(typingShown(now, showsMascot: true, line: .fold), "\(now)")
        }
        for now: WorkNow in [working, .handoff(agent: "Ada")] {
            XCTAssertFalse(typingShown(now, showsMascot: true, line: .fold), "\(now)")
        }
        for now: WorkNow in [.writing, .waitingForYou, .waitingAway, .stopping] {
            for line: ChatWorkLine in [.none, .fold, .live] {
                XCTAssertFalse(typingShown(now, showsMascot: true, line: line), "\(now)")
                XCTAssertFalse(typingShown(now, showsMascot: false, line: line), "\(now)")
            }
        }
    }

    /// Item 3605 (issue #2939): the hero holds the player only while the transcript is truly empty; a chat
    /// with a message whose run has not arrived as a run yet keeps the mascot in its header, never nowhere.
    func testTheHeroHoldsThePlayerOnlyWhileTheChatIsTrulyEmpty() {
        func place(
            showsMascot: Bool = true, withDot: Bool = true, loaded: Bool = true, hasItems: Bool = false,
            hasPending: Bool = false, starting: Bool = false, hasPlaceholder: Bool = false
        ) -> MascotPlacement {
            mascotPlacement(
                showsMascot: showsMascot, withDot: withDot, loaded: loaded, hasItems: hasItems,
                hasPending: hasPending, starting: starting, hasPlaceholder: hasPlaceholder)
        }
        XCTAssertEqual(place(), .hero, "a loaded, empty chat with Dot greets with the large mascot")
        XCTAssertEqual(place(hasItems: true), .header, "one sent message and its answer: the header holds it")
        XCTAssertEqual(place(hasPending: true), .header, "a pending message is a message")
        XCTAssertEqual(place(starting: true), .header, "a run starting is no longer an empty chat")
        XCTAssertEqual(place(hasPlaceholder: true), .header, "a notice in place of the transcript is not empty")
        XCTAssertEqual(place(loaded: false), .header, "still loading: no hero flash, the header holds it")
        XCTAssertEqual(place(showsMascot: false), .none, "Show Dot in chats off")
        XCTAssertEqual(place(withDot: false), .none, "an agent's, a team's and a helper's chat wear their own faces")
        XCTAssertEqual(place(showsMascot: false, hasItems: true), .none)
    }

    func testOnlyTheLiveLineTakesOverTheThinkingCaption() {
        for now: WorkNow in [.queued, .typing, .thinking] {
            let head = MascotAtWork(now, line: .live)
            XCTAssertFalse(head.showsWords)
            XCTAssertEqual(head.words, mascotStatusWords(now))
            XCTAssertTrue(MascotAtWork(now, line: .none).showsWords)
        }
        XCTAssertTrue(MascotAtWork(.thinking, line: .fold).showsWords)
        let search = HelperStep(tool: "web_search", target: "", line: "", at: 0)
        for now: WorkNow in [.tool(search), .stopping, .writing] {
            XCTAssertTrue(MascotAtWork(now, line: .live).showsWords, "\(now)")
        }
        for line: ChatWorkLine in [.live, .fold, .none] {
            for now: WorkNow in [.waitingForYou, .waitingAway] {
                XCTAssertFalse(MascotAtWork(now, line: line).showsWords, "the chat itself says that it waits on the owner: \(now)")
            }
        }
    }

    func testTheLineReflectsTheActualRowNotJustTheStepPreference() {
        for now: WorkNow in [.queued, .typing, .preparing] {
            XCTAssertEqual(chatWorkLine(now, activity: nil, linesTheWork: false, stepsOpen: false, wordsInSight: true), .live)
            XCTAssertEqual(chatWorkLine(now, activity: nil, linesTheWork: true, stepsOpen: true, wordsInSight: true), .live)
        }
        XCTAssertEqual(chatWorkLine(.thinking, activity: nil, linesTheWork: true, stepsOpen: false, wordsInSight: true), .live)
        XCTAssertEqual(chatWorkLine(.thinking, activity: nil, linesTheWork: true, stepsOpen: true, wordsInSight: true), .fold)
        XCTAssertEqual(chatWorkLine(.thinking, activity: nil, linesTheWork: false, stepsOpen: false, wordsInSight: true), .none)
        // Item 4268: with streaming off the stream has no live thought, so the line says the thinking itself.
        XCTAssertEqual(chatWorkLine(.thinking, activity: nil, linesTheWork: true, stepsOpen: true, wordsInSight: false), .live)
        XCTAssertEqual(chatWorkLine(.thinking, activity: nil, linesTheWork: false, stepsOpen: false, wordsInSight: false), .live)
        XCTAssertEqual(chatWorkLine(.writing, activity: nil, linesTheWork: true, stepsOpen: false, wordsInSight: true), .none)
        let wait = HelperStep(tool: "wait_until", target: "", line: "Checking", at: 0)
        let line = chatWorkLine(.tool(wait), activity: .tool(wait), linesTheWork: true, stepsOpen: true, wordsInSight: true)
        guard case .waiting(_, true) = line else { return XCTFail("An active wait has priority over the fold button") }
        XCTAssertEqual(chatWorkLine(.stopping, activity: .tool(wait), linesTheWork: true, stepsOpen: true, wordsInSight: true), .live)
        // Item 4269: an ask says its own wait, so no line does, but for the way to fold open steps.
        XCTAssertEqual(chatWorkLine(.waitingForYou, activity: .tool(wait), linesTheWork: true, stepsOpen: false, wordsInSight: true), .none)
        XCTAssertEqual(chatWorkLine(.waitingForYou, activity: .tool(wait), linesTheWork: true, stepsOpen: true, wordsInSight: true), .fold)
    }

    /// Item 3762: a summary under way has no row in the work log, so the live line says it with the steps open too.
    func testASummaryUnderWayHasTheLiveLineWithTheStepsOpen() {
        let line = chatWorkLine(.compacting, activity: nil, linesTheWork: true, stepsOpen: true, wordsInSight: true)
        XCTAssertEqual(line, .live)
        XCTAssertTrue(workLineMoves(.compacting))
        XCTAssertFalse(MascotAtWork(.compacting, line: line).showsWords)
    }

    func testModelWaitIsStillAndCannotBeReplacedByWorkWordsOrAnOlderTool() {
        let now: WorkNow = .modelWait(.rateLimit, retryAt: 1234)
        let tool = HelperStep(tool: "wait_until", target: "", line: "Checking", at: 0)
        let line = chatWorkLine(now, activity: .tool(tool), linesTheWork: true, stepsOpen: true, wordsInSight: true)
        guard case .modelWait(let words) = line else { return XCTFail("the provider wait must have its own line") }
        XCTAssertEqual(words, workLineWords(now, wordsInSight: true))
        XCTAssertEqual(chatWorkLine(now, activity: nil, linesTheWork: false, stepsOpen: false, wordsInSight: true), line)
        XCTAssertFalse(summarySays(now))
        XCTAssertFalse(workLineMoves(now))
        XCTAssertFalse(typingShown(now, showsMascot: true, line: line))
        XCTAssertFalse(MascotAtWork(now, line: line).showsWords)
    }

    func testEveryMascotStateHasItsOwnVoiceOverWord() {
        let words: [String] = DotEngine.MascotState.allCases.map(mascotStateWords)
        XCTAssertEqual(Set(words).count, words.count, "no two states sound the same")
        XCTAssertTrue(words.allSatisfy { !$0.isEmpty })
        XCTAssertEqual(mascotStateWords(.idle), "Idle")
        XCTAssertEqual(mascotStateWords(.sleeping), "Asleep")
        XCTAssertEqual(mascotStateWords(.askRisky), "Waiting for your approval")
    }

    func testEveryEngineStateHasItsClipByRawValue() {
        for state in DotEngine.MascotState.allCases {
            XCTAssertEqual(mascotClip(for: state).rawValue, state.rawValue, state.rawValue)
        }
        XCTAssertEqual(DotEngine.MascotState.allCases.count, MascotClip.allCases.count)
    }

    func testTheFeedSaysWhatTheEngineHears() {
        XCTAssertEqual(mascotState(for: MascotFeed(connected: false).signal(reaction: nil)), .sleeping)
        XCTAssertEqual(mascotState(for: MascotFeed(voiceActive: true).signal(reaction: nil)), .voiceLive)
        XCTAssertEqual(mascotState(for: MascotFeed(pendingApproval: true).signal(reaction: nil)), .askRisky)
        XCTAssertEqual(mascotState(for: MascotFeed(work: .thinking).signal(reaction: nil)), .thinking)
        XCTAssertEqual(
            mascotState(for: MascotFeed(work: .tool(HelperStep(tool: "web_search", target: "", line: "", at: 0))).signal(reaction: nil)),
            .searching)
        XCTAssertEqual(mascotState(for: MascotFeed().signal(reaction: nil)), .idle, "the owner typing is idle")
        XCTAssertEqual(
            mascotState(for: MascotFeed(scheduledWork: .typing, hasScheduledRun: true).signal(reaction: nil)),
            .scheduleRun)
    }

    func testASessionSeedsOldHistoryAndShowsAReactionOnce() {
        let session: MascotSession = MascotSession()
        let start: Date = Date(timeIntervalSince1970: 1_000)
        let ended: MascotFeed.RunEnd = MascotFeed.RunEnd(runId: "run-1", status: "done", endReason: nil)
        session.apply(MascotFeed(runEnds: [ended]), now: start)
        XCTAssertEqual(session.state, .idle, "opening a chat does not replay the last run's reaction")

        let working: MascotFeed.RunEnd = MascotFeed.RunEnd(runId: "run-2", status: "running", endReason: nil)
        session.apply(MascotFeed(work: .thinking, runEnds: [ended, working]), now: start.addingTimeInterval(2))
        XCTAssertEqual(session.state, .thinking)

        let done: MascotFeed.RunEnd = MascotFeed.RunEnd(runId: "run-2", status: "done", endReason: nil)
        session.apply(MascotFeed(runEnds: [ended, done]), now: start.addingTimeInterval(4))
        XCTAssertEqual(session.state, .completed)
        XCTAssertEqual(session.playId, "run-2/completed")

        session.clipEnded("run-2/completed", now: start.addingTimeInterval(6))
        XCTAssertEqual(session.state, .idle)
        session.apply(MascotFeed(runEnds: [ended, done]), now: start.addingTimeInterval(8))
        XCTAssertEqual(session.state, .idle, "the same end is not shown twice")
    }

    func testASessionSeedsOnTheFirstLoadedFeedNotTheFirstFeed() {
        let session: MascotSession = MascotSession()
        let start: Date = Date(timeIntervalSince1970: 1_500)
        // A chat still loading feeds an empty, not-loaded feed first (its history has not arrived).
        session.apply(MascotFeed(loaded: false), now: start)
        XCTAssertEqual(session.state, .idle)
        // The history then arrives: ended runs and a memory save, all old. None of it replays.
        let history: MascotFeed = MascotFeed(
            runEnds: [
                MascotFeed.RunEnd(runId: "run-1", status: "done", endReason: nil),
                MascotFeed.RunEnd(runId: "run-2", status: "blocked", endReason: nil),
            ],
            memoryCalls: [MascotFeed.MemoryCall(eventId: 7, runId: "run-2", action: "save")])
        session.apply(history, now: start.addingTimeInterval(2))
        XCTAssertEqual(session.state, .idle, "history that arrives after an empty feed is seeded, not replayed")
        XCTAssertEqual(session.playId, DotEngine.MascotState.idle.rawValue)
        session.apply(history, now: start.addingTimeInterval(4))
        XCTAssertEqual(session.state, .idle, "no reaction was queued behind the seeding")
    }

    func testEarlierRunsAndLateEventsOfAnEndedRunAreNotReplayed() {
        let session: MascotSession = MascotSession()
        let start: Date = Date(timeIntervalSince1970: 1_800)
        let latest: MascotFeed.RunEnd = MascotFeed.RunEnd(runId: "run-9", status: "done", endReason: nil)
        session.apply(MascotFeed(runEnds: [latest]), now: start)
        // "Load earlier" puts older ended runs in front of the ones the chat opened with.
        let older: [MascotFeed.RunEnd] = [
            MascotFeed.RunEnd(runId: "run-7", status: "done", endReason: nil),
            MascotFeed.RunEnd(runId: "run-8", status: "failed", endReason: nil),
        ]
        session.apply(MascotFeed(runEnds: older + [latest]), now: start.addingTimeInterval(2))
        XCTAssertEqual(session.state, .idle, "an earlier page of runs is history, not new ends")
        // The ended latest run's events load after the chat: its memory save is history too.
        let save: MascotFeed.MemoryCall = MascotFeed.MemoryCall(eventId: 40, runId: "run-9", action: "save")
        session.apply(MascotFeed(runEnds: older + [latest], memoryCalls: [save]), now: start.addingTimeInterval(4))
        XCTAssertEqual(session.state, .idle, "a late memory save of an ended run does not replay")
        // A run started after them that ends is still shown.
        let fresh: MascotFeed.RunEnd = MascotFeed.RunEnd(runId: "run-10", status: "done", endReason: nil)
        session.apply(MascotFeed(runEnds: older + [latest, fresh]), now: start.addingTimeInterval(6))
        XCTAssertEqual(session.state, .completed)
    }

    func testAMemorySaveReactsAndAReadDoesNot() {
        let session: MascotSession = MascotSession()
        let start: Date = Date(timeIntervalSince1970: 2_000)
        session.apply(MascotFeed(work: .thinking), now: start)
        XCTAssertEqual(session.state, .thinking)
        let read: MascotFeed.MemoryCall = MascotFeed.MemoryCall(eventId: 1, runId: "run-1", action: "read")
        session.apply(MascotFeed(work: .thinking, memoryCalls: [read]), now: start.addingTimeInterval(2))
        XCTAssertEqual(session.state, .thinking)
        let save: MascotFeed.MemoryCall = MascotFeed.MemoryCall(eventId: 2, runId: "run-1", action: "save")
        session.apply(MascotFeed(work: .thinking, memoryCalls: [read, save]), now: start.addingTimeInterval(4))
        XCTAssertEqual(session.state, .memorySaving)
        session.clipEnded(session.playId, now: start.addingTimeInterval(6))
        XCTAssertEqual(session.state, .thinking, "the reaction hands back to the work under it")
    }

    func testTheDwellHoldsAStateBeforeTheNext() {
        let session: MascotSession = MascotSession()
        let start: Date = Date(timeIntervalSince1970: 3_000)
        session.apply(MascotFeed(work: .thinking), now: start)
        XCTAssertEqual(session.state, .thinking)
        session.apply(MascotFeed(), now: start.addingTimeInterval(0.5))
        XCTAssertEqual(session.state, .thinking, "a state shows for the dwell before the next")
        XCTAssertNotNil(session.holdUntil)
        session.wake(now: start.addingTimeInterval(0.5 + MascotDwell.minimum))
        XCTAssertEqual(session.state, .idle)
        XCTAssertNil(session.holdUntil)
    }

    func testAPendingApprovalPreemptsTheDwell() {
        let session: MascotSession = MascotSession()
        let start: Date = Date(timeIntervalSince1970: 4_000)
        session.apply(MascotFeed(work: .thinking), now: start)
        session.apply(MascotFeed(pendingApproval: true, work: .waitingForYou), now: start.addingTimeInterval(0.2))
        XCTAssertEqual(session.state, .askRisky)
    }

    /// Item 3996: the chat feeds its session while Talk covers it, covered, so a run ending during the call
    /// is observed then and its reaction expires under the call instead of queueing for the return — with
    /// the microphone open (voice_live over the reaction) and muted (no signal over it) alike. The surface
    /// and the player feeding the same feed take it once.
    func testARunEndingWhileCoveredDoesNotReplayOnReturn() {
        let session: MascotSession = MascotSession()
        let start: Date = Date(timeIntervalSince1970: 5_000)
        func end(_ run: String, _ status: String) -> MascotFeed.RunEnd {
            MascotFeed.RunEnd(runId: run, status: status, endReason: nil)
        }
        session.apply(MascotFeed(runEnds: [end("run-1", "done")]), now: start)
        session.apply(MascotFeed(work: .thinking, runEnds: [end("run-1", "done"), end("run-2", "running")]), now: start.addingTimeInterval(2))
        XCTAssertEqual(session.state, .thinking)
        // The call covers the chat and run-2 ends under it, microphone open.
        let coveredEnds: [MascotFeed.RunEnd] = [end("run-1", "done"), end("run-2", "done")]
        session.apply(MascotFeed(voiceActive: true, runEnds: coveredEnds), now: start.addingTimeInterval(4), covered: true)
        XCTAssertEqual(session.state, .voiceLive)
        // Back from the call: no completed reaction was queued behind it.
        session.apply(MascotFeed(runEnds: coveredEnds), now: start.addingTimeInterval(6))
        XCTAssertEqual(session.state, .idle, "a run that ended during the call does not replay on return")
        // Muted under the next call, nothing outranks the reaction, and it still expires covered.
        session.apply(MascotFeed(work: .thinking, runEnds: coveredEnds + [end("run-3", "running")]), now: start.addingTimeInterval(8))
        XCTAssertEqual(session.state, .thinking)
        let mutedEnds: [MascotFeed.RunEnd] = coveredEnds + [end("run-3", "done")]
        session.apply(MascotFeed(runEnds: mutedEnds), now: start.addingTimeInterval(10), covered: true)
        XCTAssertEqual(session.state, .idle, "covered, the reaction expires instead of showing unseen")
        session.apply(MascotFeed(runEnds: mutedEnds), now: start.addingTimeInterval(12))
        XCTAssertEqual(session.state, .idle, "and nothing queues for the return either")
        // The same feed from the surface and the player is one take: the reaction shows once.
        session.apply(MascotFeed(work: .thinking, runEnds: mutedEnds + [end("run-4", "running")]), now: start.addingTimeInterval(14))
        let doneFeed: MascotFeed = MascotFeed(runEnds: mutedEnds + [end("run-4", "done")])
        session.apply(doneFeed, now: start.addingTimeInterval(16))
        session.apply(doneFeed, now: start.addingTimeInterval(16))
        XCTAssertEqual(session.state, .completed)
        XCTAssertEqual(session.playId, "run-4/completed")
        session.clipEnded("run-4/completed", now: start.addingTimeInterval(18))
        XCTAssertEqual(session.state, .idle)
        session.apply(doneFeed, now: start.addingTimeInterval(20))
        XCTAssertEqual(session.state, .idle, "the same end is not shown twice")
    }

    /// Item 4009: switching Show Dot in chats off while a reaction plays covers the session with the same
    /// feed, so the reaction expires instead of playing again when it is switched back on. The chat feeds
    /// the cover itself on the switch (``ChatScreen``), as it does when Talk starts or ends.
    func testSwitchingShowDotOffAndOnDoesNotReplayAPlayingReaction() {
        let session: MascotSession = MascotSession()
        let start: Date = Date(timeIntervalSince1970: 6_000)
        func end(_ run: String, _ status: String) -> MascotFeed.RunEnd {
            MascotFeed.RunEnd(runId: run, status: status, endReason: nil)
        }
        session.apply(MascotFeed(runEnds: [end("run-1", "done")]), now: start)
        session.apply(
            MascotFeed(work: .thinking, runEnds: [end("run-1", "done"), end("run-2", "running")]),
            now: start.addingTimeInterval(2))
        let doneFeed: MascotFeed = MascotFeed(runEnds: [end("run-1", "done"), end("run-2", "done")])
        session.apply(doneFeed, now: start.addingTimeInterval(4))
        XCTAssertEqual(session.state, .completed)
        XCTAssertEqual(session.playId, "run-2/completed")
        // Show Dot in chats off, then on: the same feed, covered, then shown.
        session.apply(doneFeed, now: start.addingTimeInterval(6), covered: true)
        XCTAssertEqual(session.state, .idle, "covered, the playing reaction expires")
        session.apply(doneFeed, now: start.addingTimeInterval(8), covered: false)
        XCTAssertEqual(session.state, .idle, "switching back on does not replay it")
        XCTAssertEqual(session.playId, DotEngine.MascotState.idle.rawValue)
    }

    /// Item 4064: whatever the size, the head's top stays where Medium's is, clear of the status bar, and Medium is what
    /// stood before the setting.
    func testEachMascotSizeKeepsTheHeadsTopInPlace() {
        XCTAssertEqual(MascotSize.medium.head, 64)
        XCTAssertEqual(MascotSize.medium.hero, 72)
        XCTAssertEqual(MascotSize.medium.drop, 28)
        for size in MascotSize.allCases {
            XCTAssertEqual(size.drop - size.head / 2, MascotSize.medium.drop - MascotSize.medium.head / 2, "\(size)")
        }
    }
}
