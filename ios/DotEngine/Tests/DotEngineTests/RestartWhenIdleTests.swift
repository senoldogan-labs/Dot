import XCTest

@testable import DotEngine

final class RestartWhenIdleTests: XCTestCase {
    func testReadsAndRequestsADeferredRestartWithoutChangingAnExistingRequest() async throws {
        let daemon = FakeDaemon(version: "0.2.0")
        let api = daemon.api()
        let before = try await api.restartWhenIdleState()
        XCTAssertFalse(before.waiting)
        XCTAssertEqual(before.message, "no restart waits for the runs to end")
        let request = try await api.requestRestartWhenIdle()
        XCTAssertTrue(request.waiting)
        XCTAssertFalse(request.already)
        let already = try await api.requestRestartWhenIdle()
        XCTAssertTrue(already.waiting)
        XCTAssertTrue(already.already)
        let after = try await api.restartWhenIdleState()
        XCTAssertTrue(after.waiting)
        XCTAssertFalse(after.already, "a read does not report a duplicate write")
    }

    func testRestartsRefusedByTheMacAndTheMissingReadOnOlderDotRemainErrors() async throws {
        let daemon = FakeDaemon(version: "0.2.0")
        let api = daemon.api()
        let path = "/api/system/restart/when-idle"
        for message in ["the service is not installed: launchd has no job dev.dotagent.dot",
                        "Dot was not started the way that lets it start itself again",
                        "Dot could not tell whether it starts again by itself, so it was not stopped"] {
            daemon.failNext("POST", path: path, status: 422, body: #"{"message":"\#(message)","context":{}}"#)
            do throws(DaemonRequestError) {
                _ = try await api.requestRestartWhenIdle()
                XCTFail("A refusal must not decode as a waiting restart")
            } catch {
                XCTAssertEqual(error.statusCode, 422)
                XCTAssertEqual(error.detail, message)
            }
        }
        daemon.failNext("GET", path: path, status: 404, body: #"{"message":"Not Found","context":{}}"#)
        do throws(DaemonRequestError) {
            _ = try await api.restartWhenIdleState()
            XCTFail("A missing route must not be read as no restart waiting")
        } catch {
            XCTAssertEqual(settingsFailure(error), .daemonTooOld)
        }
        XCTAssertEqual(daemon.requests.filter { $0.method == "POST" }.map(\.path), Array(repeating: path, count: 3))
    }
}
