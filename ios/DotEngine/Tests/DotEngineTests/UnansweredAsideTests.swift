import XCTest

@testable import DotEngine

/// Item 4176: a side question that got no answer comes back to its chat's composer and is not lost, whatever happened
/// to the composer while the answer was on its way.
final class UnansweredAsideTests: XCTestCase {
    private let slow: UnansweredAside = UnansweredAside(asked: "/btw is it slow?", why: "no link")
    private let why: UnansweredAside = UnansweredAside(asked: "/btw why?", why: "no link")

    private func edit(liveDraft: String) throws -> QueueEdit {
        let message: QueuedMessageView = try JSONDecoder().decode(
            QueuedMessageView.self,
            from: Data(#"{"id":"q_1","thread_id":"thr_1","position":1,"kind":"queue","text":"book the car","created_at":1,"source":"ui"}"#.utf8))
        return QueueEdit(message: message, liveDraft: liveDraft)
    }

    func testWithNoEditItStandsInTheBoxAheadOfWhatWasTyped() {
        XCTAssertEqual(composerTaking([slow], box: " \n", edit: nil), ComposerWords(box: "/btw is it slow?", edit: nil))
        let typed: ComposerWords = composerTaking([slow], box: "and book it", edit: nil)
        XCTAssertEqual(typed.box, "/btw is it slow?\n\nand book it")
        XCTAssertEqual(typed.draft, typed.box)
        XCTAssertEqual(composerCommand(typed.box), .aside("is it slow?\n\nand book it"), "sent as it stands, it never goes into the run")
    }

    func testUnderAnEditItStandsInWhatTheEditPutsBack() throws {
        let taken: ComposerWords = composerTaking([slow], box: "half a thought", edit: try edit(liveDraft: "half a thought"))
        XCTAssertEqual(taken.edit?.liveDraft, "/btw is it slow?\n\nhalf a thought", "Cancel and ✓ put it back")
        XCTAssertEqual(taken.box, taken.edit?.liveDraft, "another edit begun over this one keeps it too")
        XCTAssertEqual(taken.draft, taken.edit?.liveDraft, "and so does the kept draft")
        XCTAssertEqual(taken.edit?.text, "book the car", "the words being edited are left alone")
    }

    /// A screen opened after the failure loads the kept draft first and then takes the question that waited.
    func testAChatLeftAndOpenedAgainTakesItOverItsKeptDraft() {
        let reopened: ComposerWords = composerTaking([slow], box: "typed before leaving", edit: nil)
        XCTAssertEqual(reopened.draft, "/btw is it slow?\n\ntyped before leaving")
    }

    func testTwoFailuresInARowAreBothKeptInTheirOrder() {
        let together: ComposerWords = composerTaking([slow, why], box: "typed", edit: nil)
        XCTAssertEqual(together.box, "/btw is it slow?\n\n/btw why?\n\ntyped")
        let first: ComposerWords = composerTaking([slow], box: "typed", edit: nil)
        let second: ComposerWords = composerTaking([why], box: first.box, edit: first.edit)
        XCTAssertEqual(second.box, "/btw is it slow?\n\ntyped\n\n/btw why?")
    }

    func testAnEditWhoseMessageStartedKeepsTheQuestionThatWaitedUnderIt() {
        XCTAssertEqual(boxOfGoneEdit("book the car at nine", liveDraft: "/btw why?"), "/btw why?\n\nbook the car at nine")
        XCTAssertEqual(boxOfGoneEdit("book the car at nine", liveDraft: "half a thought"), "book the car at nine")
    }
}
