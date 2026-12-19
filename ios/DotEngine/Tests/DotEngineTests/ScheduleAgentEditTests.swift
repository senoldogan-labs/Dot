import XCTest

@testable import DotEngine

final class ScheduleAgentEditTests: XCTestCase {
    func testStoredAgentSurvivesAMissingCatalogEntryAndAnUnrelatedSave() throws {
        let view: ScheduleView = try JSONDecoder().decode(ScheduleView.self, from: Data("""
            {"record":{"id":"s","name":"Read","cron":"0 9 * * *","goal":"Read","mode":"research","enabled":true,
             "last_status":"","runs_failed_in_row":0,"options":{"model":"custom/ref","effort":"high","agent_id":"missing"}},
             "zone":"Europe/Helsinki","when":"daily","agent":null}
            """.utf8))
        XCTAssertNil(view.agent)
        XCTAssertEqual(view.agentId, "missing")
        let required: Set<String> = ["name", "goal", "cron", "at", "mode", "model", "effort", "approvals", "goal_mode", "timezone"]
        func body(agent: String?) throws -> [String: Any] {
            let edit: ScheduleEdit = ScheduleEdit(
                name: "Renamed", goal: view.record.goal, cron: view.record.cron, at: nil, mode: view.record.mode, model: view.record.options.model,
                effort: view.record.options.effort, approvals: nil, goalMode: false, timezone: "UTC", watch: nil, agentId: agent, originalAgentId: view.agentId)
            return try XCTUnwrap(JSONSerialization.jsonObject(with: DaemonAPI.json(edit)) as? [String: Any])
        }

        let unchanged: [String: Any] = try body(agent: view.agentId)
        XCTAssertEqual(Set(unchanged.keys), required)
        XCTAssertEqual(unchanged["mode"] as? String, "research")
        XCTAssertEqual(unchanged["model"] as? String, "custom/ref")
        XCTAssertEqual(unchanged["effort"] as? String, "high")
        XCTAssertEqual(unchanged["timezone"] as? String, "UTC")
        XCTAssertEqual(unchanged["goal_mode"] as? Bool, false)
        XCTAssertTrue(unchanged["at"] is NSNull)
        let changed: [String: Any] = try body(agent: "replacement")
        XCTAssertEqual(Set(changed.keys), required.union(["agent_id"]))
        XCTAssertEqual(changed["agent_id"] as? String, "replacement")
        let cleared: [String: Any] = try body(agent: nil)
        XCTAssertEqual(Set(cleared.keys), required.union(["agent_id"]))
        XCTAssertTrue(cleared["agent_id"] is NSNull)
    }

    func testZoneChangesKeepTheClockAndATimingEditStillUsesThePickedWallTime() throws {
        let shownZone = try XCTUnwrap(TimeZone(identifier: "Europe/Helsinki"))
        let original = try XCTUnwrap(PhoneTimes.moment("2027-10-31T01:30:27Z"))
        let timing = ScheduleEditTiming(cron: nil, runAt: original.timeIntervalSince1970)
        let storedClock = "2027-10-31T03:30"
        XCTAssertEqual(timing.values(for: timing.original, in: shownZone).at, "2027-10-31T01:30:27Z")
        XCTAssertEqual(timing.valuesAfterZoneChange(for: timing.original, in: shownZone, keepingClock: storedClock).at, storedClock)
        XCTAssertEqual(timing.valuesAfterZoneChange(for: nil, in: shownZone, keepingClock: nil).at, storedClock)
        let offset = "2027-10-31T03:30:27+02:00"
        XCTAssertEqual(timing.valuesAfterZoneChange(for: timing.original, in: shownZone, keepingClock: offset).at, offset)

        let changed = try XCTUnwrap(PhoneTimes.moment("2027-11-02T13:40:00Z"))
        let dateAndZone = timing.valuesAfterZoneChange(for: .once(changed), in: shownZone, keepingClock: storedClock)
        XCTAssertNil(dateAndZone.cron)
        XCTAssertEqual(dateAndZone.at, "2027-11-02T15:40")

        let repeatTiming = ScheduleEditTiming(cron: "05  8 * * *", runAt: nil)
        let repeatInNewZone = repeatTiming.valuesAfterZoneChange(for: repeatTiming.original, in: shownZone, keepingClock: nil)
        XCTAssertEqual(repeatInNewZone.cron, "05  8 * * *")
        XCTAssertNil(repeatInNewZone.at)
    }
}
