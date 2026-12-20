import DotEngine
import XCTest

@testable import DotNext

/// Edit from here and a Retry left in the box put the message's files back in the composer (item 3535), and so
/// does the recovery of an interrupted edit when the chat opens (item 3539): a file that cannot be fetched, is
/// past its kind's limit or finds no room is left out and named, never dropped in silence.
final class RewoundFilesTests: XCTestCase {
    private func rewound(_ files: String) throws -> RewindView {
        let json: String = #"{"thread_id":"thr_1","back_to":null,"text":"with the letter","files":\#(files),"reverted":[],"left":[]}"#
        return try JSONDecoder().decode(RewindView.self, from: Data(json.utf8))
    }

    @MainActor
    func testAFetchedFileIsAReadyPickAndAFailedFetchIsLeftOut() async throws {
        let cut: RewindView = try rewound(
            #"[{"id":"att_1","name":"letter.txt","kind":"text","size":5},{"id":"att_2","name":"photo.png","kind":"image","size":3}]"#)
        let (picks, left) = await rewoundFiles(cut.files, room: OutgoingAttachment.maximumCount) { file in
            file.id == "att_1" ? ComposerAttachment.rewound(file, bytes: Data("hello".utf8)) : nil
        }
        XCTAssertEqual(picks.map(\.name), ["letter.txt"])
        XCTAssertEqual(picks.first?.outgoing, OutgoingAttachment(name: "letter.txt", mediaType: "text/plain", data: Data("hello".utf8)))
        XCTAssertEqual(left.map(\.name), ["photo.png"])
    }

    @MainActor
    func testNoRoomAndPastTheLimitAreLeftOutUnfetched() async throws {
        let big: Int = OutgoingAttachment.maximumBytes + 1
        let cut: RewindView = try rewound(
            #"[{"id":"att_1","name":"big.txt","kind":"text","size":\#(big)},{"id":"att_2","name":"one.txt","kind":"text","size":1},{"id":"att_3","name":"two.txt","kind":"text","size":1}]"#)
        var fetched: [String] = []
        let (picks, left) = await rewoundFiles(cut.files, room: 1) { file in
            fetched.append(file.name)
            return ComposerAttachment.rewound(file, bytes: Data("x".utf8))
        }
        XCTAssertEqual(fetched, ["one.txt"])
        XCTAssertEqual(picks.map(\.name), ["one.txt"])
        XCTAssertEqual(left.map(\.name), ["big.txt", "two.txt"])
    }

    @MainActor
    func testARecoveredNotesFilesComeBackAndAFailedFetchIsNamed() async throws {
        let cut: RewindView = try rewound(
            #"[{"id":"att_1","name":"letter.txt","kind":"text","size":5},{"id":"att_2","name":"photo.png","kind":"image","size":3},{"id":"att_3","name":"notes.txt","kind":"text","size":2}]"#)
        // An earlier recovery already put the letter back but could not end the note: it is not fetched again.
        let box: [ComposerAttachment] = [try XCTUnwrap(ComposerAttachment.rewound(cut.files[0], bytes: Data("hello".utf8)))]
        let toFetch: [AttachedFile] = rewindFilesNotInBox(cut.files, box: box)
        XCTAssertEqual(toFetch.map(\.name), ["photo.png", "notes.txt"])
        let (picks, left) = await rewoundFiles(toFetch, room: OutgoingAttachment.maximumCount - box.count) { file in
            file.id == "att_3" ? ComposerAttachment.rewound(file, bytes: Data("hi".utf8)) : nil
        }
        XCTAssertEqual(picks.map(\.name), ["notes.txt"])
        XCTAssertEqual(left.map(\.name), ["photo.png"])
        XCTAssertTrue(leftOutWords(left.map(\.name)).contains("photo.png"))
    }
}
