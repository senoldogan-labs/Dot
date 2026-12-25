import Foundation
import XCTest

@testable import DotEngine

/// The Mac's mouse and keyboard from the phone (item 4028): messages as the Mac reads them, a slow link, and what fingers
/// on the trackpad mean.
final class MacControlTests: XCTestCase {
    private let here: PictureFraction = PictureFraction(x: 0.25, y: 0.5)

    private func read(_ batch: MacControlBatch) throws -> NSDictionary {
        try XCTUnwrap(JSONSerialization.jsonObject(with: Data(DaemonAPI.macControlMessage(batch).utf8)) as? NSDictionary)
    }

    func testAMessageIsWrittenAsTheMacReadsIt() throws {
        let queue: MacControlQueue = MacControlQueue().adding(
            macClick(at: here, button: .right, clicks: 1, modifiers: [.cmd])
                + [.wheel(here, dx: 1, dy: -2, modifiers: []), .fling(here, vx: 0, vy: 900, modifiers: []), .move(here), .key("cmd+c"), .text("ağ")])
        let batch: MacControlBatch = try XCTUnwrap(queue.next(atMs: 42)).batch
        let expected: String = """
            {"seq": 1, "at_ms": 42, "events": [
              {"kind": "down", "x": 0.25, "y": 0.5, "button": "right", "clicks": 1, "modifiers": ["cmd"]},
              {"kind": "up", "x": 0.25, "y": 0.5, "button": "right", "clicks": 1, "modifiers": ["cmd"]},
              {"kind": "wheel", "x": 0.25, "y": 0.5, "dx": 1, "dy": -2, "modifiers": []},
              {"kind": "fling", "x": 0.25, "y": 0.5, "vx": 0, "vy": 900, "modifiers": []},
              {"kind": "move", "x": 0.25, "y": 0.5},
              {"kind": "key", "chord": "cmd+c"},
              {"kind": "text", "text": "ağ"}]}
            """
        XCTAssertEqual(try read(batch), try JSONSerialization.jsonObject(with: Data(expected.utf8)) as? NSDictionary)
    }

    func testWhatTheMacSays() {
        // A Mac from before item 4175 does not say that it takes corrections, so none is sent to it.
        XCTAssertEqual(macControlTold(#"{"kind":"ready","width":1710,"height":1112,"applied_seq":7}"#), .ready(width: 1710, height: 1112, appliedSeq: 7, corrects: false))
        XCTAssertEqual(macControlTold(#"{"kind":"ready","width":1710,"height":1112,"applied_seq":7,"corrects":true}"#), .ready(width: 1710, height: 1112, appliedSeq: 7, corrects: true))
        XCTAssertEqual(macControlTold(#"{"kind":"refused","seq":3,"reason":"words_elsewhere"}"#), .refused(.wordsElsewhere))
        XCTAssertEqual(macControlTold(#"{"kind":"done","seq":3}"#), .done(seq: 3))
        XCTAssertEqual(macControlTold(#"{"kind":"refused","seq":3,"reason":"password_manager"}"#), .refused(.passwordManager))
        XCTAssertEqual(macControlTold(#"{"kind":"refused","seq":3,"reason":"a new one"}"#), .refused(.other))
        XCTAssertEqual(macControlTold(#"{"kind":"ended","reason":"display_changed"}"#), .ended(.displayChanged))
        XCTAssertNil(macControlTold(#"{"kind":"something"}"#))
    }

    func testMovesAndScrollsThatWaitBecomeOneAndNothingElseDoes() {
        let there: PictureFraction = PictureFraction(x: 0.9, y: 0.5)
        let click: [MacControlEvent] = macClick(at: there, button: .left, clicks: 1, modifiers: [])
        let queue: MacControlQueue = MacControlQueue()
            .adding([.move(here), .move(there)]).adding(click).adding([.wheel(here, dx: 0, dy: 5, modifiers: [])])
            .adding([.wheel(there, dx: 1, dy: 6, modifiers: []), .wheel(there, dx: 0, dy: 1, modifiers: [.cmd]), .text("a"), .text("b")])
        XCTAssertEqual(
            queue.waiting,
            [.move(there)] + click
                + [.wheel(there, dx: 1, dy: 11, modifiers: []), .wheel(there, dx: 0, dy: 1, modifiers: [.cmd]), .text("a"), .text("b")])
    }

    func testASlowLinkHoldsMessagesBackAndANewConnectionSendsNoneAgain() throws {
        var queue: MacControlQueue = MacControlQueue()
        for _ in 0..<MacControlQueue.window { queue = try XCTUnwrap(queue.adding([.text("a")]).next(atMs: 1)).queue }
        queue = queue.adding([.move(here)])
        XCTAssertNil(queue.next(atMs: 2))
        XCTAssertEqual(queue.hearing(done: 1).next(atMs: 2)?.batch.seq, MacControlQueue.window + 1)
        let again: MacControlQueue = queue.reconnected(appliedSeq: 4)
        XCTAssertTrue(again.waiting.isEmpty)
        XCTAssertEqual(again.pulse(atMs: 3).batch.seq, MacControlQueue.window + 1)
        XCTAssertEqual(MacControlQueue().reconnected(appliedSeq: 90).adding([.move(here)]).next(atMs: 3)?.batch.seq, 91)
    }

    /// Item 4210: a Return typed after a correction the Mac refused went to whatever had the keyboard.
    func testAfterRefusedWordsNothingIsTypedUntilAPressAndWhatIsTypedBehindItGoes() throws {
        let up = MacControlEvent.up(here, button: .left, clicks: 1, modifiers: [])
        let down = MacControlEvent.down(here, button: .left, clicks: 1, modifiers: [])
        let first = try XCTUnwrap(MacControlQueue().adding([.text("first")]).next(atMs: 1)).queue
        let refused = first.adding([.correct(erased: 1, text: "x"), .move(here), .key("return"), down, up]).hearing(refusal: .wordsElsewhere)
        XCTAssertEqual(refused.waiting, [.move(here), up], "a held button is still let go")
        XCTAssertEqual(refused.unanswered, first.unanswered)
        XCTAssertEqual(refused.patienceMs, first.patienceMs)
        let typed = refused.adding([.text("lost"), .key("return")])
        XCTAssertEqual(typed.waiting, refused.waiting)
        XCTAssertTrue(typed.typingBlocked && typed.hearing(done: 1).typingBlocked && typed.reconnected(appliedSeq: 1).typingBlocked)
        let pressed = typed.adding([down, up, .text("new")])
        XCTAssertEqual(pressed.waiting, [.move(here), up, down, up, .text("new")])
        XCTAssertFalse(pressed.typingBlocked || pressed.hearing(refusal: .late).typingBlocked)
    }

    func testTextIsCutBetweenCharactersAndByTheMacsOwnCount() {
        let family: String = "👨‍👩‍👧‍👦"
        let events: [MacControlEvent] = macTextEvents(String(repeating: family, count: 100))
        let pieces: [String] = events.compactMap { if case .text(let piece) = $0 { piece } else { nil } }
        XCTAssertEqual(pieces.joined(), String(repeating: family, count: 100))
        XCTAssertTrue(pieces.allSatisfy { $0.unicodeScalars.count <= macTextLimit && $0.hasSuffix(family) })
        XCTAssertEqual(pieces.count, 2)
    }

    func testTheMacGetsTheTimeThatALongTextTakesToType() {
        let queue: MacControlQueue = MacControlQueue().adding(macTextEvents(String(repeating: "a", count: 2000)))
        guard let sent = queue.next(atMs: 1)?.queue else { return XCTFail("the text was not sent") }
        XCTAssertEqual(sent.patienceMs, MacControlQueue().patienceMs + 30_000)
        XCTAssertEqual(sent.pulse(atMs: 2).queue.patienceMs, sent.patienceMs)
        XCTAssertEqual(sent.hearing(done: 1).patienceMs, MacControlQueue().patienceMs)
    }

    func testChords() {
        XCTAssertEqual(macChord("c", modifiers: [.cmd, .shift]), "shift+cmd+c")
        XCTAssertEqual(macChordKey(of: "C"), "c")
        XCTAssertEqual(macChordKey(of: " "), "space")
        XCTAssertNil(macChordKey(of: "ğ"))
        XCTAssertNil(macChordKey(of: "İ"))
        XCTAssertEqual(MacLatch.off.tapped(sinceLast: 9), .once)
        XCTAssertEqual(MacLatch.once.tapped(sinceLast: 0.2), .locked)
        XCTAssertEqual(MacLatch.once.tapped(sinceLast: 2), .off)
        XCTAssertEqual([MacLatch.once.used, MacLatch.locked.used], [.off, .locked])
    }

    func testASlowFingerIsFineAndAQuickOneCrossesTheDisplay() {
        let slow: PictureFraction = macPointer(here, dx: 1, dy: 0, seconds: 0.05, width: 1710, height: 1112)
        XCTAssertEqual((slow.x - here.x) * 1710, 0.9, accuracy: 0.01)
        let quick: PictureFraction = macPointer(here, dx: 16, dy: 0, seconds: 0.016, width: 1710, height: 1112)
        XCTAssertEqual((quick.x - here.x) * 1710, 16 * 4.6, accuracy: 0.01)
        XCTAssertEqual(macPointer(here, dx: -900, dy: 900, seconds: 0.016, width: 1710, height: 1112), PictureFraction(x: 0, y: 1))
        XCTAssertNil(macFling(at: here, vx: 0, vy: 10, scale: 2, modifiers: []))
    }

    func testWhatThePhoneSigns() {
        XCTAssertEqual(String(decoding: macEnableMessage(phone: "p", nonce: "n", expiresAt: 9), as: UTF8.self), "dot-desktop-enable:v1:p:n:9")
        XCTAssertEqual(
            String(decoding: macHoldMessage(phone: "p", hold: "h", nonce: "n", expiresAt: 9, scopeHash: "s"), as: UTF8.self), "dot-desktop-hold:v1:p:h:n:9:s")
    }

    // MARK: The trackpad

    private func point(_ x: Double, _ y: Double) -> PadPoint { PadPoint(x: x, y: y) }

    func testATapClicksAndASecondOneIsADoubleClick() {
        var touch: TrackpadTouch = TrackpadTouch().began(1, at: point(10, 10), time: 0)
        var done: (touch: TrackpadTouch, actions: [PadAction]) = touch.moved([1: point(12, 11)], time: 0.02)
        XCTAssertEqual(done.actions, [], "a finger that shakes rests")
        done = done.touch.ended(1, time: 0.08)
        XCTAssertEqual(done.actions, [.click(count: 1)])
        touch = done.touch.began(2, at: point(10, 10), time: 0.2)
        XCTAssertEqual(touch.ended(2, time: 0.25).actions, [.click(count: 2)])
        XCTAssertEqual(done.touch.began(2, at: point(10, 10), time: 2).ended(2, time: 2.1).actions, [.click(count: 1)])
    }

    func testOneFingerMovesThePointerAndLosesNothingOfTheWay() {
        let touch: TrackpadTouch = TrackpadTouch().began(1, at: point(0, 0), time: 0)
        let first = touch.moved([1: point(3, 0)], time: 0.01)
        let second = first.touch.moved([1: point(6, 0)], time: 0.02)
        XCTAssertEqual(first.actions, [])
        XCTAssertEqual(second.actions, [.move(dx: 6, dy: 0, seconds: 0.02)])
        XCTAssertEqual(second.touch.held().actions, [], "a finger that moves is not held")
        XCTAssertEqual(second.touch.ended(1, time: 0.03).actions, [])
    }

    func testAFingerHeldDragsWhenItMovesAndIsARightClickWhenItLeaves() {
        let armed = TrackpadTouch().began(1, at: point(0, 0), time: 0).held()
        XCTAssertEqual(armed.actions, [.armed])
        XCTAssertEqual(armed.touch.ended(1, time: 0.6).actions, [.rightClick])
        let dragged = armed.touch.moved([1: point(0, 10)], time: 0.6)
        XCTAssertEqual(dragged.actions.first, .dragBegan)
        XCTAssertEqual(dragged.touch.ended(1, time: 0.9).actions, [.dragEnded])
        XCTAssertEqual(dragged.touch.cancelled().actions, [.dragEnded])
    }

    func testAFingerBackAtOnceAfterATapDrags() {
        let tapped: TrackpadTouch = TrackpadTouch().began(1, at: point(0, 0), time: 0).ended(1, time: 0.05).touch
        let dragged = tapped.began(1, at: point(0, 0), time: 0.15).moved([1: point(10, 0)], time: 0.2)
        XCTAssertEqual(dragged.actions.first, .dragBegan)
    }

    func testTwoFingersScrollAndRunOutOrTapForARightClick() {
        let two: TrackpadTouch = TrackpadTouch().began(1, at: point(0, 0), time: 0).began(2, at: point(40, 0), time: 0.01)
        XCTAssertEqual(two.held().actions, [])
        let lifted = two.ended(1, time: 0.1)
        XCTAssertEqual(lifted.actions, [])
        XCTAssertEqual(lifted.touch.ended(2, time: 0.11).actions, [.rightClick])
        var touch: TrackpadTouch = two
        var scrolled: Double = 0
        for step in 1...10 {
            let next = touch.moved([1: point(0, Double(step) * 8), 2: point(40, Double(step) * 8)], time: 0.01 + Double(step) * 0.016)
            touch = next.touch
            for case .scroll(_, let dy) in next.actions { scrolled += dy }
        }
        XCTAssertEqual(scrolled, 80, accuracy: 0.001)
        let left = touch.ended(1, time: 0.18)
        guard case .scrollEnded(_, let vy)? = left.actions.first else { return XCTFail("the scroll did not end: \(left.actions)") }
        XCTAssertEqual(vy, 500, accuracy: 60)
        XCTAssertEqual(left.touch.moved([2: point(80, 80)], time: 0.19).actions, [], "the finger left behind says nothing")
        XCTAssertEqual(touch.ended(1, time: 0.5).actions, [.scrollEnded(vx: 0, vy: 0)], "fingers that stopped first leave the page at rest")
    }
}
