import DotLook
import SwiftUI
import XCTest

@testable import DotNext

/// Item 4116: the chat's type hierarchy and the attach sheet's actions.
final class ChatLookTests: XCTestCase {
    func testTheAttachSheetKeepsTheSameActionsAsTheMenu() {
        let shown: [ComposerAttachAction] = composerAttachActions(camera: true, scan: true, paste: true)
        XCTAssertEqual(shown.map(\.id), ["camera", "photos", "files", "scan", "paste"])
        XCTAssertEqual(
            shown.map(\.title),
            [
                String(localized: "Camera", comment: "Composer + menu: takes a photo or records a video"),
                String(localized: "Photos and videos", comment: "Composer + menu: opens the photo library"),
                String(localized: "Files", comment: "Composer + menu: picks documents or other files"),
                String(localized: "Scan a document", comment: "Composer + menu: scans paper pages"),
                String(localized: "Paste image", comment: "Composer + menu: adds the image on the clipboard"),
            ])
        XCTAssertEqual(composerAttachActions(camera: false, scan: false, paste: false).map(\.id), ["photos", "files"])
    }

    func testChatTypeKeepsHeadingAboveBodyAboveTheStamp() {
        let large: DynamicTypeSize = .large
        XCTAssertGreaterThan(TypeRole.title.scaled(at: large).size, TypeRole.body.scaled(at: large).size)
        XCTAssertGreaterThan(TypeRole.body.scaled(at: large).size, TypeRole.micro.scaled(at: large).size)
        XCTAssertGreaterThan(DotType.profileName.points.size, DotType.body.points.size)
        XCTAssertGreaterThan(DotType.body.points.size, TypeRole.micro.points.size)
    }
}
