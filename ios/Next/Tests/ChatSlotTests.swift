import DotEngine
import Observation
import XCTest

@testable import DotNext

/// Each open chat is observed on its own (item 2239): a chat that changes beside the one on screen does not draw it again.
@MainActor
final class ChatSlotTests: XCTestCase {
    /// Whether an observation's change came; raised from whatever thread tells it.
    private final class Flag: @unchecked Sendable {
        private let lock: NSLock = NSLock()
        private var value: Bool = false

        var raised: Bool {
            lock.lock()
            defer { lock.unlock() }
            return value
        }

        func raise() {
            lock.lock()
            value = true
            lock.unlock()
        }
    }

    private func snapshot(_ chats: [String: ChatProjection]) -> EngineSnapshot {
        var drawn: EngineSnapshot = .empty
        drawn.chats = chats
        return drawn
    }

    func testAChatChangingBesideTheOneReadDoesNotInvalidateIt() {
        let model: AppModel = AppModel()
        let shown: ChatProjection = ChatProjection(threadId: "thr_a")
        model.showFixture(snapshot(["thr_a": shown, "thr_b": ChatProjection(threadId: "thr_b")]), mac: "Mac", teams: nil)
        let slot: ChatSlot? = model.chatSlots["thr_a"]
        let flag: Flag = Flag()
        withObservationTracking {
            _ = model.chat("thr_a")
        } onChange: {
            flag.raise()
        }
        model.showFixture(snapshot(["thr_a": shown, "thr_b": ChatProjection(threadId: "thr_b").writing("words", run: "run_b")]), mac: "Mac", teams: nil)
        XCTAssertFalse(flag.raised, "the other chat streamed; this one is not drawn again")
        XCTAssertTrue(model.chatSlots["thr_a"] === slot, "an unchanged chat keeps its slot")
        XCTAssertEqual(model.chat("thr_b")?.writing["run_b"], "words")
        model.showFixture(snapshot(["thr_a": shown.writing("mine", run: "run_a"), "thr_b": ChatProjection(threadId: "thr_b")]), mac: "Mac", teams: nil)
        XCTAssertTrue(flag.raised, "its own change draws it again")
    }

    func testClosingAChatDropsItsSlot() {
        let model: AppModel = AppModel()
        model.showFixture(snapshot(["thr_a": ChatProjection(threadId: "thr_a"), "thr_b": ChatProjection(threadId: "thr_b")]), mac: "Mac", teams: nil)
        model.showFixture(snapshot(["thr_a": ChatProjection(threadId: "thr_a")]), mac: "Mac", teams: nil)
        XCTAssertNil(model.chat("thr_b"))
        XCTAssertNotNil(model.chat("thr_a"))
    }

    func testTheBotsAreBuiltAgainOnlyWhenWhatTheyComeFromChanged() {
        let model: AppModel = AppModel()
        // `pinnedBots` is kept in the simulator's defaults: the owner's pins there are put back.
        let pins: [String] = model.pinnedBots
        defer { model.pinnedBots = pins }
        model.pinnedBots = []
        _ = model.bots
        XCTAssertEqual(model.botsMemo?.pinned, [])
        model.pinnedBots = ["agt_x"]
        XCTAssertEqual(model.botsMemo?.pinned, [], "nothing is built before the bots are read")
        _ = model.bots
        XCTAssertEqual(model.botsMemo?.pinned, ["agt_x"], "a pin builds them again")
    }

    func testLearningHelperParentsDoesNotRedrawAChatUsingTheDefaultSteps() {
        let model = AppModel()
        let saved = model.stepsOverrides
        defer { model.stepsOverrides = saved }
        model.stepsOverrides = [:]
        let flag = Flag()
        withObservationTracking {
            XCTAssertTrue(model.showsSteps(of: "parent", everywhere: true))
        } onChange: {
            flag.raise()
        }
        model.noteHelpers(["child"], of: "parent")
        XCTAssertFalse(flag.raised, "learning who these helpers work for does not change the default")
        model.stepsOverrides = ["parent": false]
        XCTAssertTrue(flag.raised, "a new choice still invalidates the old answer")
        XCTAssertFalse(model.showsSteps(of: "child", everywhere: true), "the helper still inherits its parent's choice")
    }
}
