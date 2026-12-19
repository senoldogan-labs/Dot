import Foundation
import Testing
@testable import DotLook
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

/// Every icon the enum names is in the bundle as a template the system can draw, at the size and stroke the set is
/// drawn with; a case without its asset (or an asset renamed under it) fails here rather than as a blank row.
struct DotIconTests {
    @Test func everyIconResolvesInTheBundle() throws {
        let bundle = try LookResources.bundle()
        #expect(DotIcon.allCases.count == 65)
        #expect(Set(DotIcon.allCases.map(\.rawValue)).count == DotIcon.allCases.count)
        for icon in DotIcon.allCases {
            #if canImport(UIKit)
            let picture = UIImage(named: icon.rawValue, in: bundle, compatibleWith: nil)
            #expect(picture != nil, "\(icon.rawValue) is not in the bundle")
            #expect(picture?.renderingMode == .alwaysTemplate, "\(icon.rawValue) does not draw as a template")
            #else
            #expect(bundle.image(forResource: NSImage.Name(icon.rawValue)) != nil, "\(icon.rawValue) is not in the bundle")
            #endif
        }
    }

    @Test func theSetIsDrawnAtOneSizeAndStroke() {
        #expect(DotIcon.standardSize == 24)
        #expect(DotIcon.strokeWidth == 1.75)
    }
}
