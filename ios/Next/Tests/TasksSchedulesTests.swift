import DotEngine
import XCTest

@testable import DotNext

final class TasksSchedulesTests: XCTestCase {
    /// Item 3933: Tasks says it is empty once the Mac has said it holds no schedule, not while that is being read.
    func testTasksIsEmptyOnlyOnceTheSchedulesWereRead() {
        let day: TodayDay = TodayDay(waiting: [], working: [], recent: [])
        XCTAssertEqual(tasksEmpty(day, schedules: .loading), .reading)
        XCTAssertEqual(tasksEmpty(day, schedules: .loaded([])), .nothing)
        XCTAssertNil(tasksEmpty(day, schedules: .failed(.unreachable)))
    }

    /// Item 3946: a read no longer ends with its page, so only the newest answer counts, and none undoes what the owner changed
    /// while it was on its way.
    func testAnOldAnswerUndoesNothingOnTasks() throws {
        func stopped(_ engaged: Bool) throws -> Loadable<FailsafeState> {
            .loaded(try JSONDecoder().decode(FailsafeState.self, from: Data(#"{"engaged":\#(engaged)}"#.utf8)))
        }
        let wake: ActivityWake = ActivityWake(heard: 1, live: true)
        var reads: TasksReads = TasksReads()
        let older: Int = reads.askFailsafe()
        let newer: Int = reads.askFailsafe()
        reads.take(try stopped(true), asked: newer)
        reads.take(try stopped(false), asked: older)
        XCTAssertEqual(reads.failsafe.value?.engaged, true)
        let before: Int = reads.askFailsafe()
        reads.failsafe = try stopped(false)
        reads.take(try stopped(true), asked: before)
        XCTAssertEqual(reads.failsafe.value?.engaged, false, "the owner's own press stands")

        let first: Int = reads.askSchedules()
        let second: Int = reads.askSchedules()
        reads.take(.loaded([]), asked: first, at: wake)
        XCTAssertNotNil(reads.schedules.value, "an older answer is better than none")
        reads.take(.failed(.unreachable), asked: second, at: wake)
        XCTAssertNotNil(reads.schedules.value, "a failure leaves what was read")
        let flipped: Int = reads.askSchedules()
        reads.schedules = .loaded([])
        XCTAssertNotEqual(reads.schedulesAsked, flipped, "a change of the owner's is newer than the read on its way")
    }

    /// Item 3626: the next to start stands first and the paused last; one that ran at its one time is not on Tasks.
    func testTasksListsWhatStartsNextFirst() {
        func schedule(_ id: String, enabled: Bool, next: Double?, ranOnce: Bool) -> ScheduleView {
            ScheduleView(
                record: ScheduleRecord(
                    id: id, name: id, cron: "0 8 * * *", runAt: nil, goal: "g", mode: "task", enabled: enabled, lastRunAt: nil, nextRunAt: next, lastStatus: "",
                    options: ScheduleOptions(model: nil, effort: nil, approvals: nil, goalMode: nil, timezone: nil, watch: nil, command: nil),
                    runsFailedInRow: 0, threadId: nil),
                when: "Every day at 08:00", nextLocal: nil, lastLocal: nil, runAtInput: nil, zone: "Europe/Helsinki", agent: nil, lastResult: nil, notes: nil,
                ranOnce: ranOnce, revision: nil)
        }
        let listed: [ScheduleView] = schedulesOnTasks([
            schedule("paused", enabled: false, next: 5, ranOnce: false),
            schedule("ran", enabled: false, next: nil, ranOnce: true),
            schedule("no time", enabled: true, next: nil, ranOnce: false),
            schedule("later", enabled: true, next: 20, ranOnce: false),
            schedule("soon", enabled: true, next: 10, ranOnce: false),
        ])
        XCTAssertEqual(listed.map(\.id), ["soon", "later", "no time", "paused"])
    }
}
