import Foundation
import Testing
@testable import DotLook

/// The bundle holds every clip, the still and the icons' licence, within the size the apps can carry.
struct LookResourcesTests {
    @Test func everyClipAndTheStillAreInTheBundle() throws {
        for clip in MascotClip.allCases {
            let url = try LookResources.file(clip.relativePath)
            #expect(FileManager.default.fileExists(atPath: url.path), "\(clip.rawValue)")
        }
        _ = try LookResources.file(MascotClip.stillPath)
    }

    @Test func theIconLicenceShips() throws {
        let text = try String(contentsOf: LookResources.file("LICENSE-lucide.txt"), encoding: .utf8)
        #expect(text.contains("ISC License"))
        // Some icons derive from an MIT-licensed set; its notice ships too.
        #expect(text.contains("The MIT License"))
        #expect(text.contains("Cole Bemis"))
    }

    /// A re-encoded clip must not grow the apps unseen: each clip stays under 3 MB, all under 20 MB.
    @Test func theClipsStayWithinTheirSize() throws {
        var total = 0
        for clip in MascotClip.allCases {
            let url = try LookResources.file(clip.relativePath)
            let bytes = try #require(try url.resourceValues(forKeys: [.fileSizeKey]).fileSize)
            #expect(bytes < 3_000_000, "\(clip.rawValue) is \(bytes) bytes")
            total += bytes
        }
        #expect(total < 20_000_000, "the clips are \(total) bytes")
    }

    @Test func theLookupTriesTheAppsResourcesFirst() {
        let found = LookResources.candidates(
            mainResources: URL(filePath: "/A.app/Contents/Resources"),
            mainBundle: URL(filePath: "/A.app"),
            binaryResources: URL(filePath: "/build/Products/Debug/DotLookTests.xctest/Contents/Resources"),
            binaryFolder: URL(filePath: "/A.app/Contents/Frameworks")
        )
        #expect(found.map(\.path) == [
            "/A.app/Contents/Resources/DotLook_DotLook.bundle",
            "/A.app/DotLook_DotLook.bundle",
            "/build/Products/Debug/DotLookTests.xctest/Contents/Resources/DotLook_DotLook.bundle",
            "/A.app/Contents/Frameworks/DotLook_DotLook.bundle",
            "/A.app/Contents/Resources/DotLook_DotLook.bundle",
        ])
    }
}
