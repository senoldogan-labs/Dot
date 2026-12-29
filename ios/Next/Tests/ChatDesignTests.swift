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
    }

    func testReduceMotionKeepsTheRiseStill() {
        XCTAssertEqual(messageRiseOffset(reduceMotion: true), 0)
        XCTAssertEqual(messageRiseOffset(reduceMotion: false), 10)
        XCTAssertNil(messageRiseAnimation(reduceMotion: true))
        XCTAssertNotNil(messageRiseAnimation(reduceMotion: false))
    }
}
