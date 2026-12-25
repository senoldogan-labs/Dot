import DotEngine
import UIKit
import XCTest

@testable import DotNext

/// What the phone's keyboard puts in the hidden field reaches the other computer (item 4123): a typed key at once, what
/// is dictated or composed once it is final.
@MainActor
final class KeyCatcherTests: XCTestCase {
    private enum Told: Equatable {
        case key(String)
        case written(FieldChange)
        case enter
        case backspace
    }

    @MainActor private final class Taker: KeyTaker {
        weak var keys: KeyCatcherView?
        var told: [Told] = []
        func type(_ key: String) { told.append(.key(key)) }
        func write(_ change: FieldChange) { told.append(.written(change)) }
        func enter() { told.append(.enter) }
        func backspace() { told.append(.backspace) }
    }

    /// The field's wait, ended by the test rather than by a clock.
    @MainActor private final class Still {
        private var due: (@MainActor () -> Void)?
        var waiting: Bool { due != nil }

        func wait(_ act: @escaping @MainActor () -> Void) -> (@MainActor () -> Void) {
            due = act
            return { self.due = nil }
        }

        func pass() {
            let act: (@MainActor () -> Void)? = due
            due = nil
            act?()
        }
    }

    private struct Desk {
        let field: KeyCatcherView
        let taker: Taker
        let still: Still
    }

    private func desk() -> Desk {
        let still: Still = Still()
        let taker: Taker = Taker()
        let field: KeyCatcherView = KeyCatcherView(stillness: still.wait)
        field.taker = taker
        return Desk(field: field, taker: taker, still: still)
    }

    private func written(_ erased: Int, _ text: String) -> Told { .written(FieldChange(erased: erased, text: text)) }

    /// Replaces `old` in the field as dictation corrects a word: by its range, with no key.
    private func correct(_ field: KeyCatcherView, _ old: String, to new: String) throws {
        let found: NSRange = (field.text as NSString).range(of: old)
        let start: UITextPosition = try XCTUnwrap(field.position(from: field.beginningOfDocument, offset: found.location))
        let end: UITextPosition = try XCTUnwrap(field.position(from: start, offset: found.length))
        field.replace(try XCTUnwrap(field.textRange(from: start, to: end)), withText: new)
        field.selectedRange = NSRange(location: (field.text as NSString).length, length: 0)
    }

    func testTheCatcherTakesTheTextThatDictationAndInputMethodsCompose() {
        XCTAssertTrue(KeyCatcherView.instancesRespond(to: #selector(UITextInput.setMarkedText(_:selectedRange:))))
        XCTAssertTrue(KeyCatcherView.instancesRespond(to: #selector(UITextInput.dictationRecordingDidEnd)))
    }

    func testATypedKeyGoesOutAtOnceAndReturnAndDeleteAreKeys() {
        let desk: Desk = desk()
        for key in ["a", "ğ", "👍🏽"] { desk.field.insertText(key) }
        XCTAssertEqual(desk.taker.told, [.key("a"), .key("ğ"), .key("👍🏽")])
        XCTAssertFalse(desk.still.waiting)
        for _ in 0..<4 { desk.field.deleteBackward() }
        XCTAssertEqual(desk.taker.told.suffix(4), [.backspace, .backspace, .backspace, .backspace], "an empty field deletes too")
        desk.field.insertText("x")
        desk.field.insertText("\n")
        XCTAssertEqual(desk.taker.told.suffix(2), [.key("x"), .enter])
        XCTAssertEqual(desk.field.text, "")
    }

    func testDictatedWordsWaitUntilTheFieldStandsStillAndGoOnce() throws {
        let desk: Desk = desk()
        desk.field.insertText("bugun hava")
        try correct(desk.field, "bugun", to: "Bugün")
        desk.field.insertText(" güzel.")
        XCTAssertEqual(desk.taker.told, [])
        desk.still.pass()
        desk.still.pass()
        XCTAssertEqual(desk.taker.told, [written(0, "Bugün hava güzel.")])
    }

    func testACorrectionOfWhatWasSentIsErasedAndWrittenAgain() throws {
        let desk: Desk = desk()
        desk.field.insertText("I see the sea")
        desk.still.pass()
        try correct(desk.field, "the", to: "a")
        desk.still.pass()
        XCTAssertEqual(desk.taker.told, [written(0, "I see the sea"), written(7, "a sea")])
    }

    func testTheSamePhraseSaidTwiceIsWrittenTwice() {
        let desk: Desk = desk()
        for _ in 0..<2 {
            desk.field.insertText("merhaba ")
            desk.still.pass()
        }
        XCTAssertEqual(desk.taker.told, [written(0, "merhaba "), written(0, "merhaba ")])
    }

    func testMarkedTextWaitsForTheChoiceHoweverLongTheFieldStandsStill() {
        let desk: Desk = desk()
        desk.field.setMarkedText("ni", selectedRange: NSRange(location: 2, length: 0))
        desk.still.pass()
        desk.field.setMarkedText("nihao", selectedRange: NSRange(location: 5, length: 0))
        desk.still.pass()
        XCTAssertEqual(desk.taker.told, [])
        desk.field.unmarkText()
        desk.still.pass()
        XCTAssertEqual(desk.taker.told, [written(0, "nihao")])
    }

    func testReturnWhileWordsWaitSendsThemAndThenReturnOnce() {
        let desk: Desk = desk()
        desk.field.insertText("send it")
        desk.field.insertText("\n")
        desk.still.pass()
        XCTAssertEqual(desk.taker.told, [written(0, "send it"), .enter])
        XCTAssertEqual(desk.field.text, "")
    }

    func testALineBreakWithinWordsIsASpace() {
        let desk: Desk = desk()
        desk.field.insertText("one\ntwo")
        desk.still.pass()
        XCTAssertEqual(desk.taker.told, [written(0, "one two")])
    }

    func testTheEndOfDictationSendsAtOnce() {
        let desk: Desk = desk()
        desk.field.insertText("hello there")
        desk.field.dictationRecordingDidEnd()
        XCTAssertEqual(desk.taker.told, [written(0, "hello there")])
        XCTAssertFalse(desk.still.waiting)
    }

    func testAKeyAfterWordsThatStillWaitSendsThemAtOnce() {
        let spaced: Desk = desk()
        spaced.field.insertText("hello")
        spaced.field.insertText(" ")
        XCTAssertEqual(spaced.taker.told, [written(0, "hello ")])
        let erased: Desk = desk()
        erased.field.insertText("hello")
        erased.field.deleteBackward()
        XCTAssertEqual(erased.taker.told, [written(0, "hell")])
    }

    func testWhatIsForgottenIsNeitherSentNorErased() {
        let desk: Desk = desk()
        desk.field.insertText("never sent")
        desk.field.forget()
        desk.still.pass()
        XCTAssertEqual(desk.taker.told, [])
        desk.field.insertText("first words")
        desk.field.sendAndForget()
        desk.field.insertText("next words")
        desk.still.pass()
        desk.field.forget()
        desk.field.deleteBackward()
        XCTAssertEqual(desk.taker.told, [written(0, "first words"), written(0, "next words"), .backspace])
    }

    func testInAWindowTheFieldTakesTheKeyboardAndClosingItSendsAndForgets() throws {
        let desk: Desk = desk()
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIViewController()
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        window.rootViewController?.view.addSubview(desk.field)
        XCTAssertTrue(desk.field.becomeFirstResponder())
        desk.field.insertText("two words")
        XCTAssertTrue(desk.field.resignFirstResponder())
        XCTAssertEqual(desk.taker.told, [written(0, "two words")])
        XCTAssertEqual(desk.field.text, "")
    }

    func testTheMacKeepsNothingThatIsNotAtItsCaretAndNoLatchedKeyMakesAShortcutOfAText() {
        let control: MacControl = MacControl()
        let field: KeyCatcherView = KeyCatcherView(stillness: Still().wait)
        field.taker = control
        control.holdSample()
        control.pictureIsLive = true
        field.insertText("spoken as the picture stopped")
        control.pictureIsLive = false
        XCTAssertEqual(field.text, "")
        field.insertText("said while there was no picture")
        control.pictureIsLive = true
        XCTAssertEqual(field.text, "", "it never reached the Mac, so no correction of it may erase anything there")
        control.latch(.cmd)
        field.insertText("a")
        XCTAssertEqual(field.text, "", "⌘A wrote nothing at the Mac's caret")
        control.latch(.cmd)
        control.write(FieldChange(erased: 0, text: "all of it"))
        XCTAssertEqual(control.latches.down, [], "a key tapped once is let go by a text, which it does not change")
        field.insertText("said as the Mac was given back")
        control.release()
        XCTAssertEqual(field.text, "")
    }

    func testAPageGivenBackKeepsNothingOfTheField() {
        let control: RunControl = RunControl(run: "run_test")
        let field: KeyCatcherView = KeyCatcherView(stillness: Still().wait)
        field.taker = control
        control.holdSample()
        field.insertText("said as the page was given back")
        control.follow(.free, active: true)
        XCTAssertEqual(field.text, "")
    }
}
