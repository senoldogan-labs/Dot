import XCTest

@testable import DotEngine

/// A schedule made on the phone: the rhythm the form picks becomes the daemon's cron or `at`, the body leaves out what
/// the owner left on Default, and its history decodes as `GET /api/schedules/{id}/firings` answers.
final class ScheduleCreateTests: XCTestCase {
    private func object(_ value: some Encodable) throws -> [String: Any] {
        try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(value)) as? [String: Any])
    }

    func testScheduleAndPhoneFormatsCanAlternateTimeZones() throws {
        let time = try XCTUnwrap(PhoneTimes.moment("2027-01-15T12:00:00.500Z"))
        let east = try XCTUnwrap(TimeZone(secondsFromGMT: 3 * 3600))
        let west = try XCTUnwrap(TimeZone(secondsFromGMT: -5 * 3600))
        let schedule = ScheduleRhythm.once(time)
        XCTAssertEqual(schedule.at(in: east), "2027-01-15T15:00:00+03:00")
        XCTAssertEqual(PhoneTimes.wire(time, zone: west), "2027-01-15T07:00:00-05:00")
        XCTAssertEqual(schedule.at(in: east), "2027-01-15T15:00:00+03:00")
    }

    func testEachRhythmIsTheWebFormsCron() {
        XCTAssertEqual(ScheduleRhythm.hourly.cron, "0 * * * *")
        XCTAssertEqual(ScheduleRhythm.daily(hour: 9, minute: 0).cron, "0 9 * * *")
        XCTAssertEqual(ScheduleRhythm.weekdays(hour: 9, minute: 30).cron, "30 9 * * 1-5")
        XCTAssertEqual(ScheduleRhythm.weekly(weekday: 1, hour: 18, minute: 5).cron, "5 18 * * 1")
        XCTAssertEqual(ScheduleRhythm.custom("  0  9 * *   1-5 ").cron, "0 9 * * 1-5", "spaces typed by hand are folded")
        XCTAssertNil(ScheduleRhythm.once(Date(timeIntervalSince1970: 0)).cron)
        XCTAssertNil(ScheduleRhythm.daily(hour: 9, minute: 0).at(in: .gmt))
    }

    func testASingleRunCarriesThePhonesOffset() throws {
        let istanbul: TimeZone = try XCTUnwrap(TimeZone(identifier: "Europe/Istanbul"))
        // 2026-11-27 06:00 UTC is 09:00 in Istanbul.
        let rhythm: ScheduleRhythm = .once(Date(timeIntervalSince1970: 1_795_759_200))
        XCTAssertEqual(rhythm.at(in: istanbul), "2026-11-27T09:00:00+03:00")
        XCTAssertEqual(rhythm.at(in: .gmt), "2026-11-27T06:00:00Z")
    }

    func testTheBodyLeavesOutWhatIsLeftOnDefault() throws {
        let plain: [String: Any] = try object(
            ScheduleCreate(name: "Brief", goal: "Read my mail", rhythm: .daily(hour: 8, minute: 0), zone: .gmt, mode: "task", model: nil, effort: nil, approvals: nil, goalMode: nil, agentId: nil))
        XCTAssertEqual(Set(plain.keys), ["name", "goal", "cron", "mode"], "a null would be read as a choice; left out, the daemon's default stands")
        XCTAssertEqual(plain["cron"] as? String, "0 8 * * *")
        let full: [String: Any] = try object(
            ScheduleCreate(
                name: "Scout", goal: "Look for news", rhythm: .once(Date(timeIntervalSince1970: 1_795_759_200)), zone: .gmt, mode: "research", model: "ollama:qwen3:cloud",
                effort: "high", approvals: "yolo", goalMode: true, agentId: "ag_1"))
        XCTAssertEqual(Set(full.keys), ["name", "goal", "at", "mode", "model", "effort", "approvals", "goal_mode", "agent_id"])
        XCTAssertEqual(full["agent_id"] as? String, "ag_1")
        XCTAssertEqual(full["goal_mode"] as? Bool, true)
    }

    /// Item 3436: the four run choices ride only when the owner picked one; false and 0 are picks, Default is left out.
    func testTheBodyCarriesOnlyTheRunChoicesPicked() throws {
        func body(_ choices: ScheduleRunChoices) throws -> [String: Any] {
            try object(
                ScheduleCreate(
                    name: "Brief", goal: "Read my mail", rhythm: .daily(hour: 8, minute: 0), zone: .gmt, mode: "task", model: nil, effort: nil, approvals: nil,
                    goalMode: nil, agentId: nil, runChoices: choices))
        }
        let untouched: [String: Any] = try body(ScheduleRunChoices())
        for key in ["history_runs", "same_chat", "stop_after_failures", "notify"] {
            XCTAssertNil(untouched[key], "\(key) left on Default is left out, so the configured choice applies")
        }
        let picked: [String: Any] = try body(ScheduleRunChoices(historyRuns: 0, sameChat: false, stopAfterFailures: 0, notify: "never"))
        XCTAssertEqual(picked["history_runs"] as? Int, 0)
        XCTAssertEqual(picked["same_chat"] as? Bool, false)
        XCTAssertEqual(picked["stop_after_failures"] as? Int, 0)
        XCTAssertEqual(picked["notify"] as? String, "never")
        let one: [String: Any] = try body(ScheduleRunChoices(notify: "problems"))
        XCTAssertEqual(Set(one.keys), ["name", "goal", "cron", "mode", "notify"], "only the picked choice is sent")
    }

    /// Item 3516: the check decodes from the record's options, a create carries the check or the watched sources it
    /// was given and leaves both out when given neither, and an edit sends the check only when it changed, with an
    /// explicit null to clear it.
    func testTheCheckAndWatchedSourcesRideTheWire() throws {
        let view: ScheduleView = try JSONDecoder().decode(ScheduleView.self, from: Data("""
            {"record":{"id":"s","name":"Prices","cron":"0 9 * * *","goal":"Look","mode":"task","enabled":true,
             "last_status":"","runs_failed_in_row":0,"options":{"precheck":"price-drop.sh","watch":["mail"]}},
             "zone":"Europe/Helsinki","when":"daily","agent":null}
            """.utf8))
        XCTAssertEqual(view.record.options.precheck, "price-drop.sh")
        XCTAssertEqual(view.record.options.watch, ["mail"])

        func create(precheck: String?, watch: [String]?) throws -> [String: Any] {
            try object(
                ScheduleCreate(
                    name: "Prices", goal: "Look", rhythm: .daily(hour: 9, minute: 0), zone: .gmt, mode: "task", model: nil, effort: nil,
                    approvals: nil, goalMode: nil, agentId: nil, precheck: precheck, watch: watch))
        }
        let checked: [String: Any] = try create(precheck: "price-drop.sh", watch: nil)
        XCTAssertEqual(checked["precheck"] as? String, "price-drop.sh")
        XCTAssertNil(checked["watch"], "no watched sources picked sends none")
        let watched: [String: Any] = try create(precheck: nil, watch: ["https://example.com/jobs", "mail"])
        XCTAssertEqual(watched["watch"] as? [String], ["https://example.com/jobs", "mail"])
        XCTAssertNil(watched["precheck"])
        let plain: [String: Any] = try create(precheck: nil, watch: nil)
        XCTAssertNil(plain["precheck"])
        XCTAssertNil(plain["watch"])

        func edit(precheck: String?) throws -> [String: Any] {
            try object(
                ScheduleEdit(
                    name: "Prices", goal: "Look", cron: "0 9 * * *", at: nil, mode: "task", model: nil, effort: nil, approvals: nil,
                    goalMode: nil, timezone: nil, watch: nil, precheck: precheck, originalPrecheck: view.record.options.precheck))
        }
        XCTAssertNil(try edit(precheck: "price-drop.sh")["precheck"], "an unchanged check is left out and the daemon keeps it")
        XCTAssertEqual(try edit(precheck: "other.sh")["precheck"] as? String, "other.sh")
        XCTAssertTrue(try edit(precheck: nil)["precheck"] is NSNull, "an explicit null clears the check")
    }

    func testACommandScheduleDecodesWithItsCommandAndLastResult() throws {
        let json: String = """
            [{"record":{"id":"s1","name":"Games","cron":"0 9 * * *","run_at":null,"goal":"Run the command","mode":"task","enabled":true,
              "last_run_at":null,"next_run_at":null,"thread_id":null,"last_status":"failed","runs_failed_in_row":1,
              "options":{"model":null,"effort":null,"approvals":null,"goal_mode":null,"timezone":null,
                "command":{"command":"./run-daily.sh","cwd":"~/games","timeout_s":300}}},
              "when":"cron 0 9 * * *","next_local":null,"last_local":null,"run_at_input":null,"zone":"Europe/Helsinki","agent":null,
              "last_result":"[exit 1 in 0.4s]\\nbroken"},
             {"record":{"id":"s2","name":"Brief","cron":"0 8 * * *","run_at":null,"goal":"Read my mail","mode":"task","enabled":true,
              "last_run_at":null,"next_run_at":null,"thread_id":null,"last_status":"","runs_failed_in_row":0,
              "options":{"model":null,"effort":null,"approvals":null,"goal_mode":null,"timezone":null}},
              "when":"cron 0 8 * * *","next_local":null,"last_local":null,"run_at_input":null,"zone":"Europe/Helsinki","agent":null}]
            """
        let views: [ScheduleView] = try JSONDecoder().decode([ScheduleView].self, from: Data(json.utf8))
        XCTAssertEqual(views[0].record.options.command, ScheduleCommand(command: "./run-daily.sh", cwd: "~/games", timeoutS: 300))
        XCTAssertEqual(views[0].lastResult, "[exit 1 in 0.4s]\nbroken")
        XCTAssertNil(views[1].record.options.command, "a goal's schedule, as a Mac before item 2323 sends every one")
        XCTAssertNil(views[1].lastResult)
    }

    func testAFiringDecodesWithItsRunAndChat() throws {
        let json: String = """
            [{"run":{"id":"r1","thread_id":"t1","goal":"g","mode":"task","model":"m","status":"done","created_at":1,"finished_at":2,
              "result":"All read.\\nThree replies drafted.","parent_run_id":null,"source":"schedule","effort":null,"steps":4},
              "chat_title":"Brief"}]
            """
        let firings: [ScheduleFiring] = try JSONDecoder().decode([ScheduleFiring].self, from: Data(json.utf8))
        XCTAssertEqual(firings.first?.id, "r1")
        XCTAssertEqual(firings.first?.run.threadId, "t1")
        XCTAssertEqual(firings.first?.chatTitle, "Brief")
    }
}
