import Foundation
import XCTest

@testable import DotEngine

final class SkillManagementTests: XCTestCase {
    func testGalleryInstallUsesTheConfirmedIDAndReadsItsReturnedGallery() async throws {
        let daemon = FakeDaemon(version: "1")
        let path = "/api/plugin-gallery/reports"
        let available = #"{"plugins":[{"id":"reports","name":"Reports","does":"Writes reports","state":"available","repository":"team/reports","commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","revertible":false}],"others":[]}"#
        let installed = available.replacingOccurrences(of: #""available""#, with: #""installed""#)
        daemon.failNext("GET", path: "/api/plugin-gallery", status: 200, body: available)
        daemon.failNext("POST", path: path, status: 200, body: installed)
        let api = daemon.api()
        let before = try await api.installedPlugins()
        let entry = try XCTUnwrap(before.plugins.first)
        XCTAssertEqual(entry.installSource, "team/reports @ aaaaaaa")

        let after = try await api.installGalleryPlugin(entry.id)
        XCTAssertEqual(after.plugins.first?.id, entry.id)
        XCTAssertEqual(after.plugins.first?.installed, true)
        XCTAssertNil(after.plugins.first?.installSource)
        let posts = daemon.requests.filter { $0.method == "POST" && $0.path == path }
        XCTAssertEqual(posts.count, 1)
        XCTAssertNil(posts.first?.body)
    }

    func testTheConfirmationMatchesTheFullPinNotItsShortLabel() throws {
        func entry(_ commit: String) throws -> GalleryPlugin {
            let raw = #"{"id":"reports","name":"Reports","does":"Writes reports","state":"available","repository":"team/reports","commit":"\#(commit)","revertible":false}"#
            return try JSONDecoder().decode(GalleryPlugin.self, from: Data(raw.utf8))
        }
        let seen = try entry("aaaaaaa1111111111111111111111111111111111")
        let moved = try entry("aaaaaaa2222222222222222222222222222222222")
        XCTAssertEqual(seen.installSource, moved.installSource, "both read as team/reports @ aaaaaaa")
        XCTAssertNotEqual(seen.pinnedSource, moved.pinnedSource, "a moved pin is a different source")
        XCTAssertEqual(seen.pinnedSource, try entry("aaaaaaa1111111111111111111111111111111111").pinnedSource)
    }

    func testTakenAndLegacyGalleryEntriesHaveNoInstallSource() throws {
        for fields in [
            #""state":"taken","repository":"team/reports","commit":"abc""#,
            #""state":"available""#,
            #""state":"available","repository":"team/reports""#,
        ] {
            let raw = #"{"id":"reports","name":"Reports","does":"Writes reports","revertible":false,\#(fields)}"#
            let entry = try JSONDecoder().decode(GalleryPlugin.self, from: Data(raw.utf8))
            XCTAssertNil(entry.installSource)
        }
    }

    func testGalleryInstallConflictsKeepTheDaemonReasonAndNeverRetry() async throws {
        let path = "/api/plugin-gallery/reports"
        for reason in [
            "Dot already has a plugin named reports",
            "the plugin's files are not the ones pinned in Dot's gallery, so it is not installed",
        ] {
            let daemon = FakeDaemon(version: "1")
            daemon.failNext("POST", path: path, status: 409, body: #"{"message":"\#(reason)","context":{}}"#)
            do {
                _ = try await daemon.api().installGalleryPlugin("reports")
                XCTFail("An install conflict must not be reported as a successful install")
            } catch {
                XCTAssertEqual(error.statusCode, 409)
                XCTAssertEqual(settingsFailure(error), .other(reason))
            }
            XCTAssertEqual(daemon.requests.filter { $0.method == "POST" && $0.path == path }.count, 1)
        }
    }

    func testRevertedAndRemovedPluginsUseExistingRoutes() async throws {
        let daemon = FakeDaemon(version: "1")
        let gallery = #"{"plugins":[{"id":"reports","name":"Reports","does":"Writes reports","state":"installed","revertible":false}],"others":[]}"#
        daemon.failNext("POST", path: "/api/plugin-gallery/reports/revert", status: 200, body: gallery)
        daemon.failNext("DELETE", path: "/api/installed-plugins/reports", status: 200, body: #"{"servers":[]}"#)
        let api = daemon.api()

        let installed: InstalledPlugins = try await api.revertInstalledPlugin("reports")
        XCTAssertEqual(installed.plugins.first?.installed, true)
        XCTAssertEqual(installed.plugins.first?.revertible, false)
        try await api.removeInstalledPlugin("reports")
        XCTAssertTrue(daemon.requests.contains { $0.method == "DELETE" && $0.path == "/api/installed-plugins/reports" })
    }
}
