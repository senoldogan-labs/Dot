import XCTest

@testable import DotEngine

/// How the lines of a paragraph of a Markdown file stand (item 4143).
final class DocumentTextTests: XCTestCase {
    func testFieldsStandOnLinesOfTheirOwnWithTheirNamesBold() {
        XCTAssertEqual(
            documentLines("Post: https://x.com/a/status/1\nText: Cheap guardrail: fail the run when the diff blows past a budget and make a human hit continue.\nReason: On topic."),
            [
                "**Post:** https://x.com/a/status/1",
                "**Text:** Cheap guardrail: fail the run when the diff blows past a budget and make a human hit continue.",
                "**Reason:** On topic.",
            ])
        XCTAssertEqual(documentLines("**Post:** a\n**Text:** b"), ["**Post:** a", "**Text:** b"], "already bold")
        XCTAssertEqual(documentLines("See https://a.b\nTime: 15:00"), ["See https://a.b", "Time: 15:00"], "not every line is a field")
    }

    func testATextWrappedAtAWidthIsOneText() {
        let wrapped: String = """
            Owner standing permission: Editor auto-approves the best drafts and posts them
            without waiting. Permanent rules are in the rules file (6 h window, 40-reply cap;
            diversity: at most one reply per author per day, not the same author two tours in
            a row).
            """
        XCTAssertEqual(documentLines(wrapped), [wrapped.replacingOccurrences(of: "\n", with: " ")])
        // A list's item: its first line lost "- ".
        XCTAssertEqual(
            documentLines("a click on a page that answers late keeps its whole time and does not\nend with the page's first answer, which came from the page before it").count, 1)
    }

    func testLinesWrittenApartStayApart() {
        for text in [
            "Şenol Doğan\nOulu, Finland",
            "The parcel was handed to the courier this morning at nine.\nThe tracking number comes by message tomorrow afternoon.",
            "✅ The first check of the long list passed on the second try\n✅ The second check of the long list passed on the first try",
            "short\nlines",
        ] {
            XCTAssertEqual(documentLines(text), text.components(separatedBy: "\n"), text)
        }
        XCTAssertEqual(documentLines("one line"), ["one line"])
        XCTAssertEqual(documentLines(""), [])
    }
}
