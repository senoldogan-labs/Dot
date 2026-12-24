import XCTest

@testable import DotNext

/// The line over the composer that opens a side answer again shows its first words as they read (item 4068).
final class SideAnswerTests: XCTestCase {
    func testTheFirstWordsAreTheFirstBlockWithWordsOnOneLineWithoutMarkdown() {
        XCTAssertEqual(sideAnswerFirstWords("---\n\n## The **build** is\ngreen\n\nIt took 4 minutes."), "The build is")
        XCTAssertEqual(sideAnswerFirstWords("- [the log](https://example.com/log) says `ok`\n- more"), "the log says ok")
        XCTAssertEqual(sideAnswerFirstWords("```sh\nmake check\n```"), "make check")
        XCTAssertEqual(sideAnswerFirstWords(""), "")
    }
}
