import DotEngine
import XCTest

@testable import DotNext

final class PhoneAsksTests: XCTestCase {
    /// Item 3901: Dot's streams stay open for some seconds after the phone is locked, so an ask can still come then.
    func testAPhonePutAwaySaysNothingOfItsPlace() async {
        let answer: PhoneAnswer = await PhoneAsks(isOnScreen: { false }).answer(.location(id: "ask_1"))
        guard case .refused(.failed, let message) = answer else { return XCTFail("\(answer)") }
        XCTAssertTrue(message.contains("only while it is open on the screen"), message)
    }
}
