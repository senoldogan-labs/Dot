import XCTest

@testable import DotEngine

final class FullDoctorTests: XCTestCase {
    func testReadsTheLastResultAndNeverRepeatsAnUnconfirmedPost() async throws {
        let daemon = FakeDaemon(version: "1")
        let api = daemon.api()
        let path = "/api/doctor/full"
        let first = try await api.lastFullCheck()
        XCTAssertEqual(first.state, .never)
        XCTAssertNil(first.ranAt)
        guard case .answered(let done) = try await api.runFullCheck() else { return XCTFail("missing reply") }
        XCTAssertEqual(done.state, .done)
        XCTAssertEqual(done.checks.first?.detail, "A fresh browser started.")
        XCTAssertEqual(done.startedAt, 20)
        XCTAssertEqual(done.ranAt, 22)
        daemon.failNext("POST", path: path, status: 409, body: #"{"detail":"already running"}"#)
        guard case .readBack(.alreadyRunning, .success(let last)) = try await api.runFullCheck() else { return XCTFail("missing conflict") }
        XCTAssertEqual(last.ranAt, done.ranAt)
        daemon.loseNextAnswers(1)
        guard case .readBack(.unconfirmed, .success(let prior)) = try await api.runFullCheck() else { return XCTFail("missing readback") }
        XCTAssertEqual(prior.ranAt, done.ranAt)
        XCTAssertEqual(daemon.requests.filter { $0.path == path }.map(\.method), ["GET", "POST", "POST", "GET", "POST", "GET"])
    }

    func testRunningAndTimedOutCanBothCarryOlderRows() async throws {
        let daemon = FakeDaemon(version: "1")
        let api = daemon.api()
        for state in [FullDoctorReport.State.running, .timedOut] {
            daemon.failNext("GET", path: "/api/doctor/full", status: 200,
                            body: #"{"state":"\#(state.rawValue)","ran_at":22,"started_at":28,"checks":[{"name":"Browser","ok":true,"required":true,"detail":"Earlier run"}],"problem":null}"#)
            let report = try await api.lastFullCheck()
            XCTAssertEqual(report.state, state)
            XCTAssertEqual(report.ranAt, 22)
            XCTAssertEqual(report.startedAt, 28)
            XCTAssertEqual(report.checks.first?.detail, "Earlier run")
        }
    }
}
