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

    func testACorrectionIsOneEventToAMacThatTakesThemAndWordsAddedAreTyping() {
        XCTAssertEqual(macCorrectionEvents(change(2, "cmd a")), [.correct(erased: 2, text: "cmd a")])
        XCTAssertEqual(macCorrectionEvents(change(3, "")), [.correct(erased: 3, text: "")])
        XCTAssertEqual(macCorrectionEvents(change(0, "words")), [.text("words")])
        XCTAssertEqual(macCorrectionEvents(change(0, "")), [])
        XCTAssertEqual(pageCorrectionEvents(change(2, "a")), [.correct(erased: 2, text: "a")])
        XCTAssertEqual(pageCorrectionEvents(change(0, "a")), [.text("a")])
    }

    func testALongCorrectionGoesOnInFurtherOnesThatEraseNothingAndNeverInPlainText() {
        let long: String = String(repeating: "👩‍💻", count: 200)
        let parts: [String] = macTextEvents(long).compactMap { if case .text(let part) = $0 { part } else { nil } }
        XCTAssertEqual(parts.count, 2)
        XCTAssertEqual(macCorrectionEvents(change(4, long)), [.correct(erased: 4, text: parts[0]), .correct(erased: 0, text: parts[1])])
        XCTAssertEqual(pageCorrectionEvents(change(4, long)), [.correct(erased: 4, text: parts[0]), .correct(erased: 0, text: parts[1])])
    }

    func testACorrectionIsWrittenAsTheMacAndAPageReadIt() throws {
        let expected: NSDictionary = ["kind": "correct", "erased": 2, "text": "ağ"]
        for data in [try JSONEncoder().encode(MacControlEvent.correct(erased: 2, text: "ağ")), try JSONEncoder().encode(RemoteInputEvent.correct(erased: 2, text: "ağ"))] {
            XCTAssertEqual(try JSONSerialization.jsonObject(with: data) as? NSDictionary, expected)
        }
    }
}
