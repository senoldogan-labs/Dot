import XCTest

@testable import DotNext

/// Item 3923: what a tap on a shown page may ask of the app.
final class PageTapTests: XCTestCase {
    func testAChoiceGivesItsWordsAndALinkItsAddress() {
        XCTAssertEqual(PageTap.read(["answer": "  Option B \n"]), .answer("Option B"))
        XCTAssertEqual(PageTap.read(["link": "https://example.com/a?b=1#c"]), .link(URL(string: "https://example.com/a?b=1#c")!))
        XCTAssertEqual(PageTap.read(["answer": String(repeating: "a", count: 5_000)]), .answer(String(repeating: "a", count: PageTap.mostWords)))
    }

    func testNothingElseIsATap() {
        let refused: [Any] = [
            ["answer": " \n"], ["link": "javascript:alert(1)"], ["link": "file:///etc/hosts"], ["link": "tel:112"],
            ["link": "dotfile:/a"], ["link": "https://"], ["other": "x"], "https://example.com", 3.0,
        ]
        for body in refused { XCTAssertNil(PageTap.read(body), "\(body)") }
    }

    func testOnlyAFragmentOfThePageItselfIsInsideIt() {
        let page: URL = URL(string: "http://127.0.0.1:8765/pages/page_a")!
        XCTAssertTrue(PageTap.isInside(URL(string: "http://127.0.0.1:8765/pages/page_a#top"), page: page))
        for other in ["http://127.0.0.1:8765/pages/page_a", "http://127.0.0.1:8765/pages/page_b#top", "https://example.com/#top"] {
            XCTAssertFalse(PageTap.isInside(URL(string: other), page: page), other)
        }
        XCTAssertFalse(PageTap.isInside(nil, page: page))
    }
}
