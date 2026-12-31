import DotEngine
import SwiftUI
import XCTest

@testable import DotNext

/// Item 4127: the composer's + menu lists the actions Dot can take, and a message that arrives after the chat
/// has opened rises into the stream unless Reduce Motion is on.
final class ChatDesignTests: XCTestCase {
    func testTheAttachMenuListsCameraPhotosFilesAndScan() {
        XCTAssertEqual(
            composerAttachActions(camera: true, scan: true, paste: false).map(\.id),
            ["camera", "photos", "files", "scan", "secret"])
    }

    func testTheAttachMenuLeavesOutWhatThisPhoneCannotDoAndAddsPasteWhenTheClipboardHoldsAPicture() {
        XCTAssertEqual(composerAttachActions(camera: false, scan: false, paste: false).map(\.id), ["photos", "files", "secret"])
        XCTAssertEqual(composerAttachActions(camera: true, scan: false, paste: true).map(\.id), ["camera", "photos", "files", "paste", "secret"])
        XCTAssertEqual(composerAttachActions(camera: false, scan: true, paste: true).map(\.id), ["photos", "files", "scan", "paste", "secret"])
    }

    func testAMessageAlreadyOnScreenWhenTheChatOpensDoesNotRise() {
        XCTAssertFalse(
            messageRises(id: "u:1", lastId: "u:1", arrived: ["u:1"], seeded: true),
            "opening a chat must not animate the messages already there")
        XCTAssertFalse(
            messageRises(id: "r:1", lastId: "r:1", arrived: [], seeded: false),
            "the first drawing of a chat seeds its rows and does not rise them")
    }

    func testANewlyArrivedLastMessageRisesAndAnEarlierRowDoesNot() {
        XCTAssertTrue(messageRises(id: "u:2", lastId: "u:2", arrived: ["u:1"], seeded: true))
        XCTAssertTrue(messageRises(id: "r:2", lastId: "r:2", arrived: ["u:1", "r:1"], seeded: true))
        XCTAssertFalse(
            messageRises(id: "u:0", lastId: "u:2", arrived: ["u:1", "u:2"], seeded: true),
            "Load earlier adds rows above, which must not rise")
        XCTAssertTrue(messageRises(id: "a:3", lastId: "a:3", arrived: ["u:2"], seeded: true), "a line Dot says on the way")
        XCTAssertFalse(messageRises(id: "steps:t:4", lastId: "steps:t:4", arrived: ["u:2"], seeded: true), "steps come one after another")
    }

    /// Item 4457: a reply came in over its own words, which faded under it, as each step ended and once more as its run did,
    /// which gives the last reply another row.
    @MainActor func testAReplyWhoseWordsStoodThereDoesNotRiseAndTheNextUnseenOneDoes() {
        func said(_ id: String, _ text: String = "The third **list** is clean.", writing: Bool = false) -> TranscriptBlock {
            .item(.answer(id: id, text: text, writing: writing, endedAt: nil))
        }
        let arrivals: RowArrivals = RowArrivals()
        arrivals.open(with: ["u:run_a"])
        /// Whether the row, the chat's last now, rises as it comes.
        func rises(_ row: TranscriptBlock, run: String = "run_a") -> Bool {
            defer { arrivals.appeared(row, run: run) }
            return arrivals.rises(row, run: run, last: row.id)
        }
        XCTAssertTrue(rises(said("w:run_a", "The third", writing: true)), "the bubble the words are written in")
        XCTAssertFalse(rises(said("a:7")), "it takes their place")
        XCTAssertFalse(rises(said("r:run_a", "The third list is clean.")), "the same words as the run's answer")
        XCTAssertFalse(rises(said("f:9", "The third list is clean.")), "the answer the run went on from")
        XCTAssertTrue(rises(said("a:10", "One line is left.")), "a reply nobody saw being written")
        XCTAssertTrue(rises(said("a:12"), run: "run_b"), "another run says it")
    }

    /// Item 4176, held by the arrivals now.
    @MainActor func testAMessageThatWaitedDoesNotRiseAgainAndTheSameWordsLaterDo() {
        func mine(_ id: String) -> TranscriptBlock { .item(.owner(id: id, text: "And the third one?", delivery: nil, files: [])) }
        let arrivals: RowArrivals = RowArrivals()
        arrivals.open(with: [])
        XCTAssertTrue(arrivals.rises(mine("p:key"), run: nil, last: "p:key"))
        arrivals.appeared(mine("p:key"), run: nil)
        arrivals.wait(for: ["And the third one?"])
        XCTAssertFalse(arrivals.rises(mine("u:run_a"), run: "run_a", last: "u:run_a"), "it stood there under the outbox's key")
        arrivals.appeared(mine("u:run_a"), run: "run_a")
        XCTAssertTrue(arrivals.rises(mine("u:run_b"), run: "run_b", last: "u:run_b"))
    }

    func testReduceMotionKeepsTheRiseStill() {
        XCTAssertEqual(messageRiseOffset(reduceMotion: true), 0)
        XCTAssertEqual(messageRiseOffset(reduceMotion: false), 10)
        XCTAssertNil(messageRiseAnimation(reduceMotion: true))
        XCTAssertNotNil(messageRiseAnimation(reduceMotion: false))
    }
}
