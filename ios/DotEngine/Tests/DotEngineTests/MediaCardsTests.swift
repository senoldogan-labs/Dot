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

    /// Item 4157: an answer that names a video by its path, its path from the home folder and its name opened a card for each.
    func testAFileNamedInSeveralWaysIsOneCard() {
        let whole: String = "/Users/me/work/out/a.mp4"
        let ways: [[String]] = [
            ["~/work/out/a.mp4", whole, "out/a.mp4", "a.mp4"], ["a.mp4", "out/a.mp4", whole], [whole, "./out/a.mp4", "~/work/out/a.mp4"],
        ]
        for names in ways {
            XCTAssertEqual(mediaCards(names, files: .every, shown: [], most: 3), [MediaCardName(name: whole, kind: .video)], "\(names)")
        }
    }

    func testFilesOfOneNameInTwoFoldersAreTwo() {
        let two: [[String]] = [
            ["out/a.mp4", "raw/a.mp4"], ["/a.mp4", "out/a.mp4"], ["/w/a.mp4", "/w/old/a.mp4"], ["~/a.mp4", "~/old/a.mp4"],
            ["~/a.mp4", "/Users/me/work/a.mp4"], ["/Volumes/disk/work/a.mp4", "~/work/a.mp4"], ["~/a.mp4", "old/a.mp4"],
        ]
        for names in two {
            XCTAssertEqual(mediaCards(names, files: .every, shown: [], most: 3).map(\.name), names, "\(names)")
            XCTAssertEqual(mediaCards(names.reversed(), files: .every, shown: [], most: 3).count, 2, "\(names)")
        }
        XCTAssertEqual(mediaCards(["/w/shots/a.png", "/w/art/a.png"], files: .every, shown: ["art/a.png"], most: 3).map(\.name), ["/w/shots/a.png"])
        XCTAssertEqual(mediaCards(["~/a.png"], files: .every, shown: ["/w/art/a.png"], most: 3).count, 1, "another one of the name is shown")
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
