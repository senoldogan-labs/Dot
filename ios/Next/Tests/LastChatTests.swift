import XCTest

@testable import DotNext

/// The last chat open comes back on a cold launch (item 3444): the pure decision, and the memory kept on the phone.
final class LastChatTests: XCTestCase {
    private let saved: LastChat = LastChat(mac: "mac.tailnet.ts.net", bot: "dot", thread: "thr_a")

    func testAnOrdinaryLaunchOnTheSameMacOpensTheListedChat() {
        XCTAssertTrue(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .ordinary, listed: true))
    }

    func testAPushOrLinkLaunchLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .pushOrLink, listed: true))
    }

    func testAHarnessSceneLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .scene, listed: true))
    }

    func testAnotherMacLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "other.tailnet.ts.net", launch: .ordinary, listed: true))
        XCTAssertFalse(lastChatOpens(saved: saved, mac: nil, launch: .ordinary, listed: true))
    }

    func testAChatNoLongerListedStaysShut() {
        // Deleted or hidden: the list no longer holds it in sight, and the launch lands on Home.
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .ordinary, listed: false))
    }

    func testNothingSavedOpensNothing() {
        XCTAssertFalse(lastChatOpens(saved: nil, mac: "mac.tailnet.ts.net", launch: .ordinary, listed: true))
    }

    func testTheMemoryRoundTripsAndForgetsOneChat() throws {
        let defaults: UserDefaults = try XCTUnwrap(UserDefaults(suiteName: "LastChatTests"))
        defaults.removePersistentDomain(forName: "LastChatTests")
        XCTAssertNil(LastChatStore.load(defaults))
        LastChatStore.save(saved, defaults)
        XCTAssertEqual(LastChatStore.load(defaults), saved)
        LastChatStore.clear(thread: "thr_other", defaults)
        XCTAssertEqual(LastChatStore.load(defaults), saved, "another chat's deletion keeps the memory")
        LastChatStore.clear(thread: "thr_a", defaults)
        XCTAssertNil(LastChatStore.load(defaults), "the saved chat's deletion forgets it")
        LastChatStore.save(saved, defaults)
        LastChatStore.clear(defaults)
        XCTAssertNil(LastChatStore.load(defaults))
        defaults.removePersistentDomain(forName: "LastChatTests")
    }
}
