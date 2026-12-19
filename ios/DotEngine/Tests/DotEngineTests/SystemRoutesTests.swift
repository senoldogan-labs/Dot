import XCTest

@testable import DotEngine

final class SystemRoutesTests: XCTestCase {
    func testMacPermissionsDecodesTheResponsibleProgramAndEachGrant() async throws {
        let daemon = FakeDaemon(version: "1")
        daemon.failNext("GET", path: "/api/desktop/permissions", status: 200, body: #"""
        {"program":"/Applications/Utilities/Terminal.app","accessibility":true,"input_events":false,"screen_recording":true,
         "panes":["accessibility"],"titles":{"accessibility":"Accessibility","screen_recording":"Screen & System Audio Recording",
         "input_monitoring":"Input Monitoring","automation":"Automation","full_disk_access":"Full Disk Access"},
         "service":false,"service_problem":"Service status unavailable"}
        """#)
        let permissions = try await daemon.api().restartAvailability()
        XCTAssertEqual(permissions.programName, "Terminal.app")
        XCTAssertEqual(permissions.accessibility, true)
        XCTAssertEqual(permissions.inputEvents, false)
        XCTAssertEqual(permissions.screenRecording, true)
        XCTAssertEqual(permissions.panes, ["accessibility"])
        XCTAssertEqual(permissions.titles?["input_monitoring"], "Input Monitoring")
        XCTAssertFalse(permissions.service)
        XCTAssertEqual(permissions.serviceProblem, "Service status unavailable")
    }

    func testReadsHealthChecksAndServiceStatusAndRequestsRestart() async throws {
        let daemon = FakeDaemon(version: "1")
        daemon.failNext("GET", path: "/api/doctor", status: 200,
                        body: #"[{"name":"Chrome","ok":false,"required":false,"detail":"Chrome is missing."}]"#)
        daemon.failNext("GET", path: "/api/desktop/permissions", status: 200, body: #"{"service":true,"service_problem":null}"#)
        daemon.failNext("POST", path: "/api/system/restart", status: 200, body: #"{"restarting":true}"#)

        let api: DaemonAPI = daemon.api()
        let checks: [SystemCheck] = try await api.systemChecks()
        XCTAssertEqual(checks.first?.detail, "Chrome is missing.")
        XCTAssertEqual(checks.first?.required, false)
        let availability: RestartAvailability = try await api.restartAvailability()
        XCTAssertTrue(availability.service)
        XCTAssertNil(availability.inputEvents, "an older, service-only response does not say that a grant is missing")
        let receipt: RestartReceipt = try await api.restartDot()
        XCTAssertTrue(receipt.restarting)
    }
}
