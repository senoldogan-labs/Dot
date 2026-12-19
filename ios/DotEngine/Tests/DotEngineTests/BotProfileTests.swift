import XCTest
@testable import DotEngine

final class BotProfileTests: XCTestCase {
    func testStatusUsesConnectionAndExistingChatState() {
        XCTAssertEqual(BotProfileStatus(connected: false, state: .needsYou), .offline)
        XCTAssertEqual(BotProfileStatus(connected: true, state: .needsYou), .waiting)
        XCTAssertEqual(BotProfileStatus(connected: true, state: .working), .working)
        XCTAssertEqual(BotProfileStatus(connected: true, state: .waitingOnHelpers(1)), .working)
        XCTAssertEqual(BotProfileStatus(connected: true, state: .waiting("Scheduled check")), .connected)
        XCTAssertEqual(BotProfileStatus(connected: true, state: .rest), .connected)
    }
}
