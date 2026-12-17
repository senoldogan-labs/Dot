import XCTest

@testable import DotEngine

final class SystemRoutesTests: XCTestCase {
    func testReadsHealthChecksAndServiceStatusAndRequestsRestart() async throws {
        let daemon = FakeDaemon(version: "1")
        daemon.failNext("GET", path: "/api/doctor", status: 200,
                        body: #"[{"name":"Chrome","ok":false,"required":false,"detail":"Chrome is missing."}]"#)
        daemon.failNext("GET", path: "/api/desktop/permissions", status: 200, body: #"{"program":"Dot","accessibility":false,"input_events":true,"screen_recording":false,"panes":["accessibility","screen_recording"],"titles":{"accessibility":"Accessibility","screen_recording":"Screen & System Audio Recording"},"service":true,"service_problem":null}"#)
        daemon.failNext("POST", path: "/api/system/restart", status: 200, body: #"{"restarting":true}"#)

        let api: DaemonAPI = daemon.api()
        let checks: [SystemCheck] = try await api.systemChecks()
        XCTAssertEqual(checks.first?.detail, "Chrome is missing.")
        XCTAssertEqual(checks.first?.required, false)
        let permissions: PermissionsView = try await api.desktopPermissions()
        XCTAssertTrue(permissions.service)
        XCTAssertEqual(permissions.panes, ["accessibility", "screen_recording"])
        XCTAssertEqual(permissions.titles["screen_recording"], "Screen & System Audio Recording")
        XCTAssertFalse(permissions.accessibility)
        XCTAssertTrue(permissions.inputEvents)
        let receipt: RestartReceipt = try await api.restartDot()
        XCTAssertTrue(receipt.restarting)
    }
}
