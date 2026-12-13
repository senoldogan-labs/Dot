import Foundation
import XCTest

@testable import DotEngine

final class MascotTests: XCTestCase {
    private func signal(
        connected: Bool = true, voice: Bool = false, approval: Bool = false, work: WorkNow? = nil,
        scheduled: Bool = false, scheduledWork: WorkNow? = nil, characters: Int = 0, reaction: MascotReaction? = nil
    ) -> MascotSignal {
        MascotSignal(
            isConnected: connected, isVoiceActive: voice, hasPendingApproval: approval, interactiveWork: work,
            hasScheduledRun: scheduled, scheduledWork: scheduledWork, streamedCharacters: characters, reaction: reaction)
    }

    private func tool(_ name: String) -> WorkNow {
        .tool(HelperStep(tool: name, target: "", line: "", at: 0))
    }

    func testPriorityAndWritingThreshold() {
        var reactions = MascotReactions()
        reactions.observeRunEnd(status: "failed", endReason: nil, runID: "one")
        let blocked = reactions.next
        let browser = tool("browser_act")
        let rows: [(MascotSignal, MascotState)] = [
            (signal(connected: false, voice: true, approval: true, work: browser, reaction: blocked), .sleeping),
            (signal(voice: true, approval: true, work: browser, reaction: blocked), .voiceLive),
            (signal(approval: true, work: browser, reaction: blocked), .askRisky),
            (signal(work: browser, reaction: blocked), .blocked),
            (signal(work: .waitingForYou), .thinking),
            (signal(work: browser, characters: 41), .browserUse),
            (signal(work: .writing, characters: 40), .thinking),
            (signal(work: .writing, characters: 41), .writing),
            (signal(work: .thinking, scheduled: true), .thinking),
            (signal(scheduled: true), .scheduleRun),
            (signal(scheduled: true, scheduledWork: browser), .browserUse),
            (signal(characters: 100), .idle),
            (signal(), .idle),
        ]
        for (input, expected) in rows {
            XCTAssertEqual(mascotState(for: input), expected, "\(input)")
        }
    }

    func testEveryRegisteredToolHasItsExpectedMascotState() throws {
        // The daemon's prompt-surface check holds this fixture to build_registry, including optional tools.
        var root = URL(fileURLWithPath: #filePath)
        for _ in 0..<5 { root.deleteLastPathComponent() }
        let path = root.appending(path: "tests/fixtures/prompt_surface/tools.json")
        struct Entry: Decodable { let name: String }
        let tools = try JSONDecoder().decode([Entry].self, from: Data(contentsOf: path)).map(\.name)
        XCTAssertGreaterThan(tools.count, 100)

        let browserReads: Set<String> = [
            "browser_console", "browser_extension_list", "browser_extract", "browser_find", "browser_links",
            "browser_logins", "browser_read_text", "browser_requests", "browser_screenshot", "browser_snapshot",
            "browser_wait_text",
        ]
        let special: [String: MascotState] = [
            "find_files": .searching, "list_dir": .searching, "mail_draft": .writing, "memory_search": .searching,
            "read_file": .searching, "safari_act": .browserUse, "safari_open": .browserUse, "safari_read": .searching,
            "search_files": .searching, "send_to_chat": .writing, "edit_file": .writing, "web_fetch": .searching,
            "web_search": .searching, "write_file": .creating, "write_notes": .writing,
        ]
        XCTAssertEqual(browserReads.union(Set(special.keys)).subtracting(tools), [], "a named tool moved or was renamed")
        for name in tools {
            let expected: MascotState
            switch name.split(separator: "_", maxSplits: 1).first {
            case "browser": expected = browserReads.contains(name) ? .searching : .browserUse
            case "desktop": expected = .desktopAct
            case "create", "generate": expected = .creating
            case "draft": expected = .writing
            default: expected = special[name] ?? .thinking
            }
            XCTAssertEqual(mascotState(for: signal(work: tool(name))), expected, name)
        }
        XCTAssertEqual(mascotState(for: signal(work: tool("mcp__tools__browser_act"))), .browserUse)
        XCTAssertEqual(mascotState(for: signal(work: tool("mcp__browser_act"))), .thinking)
    }

    func testClipKeysAndRoles() {
        let keys = [
            "idle", "thinking", "searching", "browser_use", "desktop_act", "writing", "creating", "voice_live",
            "ask_risky", "schedule_run", "sleeping", "memory_saving", "completed", "goal_achieved", "blocked",
        ]
        XCTAssertEqual(MascotState.allCases.map(\.rawValue), keys)
        XCTAssertEqual(Set(MascotState.allCases.map(\.accessibilityLabelKey)).count, keys.count)
        XCTAssertEqual(Set(MascotState.allCases.filter { !$0.loops }), [.blocked, .goalAchieved, .memorySaving, .completed])
    }

    func testReactionsKeepPriorityAndConsumeOnlyTheExactClip() throws {
        var reactions = MascotReactions()
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "one")
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "two")
        reactions.observeToolCall(tool: "memory", action: "save", runID: "one")
        reactions.goalAchieved(runID: "one")
        reactions.observeRunEnd(status: "failed", endReason: nil, runID: "three")

        let blocked = try XCTUnwrap(reactions.next)
        XCTAssertEqual(blocked.state, .blocked)
        XCTAssertEqual(mascotState(for: signal(voice: true, reaction: blocked)), .voiceLive)
        XCTAssertEqual(reactions.next, blocked, "preemption does not consume an unseen reaction")
        reactions.clipEnded(blocked.id)
        let priorities: [MascotState] = [.goalAchieved, .memorySaving, .completed]
        for expected in priorities {
            let item = try XCTUnwrap(reactions.next)
            XCTAssertEqual(item.state, expected)
            XCTAssertEqual(item.runID, "one")
            reactions.clipEnded(item.id)
            reactions.clipEnded(item.id)
        }
        let secondCompletion = try XCTUnwrap(reactions.next)
        XCTAssertEqual(secondCompletion.state, .completed)
        XCTAssertEqual(secondCompletion.runID, "two")
        reactions.clipEnded(secondCompletion.id)

        reactions.observeRunEnd(status: "done", endReason: nil, runID: "one")
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "three")
        reactions.observeToolCall(tool: "memory", action: "save", runID: "one")
        reactions.goalAchieved(runID: "one")
        reactions.observeRunEnd(status: "cancelled", endReason: nil, runID: "four")
        XCTAssertNil(reactions.next)
    }

    func testAnOwnerWaitDoesNotConsumeALaterEnd() throws {
        var reactions = MascotReactions()
        reactions.observeRunEnd(status: "done", endReason: "owner_wait", runID: "one")
        reactions.observeRunEnd(status: "blocked", endReason: nil, runID: "one")
        XCTAssertNil(reactions.next)
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "one")
        let finished = try XCTUnwrap(reactions.next)
        XCTAssertEqual(finished.state, .completed)
        XCTAssertEqual(finished.runID, "one")
    }

    func testTheReactionFollowsHowTheChatShowsTheEnd() throws {
        for reason in ["unavailable", "goal_check_unavailable", "provider_refusal", "malformed_verdict", "partial"] {
            var reactions = MascotReactions()
            reactions.observeRunEnd(status: "failed", endReason: reason, runID: "one")
            XCTAssertEqual(try XCTUnwrap(reactions.next).state, reason == "partial" ? .blocked : .completed, reason)
        }
    }

    func testTheRealMemoryToolReactsToSaveAndUpdateButNotForgetOrRead() throws {
        var reactions = MascotReactions()
        reactions.observeToolCall(tool: "memory", action: "forget", runID: "one")
        reactions.observeToolCall(tool: "memory", action: nil, runID: "one")
        reactions.observeToolCall(tool: "memory_search", action: "save", runID: "one")
        XCTAssertNil(reactions.next)

        reactions.observeToolCall(tool: "mcp__tools__memory", action: "save", runID: "one")
        let saving = try XCTUnwrap(reactions.next)
        let call = tool("memory")
        XCTAssertEqual(mascotState(for: signal(work: call, reaction: saving)), .memorySaving)
        reactions.clipEnded(saving.id)
        reactions.observeToolCall(tool: "memory", action: "save", runID: "one")
        XCTAssertNil(reactions.next)
        XCTAssertEqual(mascotState(for: signal(work: call, reaction: reactions.next)), .thinking)
        reactions.observeToolCall(tool: "memory", action: "update", runID: "two")
        XCTAssertEqual(try XCTUnwrap(reactions.next).id, "two/memory_saving")
    }

    func testTwoConsecutiveCompletedClipsHaveSeparatePlayIdentities() throws {
        var reactions = MascotReactions()
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "one")
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "two")
        let first = try XCTUnwrap(reactions.next)
        let firstID = mascotPlayID(state: .completed, reaction: first)
        XCTAssertEqual(firstID, "one/completed")
        reactions.clipShown(firstID)
        reactions.clipEnded(firstID)
        let second = try XCTUnwrap(reactions.next)
        let secondID = mascotPlayID(state: .completed, reaction: second)
        XCTAssertEqual(secondID, "two/completed")
        let now = Date(timeIntervalSince1970: 100)
        XCTAssertEqual(
            MascotDwell.next(displayedPlayID: firstID, shownSince: now, target: .completed, targetPlayID: secondID, now: now),
            .show(.completed))
        reactions.clipShown(secondID)
        reactions.clipEnded(firstID)
        XCTAssertEqual(reactions.next, second)
        reactions.clipEnded(secondID)
        XCTAssertNil(reactions.next)
    }

    func testAnInterruptedClipDoesNotReplayButAnUnseenClipWaits() throws {
        var reactions = MascotReactions()
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "one")
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "two")
        let first = try XCTUnwrap(reactions.next)
        let voice = mascotPlayID(state: .voiceLive, reaction: first)
        XCTAssertEqual(voice, "voice_live")
        reactions.clipShown(voice)
        XCTAssertEqual(reactions.next, first, "voice took precedence before the reaction was shown")
        reactions.clipShown(first.id)
        reactions.clipShown(voice)
        XCTAssertEqual(try XCTUnwrap(reactions.next).id, "two/completed")
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "one")
        reactions.clipEnded("two/completed")
        XCTAssertNil(reactions.next)
    }

    func testAWindowBoundsPendingAndRememberedRuns() throws {
        var reactions = MascotReactions()
        for number in 0...MascotReactions.retainedRunLimit {
            reactions.observeRunEnd(status: "done", endReason: nil, runID: "run_\(number)")
        }
        let second = try XCTUnwrap(reactions.next)
        XCTAssertEqual(second.runID, "run_1", "the oldest run and its pending clip are outside the window")
        while let reaction = reactions.next { reactions.clipEnded(reaction.id) }
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "run_1")
        XCTAssertNil(reactions.next, "replays within the window stay deduped")
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "run_0")
        XCTAssertEqual(try XCTUnwrap(reactions.next).runID, "run_0", "terminal and reaction history were both evicted")
    }

    func testDwellUsesOneDeadlineAndPriorityPreempts() {
        let began = Date(timeIntervalSince1970: 100)
        let deadline = began.addingTimeInterval(1.2)
        XCTAssertEqual(
            MascotDwell.next(displayedPlayID: "thinking", shownSince: began, target: .searching, targetPlayID: "searching", now: began),
            .holdUntil(deadline))
        XCTAssertEqual(
            MascotDwell.next(displayedPlayID: "thinking", shownSince: began, target: .searching, targetPlayID: "searching", now: deadline),
            .show(.searching))
        XCTAssertEqual(
            MascotDwell.next(displayedPlayID: "thinking", shownSince: began, target: .thinking, targetPlayID: "thinking", now: began),
            .show(.thinking))
        XCTAssertEqual(
            MascotDwell.next(
                displayedPlayID: "one/memory_saving", shownSince: began, target: .memorySaving,
                targetPlayID: "two/memory_saving", now: began),
            .holdUntil(deadline), "the same clip with a different play identity is a change")
        let priorities: [MascotState] = [.sleeping, .askRisky, .voiceLive, .blocked, .goalAchieved, .completed]
        for state in priorities {
            XCTAssertEqual(
                MascotDwell.next(displayedPlayID: "thinking", shownSince: began, target: state, targetPlayID: state.rawValue, now: began),
                .show(state))
        }
    }
}
