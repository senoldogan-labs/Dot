import CoreGraphics
import DotEngine
import UIKit
import XCTest

@testable import DotNext

final class ComposerDocumentPreviewTests: XCTestCase {
    // Only the test's JPEG encoder needs the big source. Its one-bit gray backing takes 6 MB.
    private func plainJPEG() throws -> Data {
        let rowBytes = 1_000
        let bits = Data(repeating: 0, count: rowBytes * 6_000)
        let provider = try XCTUnwrap(CGDataProvider(data: bits as CFData))
        let image = try XCTUnwrap(CGImage(
            width: 8_000, height: 6_000, bitsPerComponent: 1, bitsPerPixel: 1, bytesPerRow: rowBytes,
            space: CGColorSpaceCreateDeviceGray(), bitmapInfo: [], provider: provider,
            decode: nil, shouldInterpolate: false, intent: .defaultIntent))
        return try XCTUnwrap(UIImage(cgImage: image).jpegData(compressionQuality: 0.8))
    }

    func testPickingThenRestoringALargeJPEGKeepsItsBytesButOnlyShowsATile() async throws {
        let data = try plainJPEG()
        let url = URL.temporaryDirectory.appending(path: "\(UUID().uuidString).jpg")
        try data.write(to: url)
        addTeardownBlock { try FileManager.default.removeItem(at: url) }

        let picked = try await ComposerAttachment.document(url)
        let outgoing = try XCTUnwrap(picked.outgoing)
        let restored = try XCTUnwrap(ComposerAttachment.restored(outgoing))
        for attachment in [picked, restored] {
            let pixels = try XCTUnwrap(attachment.preview?.cgImage)
            XCTAssertEqual(pixels.width, 240)
            XCTAssertEqual(pixels.height, 180)
            XCTAssertEqual(attachment.photoBytes, data, "The original picture is still available to open or send.")
        }
    }
}
