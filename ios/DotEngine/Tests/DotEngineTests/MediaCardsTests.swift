import XCTest

@testable import DotEngine

/// Which files of an answer stand under it as a card (item 4057).
final class MediaCardsTests: XCTestCase {
    func testAVideoOrAPictureGetsACardAndEveryOtherNameStaysAName() {
        XCTAssertEqual(["a.mp4", "b.MOV", "c.m4v"].map(mediaCardKind), [.video, .video, .video])
        XCTAssertEqual(["a.png", "b.JPG", "c.jpeg", "e.gif", "f.webp"].compactMap(mediaCardKind).count, 5)
        XCTAssertEqual(["a.webm", "b.mkv", "c.svg", "d.heic", "mp4", "e.m4a"].map(mediaCardKind), [nil, nil, nil, nil, nil, nil])
        XCTAssertTrue(mayNameMedia("Saved to `~/Movies/Intro.MP4`."))
        XCTAssertFalse(mayNameMedia("An mp4 was asked for; see notes.md."))
    }

    func testEachFileStandsOnceAndAtMostThree() {
        let names: [String] = ["intro.mp4", "notes.md", "/w/out/intro.mp4", "a.png", "b.png", "c.png"]
        XCTAssertEqual(
            mediaCards(names, files: .every, shown: [], most: 3),
            [MediaCardName(name: "/w/out/intro.mp4", kind: .video), MediaCardName(name: "a.png", kind: .picture), MediaCardName(name: "b.png", kind: .picture)])
        XCTAssertEqual(mediaCards(["/w/a/x.mp4", "/w/b/x.mp4"], files: .every, shown: [], most: 3).count, 2)
    }

    func testOnlyWhatTheMacCanShowAndTheChatDoesNotShowAlreadyGetsACard() {
        let names: [String] = ["gone.mp4", "made.png", "kept.mov"]
        XCTAssertEqual(
            mediaCards(names, files: .only(["made.png", "kept.mov"]), shown: ["/w/art/made.png"], most: 3), [MediaCardName(name: "kept.mov", kind: .video)])
        XCTAssertEqual(mediaCards(names, files: .only([]), shown: [], most: 3), [])
    }

    func testThePicturesGenerateImageSavedAreThoseOfTheStrip() {
        func event(_ id: Int, _ kind: String, _ data: [String: JSONValue]) -> EventRecord {
            EventRecord(id: id, runId: "r", ts: Double(id), kind: kind, data: data)
        }
        let events: [EventRecord] = [
            event(1, "tool_call", ["tool": .string("generate_image"), "call_id": .string("1"), "args": .object(["path": .string("art/a.png")])]),
            event(2, "tool_result", ["tool": .string("generate_image"), "call_id": .string("1"), "ok": .bool(true)]),
            event(3, "tool_call", ["tool": .string("generate_image"), "call_id": .string("2"), "args": .object(["path": .string("art/failed.png")])]),
            event(4, "tool_result", ["tool": .string("generate_image"), "call_id": .string("2"), "ok": .bool(false)]),
            event(5, "tool_call", ["tool": .string("write_file"), "call_id": .string("3"), "args": .object(["path": .string("art/c.png")])]),
            event(6, "tool_result", ["tool": .string("write_file"), "call_id": .string("3"), "ok": .bool(true)]),
        ]
        XCTAssertEqual(madePicturePaths(events), ["art/a.png"])
    }
}
