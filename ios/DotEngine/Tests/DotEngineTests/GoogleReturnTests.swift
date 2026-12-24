import Foundation
import XCTest

@testable import DotEngine

/// What the Mac says of a sign-in on Google's page (item 4135).
final class GoogleReturnTests: XCTestCase {
    private func server(_ more: String) throws -> McpServerView {
        let json: String = #"{"name":"gmail","origin":"connected","service":"gmail","state":"signing_in""# + more + "}"
        return try JSONDecoder().decode(McpServerView.self, from: Data(json.utf8))
    }

    func testReadsWhatGoogleNeeds() throws {
        let found: McpServerView = try server(#","google_return":{"address":"https://mac.example.test/oauth/callback","clients_page":"https://clients.example.test","refused":true}"#)
        XCTAssertEqual(found.googleReturn?.address, "https://mac.example.test/oauth/callback")
        XCTAssertEqual(found.googleReturn?.clientsPage, "https://clients.example.test")
        XCTAssertEqual(found.googleReturn?.refused, true)
    }

    func testAMacBeforeItSaysNothing() throws {
        XCTAssertNil(try server("").googleReturn)
        XCTAssertNil(try server(#","google_return":null"#).googleReturn)
    }
}
