import XCTest

@testable import DotEngine

/// Item 4123: what of the phone's hidden field reached the other computer, and what makes it hold the field's words.
final class SentFieldTests: XCTestCase {
    /// The changes as the field goes through `fields`, one after another.
    private func changes(_ fields: [String]) -> [FieldChange] {
        var sent: SentField = SentField(sent: "")
        return fields.map { field in
            let next: (change: FieldChange, after: SentField) = sent.change(to: field)
            sent = next.after
            return next.change
        }
    }

    private func change(_ erased: Int, _ text: String) -> FieldChange { FieldChange(erased: erased, text: text) }

    func testTypingAndDeletingSayOneCharacterAtATime() {
        XCTAssertEqual(changes(["a", "ağ", "ağ👍🏽", "ağ", "a", ""]), [
            change(0, "a"), change(0, "ğ"), change(0, "👍🏽"), change(1, ""), change(1, ""), change(1, ""),
        ])
    }

    func testACorrectionInTheMiddleErasesBackToItAndWritesTheRest() {
        XCTAssertEqual(changes(["bugun hava", "Bugün hava güzel."]), [change(0, "bugun hava"), change(10, "Bugün hava güzel.")])
        XCTAssertEqual(changes(["Bugün hava", "Bugün hava güzel."]), [change(0, "Bugün hava"), change(0, " güzel.")])
        XCTAssertEqual(changes(["I see the sea", "I see a sea"]), [change(0, "I see the sea"), change(7, "a sea")])
    }

    func testTheSamePhraseSaidTwiceIsWrittenTwice() {
        XCTAssertEqual(changes(["merhaba ", "merhaba merhaba "]), [change(0, "merhaba "), change(0, "merhaba ")])
        XCTAssertEqual(changes(["merhaba", "merhaba"]), [change(0, "merhaba"), change(0, "")])
    }

    func testALineBreakIsASpaceAndTheMarkOfWordsToComeIsNoText() {
        XCTAssertEqual(changes(["one\ntwo\r\nthree"]), [change(0, "one two three")])
        XCTAssertEqual(changes(["one", "one\u{FFFC}", "one two"]), [change(0, "one"), change(0, ""), change(0, " two")])
        XCTAssertTrue(change(0, "").isEmpty)
        XCTAssertFalse(change(1, "").isEmpty)
    }

    func testAChangeReachesTheMacAndAPageAsBackspacesAndTextWithNoModifier() {
        XCTAssertEqual(macChangeEvents(change(2, "cmd a")), [.key("delete"), .key("delete"), .text("cmd a")])
        XCTAssertEqual(pageChangeEvents(change(1, "a")), [.key("Backspace"), .text("a")])
        XCTAssertEqual(macChangeEvents(change(0, "")), [])
        XCTAssertEqual(pageChangeEvents(change(0, "")), [])
    }
}
