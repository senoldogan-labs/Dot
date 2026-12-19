import XCTest
@testable import DotNext

/// The icon set's contracts (item 3269): every `DotIcon` case has its Lucide imageset and SVG, and every SVG carries
/// the bold 2.25 pt stroke so the icons read bold beside semibold words.
final class DotIconTests: XCTestCase {
    func testEveryIconHasItsImagesetAndSvg() throws {
        for icon in DotIcon.allCases {
            let imageset: URL = Self.catalog.appendingPathComponent("\(icon.rawValue).imageset", isDirectory: true)
            let contents: URL = imageset.appendingPathComponent("Contents.json")
            let svg: URL = imageset.appendingPathComponent("\(icon.rawValue).svg")
            XCTAssertTrue(FileManager.default.fileExists(atPath: contents.path), "Missing Contents.json for \(icon.rawValue)")
            XCTAssertTrue(FileManager.default.fileExists(atPath: svg.path), "Missing SVG for \(icon.rawValue)")
            let json: [String: Any]? = try JSONSerialization.jsonObject(with: Data(contentsOf: contents)) as? [String: Any]
            let names: [String] = (json?["images"] as? [[String: Any]] ?? []).compactMap { $0["filename"] as? String }
            XCTAssertTrue(names.contains("\(icon.rawValue).svg"), "Contents.json for \(icon.rawValue) does not list its SVG")
        }
    }

    func testEveryIconCarriesTheBoldStroke() throws {
        XCTAssertEqual(DotIcon.strokeWidth, 2.25)
        for icon in DotIcon.allCases {
            let svg: URL = Self.catalog.appendingPathComponent("\(icon.rawValue).imageset", isDirectory: true)
                .appendingPathComponent("\(icon.rawValue).svg")
            let text: String = try String(contentsOf: svg, encoding: .utf8)
            XCTAssertTrue(text.contains("stroke-width=\"2.25\""), "\(icon.rawValue) does not carry stroke-width 2.25")
        }
    }

    /// Path of `ios/Next/Resources/Assets.xcassets`, from this test file.
    private static var catalog: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Resources/Assets.xcassets", isDirectory: true)
    }
}
