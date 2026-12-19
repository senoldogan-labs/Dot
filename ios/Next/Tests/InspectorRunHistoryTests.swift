import DotEngine
import XCTest

@testable import DotNext

final class InspectorRunHistoryTests: XCTestCase {
    private func record(_ id: String, _ at: Double, status: String = "done", parent: String? = nil, thread: String = "chat") -> RunRecord {
        RunRecord(id: id, threadId: thread, goal: "", mode: "task", model: "fixture:model", status: status, createdAt: at,
                  finishedAt: nil, result: "", parentRunId: parent, source: "phone", effort: nil, inputTokens: nil,
                  outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    func testNewestFirstAndKeepsAnExplicitChoiceWhenTheWindowMoves() {
        let earlier = record("earlier", 3)
        let first = record("first", 4)
        let latest = record("latest", 4, status: "running")
        let nested = record("child", 6, parent: "first")
        let otherChat = record("other", 7, thread: "other")
        let runs = inspectorRunHistory(thread: "chat", earlier: [earlier], window: [first, latest, nested, otherChat], helpers: ["child"])
        XCTAssertEqual(runs.map(\.id), ["latest", "first", "earlier"])
        XCTAssertEqual(inspectorSelectedRun(in: runs, picked: nil), latest)
        XCTAssertEqual(inspectorSelectedRun(in: runs, picked: first), first)
        XCTAssertEqual(inspectorSelectedRun(in: [latest], picked: first), first, "a refresh must not jump to the newest")
        XCTAssertEqual([latest, first].map { inspectorOffersRunPicker([latest], selection: $0) }, [false, true])
    }

    func testLabelsSayTheStartAndTheActualOutcome() {
        let locale = Locale(identifier: "en_US")
        var partial = record("partial", 1_700_000_000, status: "failed")
        partial.endReason = "partial"
        let when = Date(timeIntervalSince1970: partial.createdAt).formatted(Date.FormatStyle(date: .abbreviated, time: .standard).locale(locale))
        XCTAssertTrue(inspectorRunLabel(partial, locale: locale).contains(when))
        XCTAssertTrue(inspectorRunLabel(partial, locale: locale).contains(ChatStatus.partlyDone.word))
        XCTAssertEqual(inspectorRunOutcome(record("failed", 1, status: "failed")), ChatStatus.failed.word)
    }
}
