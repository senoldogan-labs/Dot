import XCTest

@testable import DotEngine

final class ScheduleRunChoicesTests: XCTestCase {
    func testReadsScheduleOverridesAndConfiguredDefaults() throws {
        let decoder: JSONDecoder = JSONDecoder()
        let record: ScheduleRecord = try decoder.decode(ScheduleRecord.self, from: Data("""
            {"id":"sch_1","name":"Report","goal":"Read the report","mode":"task","enabled":true,"last_status":"","runs_failed_in_row":0,
             "options":{"history_runs":7,"same_chat":false,"stop_after_failures":null,"notify":"problems"}}
            """.utf8))
        XCTAssertEqual(record.options.runChoices, ScheduleRunChoices(historyRuns: 7, sameChat: false, notify: "problems"))
        let oldOptions: ScheduleOptions = try decoder.decode(ScheduleOptions.self, from: Data("{}".utf8))
        XCTAssertEqual(oldOptions.runChoices, ScheduleRunChoices())

        let statusBase: String = """
            "version":"1","uptime_s":1,"active_runs":[],"pending_approvals":0,"scheduler_running":true,"failsafe_engaged":false,
            "approvals":"ask","goal_mode":false,"models":{"main":"test"},"resume":{"resume":"off","resume_within_s":0}
            """
        let status: StatusView = try decoder.decode(StatusView.self, from: Data("""
            {\(statusBase),"schedule_history_runs":3,"schedule_same_chat":true,"schedule_stop_after_failures":0,"schedule_notify":"always"}
            """.utf8))
        XCTAssertEqual(status.scheduleDefaults, ScheduleRunChoices(historyRuns: 3, sameChat: true, stopAfterFailures: 0, notify: "always"))
        let oldStatus: StatusView = try decoder.decode(StatusView.self, from: Data("{\(statusBase)}".utf8))
        XCTAssertEqual(oldStatus.scheduleDefaults, ScheduleRunChoices())
    }

    func testEditOmitsUnchangedChoicesAndDistinguishesOverridesFromDefault() throws {
        let old: ScheduleRunChoices = ScheduleRunChoices(historyRuns: 7, sameChat: true, stopAfterFailures: 3, notify: "always")
        func body(_ choices: ScheduleRunChoices) throws -> [String: Any] {
            let edit: ScheduleEdit = ScheduleEdit(
                name: "Report", goal: "Read the report", cron: "0 9 * * *", at: nil, mode: "task", model: nil, effort: nil, approvals: nil,
                goalMode: nil, timezone: nil, watch: nil, runChoices: choices, originalRunChoices: old)
            return try XCTUnwrap(JSONSerialization.jsonObject(with: DaemonAPI.json(edit)) as? [String: Any])
        }

        let keys: Set<String> = ["name", "goal", "cron", "at", "mode", "model", "effort", "approvals", "goal_mode", "timezone"]
        XCTAssertEqual(Set(try body(old).keys), keys)
        var oneChange: ScheduleRunChoices = old
        oneChange.notify = "never"
        let oneField: [String: Any] = try body(oneChange)
        XCTAssertEqual(Set(oneField.keys), keys.union(["notify"]))
        XCTAssertEqual(oneField["notify"] as? String, "never")
        let overrides: [String: Any] = try body(ScheduleRunChoices(historyRuns: 0, sameChat: false, stopAfterFailures: 0, notify: old.notify))
        XCTAssertEqual(Set(overrides.keys), keys.union(["history_runs", "same_chat", "stop_after_failures"]))
        XCTAssertEqual(overrides["history_runs"] as? Int, 0)
        XCTAssertEqual(overrides["same_chat"] as? Bool, false)
        XCTAssertEqual(overrides["stop_after_failures"] as? Int, 0)
        let defaults: [String: Any] = try body(ScheduleRunChoices())
        for key in ["history_runs", "same_chat", "stop_after_failures", "notify"] {
            XCTAssertTrue(defaults[key] is NSNull, key)
        }
    }
}
