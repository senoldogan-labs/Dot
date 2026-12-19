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

    func testOnlyValidNewIntentsSupersedeAndRepeatedPushesAreDistinct() throws {
        let model = AppModel()
        model.openNotification(route: "#/runs/run_a")
        let first = try XCTUnwrap(model.requestedRun)
        model.openNotification(route: "#/settings")
        XCTAssertEqual(model.requestedRun, first)
        model.openNotification(route: "#/runs/run_a")
        XCTAssertNotEqual(model.requestedRun, first)
        let web = try XCTUnwrap(URL(string: "https://mac.example/#/runs/run_a"))
        model.open(url: web)
        model.bind(push: PhonePush())
        XCTAssertEqual(model.runNavigation, .awaitingHost(web), "an older notification must not replay over a later link")
    }
}
