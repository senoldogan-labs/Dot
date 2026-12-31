import SwiftUI
import XCTest

@testable import DotNext

/// The hold on a chat's end while its rows settle late (the owner's report of 2026-12-07, item 2748's second cause): a
/// chat that opened at its end and then grew above it (a picture, a card, a work log group measured late) goes back to
/// its end, once, while it follows and the owner is not scrolling; it never chases the height without end (item 1932),
/// a move of the height while the end was already away (the composer grew a line) takes no pass, and a pass that landed
/// short of the end is taken again until the end is reached.
final class EndHoldTests: XCTestCase {
    func testAChatThatFollowsGoesBackToItsEndAfterLateRowsPushedItAway() {
        var hold: EndHold = EndHold()
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false), "a late row moved the height at the end")
        XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false), "pushed away from the end: a pass")
        XCTAssertEqual(hold.passes, 1)
        XCTAssertFalse(hold.armed, "the pass disarms the hold")
    }

    func testAnArmedHoldWaitsUntilTheHeightStopsMoving() {
        var hold: EndHold = EndHold()
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
        XCTAssertTrue(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false), "the next move of a settling row restarts the wait")
        XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertEqual(hold.passes, 1, "one pass once the height stood still")
    }

    func testAChatAtItsEndTakesNoPass() {
        var hold: EndHold = EndHold()
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: false, atEnd: true))
        XCTAssertEqual(hold.passes, 0, "a pass that was not needed is not counted")
        XCTAssertFalse(hold.armed)
    }

    /// Typing in the composer: each new line moves the end out of sight, then the lazy stack measures the rows that come
    /// into sight and the height moves. Neither is a late row, and a pass would scroll and draw the chat screen again
    /// (ios.yml run 48135454002, `testTypingDoesNotDrawTheChatAgain`).
    func testAMoveWhileTheEndWasAlreadyAwayTakesNoPass() {
        var hold: EndHold = EndHold()
        XCTAssertFalse(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false))
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertEqual(hold.passes, 0)
    }

    func testAnOwnerWhoScrolledUpOrIsScrollingIsLeftWhereTheyAre() {
        var hold: EndHold = EndHold()
        XCTAssertFalse(hold.due(pinned: false, ownerScrolls: false), "the follow stopped: the owner went up")
        XCTAssertFalse(hold.moved(endWasInSight: true, pinned: false, ownerScrolls: false))
        XCTAssertFalse(hold.take(pinned: false, ownerScrolls: false, atEnd: false))
        XCTAssertFalse(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: true), "a finger on the transcript is the owner's")
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: true, atEnd: false))
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false), "armed before the finger came")
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: true, atEnd: false), "a finger that came during the wait keeps the pass away")
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
        XCTAssertFalse(hold.take(pinned: false, ownerScrolls: false, atEnd: false), "an owner who went up during the wait is left there")
        XCTAssertEqual(hold.passes, 0)
    }

    /// A pass scrolls to an end the lazy stack only estimated: the rows it brings into sight are measured and move the
    /// height with the end still away. Those moves arm the hold again until a wait finds the end in sight.
    func testAPassThatLandsShortIsTakenAgainUntilTheEndIsReached() {
        var hold: EndHold = EndHold()
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false), "a late row pushed the end away")
        XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertTrue(hold.reaching, "the pass may land short")
        XCTAssertTrue(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false), "the rows the pass brought in moved the height")
        XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false), "it landed short: a second pass")
        XCTAssertTrue(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false))
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: false, atEnd: true), "the second reached the end")
        XCTAssertEqual(hold.passes, 2)
        XCTAssertFalse(hold.reaching)
        XCTAssertFalse(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false), "the composer's growth after it arms nothing")
    }

    /// The end seen between the moves (the pass landed on it) ends the retry, so the moves that come later with the end
    /// away (typing) take no pass.
    func testAPassThatReachedTheEndArmsNothingLater() {
        var hold: EndHold = EndHold()
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
        XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        hold.reached()
        XCTAssertFalse(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false))
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertEqual(hold.passes, 1)
    }

    /// A finger that came on the transcript during the retry is the owner's: the hold lets go (the finger with the end
    /// away already stopped the follow, `followsAfterScroll`), and a later move with the end away arms nothing.
    func testAFingerDuringTheRetryLetsTheHoldGo() {
        var hold: EndHold = EndHold()
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
        XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertTrue(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false))
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: true, atEnd: false))
        XCTAssertFalse(hold.reaching)
        XCTAssertFalse(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false))
        XCTAssertEqual(hold.passes, 1)
    }

    /// Passes that keep landing short stop at the budget like any others.
    func testARetryThatNeverReachesTheEndStopsAtTheBudget() {
        var hold: EndHold = EndHold()
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
        for _ in 0..<EndHold.budget {
            XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
            _ = hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false)
        }
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertFalse(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false))
        XCTAssertEqual(hold.passes, EndHold.budget)
    }

    /// A real scroll view with bars over both its ends, on whatever iOS runs this: at its end the distance is 0. Measured
    /// with the container's size it was the height of the two bars on iOS 27, so a touch stopped the follow for good
    /// (item 4466).
    @MainActor func testTheEndUnderBarsIsTheEnd() throws {
        var distance: Double?
        let page = ScrollView { Color.clear.frame(height: 3_000) }
            .onScrollGeometryChange(for: Double.self) { $0.distanceFromEnd } action: { _, now in distance = now }
            .safeAreaInset(edge: .top) { Color.clear.frame(height: 100) }
            .safeAreaInset(edge: .bottom) { Color.clear.frame(height: 80) }
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: page)
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        window.layoutIfNeeded()
        func scrollView(in view: UIView) -> UIScrollView? {
            view as? UIScrollView ?? view.subviews.lazy.compactMap(scrollView(in:)).first
        }
        let scroll: UIScrollView = try XCTUnwrap(scrollView(in: window))
        let end: CGFloat = scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height
        for away in [300.0, 0.0] {
            distance = nil
            scroll.contentOffset.y = end - away
            let limit: Date = Date(timeIntervalSinceNow: 5)
            while distance == nil, limit.timeIntervalSinceNow > 0 { RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.02)) }
            XCTAssertEqual(try XCTUnwrap(distance, "the scroll view told nothing"), away, accuracy: 1)
        }
    }

    /// The composer took a line or the keyboard came: the end goes back above them while the chat follows, even when the
    /// tap on the field had moved it a little out of sight; an owner who left the end, or whose finger is on the
    /// transcript, stays where they are.
    func testAGrownComposerKeepsAFollowingChatAtItsEnd() {
        let atEnd: HeightFacts = HeightFacts(height: 4000, inset: 90, atEnd: true)
        let grown: HeightFacts = HeightFacts(height: 4000, inset: 112, atEnd: false)
        XCTAssertTrue(keepsEndOverGrownInset(before: atEnd, now: grown, pinned: true, ownerScrolls: false))
        XCTAssertFalse(keepsEndOverGrownInset(before: atEnd, now: grown, pinned: false, ownerScrolls: false), "the owner went up")
        XCTAssertFalse(keepsEndOverGrownInset(before: atEnd, now: grown, pinned: true, ownerScrolls: true), "the owner's finger")
        let away: HeightFacts = HeightFacts(height: 4000, inset: 90, atEnd: false)
        XCTAssertTrue(keepsEndOverGrownInset(before: away, now: grown, pinned: true, ownerScrolls: false), "the tap moved the end, the chat follows")
        XCTAssertFalse(keepsEndOverGrownInset(before: grown, now: atEnd, pinned: true, ownerScrolls: false), "a composer that shrank")
        let opening: HeightFacts = HeightFacts(height: 4000, inset: 0, atEnd: true)
        XCTAssertFalse(keepsEndOverGrownInset(before: opening, now: atEnd, pinned: true, ownerScrolls: false), "the composer's first layout is the opening's")
    }

    /// The composer's scroll put the end back: the lazy stack's re-measure after it arms nothing, even in a retry.
    func testTheComposersScrollLetsTheHoldGo() {
        var hold: EndHold = EndHold()
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
        XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertTrue(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false))
        hold.letGo()
        XCTAssertFalse(hold.armed)
        XCTAssertFalse(hold.reaching)
        XCTAssertFalse(hold.moved(endWasInSight: false, pinned: true, ownerScrolls: false), "the re-measure after the composer's scroll")
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false), "a late row at the end arms it again")
        XCTAssertEqual(hold.passes, 1)
    }

    func testTheBudgetEndsTheHoldSoALazyStackNeverLoopsWithoutEnd() {
        var hold: EndHold = EndHold()
        for _ in 0..<EndHold.budget {
            XCTAssertTrue(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
            XCTAssertTrue(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        }
        XCTAssertFalse(hold.due(pinned: true, ownerScrolls: false), "the budget is spent")
        XCTAssertFalse(hold.moved(endWasInSight: true, pinned: true, ownerScrolls: false))
        XCTAssertFalse(hold.take(pinned: true, ownerScrolls: false, atEnd: false))
        XCTAssertEqual(hold.passes, EndHold.budget)
        XCTAssertEqual(EndHold(), EndHold(), "a chat that opens starts with a new hold")
    }

    /// Item 4009: "Show steps" off in This chat while the owner reads a long chat keeps the topmost row in sight that
    /// the conversation still draws, in the blocks' order, whatever order the scroll said them in.
    func testTurningShowStepsOffKeepsTheTopmostRowInSightThatStays() {
        let drawn: [String] = ["u:1", "steps:t:1", "r:1", "u:2", "steps:t:2", "r:2"]
        let surviving: Set<String> = ["u:1", "r:1", "u:2", "r:2"]
        XCTAssertEqual(anchorWhenStepsGo(visible: ["steps:t:1", "r:1", "u:2"], drawn: drawn, surviving: surviving), "r:1")
        XCTAssertEqual(anchorWhenStepsGo(visible: ["u:2", "r:1"], drawn: drawn, surviving: surviving), "r:1", "the blocks' order, not the scroll's")
    }

    /// A screen of steps alone has no row of its own to keep: the next row the conversation draws, below them, or the
    /// last above them where the steps end the chat.
    func testAScreenOfStepsAloneKeepsTheNextRowThatStays() {
        let drawn: [String] = ["u:1", "steps:t:1", "r:1", "u:2", "steps:t:2"]
        let surviving: Set<String> = ["u:1", "r:1", "u:2"]
        XCTAssertEqual(anchorWhenStepsGo(visible: ["steps:t:1"], drawn: drawn, surviving: surviving), "r:1", "the next row below the steps")
        XCTAssertEqual(anchorWhenStepsGo(visible: ["steps:t:2"], drawn: drawn, surviving: surviving), "u:2", "steps at the end: the last row above them")
    }

    /// Item 4023: a chat with no step row drawn keeps its place as it stands; turning "Show steps" off there
    /// scrolls nothing, so no row is kept.
    func testNoStepRowDrawnKeepsNothing() {
        let drawn: [String] = ["u:1", "r:1", "u:2", "r:2"]
        XCTAssertNil(anchorWhenStepsGo(visible: ["r:1", "u:2"], drawn: drawn, surviving: Set(drawn)), "nothing drawn goes away")
        XCTAssertNil(anchorWhenStepsGo(visible: ["u:1"], drawn: drawn, surviving: Set(drawn + ["r:3"])), "a row since drawn takes nothing away")
    }

    func testNoRowInSightOrNoneStayingKeepsNothing() {
        let drawn: [String] = ["u:1", "steps:t:1", "r:1"]
        XCTAssertNil(anchorWhenStepsGo(visible: [], drawn: drawn, surviving: ["u:1", "r:1"]), "the scroll said nothing yet")
        XCTAssertNil(anchorWhenStepsGo(visible: ["steps:t:1"], drawn: drawn, surviving: []), "the conversation draws none of them")
        XCTAssertNil(anchorWhenStepsGo(visible: ["gone"], drawn: drawn, surviving: ["u:1", "r:1"]), "a row no longer drawn")
    }
}
