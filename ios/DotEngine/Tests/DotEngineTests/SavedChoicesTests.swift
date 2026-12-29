import XCTest

@testable import DotEngine

final class SavedChoicesTests: XCTestCase {
    private let all: PushSettings = PushSettings(needsYou: true, ready: true, done: true)

    func testTwoSwitchesTurnedQuicklyBothStand() throws {
        var choices: PushChoices = PushChoices(confirmed: all).choosing(\.ready, false)
        let first: PushSettings = try XCTUnwrap(choices.due)
        choices = choices.sending(first).choosing(\.done, false)
        XCTAssertNil(choices.due, "one write at a time")
        XCTAssertEqual(choices.wanted, PushSettings(needsYou: true, ready: false, done: false))
        // The first answer knows nothing of the second switch yet.
        choices = choices.answered(first)
        XCTAssertEqual(choices.wanted, PushSettings(needsYou: true, ready: false, done: false))
        let second: PushSettings = try XCTUnwrap(choices.due)
        XCTAssertEqual(second, PushSettings(needsYou: true, ready: false, done: false))
        choices = choices.sending(second).answered(second)
        XCTAssertNil(choices.due)
        XCTAssertEqual(choices.confirmed, second)
    }

    func testASwitchTurnedBackWhileItsWriteIsOutIsWrittenBack() throws {
        var choices: PushChoices = PushChoices(confirmed: all).choosing(\.ready, false)
        let first: PushSettings = try XCTUnwrap(choices.due)
        choices = choices.sending(first).choosing(\.ready, true).answered(first)
        XCTAssertEqual(choices.due, all)
    }

    func testARefusedWriteShowsWhatTheMacConfirmed() throws {
        var choices: PushChoices = PushChoices(confirmed: all).choosing(\.ready, false)
        choices = choices.sending(try XCTUnwrap(choices.due)).choosing(\.done, false).refused()
        XCTAssertEqual(choices.wanted, all)
        XCTAssertNil(choices.due)
    }

    func testAReadingWhileAWriteIsOutDoesNotReplaceTheChoice() throws {
        var choices: PushChoices = PushChoices(confirmed: all).choosing(\.ready, false)
        choices = choices.sending(try XCTUnwrap(choices.due))
        XCTAssertEqual(choices.read(all).wanted.ready, false)
        XCTAssertEqual(PushChoices(confirmed: all).read(PushSettings(needsYou: false, ready: true, done: true)).wanted.needsYou, false)
    }

    private let shown: AssistantView = AssistantView(name: "Dot", owner: "X", macName: nil, developerMode: nil, firstWords: nil)

    func testASaveSendsOnlyTheNameThatWasEdited() {
        XCTAssertEqual(AssistantChange.edited(name: "Dot", owner: " Y ", since: shown), AssistantChange(name: nil, owner: "Y"))
        XCTAssertEqual(AssistantChange.edited(name: "Ada", owner: "X", since: shown), AssistantChange(name: "Ada", owner: nil))
        XCTAssertNil(AssistantChange.edited(name: "Dot ", owner: "X", since: shown))
    }

    func testAnUneditedNameIsNotInTheBody() throws {
        let body: Data = try JSONEncoder().encode(AssistantChange(name: nil, owner: "Y"))
        XCTAssertEqual(String(decoding: body, as: UTF8.self), #"{"owner":"Y"}"#)
    }
}
