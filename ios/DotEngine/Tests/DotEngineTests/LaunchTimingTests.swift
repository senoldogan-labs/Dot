import XCTest

@testable import DotEngine

/// Item 4482: how long the app took to start from nothing, as its owner waited for it.
final class LaunchTimingTests: XCTestCase {
    func testTheClockBeginsWithTheProcessUnlessIOSHadStartedItBeforeTheTap() throws {
        let tapped: LaunchTiming = try XCTUnwrap(LaunchTiming(process: 10, called: 10.6, shown: 10.7, saysPrepared: false))
        XCTAssertEqual(tapped.began, 10)
        XCTAssertEqual(tapped.loadMs, 600)
        XCTAssertFalse(tapped.prepared)
        let prepared: LaunchTiming = try XCTUnwrap(LaunchTiming(process: 10, called: 15, shown: 15.1, saysPrepared: true))
        XCTAssertEqual(prepared.began, 15)
        XCTAssertNil(prepared.loadMs, "the system had loaded it before the tap")
        let old: LaunchTiming = try XCTUnwrap(LaunchTiming(process: 10, called: 900, shown: 900.1, saysPrepared: false))
        XCTAssertEqual(old.began, 900, "no start of the owner's takes so long: iOS would have ended it")
        XCTAssertTrue(old.prepared)
        XCTAssertNil(LaunchTiming(process: 10, called: 10.6, shown: 14, saysPrepared: false), "started for a push, opened later")
    }

    func testOnlyTheFirstRowsOfWhatTheStartOpensAreTimed() throws {
        var launch: LaunchTiming = try XCTUnwrap(LaunchTiming(process: 10, called: 10.6, shown: 10.7, saysPrepared: false))
        launch.drewFrame(at: 10.8)
        launch.drewFrame(at: 11)
        launch.opens(.chat("thr_1"))
        launch.drewRows(of: .list, at: 11.5)
        launch.drewRows(of: .chat("thr_2"), at: 11.6)
        XCTAssertNil(launch.chatMs, "a chat the owner tapped is not the start's")
        launch.drewRows(of: .chat("thr_1"), at: 12.5)
        launch.drewRows(of: .chat("thr_1"), at: 13)
        XCTAssertEqual([launch.frameMs, launch.chatMs, launch.listMs], [800, 2500, nil])
    }

    func testRowsThatComeLongAfterTheStartAreNotTimed() throws {
        var launch: LaunchTiming = try XCTUnwrap(LaunchTiming(process: 10, called: 10.6, shown: 10.7, saysPrepared: false))
        launch.drewFrame(at: 10.8)
        launch.opens(.chat("thr_1"))
        launch.drewRows(of: .chat("thr_1"), at: 310)
        XCTAssertEqual([launch.frameMs, launch.chatMs], [800, nil], "the Mac was not there, or the owner left the chat and opened it again")
        XCTAssertFalse(launch.waits(for: .chat("thr_1")))
    }

    /// The same line stands in tests/unit/test_phone_launches.py, where the Mac reads it.
    func testAStartIsToldInTheFormTheMacTakesAndInARequestOfItsOwn() throws {
        var launch: LaunchTiming = try XCTUnwrap(LaunchTiming(process: 110, called: 110.6, shown: 110.7, saysPrepared: false))
        XCTAssertNil(launch.report(now: 120, wall: 20, appVersion: "1.0 (1)", osVersion: "iOS 27.2"), "nothing was drawn")
        launch.drewFrame(at: 110.8)
        launch.opens(.chat("thr_1"))
        launch.drewRows(of: .chat("thr_1"), at: 112.5)
        let told: PhoneReport = try XCTUnwrap(launch.report(now: 120, wall: 20, appVersion: "1.0 (1)", osVersion: "iOS 27.2"))
        let encoder: JSONEncoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        XCTAssertEqual(
            String(decoding: try encoder.encode(told), as: UTF8.self),
            #"{"app_version":"1.0 (1)","begins_at":10,"ends_at":12.5,"launch_chat_ms":2500,"launch_frame_ms":800,"launch_load_ms":600,"launch_prepared":false,"os_version":"iOS 27.2","source":"app"}"#)
        let other: PhoneReport = PhoneReport(source: .app, beginsAt: 1, endsAt: 2, appVersion: "1", osVersion: "iOS 27.2")
        XCTAssertEqual(reportsToSend([other, told]).send, [other], "an older Mac refuses the whole request that holds a start")
        XCTAssertEqual(reportsToSend([told, other]).send, [told])
    }
}
