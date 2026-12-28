import Foundation
import XCTest

@testable import DotEngine

/// Where a chat's row and a bot stand (item 1920), from the list's rows alone.
final class RowStateTests: XCTestCase {
    private func row(
        _ id: String, status: String, asks: Int, helpers: Int?, background: [String]?, source: String, updated: Double,
        workingTasks: Int? = nil
    ) -> ThreadRow {
        var summary: ThreadSummary = ThreadSummary(
            id: id, title: id, source: source, createdAt: updated, updatedAt: updated, pinnedAt: nil, runCount: 1, latestRunId: "r-\(id)",
            latestStatus: status, latestCreatedAt: updated, unread: false, actorId: nil, lastMessage: "", lastRole: "assistant")
        summary.workingTasks = workingTasks
        return ThreadRow(
            summary: summary,
            revision: 1, asks: asks, helpers: helpers,
            background: background?.map { BackgroundWork(kind: "command", id: "s-\($0)", title: $0, command: $0, startedAt: updated) })
    }

    func testEachChatSaysOneStateTheStrongestFirst() {
        XCTAssertEqual(rowState(row("a", status: "running", asks: 1, helpers: 2, background: nil, source: "ui", updated: 1)), .needsYou)
        XCTAssertEqual(rowState(row("b", status: "blocked", asks: 0, helpers: nil, background: nil, source: "ui", updated: 1)), .needsYou)
        XCTAssertEqual(rowState(row("c", status: "running", asks: 0, helpers: 2, background: ["npm run dev"], source: "ui", updated: 1)), .waitingOnHelpers(2))
        XCTAssertEqual(rowState(row("d", status: "running", asks: 0, helpers: 0, background: nil, source: "ui", updated: 1)), .working)
        XCTAssertEqual(rowState(row("e", status: "queued", asks: 0, helpers: nil, background: nil, source: "ui", updated: 1)), .working, "an older daemon")
        XCTAssertEqual(rowState(row("f", status: "done", asks: 0, helpers: 0, background: ["npm run dev"], source: "ui", updated: 1)), .waiting("npm run dev"))
        XCTAssertEqual(rowState(row("g", status: "done", asks: 0, helpers: nil, background: nil, source: "ui", updated: 1)), .rest)
        // Item 4244: the chat's own run ended and a task of it works, so the chat works; a task that waits for the
        // owner is in the asks and stands first, and a task at work is stronger than background work.
        XCTAssertEqual(
            rowState(row("h", status: "done", asks: 0, helpers: 0, background: nil, source: "ui", updated: 1, workingTasks: 1)), .working)
        XCTAssertEqual(
            rowState(row("i", status: "done", asks: 1, helpers: 0, background: nil, source: "ui", updated: 1, workingTasks: 1)), .needsYou)
        XCTAssertEqual(
            rowState(row("j", status: "done", asks: 0, helpers: 0, background: ["npm run dev"], source: "ui", updated: 1, workingTasks: 2)),
            .working)
        XCTAssertTrue(RowState.working.isLive && RowState.waitingOnHelpers(1).isLive)
        XCTAssertFalse(RowState.needsYou.isLive || RowState.waiting("x").isLive || RowState.rest.isLive)
    }

    func testABotSaysItsStrongestConversationAndDotsOwnWorkDoesNotMakeItBusy() {
        let dot: AgentRecord = AgentRecord(
            id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0,
            look: nil, pausedAt: nil, refuses: nil)
        func state(_ rows: [ThreadRow]) -> RowState {
            botState(bots(agents: [AgentSummary(record: dot, home: nil, load: nil)], rows: rows, pinned: [], fallbackDot: dot, gone: [], teams: [])[0])
        }
        let review: ThreadRow = row("review", status: "running", asks: 0, helpers: 0, background: nil, source: "review", updated: 9)
        let resting: ThreadRow = row("talk", status: "done", asks: 0, helpers: 0, background: nil, source: "ui", updated: 1)
        XCTAssertEqual(state([review, resting]), .rest, "a code review at work is Dot's own work")
        let waiting: ThreadRow = row("loop", status: "done", asks: 0, helpers: 0, background: ["Daily news"], source: "ui", updated: 5)
        let working: ThreadRow = row("work", status: "running", asks: 0, helpers: 0, background: nil, source: "phone", updated: 2)
        XCTAssertEqual(state([review, waiting, working, resting]), .working, "what works is stronger than what waits")
        let asking: ThreadRow = row("ask", status: "done", asks: 0, helpers: 0, background: nil, source: "schedule", updated: 3)
        XCTAssertEqual(state([waiting, ThreadRow(summary: asking.summary, revision: 1, asks: 1, helpers: 0, background: [])]), .needsYou,
                       "an ask of Dot's own work still waits on the owner")
    }

    /// Item 2731: an unread row says Done only when its newest chat ended done and nothing waits or works.
    func testAnUnreadRowSaysDoneOnlyWhenItsWorkEndedAndNothingWaits() {
        let done: ThreadRow = row("a", status: "done", asks: 0, helpers: 0, background: nil, source: "ui", updated: 1)
        let failed: ThreadRow = row("b", status: "failed", asks: 0, helpers: 0, background: nil, source: "ui", updated: 1)
        XCTAssertTrue(endedUnread(state: .rest, latest: done, unread: true))
        XCTAssertFalse(endedUnread(state: .rest, latest: done, unread: false), "a chat the owner read says nothing")
        XCTAssertFalse(endedUnread(state: .rest, latest: failed, unread: true), "a failed chat is not Done")
        XCTAssertFalse(endedUnread(state: .needsYou, latest: done, unread: true), "what waits on the owner is not Done")
        XCTAssertFalse(endedUnread(state: .working, latest: done, unread: true), "what still works is not Done")
        XCTAssertFalse(endedUnread(state: .rest, latest: nil, unread: true), "a row with no chat has none to say Done for")
    }
}
