import DotEngine
import XCTest

@testable import DotNext

@MainActor
final class PluginGalleryStoreTests: XCTestCase {
    func testOnlyASuccessfulRefreshClearsTheLastWriteError() async throws {
        let model = AppModel()
        model.showSettingsFixture(.plugins)
        let store = PluginGalleryStore()
        await store.load(model)
        let report = try XCTUnwrap(store.state.value?.plugins.first { $0.id == "reports" })
        // The fixture serves the gallery but has no revert route.
        await store.revert(report, model)
        let failure = try XCTUnwrap(store.problem)
        XCTAssertEqual(failure, .daemonTooOld)
        await store.load(AppModel())
        XCTAssertNil(store.state.value)
        XCTAssertEqual(store.problem, failure)
        await store.load(model)
        XCTAssertTrue(store.state.value?.plugins.contains { $0.id == report.id } == true)
        XCTAssertNil(store.problem)
    }

    func testReadAlreadyInFlightKeepsEvenARepeatedWriteError() async throws {
        let model = AppModel()
        model.showSettingsFixture(.plugins)
        let offline = AppModel()
        let store = PluginGalleryStore()
        await store.load(model)
        let report = try XCTUnwrap(store.state.value?.plugins.first { $0.id == "reports" })
        await store.revert(report, offline)
        await store.load(offline)
        XCTAssertNil(store.state.value)
        XCTAssertEqual(store.problem, .unreachable)

        let started = expectation(description: "Gallery refresh reached the fixture")
        let release = DispatchSemaphore(value: 0)
        FixtureDaemonProtocol.beforeNextGalleryReply.withLock { callback in
            callback = {
                started.fulfill()
                if release.wait(timeout: .now() + 10) == .timedOut { XCTFail("The test did not release its gallery read") }
            }
        }
        defer { FixtureDaemonProtocol.beforeNextGalleryReply.withLock { $0 = nil } }
        let refresh = Task { await store.load(model) }
        await fulfillment(of: [started], timeout: 5)
        await store.revert(report, offline)
        release.signal()
        await refresh.value

        XCTAssertTrue(store.state.value?.plugins.contains { $0.id == report.id } == true)
        XCTAssertEqual(store.problem, .unreachable, "A new write failed while the older read was in flight")
        await store.load(model)
        XCTAssertNil(store.problem)
    }

}
