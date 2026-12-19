import Foundation
import XCTest

@testable import DotEngine

/// The global settings the phone gained (items 2205-2207): each call sends what the daemon's route takes and reads its
/// answer.
final class SafetyRoutesTests: XCTestCase {
    private var daemon: FakeDaemon!

    override func setUp() async throws { daemon = FakeDaemon(version: "1.0") }

    private func sent(_ method: String, _ path: String) throws -> [String: JSONValue] {
        try JSONDecoder().decode([String: JSONValue].self, from: try XCTUnwrap(daemon.bodies(method, path).last))
    }

    func testTheSandboxAndTheExtraCheckerAreReadAndTheCheckerSwitchesOnAndOff() async throws {
        let api: DaemonAPI = daemon.api()
        let sandbox: SandboxView = try await api.sandbox()
        XCTAssertFalse(sandbox.sandbox)
        let switched: SandboxView = try await api.switchSandboxOn()
        XCTAssertTrue(switched.sandbox)
        XCTAssertEqual(try sent("PUT", "/api/shell/sandbox")["sandbox"]?.bool, true)
        let judge: JudgeView = try await api.judge()
        XCTAssertFalse(judge.on)
        XCTAssertEqual(judge.keyName, "GOOGLE_API_KEY")
        let on: JudgeView = try await api.switchJudgeOn()
        XCTAssertTrue(on.on)
        XCTAssertEqual(try sent("PUT", "/api/judge")["provider"]?.string, "gemini")
        let off: JudgeView = try await api.switchJudgeOff()
        XCTAssertFalse(off.on)
        XCTAssertEqual(try sent("PUT", "/api/judge")["provider"]?.string, "none")
    }

    func testDotAppsStartAtLoginAndLanguageAreWrittenOneAtATime() async throws {
        let api: DaemonAPI = daemon.api()
        let read: DesktopAppView = try await api.desktopApp()
        XCTAssertTrue(read.startAtLogin)
        let off: DesktopAppView = try await api.setDesktopAppStartAtLogin(false)
        XCTAssertFalse(off.startAtLogin)
        XCTAssertEqual(try sent("PUT", "/api/desktop-app").keys.sorted(), ["start_at_login"], "the language is left as it is")
        let turkish: DesktopAppView = try await api.setDesktopAppLanguage("tr")
        XCTAssertEqual(turkish.language, "tr")
        XCTAssertEqual(try sent("PUT", "/api/desktop-app").keys.sorted(), ["language"])
    }
}
