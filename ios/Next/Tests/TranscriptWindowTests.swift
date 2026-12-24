import DotEngine
import XCTest

@testable import DotNext

/// Item 2633: the stretch of a long chat the transcript draws (`TranscriptWindow`).
final class TranscriptWindowTests: XCTestCase {
    private func blocks(_ count: Int) -> [TranscriptBlock] {
        (0..<count).map { index in
            index % 5 == 4
                ? .steps([.thought(id: "th:\(index)", text: "thinking", live: false), .thought(id: "th:\(index)b", text: "more", live: false)])
                : .item(.note(id: "n:\(index)", text: "note \(index)"))
        }
    }

    func testALongChatDrawsItsNewestBlocksAndAShortOneAll() {
        let long: [TranscriptBlock] = blocks(200)
        XCTAssertEqual(TranscriptWindow.newest.drawn(long).map(\.id), long.suffix(TranscriptWindow.first).map(\.id))
        XCTAssertEqual(TranscriptWindow.newest.drawn(blocks(TranscriptWindow.whole)).count, TranscriptWindow.whole, "a chat of a few dozen turns is drawn whole")
        XCTAssertEqual(TranscriptWindow.all.drawn(long).count, 200)
    }

    func testAWindowFromABlockKeepsItWhileBlocksStreamInAtTheEnd() {
        let start: String = blocks(200)[170].id
        let window: TranscriptWindow = .from(start)
        XCTAssertEqual(window.drawn(blocks(200)).first?.id, start)
        XCTAssertEqual(window.drawn(blocks(230)).first?.id, start, "new blocks join the window; none leaves its top")
        XCTAssertEqual(window.drawn(blocks(230)).count, 60)
        XCTAssertEqual(TranscriptWindow.from("gone").drawn(blocks(200)).count, TranscriptWindow.first, "a start no longer held draws the newest")
    }

    func testEarlierAddsAStepOfOlderBlocksThenAll() {
        let held: [TranscriptBlock] = blocks(200)
        var window: TranscriptWindow = TranscriptWindow.newest.earlier(held)
        XCTAssertEqual(window.drawn(held).count, TranscriptWindow.first + TranscriptWindow.step)
        for _ in 0..<3 { window = window.earlier(held) }
        XCTAssertEqual(window.drawn(held).count, 190)
        XCTAssertEqual(window.earlier(held), .all, "fewer than a step left: every block")
    }

    /// Item 4038: the last rows are never lazy, and a row moves to the lazy stack only far above the screen.
    func testTheTailStartsAtTheHeldBlockWhileBlocksComeAtTheEnd() {
        let ids: [String] = blocks(200).map(\.id)
        let tail: Int = TranscriptWindow.tail
        XCTAssertEqual(TranscriptWindow.tailStart(ids, held: nil, following: true), 200 - tail)
        XCTAssertEqual(TranscriptWindow.tailStart(Array(ids.prefix(5)), held: nil, following: true), 0, "a short chat is all tail")
        let held: String = ids[100]
        XCTAssertEqual(TranscriptWindow.tailStart(Array(ids.prefix(100 + 3 * tail)), held: held, following: true), 100)
        XCTAssertEqual(TranscriptWindow.tailStart(Array(ids.prefix(101 + 3 * tail)), held: held, following: true), 101 + 2 * tail)
        XCTAssertEqual(TranscriptWindow.tailStart(ids, held: held, following: false), 100, "the owner reads up there: nothing moves")
        XCTAssertEqual(TranscriptWindow.tailStart(ids, held: "gone", following: false), 200 - tail)
    }

    func testReachingASavedMessageDrawsItsBlockWithOneAbove() {
        let held: [TranscriptBlock] = blocks(200)
        XCTAssertEqual(TranscriptWindow.newest.reaching("n:20", in: held), .from("steps:th:19"))
        XCTAssertEqual(TranscriptWindow.newest.reaching("th:24b", in: held), .from("n:23"), "a step among a block's rows")
        XCTAssertEqual(TranscriptWindow.newest.reaching("n:195", in: held), .newest, "drawn already")
        XCTAssertEqual(TranscriptWindow.newest.reaching("n:1", in: held), .all)
        XCTAssertEqual(TranscriptWindow.newest.reaching("u:older", in: held), .newest, "not held: a page of older runs decides")
    }
}
