import Foundation
import XCTest

@testable import DotEngine

/// The owner's lines, the skills of other agents, Speed and the licences on the phone
/// (items 2211-2214): each call sends what the daemon's route takes and reads its answer.
final class ToolsRoutesTests: XCTestCase {
    private var daemon: FakeDaemon!

    override func setUp() async throws { daemon = FakeDaemon(version: "1.0") }

    private func sent(_ method: String, _ path: String) throws -> [String: JSONValue] {
        try JSONDecoder().decode([String: JSONValue].self, from: try XCTUnwrap(daemon.bodies(method, path).last))
    }

    func testTheOwnersLinesAreWrittenWhole() async throws {
        let api: DaemonAPI = daemon.api()
        let saved: OwnerSection = try await api.setOwnerLines(["I work from Oulu.", "Mornings are for mail."])
        XCTAssertEqual(saved.ownerLines, ["I work from Oulu.", "Mornings are for mail."])
        XCTAssertEqual(try sent("PUT", "/api/memories/owner")["lines"]?.array?.count, 2)
    }

    func testASkillIsAddedAndAServerOnlyTakenBack() async throws {
        let api: DaemonAPI = daemon.api()
        let added: FoundElsewhere = try await api.setSkillElsewhere(agent: "Codex", name: "pdf", added: true)
        XCTAssertEqual(added.skills.first?.added, true)
        let body: [String: JSONValue] = try sent("PUT", "/api/skills/elsewhere")
        XCTAssertEqual(body["kind"]?.string, "skill")
        XCTAssertEqual(body["added"]?.bool, true)
        _ = try await api.removeServerElsewhere(agent: "Codex", name: "linear")
        let server: [String: JSONValue] = try sent("PUT", "/api/skills/elsewhere")
        XCTAssertEqual(server["kind"]?.string, "server")
        XCTAssertEqual(server["added"]?.bool, false, "a phone only takes a server back")
    }

    func testSpeedAndLicencesAreRead() async throws {
        let api: DaemonAPI = daemon.api()
        let table: SpeedTable = try await api.speed(window: "7d")
        XCTAssertEqual(table.rows.first?.name, "shell")
        XCTAssertEqual(table.rows.first?.over3s, 0)
        let licences: LicencesView = try await api.licences()
        XCTAssertEqual(licences.packages.first?.licence, "MIT")
    }
}
