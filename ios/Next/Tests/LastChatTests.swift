import XCTest

@testable import DotNext

/// The last chat open comes back on a cold launch (item 3444): the pure decision, and the memory kept on the phone.
final class LastChatTests: XCTestCase {
    private let saved: LastChat = LastChat(mac: "mac.tailnet.ts.net", bot: "dot", thread: "thr_a")

    func testAnOrdinaryLaunchOnTheSameMacOpensTheListedChat() {
        XCTAssertTrue(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .ordinary, seen: .listed))
    }

    func testAPushOrLinkLaunchLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .pushOrLink, seen: .listed))
    }

    func testAHarnessSceneLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .scene, seen: .listed))
    }

    func testAnotherMacLeavesItShut() {
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "other.tailnet.ts.net", launch: .ordinary, seen: .listed))
        XCTAssertFalse(lastChatOpens(saved: saved, mac: nil, launch: .ordinary, seen: .listed))
    }

    func testAChatGoneStaysShutButOneBeyondTheListWindowOpens() {
        // Deleted or hidden: the launch lands on Home. Missing from a list that may hold more is an older chat, and
        // opens (the pre-push review of item 3444: the list shows only the Mac's newest chats).
        XCTAssertFalse(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .ordinary, seen: .gone))
        XCTAssertTrue(lastChatOpens(saved: saved, mac: "mac.tailnet.ts.net", launch: .ordinary, seen: .beyondWindow))
    }

    func testMissingFromTheListIsGoneOnlyWhenTheListHoldsEveryChat() {
        XCTAssertEqual(lastChatSeen(inList: true, hidden: false, deleted: false, mayHaveMore: true), .listed)
        XCTAssertEqual(lastChatSeen(inList: false, hidden: false, deleted: false, mayHaveMore: true), .beyondWindow)
        XCTAssertEqual(lastChatSeen(inList: false, hidden: false, deleted: false, mayHaveMore: false), .gone)
        XCTAssertEqual(lastChatSeen(inList: true, hidden: true, deleted: false, mayHaveMore: true), .gone)
        XCTAssertEqual(lastChatSeen(inList: false, hidden: false, deleted: true, mayHaveMore: true), .gone)
    }

    func testNothingSavedOpensNothing() {
        XCTAssertFalse(lastChatOpens(saved: nil, mac: "mac.tailnet.ts.net", launch: .ordinary, seen: .listed))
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
