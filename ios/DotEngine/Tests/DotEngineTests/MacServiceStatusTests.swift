import Testing

@testable import DotEngine

@Test func serviceStatusReadsTheMacAndDoesNotGuessWhenLaunchdCannotAnswer() async throws {
    let daemon = FakeDaemon(version: "1")
    let api = daemon.api()
    let path = "/api/system/service"
    daemon.failNext("GET", path: path, status: 200, body: #"""
        {"state":"running","installed":true,"running_as_service":true,"job_label":"dot","job_loaded":true,
         "last_exit":"0","watchdog_label":"watch","watchdog_loaded":true,"watchdog_state":"waiting",
         "restart_waiting":true,"restart_state":"running","reason":null}
        """#)
    let reading = try await api.macServiceStatus()
    let known = try #require(reading)
    #expect(known.ownership == .managed && known.jobLoaded == true && known.lastExit == "0")
    #expect(known.watchdogState == "waiting" && known.restartWaiting == true && known.restartState == "running")
    daemon.failNext("GET", path: path, status: 200, body: #"""
        {"state":"unknown","installed":null,"running_as_service":false,"job_label":"dot","job_loaded":null,
         "watchdog_label":"watch","reason":"launchd unavailable"}
        """#)
    let unreadable = try await api.macServiceStatus()
    let unknown = try #require(unreadable)
    #expect(unknown.ownership == .unknown && unknown.reason == "launchd unavailable")
    #expect(unknown.watchdogLoaded == nil && unknown.restartWaiting == nil)
    for (installed, ownership) in [(false, ServiceStatusView.Ownership.notInstalled), (true, .unmanaged)] {
        daemon.failNext("GET", path: path, status: 200, body: #"""
            {"state":"not loaded","installed":\#(installed),"running_as_service":false,
             "job_label":"dot","job_loaded":false,"watchdog_label":"watch","watchdog_loaded":false,"restart_waiting":false}
            """#)
        let outside = try await api.macServiceStatus()
        #expect(outside?.ownership == ownership)
    }
}

@Test func onlyTheRemovedServiceRouteIsHidden() async throws {
    let daemon = FakeDaemon(version: "1")
    let api = daemon.api()
    let path = "/api/system/service"
    daemon.failNext("GET", path: path, status: 404, body: #"{"detail":"Not Found"}"#)
    let missing = try await api.macServiceStatus()
    #expect(missing == nil)
    for (status, body) in [(404, #"{"message":"missing service record"}"#), (503, "not available")] {
        daemon.failNext("GET", path: path, status: status, body: body)
        await #expect(throws: DaemonRequestError.status(path: path, code: status, body: body)) {
            _ = try await api.macServiceStatus()
        }
    }
}
