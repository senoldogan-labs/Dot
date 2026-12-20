import SwiftUI
import XCTest

@testable import DotNext

/// Item 3556: which key asks for what, and the colour scheme ⇧⌥⌘A moves to next.
final class KeyboardShortcutsTests: XCTestCase {
    func testTheFourCommands() {
        XCTAssertEqual(phoneKeyAction(key: "k", modifiers: .command), .search)
        XCTAssertEqual(phoneKeyAction(key: "o", modifiers: [.command, .shift]), .newChat)
        XCTAssertEqual(phoneKeyAction(key: "a", modifiers: [.command, .option]), .appearance)
        XCTAssertEqual(phoneKeyAction(key: "a", modifiers: [.command, .option, .shift]), .cycleScheme)
        XCTAssertEqual(phoneKeyAction(key: "/", modifiers: []), .search)
    }

    func testNoCtrlVariantsAndNoNearMisses() {
        // Ctrl is a text-editing key on iOS; the web's Ctrl variants stay on the web.
        XCTAssertNil(phoneKeyAction(key: "k", modifiers: .control))
        XCTAssertNil(phoneKeyAction(key: "o", modifiers: [.control, .shift]))
        XCTAssertNil(phoneKeyAction(key: "a", modifiers: [.control, .option]))
        XCTAssertNil(phoneKeyAction(key: "a", modifiers: [.control, .option, .shift]))
        XCTAssertNil(phoneKeyAction(key: "o", modifiers: .command))
        XCTAssertNil(phoneKeyAction(key: "k", modifiers: [.command, .shift]))
        XCTAssertNil(phoneKeyAction(key: "a", modifiers: .option))
        XCTAssertNil(phoneKeyAction(key: "/", modifiers: .command))
        XCTAssertNil(phoneKeyAction(key: "k", modifiers: []))
    }

    func testTheSchemeCyclesSystemLightDark() {
        XCTAssertEqual(ColorSchemeChoice.system.next, .light)
        XCTAssertEqual(ColorSchemeChoice.light.next, .dark)
        XCTAssertEqual(ColorSchemeChoice.dark.next, .system)
        XCTAssertEqual(ColorSchemeChoice.chosen("dark"), .dark)
        XCTAssertEqual(ColorSchemeChoice.chosen(""), .system)
    }
}
