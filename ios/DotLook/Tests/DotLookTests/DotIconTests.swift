import Foundation
import Testing
@testable import DotLook
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

/// Every icon the enum names is in the bundle as a symbol the system can draw, and so is its licence; a case without its
/// asset (or an asset renamed under it) fails here rather than as a blank row.
struct DotIconTests {
    @Test func everyIconResolvesInTheBundle() throws {
        let bundle = try LookResources.bundle()
        #expect(bundle.url(forResource: "LICENSE-lucide", withExtension: "txt") != nil)
        for icon in DotIcon.allCases {
            #if canImport(UIKit)
            #expect(UIImage(named: icon.rawValue, in: bundle, compatibleWith: nil)?.isSymbolImage == true, "\(icon.rawValue) is not in the bundle")
            #else
            #expect(bundle.image(forResource: NSImage.Name(icon.rawValue)) != nil, "\(icon.rawValue) is not in the bundle")
            #endif
        }
    }
}
