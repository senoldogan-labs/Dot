import DotEngine
import XCTest

@testable import DotNext

@MainActor
final class RunRequestTests: XCTestCase {
    private let current = BotRoute(bot: "dot", thread: "thr_current", find: nil)

    func testFailedPushForTheSameRunKeepsTheOpenChat() throws {
        let model = AppModel()
        model.open(url: try XCTUnwrap(URL(string: "dotnext://run/run_a")))
        let link = try XCTUnwrap(model.requestedRun)
        XCTAssertNil(link.selectionOnFailure(current))
        model.openNotification(route: "#/runs/run_a")
        let push = try XCTUnwrap(model.requestedRun)
        XCTAssertNotEqual(link, push, "a same-run tap must restart the resolver")
        model.finishRunRequest(link)
        XCTAssertEqual(model.requestedRun, push, "an older result cannot consume the later tap")
        XCTAssertEqual(push.selectionOnFailure(current), current)
        model.finishRunRequest(push)
        XCTAssertNil(model.requestedRun)
    }

    func testNotificationBeforeBindingSupersedesAParkedWebLink() throws {
        let model = AppModel()
        let web = try XCTUnwrap(URL(string: "https://mac.example/#/runs/run_a"))
        model.open(url: web)
        XCTAssertEqual(model.runNavigation, .awaitingHost(web))
        model.openNotification(route: "#/runs/run_a")
        let push = try XCTUnwrap(model.requestedRun)
        model.bind(push: PhonePush())
        model.resumeParkedLink()
        XCTAssertEqual(model.runNavigation, .requested(push))
        XCTAssertEqual(push.selectionOnFailure(current), current)
    }

    /// Item 3930: a notice about no chat opens the page the Mac names, and a later tap on a run wins over it.
    func testANoticeAboutNoChatOpensThePageTheMacNames() throws {
        let model = AppModel()
        model.openNotification(route: "#/settings/schedules")
        let asked = try XCTUnwrap(model.requestedPlace)
        XCTAssertEqual(asked.place, .settings([.schedules]))
        XCTAssertNil(model.requestedRun)
        model.openNotification(route: "#/runs/run_a")
        XCTAssertNil(model.requestedPlace)
        model.finishPlaceRequest(asked)
        XCTAssertNotNil(model.requestedRun, "an older page cannot consume the later tap")
        XCTAssertEqual(PlaceRequest.place(inRoute: "#/"), .chats)
        XCTAssertEqual(PlaceRequest.place(inRoute: "#/activity"), .settings([.activity]))
        XCTAssertEqual(PlaceRequest.place(inRoute: "#/memory"), .settings([.access, .memory]))
        XCTAssertEqual(PlaceRequest.place(inRoute: "#/settings/plugins"), .settings([.access, .plugins]))
        XCTAssertNil(PlaceRequest.place(inRoute: "#/no-such-page"))
    }

    func testOnlyValidNewIntentsSupersedeAndRepeatedPushesAreDistinct() throws {
        let model = AppModel()
        model.openNotification(route: "#/runs/run_a")
        let first = try XCTUnwrap(model.requestedRun)
        model.openNotification(route: "#/no-such-page")
        XCTAssertEqual(model.requestedRun, first)
        model.openNotification(route: "#/runs/run_a")
        XCTAssertNotEqual(model.requestedRun, first)
        let web = try XCTUnwrap(URL(string: "https://mac.example/#/runs/run_a"))
        model.open(url: web)
        model.bind(push: PhonePush())
        XCTAssertEqual(model.runNavigation, .awaitingHost(web), "an older notification must not replay over a later link")
    }

    /// Item 3743: the bot a run names may be deleted by the time its notification is tapped.
    func testARunsChatOpensUnderWhoHasItNow() {
        let model = AppModel()
        let dot = AgentSummary(record: AppModel.fallbackDot, home: nil, load: nil)
        XCTAssertEqual(model.route(forRunOf: "ag_gone", in: "thr_a").cachedRestoreThread, "thr_a", "the bots are not read yet")
        model.keepAgentsRead(.loaded([dot]))
        model.keepTeamsRead(.loaded([]))
        XCTAssertEqual(model.route(forRunOf: "ag_gone", in: "thr_a"), BotRoute(bot: "dot", thread: "thr_a", find: nil))
        XCTAssertEqual(model.route(forRunOf: nil, in: "thr_a"), BotRoute(bot: "dot", thread: "thr_a", find: nil))
    }

    /// Item 4038: two taps on one chat are two routes, so the second makes its screen again, which opens at its end.
    func testTwoArrivalsOfOneChatAreDifferentRoutes() {
        let first = current.arriving(UUID())
        let second = current.arriving(UUID())
        XCTAssertNotEqual(first, second)
        XCTAssertNotEqual(first, current, "a chat opened inside the app, then tapped on a notification")
        XCTAssertEqual(first, current.arriving(first.arrival), "one tap is one route however often it is drawn")
        XCTAssertEqual(first.thread, "thr_current")
    }

    /// Item 4038: the screen made again for the same chat leaves it open, whichever of the two comes first.
    func testAChatLeavesTheScreenOnlyWhenItsLastScreenClosedIt() {
        let one = ChatScreens().opening("thr_a")
        XCTAssertTrue(one.holds("thr_a"))
        XCTAssertFalse(one.holds("thr_b"))
        XCTAssertTrue(one.opening("thr_a").closing("thr_a").holds("thr_a"), "the new screen appeared first")
        XCTAssertFalse(one.closing("thr_a").holds("thr_a"))
        XCTAssertTrue(one.closing("thr_a").opening("thr_a").holds("thr_a"), "the old screen left first")
        XCTAssertFalse(one.closing("thr_a").closing("thr_a").holds("thr_a"), "a close of no screen is not counted")
        XCTAssertTrue(one.closing("thr_a").closing("thr_a").opening("thr_a").holds("thr_a"))
    }

    func testALateAnswerDoesNotTakeTheOwnerAwayFromWhereTheyWent() {
        let other = BotRoute(bot: "dot", thread: "thr_other", find: nil)
        let before = HomePlace(tab: .chats, chat: current, sheet: false)
        XCTAssertFalse(before.ownerMoved(from: before))
        XCTAssertFalse(HomePlace(tab: .chats, chat: nil, sheet: false).ownerMoved(from: before), "back on the list, waiting")
        XCTAssertTrue(HomePlace(tab: .chats, chat: other, sheet: false).ownerMoved(from: before))
        XCTAssertTrue(HomePlace(tab: .settings, chat: nil, sheet: false).ownerMoved(from: HomePlace(tab: .chats, chat: nil, sheet: false)))
        let writing = HomePlace(tab: .chats, chat: current, sheet: true)
        XCTAssertTrue(writing.ownerMoved(from: before), "a sheet opened since would lose what is written in it")
        XCTAssertFalse(writing.ownerMoved(from: writing), "one that stood at the tap makes way")
    }
}
