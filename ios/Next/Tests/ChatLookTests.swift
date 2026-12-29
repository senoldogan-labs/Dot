import DotLook
import SwiftUI
import XCTest

@testable import DotNext

/// Items 4116 and 4117: the chat's type hierarchy, the attach sheet's actions, and a task's words shown once they are whole.
final class ChatLookTests: XCTestCase {
    func testTheChatShipsWithAnswersShownOnceTheyAreWhole() {
        XCTAssertFalse(ChatStreaming.shipped, "a task's words appear once they are whole unless the owner turns streaming on")
    }

    func testTheWorkLineSaysWritingWhenPartialWordsAreHidden() {
        XCTAssertNil(workLineWords(.writing, wordsInSight: true), "words in sight speak for themselves")
        XCTAssertEqual(
            workLineWords(.writing, wordsInSight: false),
            String(localized: "Writing", comment: "Work line: the run is writing its words, which stay hidden until they are whole"))
        XCTAssertEqual(
            chatWorkLine(.writing, activity: nil, linesTheWork: true, stepsOpen: false, wordsInSight: false), .live,
            "with streaming off the live line says the run is writing")
        XCTAssertEqual(
            chatWorkLine(.writing, activity: nil, linesTheWork: true, stepsOpen: false, wordsInSight: true), .none,
            "with streaming on the writing row speaks for itself")
    }

    func testTheAttachSheetKeepsTheSameActionsAsTheMenu() {
        let shown: [ComposerAttachAction] = composerAttachActions(camera: true, scan: true, paste: true)
        XCTAssertEqual(shown.map(\.id), ["camera", "photos", "files", "scan", "paste", "secret"])
        XCTAssertEqual(
            shown.map(\.title),
            [
                String(localized: "Camera", comment: "Composer + menu: takes a photo or records a video"),
                String(localized: "Photos and videos", comment: "Composer + menu: opens the photo library"),
                String(localized: "Files", comment: "Composer + menu: picks documents or other files"),
                String(localized: "Scan a document", comment: "Composer + menu: scans paper pages"),
                String(localized: "Paste image", comment: "Composer + menu: adds the image on the clipboard"),
                String(localized: "Secret", comment: "Composer + menu: adds a key or a password the chat's commands can read"),
            ])
        XCTAssertEqual(composerAttachActions(camera: false, scan: false, paste: false).map(\.id), ["photos", "files", "secret"])
    }

    func testChatTypeKeepsHeadingAboveBodyAboveTheStamp() {
        let large: DynamicTypeSize = .large
        XCTAssertGreaterThan(TypeRole.title.scaled(at: large).size, TypeRole.body.scaled(at: large).size)
        XCTAssertGreaterThan(TypeRole.body.scaled(at: large).size, TypeRole.micro.scaled(at: large).size)
        XCTAssertGreaterThan(DotType.profileName.points.size, DotType.body.points.size)
        XCTAssertGreaterThan(DotType.body.points.size, TypeRole.micro.points.size)
    }
}
