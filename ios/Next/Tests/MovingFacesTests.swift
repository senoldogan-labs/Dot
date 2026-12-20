import XCTest

@testable import DotNext

/// Item 3548: Moving faces. The switch (on until turned off) lets Dot's mascot and the bots' faces move; off, every
/// face stands still, and the system's Reduce Motion holds them still whatever the switch says.
final class MovingFacesTests: XCTestCase {
    func testFacesMoveWhileTheSwitchIsOn() {
        XCTAssertTrue(facesMove(movingFaces: true, reduceMotion: false))
    }

    func testFacesStandStillWhileTheSwitchIsOff() {
        XCTAssertFalse(facesMove(movingFaces: false, reduceMotion: false))
    }

    func testReduceMotionAlwaysWins() {
        XCTAssertFalse(facesMove(movingFaces: true, reduceMotion: true))
        XCTAssertFalse(facesMove(movingFaces: false, reduceMotion: true))
    }
}
