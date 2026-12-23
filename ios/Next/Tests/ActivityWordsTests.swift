import DotEngine
import XCTest

@testable import DotNext

/// The Activity tab's words and rules (item 1826), pure functions of what the daemon said.
final class ActivityWordsTests: XCTestCase {
    private func away(done: Int, failed: Int, drafts: Int, yolo: Int) -> AwayView {
        AwayView(
            since: 0, until: 1, done: done, failed: failed, cancelled: 0, working: 0, runs: [],
            decisions: AwayDecisions(reviewerApproved: 0, reviewerDenied: 0, yoloApproved: yolo, yoloDenied: 0), decisionRuns: [], drafts: drafts)
    }

    private func row(kind: String, section: String, href: String, runId: String?) -> ActivityRow {
        row(kind: kind, section: section, href: href, runId: runId, actor: nil)
    }

    private func row(kind: String, section: String, href: String, runId: String?, actor: String?) -> ActivityRow {
        ActivityRow(
            id: runId ?? "x", section: section, kind: kind, title: "T", detail: "", since: 0, href: href, runId: runId, status: "done", minutes: nil, tokens: nil,
            steps: nil, parentRunId: nil, rootThreadId: nil, actorId: actor, threadId: nil)
    }

    private func run(_ id: String, agent: String?, status: String) -> AwayRun {
        AwayRun(runId: id, title: id, source: "team", agentId: agent, status: status, createdAt: 0, finishedAt: nil, answer: "", threadId: nil)
    }

    func testTheConnectionIsSaidOnceAndASectionsOwnFailureStaysItsOwn() {
        let own: SettingsFailure = .other("Section unavailable")
        XCTAssertEqual(activityConnectionFailure([.drafts: own, .brief: .unreachable, .watchers: .unreachable]), .unreachable)
        XCTAssertNil(activityConnectionFailure([.drafts: own, .away: .daemonTooOld]))
        XCTAssertNil(activityConnectionFailure([:]))
    }

    /// Item 3696: what keeps Add from working is named, and an account signed in meanwhile lets the same words through.
    func testAWatchersFormNamesWhatItStillNeeds() {
        func asked(_ kind: String, name: String, account: String, words: String, action: String) -> WatcherRequest {
            WatcherRequest(name: name, kind: kind, enabled: true, account: account, words: words, minutes: 5, action: action, goal: "", check: "")
        }
        func offered(github: Bool) -> WatcherOptions {
            WatcherOptions(accounts: [], github: github, minutes: [:], tellsPerHour: 1, runsPerHour: 1, looking: true)
        }
        let mail: WatcherRequest = asked("mail", name: "Bank", account: "", words: "a payment", action: "tell")
        XCTAssertEqual(watcherLack(mail, options: nil), .unreadAccounts)
        XCTAssertEqual(watcherLack(mail, options: offered(github: false)), .account)
        XCTAssertNil(watcherLack(asked("mail", name: "Bank", account: "a@b.c", words: "a payment", action: "tell"), options: offered(github: false)))
        XCTAssertEqual(watcherLack(asked("mail", name: "Bank", account: "a@b.c", words: "", action: "tell"), options: nil), .words)
        XCTAssertEqual(watcherLack(asked("github", name: "Bank", account: "", words: "", action: "tell"), options: offered(github: false)), .gitHub)
        XCTAssertNil(watcherLack(asked("github", name: "Bank", account: "", words: "", action: "tell"), options: offered(github: true)))
        XCTAssertEqual(watcherLack(asked("calendar", name: "Bank", account: "a@b.c", words: "", action: "run"), options: nil), .goal)
        XCTAssertEqual(watcherLack(asked("check", name: "", account: "", words: "", action: "tell"), options: nil), .name)
        XCTAssertEqual(watcherLack(asked("check", name: "Bank", account: "", words: "", action: "tell"), options: nil), .check)
    }

    func testAnAgentsProfileShowsOnlyItsOwnWork() {
        let all: ActivityView = ActivityView(
            waiting: [], working: [row(kind: "run", section: "working", href: "", runId: "a", actor: "agt_scout")],
            endedDelegated: [], recent: [row(kind: "run", section: "recent", href: "", runId: "b", actor: nil), row(kind: "run", section: "recent", href: "", runId: "c", actor: "agt_scout")],
            due: [], generatedAt: 0)
        let scout: ActivityView = scoped(all, to: "agt_scout")
        XCTAssertEqual((scout.working + scout.recent).map(\.id), ["a", "c"])
        let away: AwayView = AwayView(
            since: 0, until: 1, done: 2, failed: 1, cancelled: 0, working: 0,
            runs: [run("r1", agent: "agt_scout", status: "failed"), run("r2", agent: nil, status: "done"), run("r3", agent: "agt_scout", status: "done")],
            decisions: AwayDecisions(reviewerApproved: 0, reviewerDenied: 0, yoloApproved: 4, yoloDenied: 0), decisionRuns: [], drafts: 3)
        let mine: AwayView = scoped(away, to: "agt_scout")
        XCTAssertEqual(mine.runs.map(\.runId), ["r1", "r3"])
        XCTAssertEqual([mine.done, mine.failed, mine.drafts, mine.decisions.yoloApproved], [1, 1, 0, 0], "Dot-wide counts are not the agent's")
        XCTAssertEqual(scoped(away, to: "agt_other").runs, [])
        XCTAssertEqual(awayLine(scoped(away, to: "agt_other")), "", "no card for an agent that did nothing")
    }

    /// Item 2289: a group chat's profile shows the runs of its team's chats and the work its bots did for them.
    func testAGroupChatsProfileShowsTheRunsOfItsChats() {
        func row(_ id: String, thread: String?, root: String?) -> ActivityRow {
            ActivityRow(
                id: id, section: "recent", kind: "run", title: id, detail: "", since: 0, href: "", runId: id, status: "done", minutes: nil, tokens: nil, steps: nil,
                parentRunId: root == nil ? nil : "lead", rootThreadId: root, actorId: nil, threadId: thread)
        }
        let all: ActivityView = ActivityView(
            waiting: [], working: [], endedDelegated: [row("helper", thread: "thr_helper", root: "thr_team")],
            recent: [row("lead", thread: "thr_team", root: nil), row("other", thread: "thr_other", root: nil), row("loose", thread: nil, root: nil)],
            due: [], generatedAt: 0)
        let group: ActivityView = ActivityScope.chats(["thr_team"]).scoped(all)
        XCTAssertEqual((group.endedDelegated + group.recent).map(\.id), ["helper", "lead"])
        XCTAssertEqual(ActivityScope.all.scoped(all).recent.count, 3)
        let away: AwayView = AwayView(
            since: 0, until: 1, done: 2, failed: 0, cancelled: 0, working: 0,
            runs: [
                AwayRun(runId: "r1", title: "r1", source: "team", agentId: nil, status: "done", createdAt: 0, finishedAt: nil, answer: "", threadId: "thr_team"),
                AwayRun(runId: "r2", title: "r2", source: "schedule", agentId: nil, status: "done", createdAt: 0, finishedAt: nil, answer: "", threadId: "thr_other"),
            ],
            decisions: AwayDecisions(reviewerApproved: 0, reviewerDenied: 0, yoloApproved: 1, yoloDenied: 0), decisionRuns: [], drafts: 1)
        let mine: AwayView = ActivityScope.chats(["thr_team"]).scoped(away)
        XCTAssertEqual(mine.runs.map(\.runId), ["r1"])
        XCTAssertEqual([mine.done, mine.drafts, mine.decisions.yoloApproved], [1, 0, 0], "Dot-wide counts are not the group's")
    }

    func testNothingDoneWhileAwayIsNoCardAndEachKindOfNewsIsOnePart() {
        XCTAssertEqual(awayLine(away(done: 0, failed: 0, drafts: 0, yolo: 0)), "", "an empty card is never shown")
        XCTAssertEqual(awayLine(away(done: 1, failed: 1, drafts: 0, yolo: 0)).components(separatedBy: " · ").count, 1)
        XCTAssertEqual(awayLine(away(done: 1, failed: 0, drafts: 2, yolo: 3)).components(separatedBy: " · ").count, 3)
        XCTAssertEqual(awayLine(away(done: 0, failed: 0, drafts: 1, yolo: 0)).components(separatedBy: " · ").count, 1)
    }

    func testARowOpensItsRunOrTheRunItsLinkNamesAndNothingElse() {
        XCTAssertEqual(runOpened(by: row(kind: "run", section: "recent", href: "#/runs/run_a", runId: "run_a")), "run_a")
        XCTAssertEqual(runOpened(by: row(kind: "run", section: "recent", href: "#/runs/run_b", runId: nil)), "run_b", "a row without a run id opens the run its link names")
        XCTAssertNil(runOpened(by: row(kind: "schedule", section: "due", href: "#/settings/schedules", runId: nil)))
        XCTAssertNil(runOpened(by: row(kind: "run", section: "recent", href: "#/runs/", runId: nil)))
    }

    func testARunsStatusIsOneOfFourOutcomes() {
        XCTAssertEqual(RunOutcome(status: "done"), .done)
        XCTAssertEqual(RunOutcome(status: "failed"), .failed)
        XCTAssertEqual(RunOutcome(status: "cancelled"), .stopped)
        for working in ["queued", "running", "blocked", "ending"] { XCTAssertEqual(RunOutcome(status: working), .working) }
    }

    func testADraftWithoutASubjectIsNamedByItsFirstLine() {
        let message: DraftView = DraftView(
            id: "d", runId: "r", channel: "message", to: ["+90"], cc: [], subject: "", body: "\nRunning late.\nSee you.", status: "waiting", createdAt: 0, error: nil, mailbox: nil)
        XCTAssertEqual(draftTitle(message), "Running late.")
        let mail: DraftView = DraftView(id: "d", runId: "r", channel: "mail", to: ["a@b.c"], cc: [], subject: "Invoice", body: "Paid.", status: "failed", createdAt: 0, error: "x", mailbox: nil)
        XCTAssertEqual(draftTitle(mail), "Invoice")
        XCTAssertEqual(draftLine(mail).components(separatedBy: " · ").count, 3, "a failed send is said")
    }

    /// Item 3857: the time of the brief as the picker takes and gives it, and the owner's lines as the Mac keeps them.
    func testABriefsTimeAndLinesReadBackAsTheMacKeepsThem() {
        for time in ["00:00", "07:05", "23:59"] { XCTAssertEqual(clockText(clockDate(time)), time) }
        XCTAssertEqual(ownLines(" The roof repair \n\n  \nThe visa office"), ["The roof repair", "The visa office"])
        XCTAssertEqual(ownLines(" \n"), [])
    }

    /// Item 3857: a handoff shows its answer in plain words, or whether one is still to come.
    func testAHandoffSaysItsAnswerOrThatItWaitsForOne() throws {
        let handoff: (String, String) throws -> TeamHandoff = { reply, finished in
            try JSONDecoder().decode(
                TeamHandoff.self,
                from: Data(
                    #"{"run_id":"r","parent_run_id":"p","from_id":"dot","from_name":"Dot","to_id":"a","to_name":"Scout","message":"m","reply":\#(reply),"status":"done","ts":1,"finished_at":\#(finished)}"#
                        .utf8))
        }
        XCTAssertEqual(handoffAnswer(try handoff(#""**Files:** two""#, "2")), "Files: two")
        XCTAssertNotEqual(handoffAnswer(try handoff("null", "null")), handoffAnswer(try handoff("null", "2")), "working is not the same as no answer")
        XCTAssertTrue(handoffAnswer(try handoff("null", "null")).contains("Scout"))
    }

    func testTheInitiativeCountsWhatIsBeingDoneOrToDo() {
        let todo: (String) -> InitiativeTodo = { status in
            InitiativeTodo(id: status, title: "t", why: "", source: "owner", status: status, attempts: 0, runId: nil, note: "", updatedAt: 0)
        }
        let view: InitiativeView = InitiativeView(
            enabled: true, lookedAt: nil, todos: ["doing", "open", "done", "dropped"].map(todo), idleReadable: true, approvals: "yolo", peakHoursUtc: [])
        XCTAssertEqual(view.waiting, 2)
    }
}
