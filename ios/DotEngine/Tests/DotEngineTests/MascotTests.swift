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

    func testToolNamesAndClipKeys() {
        let cases: [(String, MascotState)] = [
            ("mcp__tools__browser_act", .browserUse),
            ("browser_new_tab", .browserUse),
            ("browser_snapshot", .searching),
            ("web_search", .searching),
            ("desktop_screenshot", .desktopAct),
            ("generate_image", .creating),
            ("write_file", .creating),
            ("draft_letter", .writing),
            ("edit_file", .writing),
            ("unmapped", .thinking),
            ("mcp__browser_act", .thinking),
        ]
        for (name, state) in cases {
            XCTAssertEqual(mascotState(for: signal(work: tool(name))), state, name)
        }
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
        reactions.memorySaveStarted(runID: "one")
        reactions.goalAchieved(runID: "one")
        reactions.observeRunEnd(status: "failed", endReason: nil, runID: "three")

        let blocked = try XCTUnwrap(reactions.next)
        XCTAssertEqual(blocked.state, .blocked)
        XCTAssertEqual(mascotState(for: signal(voice: true, reaction: blocked)), .voiceLive)
        XCTAssertEqual(reactions.next, blocked, "preemption does not consume an unseen reaction")
        reactions.clipEnded(blocked)
        let priorities: [MascotState] = [.goalAchieved, .memorySaving, .completed]
        for expected in priorities {
            let item = try XCTUnwrap(reactions.next)
            XCTAssertEqual(item.state, expected)
            XCTAssertEqual(item.runID, "one")
            reactions.clipEnded(item)
            reactions.clipEnded(item)
        }
        let secondCompletion = try XCTUnwrap(reactions.next)
        XCTAssertEqual(secondCompletion.state, .completed)
        XCTAssertEqual(secondCompletion.runID, "two")
        reactions.clipEnded(secondCompletion)

        reactions.observeRunEnd(status: "done", endReason: nil, runID: "one")
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "three")
        reactions.memorySaveStarted(runID: "one")
        reactions.goalAchieved(runID: "one")
        reactions.observeRunEnd(status: "cancelled", endReason: nil, runID: "four")
        XCTAssertNil(reactions.next)
    }

    func testAnOwnerWaitIsNotACompletionAndAnActiveWaitIsNotAnEnd() throws {
        var reactions = MascotReactions()
        reactions.observeRunEnd(status: "done", endReason: "owner_wait", runID: "one")
        reactions.observeRunEnd(status: "blocked", endReason: nil, runID: "two")
        XCTAssertNil(reactions.next)
        reactions.observeRunEnd(status: "done", endReason: nil, runID: "two")
        XCTAssertEqual(try XCTUnwrap(reactions.next).state, .completed)
        XCTAssertEqual(try XCTUnwrap(reactions.next).runID, "two")
    }

    func testMemoryToolHandsBackWhileTheSameCallIsStillVisible() throws {
        var reactions = MascotReactions()
        let call = tool("mcp__tools__memory_edit")
        reactions.observeWork(call, runID: "one")
        let saving = try XCTUnwrap(reactions.next)
        XCTAssertEqual(mascotState(for: signal(work: call, reaction: saving)), .memorySaving)
        reactions.clipEnded(saving)
        reactions.observeWork(call, runID: "one")
        XCTAssertNil(reactions.next)
        XCTAssertEqual(mascotState(for: signal(work: call, reaction: reactions.next)), .thinking)
    }

    func testDwellUsesOneDeadlineAndPriorityPreempts() {
        let began = Date(timeIntervalSince1970: 100)
        let deadline = began.addingTimeInterval(1.2)
        XCTAssertEqual(MascotDwell.next(displayed: .thinking, shownSince: began, target: .searching, now: began), .holdUntil(deadline))
        XCTAssertEqual(
            MascotDwell.next(displayed: .thinking, shownSince: began, target: .searching, now: deadline), .show(.searching))
        XCTAssertEqual(MascotDwell.next(displayed: .thinking, shownSince: began, target: .thinking, now: began), .show(.thinking))
        for state: MascotState in [.askRisky, .voiceLive, .blocked, .goalAchieved, .completed] {
            XCTAssertEqual(MascotDwell.next(displayed: .thinking, shownSince: began, target: state, now: began), .show(state))
        }
    }
}
