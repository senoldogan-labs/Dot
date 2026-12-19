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

    func testTheUpdatesViewDecodesAndChoosesTheFreshnessStates() throws {
        // The daemon's own JSON for `GET /api/updates` (item 3406), as routes_updates answers it.
        let view: UpdatesView = try JSONDecoder().decode(UpdatesView.self, from: Data(
            #"{"app_version":"0.2.0","checked_at":1800000000,"policy":{"auto":true,"time":"04:30","skip":[]},"programs":[{"id":"claude_code","name":"Claude Code","installed":"1","newest":"2","state":"newer","pending":true,"detail":"newer waiting","last":null,"last_at":null}],"pinned":[{"name":"a","used_by":"Dot","pinned":"1","newest":"2","pending":true,"why":"pinned"},{"name":"b","used_by":"Dot","pinned":"1","newest":"1","pending":false,"why":"pinned"}],"rows":[{"name":"Program updater","ok":true,"detail":"checked"}],"mac_handoff":"Installing is done on the Mac.","problem":null}"#.utf8))
        XCTAssertEqual(view.programs.map(\.name), ["Claude Code"])
        XCTAssertEqual(maintenanceFreshness(view, restartWaiting: true), MaintenanceFreshness(
            restartWaiting: true, updater: .checked(at: 1_800_000_000, scheduleTime: "04:30", autoInstall: true, newerPrograms: ["Claude Code"]), pins: .checked(newer: 1, total: 2)))
        let unchecked = UpdatesView(appVersion: "0.2.0", checkedAt: nil, policy: UpdaterPolicy(auto: true, time: "04:30"), programs: [], pinned: [])
        XCTAssertEqual(maintenanceFreshness(unchecked),
                       MaintenanceFreshness(restartWaiting: false, updater: .notCheckedYet(scheduleTime: "04:30"), pins: .notCheckedYet))
        let off = UpdatesView(
            appVersion: "0.2.0", checkedAt: 1_800_000_000, policy: UpdaterPolicy(auto: false, time: "off"), programs: [],
            pinned: [PinnedUpdate(name: "a", pinned: "1", newest: "1", pending: false)])
        XCTAssertEqual(maintenanceFreshness(off),
                       MaintenanceFreshness(restartWaiting: false, updater: .off, pins: .checked(newer: 0, total: 1)))
        XCTAssertEqual(maintenanceFreshness(nil, restartWaiting: true),
                       MaintenanceFreshness(restartWaiting: true, updater: .unavailable, pins: .notCheckedYet))
    }
}
