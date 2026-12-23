import UIKit
import UniformTypeIdentifiers
import XCTest

@testable import DotNext

/// Item 3746: what the share sheet makes of a picture, within what an extension may hold.
final class SharedPictureTests: XCTestCase {
    /// A grey picture of `width` × `height` written as `kind`.
    private func written(_ width: Int, _ height: Int, as kind: UTType) throws -> URL {
        let context = try XCTUnwrap(CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width,
            space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue))
        let image = try XCTUnwrap(context.makeImage())
        let url = URL.temporaryDirectory.appending(path: UUID().uuidString)
        let file = try XCTUnwrap(CGImageDestinationCreateWithURL(url as CFURL, kind.identifier as CFString, 1, nil))
        CGImageDestinationAddImage(file, image, nil)
        XCTAssertTrue(CGImageDestinationFinalize(file))
        addTeardownBlock { try? FileManager.default.removeItem(at: url) }
        return url
    }

    private func pixels(_ jpeg: Data) -> [Int] { ImageSizing.pixels(jpeg).map { [$0.width, $0.height] } ?? [] }

    func testALargePhotoIsMadeSmallFromItsFile() throws {
        let photo = try written(8064, 6048, as: .jpeg)
        XCTAssertEqual(pixels(try SharedPicture.file(photo).jpeg(longest: 2048)), [2048, 1536])
        XCTAssertEqual(pixels(try SharedPicture.data(Data(contentsOf: photo)).jpeg(longest: 2048)), [2048, 1536])
    }

    func testAPictureThatWouldBeOpenedWholeIsRefusedPastTheLimit() throws {
        let large = try written(6000, 5000, as: .png)
        XCTAssertThrowsError(try SharedPicture.file(large).jpeg(longest: 2048))
        let drawn = try XCTUnwrap(UIImage(contentsOfFile: large.path))
        XCTAssertThrowsError(try SharedPicture.drawn(drawn).jpeg(longest: 2048))
        let screen = try written(1320, 2868, as: .png)
        XCTAssertEqual(pixels(try SharedPicture.file(screen).jpeg(longest: 2048)), [943, 2048])
        XCTAssertEqual(pixels(try SharedPicture.drawn(XCTUnwrap(UIImage(contentsOfFile: screen.path))).jpeg(longest: 2048)), [943, 2048])
    }

    func testWhatIsNoPictureIsRefused() {
        XCTAssertThrowsError(try SharedPicture.data(Data("words".utf8)).jpeg(longest: 2048))
        XCTAssertThrowsError(try SharedPicture.file(URL.temporaryDirectory.appending(path: "none")).jpeg(longest: 2048))
    }
}
