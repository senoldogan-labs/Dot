import DotEngine
import XCTest

@testable import DotNext

/// Item 3285: which Mac privacy permissions the phone names as missing, in the daemon's order, from the decoded
/// `GET /api/desktop/permissions` answer.
final class MacPermissionsTests: XCTestCase {
    private func permissions(panes: String) throws -> PermissionsView {
        let body: String = """
            {"program":"Dot","accessibility":false,"input_events":false,"screen_recording":false,\
            "panes":\(panes),\
            "titles":{"accessibility":"Accessibility","screen_recording":"Screen & System Audio Recording",\
            "input_monitoring":"Input Monitoring","automation":"Automation","full_disk_access":"Full Disk Access"},\
            "service":true,"service_problem":null}
            """
        return try JSONDecoder().decode(PermissionsView.self, from: Data(body.utf8))
    }

    func testMissingPanesShowInTheDaemonsOrderWithItsTitles() throws {
        let view: PermissionsView = try permissions(panes: #"["screen_recording","accessibility"]"#)
        XCTAssertEqual(missingPermissions(view).map(\.pane), ["screen_recording", "accessibility"])
        XCTAssertEqual(missingPermissions(view).map(\.title), ["Screen & System Audio Recording", "Accessibility"])
        XCTAssertTrue(view.service)
        XCTAssertNil(view.serviceProblem)
    }

    func testNothingShowsWhenEveryGrantIsThere() throws {
        let view: PermissionsView = try permissions(panes: "[]")
        XCTAssertEqual(missingPermissions(view), [])
    }

    func testAnUnknownPaneKeepsItsNameAndARepeatShowsOnce() throws {
        let view: PermissionsView = try permissions(panes: #"["camera","accessibility","accessibility"]"#)
        XCTAssertEqual(missingPermissions(view).map(\.pane), ["camera", "accessibility"])
        XCTAssertEqual(missingPermissions(view).first?.title, "camera")
    }
}
