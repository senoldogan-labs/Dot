import DotLook
import Foundation
import UIKit
import XCTest

@testable import DotNext

/// The icon mapping's contract (item 3067, from item 3066's table): every system symbol name the iPhone interface
/// writes is listed in `AppSymbol.table`, either as Dot's own icon or as a system symbol kept by design, so a new
/// symbol cannot slip in unmapped. The test reads the app's sources the way the string catalog test reads the
/// catalog: by path from this file, which is where the sources are in the checkout the tests run from.
final class SymbolMappingTests: XCTestCase {
    /// Every `systemName:`/`systemImage:` string literal in `ios/Next` outside the tests, and every literal handed
    /// to `Symbol(name:)`/`AppGlyph(name:)`, is in the table.
    func testEverySymbolLiteralInTheAppIsMapped() throws {
        let next: URL = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let patterns: [String] = [
            #"(?:systemName|systemImage):\s*"([^"]+)""#,
            #"Symbol\(name:\s*"([^"]+)""#,
            #"AppGlyph\(name:\s*"([^"]+)""#,
        ]
        let expressions: [NSRegularExpression] = try patterns.map { try NSRegularExpression(pattern: $0) }
        var unmapped: [String] = []
        var seen: Set<String> = []
        let files: [URL] = try swiftFiles(under: next)
        XCTAssertGreaterThan(files.count, 50)
        for file in files {
            let source: String = try String(contentsOf: file, encoding: .utf8)
            for expression in expressions {
                for match in expression.matches(in: source, range: NSRange(source.startIndex..., in: source)) {
                    guard let range: Range<String.Index> = Range(match.range(at: 1), in: source) else { continue }
                    let name: String = String(source[range])
                    seen.insert(name)
                    if AppSymbol.of(name) == nil {
                        unmapped.append("\(file.lastPathComponent): \(name)")
                    }
                }
            }
        }
        XCTAssertGreaterThan(seen.count, 100)
        XCTAssertEqual(unmapped, [], "symbol names the AppSymbol table does not list:\n" + unmapped.joined(separator: "\n"))
    }

    /// The names the sample sheet shows per context are mapped too, and every name the table keeps as a system
    /// symbol is one the system actually has, so a kept glyph never draws as nothing.
    func testTheTableKeepsOnlyRealSystemSymbols() {
        for context in SymbolContext.allCases {
            for name in context.symbols {
                XCTAssertNotNil(AppSymbol.of(name), "\(context): \(name) is not in the AppSymbol table")
            }
        }
        for (name, symbol) in AppSymbol.table where symbol == .keepSF {
            XCTAssertNotNil(UIImage(systemName: name), "\(name) is kept as a system symbol but does not exist")
        }
    }

    /// A native menu or swipe item draws the plain Dot icon only where the mapping needs no rotation and no badge
    /// dot; those mappings, the kept system symbols and an unlisted name keep the system symbol in menus.
    func testMenuItemsKeepTheSystemSymbolWhereTheIconNeedsRotationOrABadge() {
        XCTAssertEqual(AppSymbol.menuIcon("square.and.pencil"), .squarePen)
        for name in ["arrow.down", "arrow.up.right", "chevron.up", "bell.badge", "trash", "not.a.symbol"] {
            XCTAssertNil(AppSymbol.menuIcon(name), "\(name) should keep its system symbol in a menu")
        }
    }

    /// Item 3618: bell, gearshape, clock and paintbrush draw as the outline system symbols, not Dot's filled
    /// icons, so a settings row's glyphs all read at one weight; menus keep them too.
    func testTheFourSettingsGlyphsKeepTheOutlineSystemSymbol() {
        for name in ["bell", "gearshape", "clock", "paintbrush"] {
            XCTAssertEqual(AppSymbol.of(name), .keepSF, "\(name) should keep its outline system symbol")
            XCTAssertNil(AppSymbol.menuIcon(name), "\(name) should keep its system symbol in a menu")
        }
    }

    private func swiftFiles(under root: URL) throws -> [URL] {
        var files: [URL] = []
        let manager: FileManager = .default
        guard let walker: FileManager.DirectoryEnumerator = manager.enumerator(
            at: root, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])
        else { return [] }
        for case let url as URL in walker {
            let path: String = url.path
            if path.contains("/Tests/") || path.contains("/UITests/") || path.contains("/scripts/") { continue }
            if url.pathExtension == "swift" { files.append(url) }
        }
        return files
    }
}
