import Foundation
import XCTest

@testable import DotEngine

/// Item 4037: a name is a file to tap only when the Mac can show it, and a `+` in a name reaches the Mac as itself.
final class FileChipsTests: XCTestCase {
    func testANameStandsAsTextUntilTheMacSaysItCanShowIt() {
        let names: [String] = ["made.md", "later.md"]
        XCTAssertEqual(fileChips(names, said: [:]), .only([]))
        let said: [String: FileWord] = ["made.md": FileWord(shows: true, after: "run-1"), "later.md": FileWord(shows: false, after: "run-1")]
        let chips: FileChips = fileChips(names, said: said)
        XCTAssertTrue(chips.draws("made.md"))
        XCTAssertFalse(chips.draws("later.md"))
        XCTAssertEqual(fileChips(["made.md"], said: said), .every)
    }

    func testANameIsAskedAgainOnceARunEnded() {
        let said: [String: FileWord] = ["made.md": FileWord(shows: true, after: "run-1")]
        XCTAssertEqual(namesToAsk(["made.md", "new.md"], said: said, after: "run-1"), ["new.md"])
        XCTAssertEqual(namesToAsk(["made.md"], said: said, after: "run-2"), ["made.md"])
    }

    func testAPlusInAFilesNameIsSentAsItself() throws {
        let host: DaemonHost = try parseDaemonHost("mac.tailnet.ts.net", buildHost: nil).get()
        let api: DaemonAPI = DaemonAPI(host: host, key: "key", session: .shared, streamSession: .shared)
        let request: URLRequest = api.request(method: "GET", path: "/api/files/preview", query: [URLQueryItem(name: "path", value: "a+b c.md")], body: nil)
        XCTAssertEqual(request.url?.query(percentEncoded: true), "path=a%2Bb%20c.md")
    }
}
