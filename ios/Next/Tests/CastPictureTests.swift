import DotEngine
import UIKit
import XCTest

@testable import DotNext

/// Dot's pointer on the picture of its browser (item 4418) stands on the page, not on the bars around it.
final class CastPictureTests: XCTestCase {
    @MainActor func testThePointerStandsOnThePageHoweverThePictureIsFitted() {
        let picture: CastPicture = CastPicture()
        picture.frame = CGRect(x: 0, y: 0, width: 400, height: 800)
        picture.point(CastPointer(x: 0.25, y: 0.5, click: false))
        XCTAssertNil(picture.tip, "no page is drawn yet")

        // 1280 x 800 in 400 x 800: 400 x 250, with 275 above and below.
        picture.image = UIGraphicsImageRenderer(size: CGSize(width: 1280, height: 800)).image { _ in }
        XCTAssertEqual(picture.tip, CGPoint(x: 100, y: 400))
        picture.point(CastPointer(x: 1, y: 0, click: true))
        XCTAssertEqual(picture.tip, CGPoint(x: 400, y: 275))
        picture.frame = CGRect(x: 0, y: 0, width: 160, height: 100)
        XCTAssertEqual(picture.tip, CGPoint(x: 160, y: 0))

        picture.hidePointer()
        XCTAssertNil(picture.tip)
    }
}
