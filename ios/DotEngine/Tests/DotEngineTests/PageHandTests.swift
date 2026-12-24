import Foundation
import XCTest

@testable import DotEngine

/// Item 4090: a held page is used with the Mac's row of keys and trackpad. What the fingers do becomes the page's input.
final class PageHandTests: XCTestCase {
    private let middle: PictureFraction = PictureFraction(x: 0.5, y: 0.5)

    private func pad(_ action: PadAction, at pointer: PagePointer, modifiers: [MacModifier] = []) -> PagePadStep {
        pagePad(action, pointer: pointer, width: 1280, height: 800, modifiers: modifiers)
    }

    private func json(_ events: [RemoteInputEvent]) throws -> [[String: JSONValue]] {
        let data: Data = try JSONEncoder().encode(RemoteInputBatch(events: events))
        let batch: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: data)
        return try XCTUnwrap(batch["events"]?.array).compactMap(\.object)
    }

    func testASlideMovesThePointerByTheMacsOwnAccelerationOnThePagesSize() {
        let slow: PagePadStep = pad(.move(dx: 30, dy: 0, seconds: 1), at: PagePointer(place: middle, drag: nil))
        let expected: PictureFraction = macPointer(middle, dx: 30, dy: 0, seconds: 1, width: 1280, height: 800)
        XCTAssertEqual(slow.pointer.place, expected)
        XCTAssertEqual(slow.events, [.move(expected)])
        XCTAssertFalse(slow.usedModifiers)
        // The page's edge stops it.
        XCTAssertEqual(pad(.move(dx: -9000, dy: 9000, seconds: 0.1), at: slow.pointer).pointer.place, PictureFraction(x: 0, y: 1))
    }

    func testAClickAndARightClickHappenAtThePointerWithTheLatchedModifiers() {
        let at: PagePointer = PagePointer(place: middle, drag: nil)
        let double: PagePadStep = pad(.click(count: 2), at: at, modifiers: [.shift, .cmd])
        XCTAssertEqual(double.events, tapEvents(at: middle, button: .left, clicks: 2, modifiers: [.shift, .cmd]))
        XCTAssertTrue(double.usedModifiers)
        XCTAssertEqual(pad(.rightClick, at: at).events, tapEvents(at: middle, button: .right, clicks: 1, modifiers: []))
        XCTAssertEqual(pad(.armed, at: at).events, [])
    }

    func testADragHoldsTheButtonAndItsModifiersUntilItEnds() {
        let began: PagePadStep = pad(.dragBegan, at: PagePointer(place: middle, drag: nil), modifiers: [.alt])
        XCTAssertEqual(began.events, [.down(middle, button: .left, clicks: 1, modifiers: [.alt])])
        XCTAssertEqual(began.pointer.drag, [.alt])
        XCTAssertTrue(began.usedModifiers)
        // The modifier tapped once is off by now; the release still names the one it began with.
        let moved: PagePadStep = pad(.move(dx: 10, dy: 10, seconds: 0.1), at: began.pointer)
        XCTAssertEqual(moved.pointer.drag, [.alt])
        let ended: PagePadStep = pad(.dragEnded, at: moved.pointer)
        XCTAssertEqual(ended.events, [.up(moved.pointer.place, button: .left, clicks: 1, modifiers: [.alt])])
        XCTAssertNil(ended.pointer.drag)
        // A drag that never began, the hold having gone meanwhile, has nothing to let go.
        XCTAssertEqual(pad(.dragEnded, at: ended.pointer).events, [])
    }

    func testAScrollMovesThePageWithTheFingersAsFarAsTheMacsDoes() {
        let at: PagePointer = PagePointer(place: middle, drag: nil)
        let up: PagePadStep = pad(.scroll(dx: 0, dy: -10), at: at, modifiers: [.cmd])
        XCTAssertEqual(up.events, [.wheel(middle, dx: 0, dy: 10 * macPadScrollGain)])
        XCTAssertFalse(up.usedModifiers, "a scroll of a page takes no modifier, so none is used up")
        XCTAssertEqual(pad(.scroll(dx: 0, dy: -9000), at: at).events, [.wheel(middle, dx: 0, dy: remoteWheelLimit)])
        XCTAssertEqual(pad(.scrollEnded(vx: 500, vy: 500), at: at).events, [], "a page's scroll does not run on")
    }

    func testEventsWithModifiersAndGoAreWrittenAsTheDaemonTakesThem() throws {
        let written: [[String: JSONValue]] = try json([
            .down(middle, button: .left, clicks: 1, modifiers: [.ctrl, .alt, .shift, .cmd]),
            .up(middle, button: .left, clicks: 1, modifiers: []),
            .go(.back),
        ])
        XCTAssertEqual(written[0]["modifiers"]?.array?.compactMap(\.string), ["Control", "Alt", "Shift", "Meta"])
        XCTAssertNil(written[1]["modifiers"], "an event without one is what an older daemon takes")
        XCTAssertEqual(written[2], ["kind": .string("go"), "to": .string("back")])
    }

    func testTheRowsKeysAndTypedCharactersAreChordsOfThePage() {
        XCTAssertEqual(RowKey.allCases.map(\.pageName), ["Escape", "Tab", "ArrowLeft", "ArrowDown", "ArrowUp", "ArrowRight", "Backspace", "Enter"])
        XCTAssertEqual(RowKey.allCases.map(\.rawValue), ["escape", "tab", "left", "down", "up", "right", "delete", "return"], "the Mac's names")
        XCTAssertEqual(pageChord("a", modifiers: [.cmd]), "Meta+a")
        XCTAssertEqual(pageChord("ArrowDown", modifiers: [.shift]), "Shift+ArrowDown")
        XCTAssertEqual(pageChord("z", modifiers: [.cmd, .shift]), "Shift+Meta+z")
        XCTAssertEqual(pageChord("Enter", modifiers: []), "Enter")
        XCTAssertEqual(pageChordKey(of: "A"), "a")
        XCTAssertEqual(pageChordKey(of: " "), "Space")
        XCTAssertEqual(pageChordKey(of: "\n"), "Enter")
        XCTAssertEqual(pageChordKey(of: "\t"), "Tab")
        XCTAssertNil(pageChordKey(of: "ç"))
    }

    func testALatchedModifierGoesOnceAndALockedOneStays() {
        let once: KeyLatches = KeyLatches().tapped(.cmd, atMs: 10_000)
        XCTAssertEqual(once.latch(.cmd), .once)
        XCTAssertEqual(once.down, [.cmd])
        XCTAssertEqual(once.used.down, [])
        let locked: KeyLatches = once.tapped(.cmd, atMs: 10_100).tapped(.shift, atMs: 10_200)
        XCTAssertEqual(locked.latch(.cmd), .locked)
        XCTAssertEqual(locked.down, [.shift, .cmd], "in the order macOS writes them")
        XCTAssertEqual(locked.used.down, [.cmd])
        XCTAssertEqual(once.tapped(.cmd, atMs: 11_000).latch(.cmd), .off, "a second, slow tap lets it go")
    }

    /// Item 4090: a word typed at once with a modifier down keeps every letter, and one tapped once goes with the first.
    func testAModifierTappedOnceGoesWithTheFirstLetterOfAWordTypedAtOnce() {
        let command: KeyLatches = KeyLatches().tapped(.cmd, atMs: 10_000)
        let shift: KeyLatches = KeyLatches().tapped(.shift, atMs: 10_000)
        XCTAssertEqual(KeyLatches().typing("çay 🍵").parts, [.text("çay 🍵")])
        XCTAssertEqual(command.typing("açık").parts, [.chord("a", [.cmd]), .text("çık")])
        XCTAssertEqual(command.typing("açık").after.down, [])
        XCTAssertEqual(shift.typing("çay").parts, [.text("Çay")])
        let locked: KeyLatches = shift.tapped(.shift, atMs: 10_100)
        XCTAssertEqual(locked.typing("çay").parts, [.text("ÇAY")])
        XCTAssertEqual(locked.typing("çay").after.down, [.shift])
        XCTAssertEqual(command.tapped(.cmd, atMs: 10_100).typing("ab").parts, [.chord("a", [.cmd]), .chord("b", [.cmd])])
    }
}
