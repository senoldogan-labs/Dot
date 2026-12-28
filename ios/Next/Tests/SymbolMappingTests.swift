import DotLook
import Foundation
import UIKit
import XCTest

@testable import DotNext

/// The icon table's contract (items 3067 and 4361): every symbol name the iPhone interface writes is listed in
/// `AppSymbol.table`, so that no icon is drawn by another pen. The test reads the app's sources the way the string catalog
/// test reads the catalog: by path from this file, which is where the sources are in the checkout the tests run from.
final class SymbolMappingTests: XCTestCase {
    /// Every `systemName:`/`systemImage:`/`pen:` string literal in `ios/Next` outside the tests, and every literal handed
    /// to `Symbol(name:)`/`AppGlyph(name:)`, is in the table.
    func testEverySymbolLiteralInTheAppIsMapped() throws {
        let next: URL = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let patterns: [String] = [
            #"(?:systemName|systemImage|pen):\s*"([^"]+)""#,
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

    /// The names the sample sheet shows per context are listed too, and every icon of the set is a symbol the app can draw
    /// at a font's size.
    func testEveryIconIsThere() {
        for context in SymbolContext.allCases {
            for name in context.symbols {
                XCTAssertNotNil(AppSymbol.of(name), "\(context): \(name) is not in the AppSymbol table")
            }
        }
        for icon in DotIcon.allCases {
            XCTAssertEqual(icon.picture(UIImage.SymbolConfiguration(pointSize: 17))?.isSymbolImage, true, icon.rawValue)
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
