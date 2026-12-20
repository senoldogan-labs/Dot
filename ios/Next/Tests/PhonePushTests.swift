import XCTest

@testable import DotNext

/// Item 3540: Tell me even in the open chat. The alert for the run of the chat on screen shows only its badge
/// while the switch is off (the default); with it on, the alert shows like any other run's.
final class PhonePushTests: XCTestCase {
    func testTheOpenChatsRunIsHiddenWhileTheSwitchIsOff() {
        XCTAssertFalse(PhonePush.shouldPresent(run: "run-1", visibleRun: "run-1", tellEvenInOpenChat: false))
    }

    func testTheOpenChatsRunShowsWhileTheSwitchIsOn() {
        XCTAssertTrue(PhonePush.shouldPresent(run: "run-1", visibleRun: "run-1", tellEvenInOpenChat: true))
    }

    func testAnotherRunsAlertShowsEitherWay() {
        XCTAssertTrue(PhonePush.shouldPresent(run: "run-2", visibleRun: "run-1", tellEvenInOpenChat: false))
        XCTAssertTrue(PhonePush.shouldPresent(run: "run-2", visibleRun: "run-1", tellEvenInOpenChat: true))
        XCTAssertTrue(PhonePush.shouldPresent(run: "run-1", visibleRun: nil, tellEvenInOpenChat: false))
    }
}
