import Foundation
import XCTest

@testable import DotEngine

final class MacMaintenanceRoutesTests: XCTestCase {
    func testMaskedLogUsesALimitedTail() async throws {
        let daemon = FakeDaemon(version: "1")
        daemon.failNext("GET", path: "/api/diagnostics/logs/dotx.log", status: 200,
                        body: #"{"name":"dotx.log","lines":["Dot is ready"]}"#)
        let tail: DiagnosticLogTail = try await daemon.api().diagnosticLog("dotx.log", lines: 300)
        XCTAssertEqual(tail.lines, ["Dot is ready"])
        XCTAssertEqual(daemon.requests.last?.query["lines"], "300")
    }

    func testSelectingAProfileAndCheckingItUsesTheMacsRoutes() async throws {
        let daemon = FakeDaemon(version: "1")
        let browser = #"{"mode":"own","enabled":true,"connected":true,"signing_in":false,"raise_window":false,"remote_input":false,"debug_port":0,"profile":"work","profiles":[{"name":"work","kind":"added"}],"look":{"fit_window":true,"viewport_width":1280,"viewport_height":720,"appearance":"system","zoom":100}}"#
        daemon.failNext("POST", path: "/api/browser/profile", status: 200, body: browser)
        daemon.failNext("POST", path: "/api/browser/profiles/work/check", status: 200, body: #"{"readable":2}"#)
        let api: DaemonAPI = daemon.api()
        let settings: BrowserSettingsView = try await api.useBrowserProfile("work")
        XCTAssertEqual(settings.profile, "work")
        XCTAssertEqual(settings.look.viewportWidth, 1280)
        let body: Data = try XCTUnwrap(daemon.bodies("POST", "/api/browser/profile").last)
        XCTAssertEqual(try JSONDecoder().decode([String: String].self, from: body), ["name": "work"])
        let checked: BrowserProfileCheck = try await api.checkBrowserProfile("work")
        XCTAssertEqual(checked.readable, 2)
    }

    func testDiagnosticHealthDecodesAndPicksWorstFindingByPriority() async throws {
        let daemon = FakeDaemon(version: "1")
        daemon.failNext(
            "GET", path: "/api/diagnostics/health", status: 200,
            body: #"{"read_at":1800000000,"started":12,"done":12,"failed":0,"tool_calls":60,"tool_errors":2,"schedule_failures":0,"skipping_schedules":0,"stalls":0,"stuck":0,"unclean_starts":0,"watchdog_restarts":0,"log_errors":0,"outliers":0,"worse_count":0}"#)
        let quiet: DiagnosticHealth = try await daemon.api().diagnosticHealth()
        XCTAssertEqual(quiet.readAt, 1_800_000_000)
        XCTAssertEqual(diagnosticWorstFinding(quiet), .healthy)
        func sample(failed: Int = 0, tools: Int = 0, schedules: Int = 0, skipping: Int = 0, stalls: Int = 0, stuck: Int = 0, unclean: Int = 0, restarts: Int = 0, log: Int = 0, worse: Int = 0) -> DiagnosticHealth {
            DiagnosticHealth(readAt: 1, started: 5, done: 5 - failed, failed: failed, toolCalls: 20, toolErrors: tools, scheduleFailures: schedules, skippingSchedules: skipping, stalls: stalls, stuck: stuck, uncleanStarts: unclean, watchdogRestarts: restarts, logErrors: log, outliers: 0, worseCount: worse)
        }
        XCTAssertEqual(diagnosticWorstFinding(sample(failed: 2, tools: 8, unclean: 1, restarts: 2, log: 4)), .unexpectedRestarts)
        XCTAssertEqual(diagnosticWorstFinding(sample(failed: 1, stalls: 2, stuck: 1)), .stalledTasks)
        XCTAssertEqual(diagnosticWorstFinding(sample(failed: 1, schedules: 1, skipping: 2)), .scheduleTrouble)
        XCTAssertEqual(diagnosticWorstFinding(sample(failed: 2, tools: 8, log: 4)), .failedTasks)
        XCTAssertEqual(diagnosticWorstFinding(sample(tools: 6, log: 2, worse: 1)), .errorsOrHighUse)
    }
    func testSignInCastContract() async throws {
        let daemon = FakeDaemon(version: "1")
        let browser = #"{"mode":"own","enabled":true,"connected":true,"signing_in":true,"sign_in_session_id":"win_1","raise_window":false,"remote_input":false,"debug_port":0,"profile":"work","profiles":[],"look":{"fit_window":true,"viewport_width":1280,"viewport_height":720,"appearance":"system","zoom":100}}"#
        daemon.failNext("POST", path: "/api/browser/sign-in", status: 200, body: browser)
        daemon.failNext("POST", path: "/api/browser/sign-in/input", status: 200, body: #"{"accepted":3,"host":"example.com","width":1280,"height":720}"#)
        daemon.failNext("POST", path: "/api/browser/sign-in/input", status: 200, body: #"{"accepted":1,"host":"example.com","width":1280,"height":720}"#)
        daemon.failNext("POST", path: "/api/browser/sign-in/done", status: 200, body: browser)
        let api: DaemonAPI = daemon.api()
        let opened: BrowserSettingsView = try await api.openBrowserProfileForSignIn()
        XCTAssertEqual(opened.signInSessionId, "win_1")
        let taken: SignInResult = try await api.sendSignInInput(session: "win_1", events: tapEvents(at: PictureFraction(x: 0.5, y: 0.5), button: .left, clicks: 1, modifiers: []))
        XCTAssertEqual(taken, SignInResult(accepted: 3, host: "example.com", width: 1280, height: 720))
        let inputBody: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: XCTUnwrap(daemon.bodies("POST", "/api/browser/sign-in/input").first))
        XCTAssertEqual(inputBody["session_id"]?.string, "win_1")
        XCTAssertEqual(inputBody["events"]?.array?.count, 3)
        _ = try await api.moveSignIn(session: "win_1", .address("example.com/login"))
        let moveBody: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: XCTUnwrap(daemon.bodies("POST", "/api/browser/sign-in/input").last))
        XCTAssertEqual(moveBody["url"]?.string, "example.com/login")
        XCTAssertEqual(moveBody["events"]?.array?.count, 0)
        _ = try await api.finishSignIn(session: "win_1")
        let doneBody: [String: String] = try JSONDecoder().decode([String: String].self, from: XCTUnwrap(daemon.bodies("POST", "/api/browser/sign-in/done").last))
        XCTAssertEqual(doneBody, ["session_id": "win_1"])
        let jpeg: Data = Data([0xFF, 0xD8])
        let frame: SSEMessage = SSEMessage(event: "frame", data: #"{"host":"example.com","jpeg_b64":""# + jpeg.base64EncodedString() + #""}"#, id: nil)
        XCTAssertEqual(signInFrame(of: frame), SignInFrame(host: "example.com", jpeg: jpeg))
        XCTAssertNil(signInFrame(of: SSEMessage(event: "keepalive", data: "{}", id: nil)))
    }
}
