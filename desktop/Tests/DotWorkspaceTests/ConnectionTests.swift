import Foundation
import Testing
@testable import DotWorkspace

@Test(arguments: ["http://127.0.0.1:8765", "http://localhost:5000", "http://[::1]:8080"])
func acceptsLocalService(_ origin: String) throws {
    let connection = try Connection(origin: origin, home: .temporaryDirectory)
    #expect(connection.host.origin.absoluteString == origin)
}

@Test(arguments: [
    "https://example.org:8765", "http://localhost:8765/#token", "http://localhost:8765?url=1",
    "http://localhost:8765/api", "http://127.0.0.1:0", "http://user@localhost:80", "http://localhost",
])
func rejectsOtherOrigins(_ origin: String) {
    #expect(throws: Connection.Issue.invalidOrigin) {
        try Connection(origin: origin, home: .temporaryDirectory)
    }
}
