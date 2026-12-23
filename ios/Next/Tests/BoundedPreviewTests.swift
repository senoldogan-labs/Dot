import UIKit
import XCTest

@testable import DotNext

final class BoundedPreviewTests: XCTestCase {
    func testSourceDimensionsUseAnOverflowSafePixelBudget() {
        XCTAssertTrue(ImageSizing.fits(width: 4_032, height: 3_024, pixels: 48_000_000))
        XCTAssertFalse(ImageSizing.fits(width: 8_000, height: 6_001, pixels: 48_000_000))
        XCTAssertFalse(ImageSizing.fits(width: Int.max, height: 2, pixels: 48_000_000))
        XCTAssertFalse(ImageSizing.fits(width: 0, height: 200, pixels: 48_000_000))
    }

    @MainActor
    func testFullScreenPreviewReportsPixelLimitSeparatelyFromUnreadableBytes() async throws {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let image = UIGraphicsImageRenderer(size: CGSize(width: 16, height: 8), format: format).image {
            $0.fill(CGRect(x: 0, y: 0, width: 16, height: 8))
        }
        let png = try XCTUnwrap(image.pngData())
        let atLimit = await ImageSizing.preparedMediaPreviewResult(png, longest: 8, pixelLimit: 128)
        XCTAssertEqual(try atLimit.get().cgImage?.width, 8)
        let overLimit = await ImageSizing.preparedMediaPreviewResult(png, longest: 8, pixelLimit: 127)
        XCTAssertThrowsError(try overLimit.get()) {
            XCTAssertEqual($0 as? ImageSizing.PreviewFailure, .tooLarge)
        }
        let unreadable = await ImageSizing.preparedMediaPreviewResult(Data([1, 2, 3]), longest: 8, pixelLimit: 127)
        XCTAssertThrowsError(try unreadable.get()) {
            XCTAssertEqual($0 as? ImageSizing.PreviewFailure, .unreadable)
        }
    }

    @MainActor
    func testAnOrdinaryWideImageIsDecodedAtDisplayPixels() throws {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let photo = UIGraphicsImageRenderer(size: CGSize(width: 512, height: 128), format: format).image { context in
            UIColor.blue.setFill()
            context.fill(CGRect(x: 0, y: 0, width: 512, height: 128))
        }
        let bytes = try XCTUnwrap(photo.pngData())
        let small = try XCTUnwrap(ImageSizing.mediaPreview(bytes, longest: 64))
        XCTAssertEqual(small.cgImage?.width, 64)
        XCTAssertEqual(small.cgImage?.height, 16)
    }
}
