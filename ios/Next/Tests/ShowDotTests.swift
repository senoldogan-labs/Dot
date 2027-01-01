import XCTest

@testable import DotNext

/// Show Dot's capture states (item 2844): the camera is asked for on the first tap only, one photo is taken and the camera
/// is off after it, and whatever ends the call, leaves the screen or interrupts the camera stops capture; an event that
/// does not fit the state does nothing. The machine is pure, so no camera is needed.
final class ShowDotTests: XCTestCase {
    func testTheFirstTapAsksForTheCameraAndAYesOpensIt() {
        var machine: ShowDotMachine = ShowDotMachine()
        XCTAssertEqual(machine.tap(.undetermined), .askPermission)
        XCTAssertEqual(machine.phase, .asking)
        XCTAssertEqual(machine.permissionAnswered(granted: true), .startCamera)
        XCTAssertEqual(machine.phase, .previewing)
        XCTAssertTrue(machine.cameraRunning)
    }

    func testAGrantedCameraOpensAtOnceAndIsNeverAskedAgain() {
        var machine: ShowDotMachine = ShowDotMachine()
        XCTAssertEqual(machine.tap(.granted), .startCamera)
        XCTAssertEqual(machine.phase, .previewing)
    }

    func testARefusedOrOffCameraIsExplainedAndNeverAskedForAgain() {
        var machine: ShowDotMachine = ShowDotMachine()
        XCTAssertEqual(machine.tap(.undetermined), .askPermission)
        XCTAssertEqual(machine.permissionAnswered(granted: false), .explainDenied)
        XCTAssertEqual(machine.phase, .closed)
        // The system has been asked: its answer is "denied" now, and a tap only explains.
        XCTAssertEqual(machine.tap(.denied), .explainDenied)
        XCTAssertEqual(machine.phase, .closed)
        XCTAssertFalse(machine.cameraRunning)
    }

    func testOnePhotoIsTakenAndTheCameraIsOffAfterIt() {
        var machine: ShowDotMachine = ShowDotMachine()
        _ = machine.tap(.granted)
        XCTAssertEqual(machine.shutter(), .takePhoto)
        XCTAssertEqual(machine.phase, .taking)
        // A second press of the shutter while the photo is coming does nothing.
        XCTAssertEqual(machine.shutter(), .none)
        XCTAssertEqual(machine.photoTaken(true), .stopCameraAndSend)
        XCTAssertEqual(machine.phase, .sending)
        XCTAssertFalse(machine.cameraRunning)
        machine.sent()
        XCTAssertEqual(machine.phase, .closed)
    }

    func testAShutterThatGivesNoPhotoStopsTheCameraToo() {
        var machine: ShowDotMachine = ShowDotMachine()
        _ = machine.tap(.granted)
        _ = machine.shutter()
        XCTAssertEqual(machine.photoTaken(false), .stopCamera)
        XCTAssertEqual(machine.phase, .closed)
    }

    func testTheShutterOnlyWorksWhileTheCameraIsOpen() {
        var machine: ShowDotMachine = ShowDotMachine()
        XCTAssertEqual(machine.shutter(), .none)
        XCTAssertEqual(machine.tap(.undetermined), .askPermission)
        XCTAssertEqual(machine.shutter(), .none)
        XCTAssertEqual(machine.phase, .asking)
    }

    func testATapWhileItIsOpenDoesNothing() {
        var machine: ShowDotMachine = ShowDotMachine()
        _ = machine.tap(.granted)
        XCTAssertEqual(machine.tap(.granted), .none)
        _ = machine.shutter()
        XCTAssertEqual(machine.tap(.undetermined), .none)
        XCTAssertEqual(machine.phase, .taking)
    }

    func testEverythingThatEndsTheCallOrTheScreenStopsTheCamera() {
        for why in [ShowDotStop.leftScreen, .callEnded, .interrupted, .closed] {
            var open: ShowDotMachine = ShowDotMachine()
            _ = open.tap(.granted)
            XCTAssertEqual(open.stop(why), .stopCamera, "\(why) with the view open")
            XCTAssertEqual(open.phase, .closed)
            XCTAssertFalse(open.cameraRunning)

            var taking: ShowDotMachine = ShowDotMachine()
            _ = taking.tap(.granted)
            _ = taking.shutter()
            XCTAssertEqual(taking.stop(why), .stopCamera, "\(why) with the shutter pressed")
            XCTAssertEqual(taking.phase, .closed)
        }
    }

    func testStoppingWhatHasNoCameraRunningStopsNothingAndLetsGo() {
        var asking: ShowDotMachine = ShowDotMachine()
        _ = asking.tap(.undetermined)
        XCTAssertEqual(asking.stop(.callEnded), .none)
        XCTAssertEqual(asking.phase, .closed)

        var sending: ShowDotMachine = ShowDotMachine()
        _ = sending.tap(.granted)
        _ = sending.shutter()
        _ = sending.photoTaken(true)
        XCTAssertEqual(sending.stop(.callEnded), .none)
        XCTAssertEqual(sending.phase, .closed)

        var closed: ShowDotMachine = ShowDotMachine()
        XCTAssertEqual(closed.stop(.leftScreen), .none)
    }

    func testAnswersThatComeAfterTheStopAreIgnored() {
        var machine: ShowDotMachine = ShowDotMachine()
        _ = machine.tap(.undetermined)
        _ = machine.stop(.callEnded)
        // The system's answer to a question asked before the call ended opens nothing.
        XCTAssertEqual(machine.permissionAnswered(granted: true), .none)
        XCTAssertEqual(machine.phase, .closed)

        _ = machine.tap(.granted)
        _ = machine.shutter()
        _ = machine.stop(.interrupted)
        XCTAssertEqual(machine.photoTaken(true), .none)
        machine.sent()
        XCTAssertEqual(machine.phase, .closed)
    }

    /// Item 4479: each chat that opened made a camera, for a call that most chats never have.
    @MainActor
    func testTheCameraIsMadeAsItIsFirstOpened() throws {
        let showDot: ShowDot = ShowDot()
        showDot.stop(.callEnded)
        let held: Any = try XCTUnwrap(Mirror(reflecting: showDot).children.first { $0.label?.hasSuffix("camera") == true }).value
        XCTAssertNil(held as? ShowDotCamera, "nobody has opened it yet")
        let camera: ShowDotCamera = showDot.camera
        XCTAssertTrue(showDot.camera === camera, "one for every time it opens")
    }
}
