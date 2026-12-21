import XCTest

@testable import DotEngine

/// How a command schedule's firing reads in the chat (item 3806): what it printed, never the raw line of its exit code.
final class CommandEndingTests: XCTestCase {
    private func run(result: String, status: String = "done", source: String = "schedule", goal: String = "Run the command, killed after 900 s: sh watch.sh")
        -> RunRecord
    {
        RunRecord(
            id: "run_1", threadId: "thr_1", goal: goal, mode: "task", model: "", status: status, createdAt: 1, finishedAt: 2, result: result,
            parentRunId: nil, source: source, effort: nil, inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    func testTheLineOfTheEndIsReadAndTheOutputKept() {
        XCTAssertEqual(commandEnding(of: run(result: "[exit 0 in 1.2s]\nall well\n")), CommandEnding(way: .exited(code: 0), output: "all well"))
        XCTAssertEqual(commandEnding(of: run(result: "[exit -9 in 0.1s]")), CommandEnding(way: .exited(code: -9), output: ""))
        XCTAssertEqual(
            commandEnding(of: run(result: "[timed out after 900s and was killed]\nhalf")), CommandEnding(way: .killed(afterSeconds: 900), output: "half"))
        XCTAssertEqual(
            commandEnding(of: run(result: "[timed out after 60s; its processes are not confirmed gone yet, and Dot keeps stopping them]"))?.way,
            .stopping(afterSeconds: 60))
    }

    func testOnlyACommandSchedulesResultIsReadSo() {
        XCTAssertNil(commandEnding(of: run(result: "[exit 1 in 2.0s]\nx", source: "phone")), "the owner's own run says what it says")
        XCTAssertNil(commandEnding(of: run(result: "[exit 1 in 2.0s]\nx", goal: "Check the site")), "a schedule with a model")
        XCTAssertNil(commandEnding(of: run(result: "Scope refused the command.")), "refused before it ran")
    }

    func testASuccessShowsTheOutputAndAFailureLeavesItToDetails() {
        let done: RunRecord = run(result: "[exit 0 in 1.2s]\nall well")
        let failed: RunRecord = run(result: "[exit 1 in 5.3s]\nWATCH FAIL", status: "failed")
        XCTAssertEqual(saidByRun(done, result: done.result, done: true), "all well")
        XCTAssertEqual(saidByRun(failed, result: failed.result, done: false), "")
        XCTAssertTrue(endedSilently(run(result: "[exit 0 in 1.2s]"), result: "[exit 0 in 1.2s]"))
        XCTAssertFalse(endedSilently(done, result: done.result))
        let model: RunRecord = run(result: "Booked.", source: "phone", goal: "Book it")
        XCTAssertEqual(saidByRun(model, result: "Booked.", done: true), "Booked.")
        XCTAssertFalse(endedSilently(model, result: ""))
    }
}
