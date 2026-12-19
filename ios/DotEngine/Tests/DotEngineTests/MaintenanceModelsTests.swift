import Foundation
import XCTest

@testable import DotEngine

/// Settings › System › Maintenance (item 1790) decodes what the daemon answers (its own JSON, from the smoke test's
/// stand-ins), and asks to resume or not in the body the daemon reads.
final class MaintenanceModelsTests: XCTestCase {
    func testTheProviderProgramsDecode() throws {
        let view: ProgramsView = try JSONDecoder().decode(
            ProgramsView.self,
            from: Data(
                #"{"programs":[{"name":"Claude Code","command":"claude","path":"/usr/local/bin/claude","version":"2.1.331","support":"supported","why":"measured with Dot (items 1580 to 1582)"},{"name":"OpenCode","command":"opencode","path":null,"version":null,"support":"missing","why":"not installed"}]}"#.utf8
            ))
        XCTAssertEqual(view.programs.map(\.support), ["supported", "missing"])
        XCTAssertEqual(view.programs[0].version, "2.1.331")
        XCTAssertNil(view.programs[1].path)
    }

    func testUpdatesFreshnessAndPendingRestartStateChoices() throws {
        let view: ProgramsView = try JSONDecoder().decode(ProgramsView.self, from: Data(
            #"{"programs":[],"updates":{"schedule_time":"04:30","auto_install":true,"checked_at":1800000000,"newer_programs":["Claude Code"],"pinned_total":5,"pinned_newer":1,"restart_pending":true,"state_problem":null}}"#.utf8))
        XCTAssertEqual(maintenanceFreshness(view.updates), MaintenanceFreshness(
            restartWaiting: true, updater: .checked(at: 1_800_000_000, scheduleTime: "04:30", autoInstall: true, newerPrograms: ["Claude Code"]), pins: .checked(newer: 1, total: 5)))
        XCTAssertEqual(maintenanceFreshness(UpdatesFreshness(scheduleTime: "04:30", autoInstall: true, checkedAt: nil, newerPrograms: [], pinnedTotal: 0, pinnedNewer: 0)),
                       MaintenanceFreshness(restartWaiting: false, updater: .notCheckedYet(scheduleTime: "04:30"), pins: .notCheckedYet))
        XCTAssertEqual(maintenanceFreshness(UpdatesFreshness(scheduleTime: "off", autoInstall: false, checkedAt: 1_800_000_000, newerPrograms: [], pinnedTotal: 4, pinnedNewer: 0)),
                       MaintenanceFreshness(restartWaiting: false, updater: .off, pins: .checked(newer: 0, total: 4)))
    }
}
