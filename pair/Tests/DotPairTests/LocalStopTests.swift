import Foundation
import Synchronization
import Testing
@testable import DotPair
import PairCore

/// Intercepts every URL so a test can never contact the running engine.
private final class StopReply: URLProtocol, @unchecked Sendable {
    static let calls = Mutex<[String]>([])
    static let fixtureKey = Mutex("fixture-ok")
    @MainActor static var whileSending: (@MainActor @Sendable () async -> Void)?
    static var requests: [String] { calls.withLock { $0 } }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url = request.url else { return }
        let key = request.value(forHTTPHeaderField: "Authorization") ?? ""
        if url.path == "/api/proof" {
            #expect(key.isEmpty)
            let body = Self.fixtureKey.withLock { fixtureProofJSON(for: request, key: $0) }
            send(url, code: 200, body: body)
            return
        }
        Self.calls.withLock { $0.append("\(request.httpMethod ?? "") \(url.absoluteString) \(key)") }
        if key == "Bearer fixture-offline" {
            client?.urlProtocol(self, didFailWithError: URLError(.notConnectedToInternet))
        } else if key == "Bearer fixture-ok" {
            // URLProtocol is not Sendable; the loading system keeps this instance alive until it finishes.
            nonisolated(unsafe) let loading = self
            Task { @MainActor in
                let beforeReceipt = Self.whileSending
                Self.whileSending = nil
                await beforeReceipt?()
                loading.finish(url, key: key)
            }
        } else {
            finish(url, key: key)
        }
    }

    private func finish(_ url: URL, key: String) {
        let code = key == "Bearer fixture-refused" ? 503 : 200
        let body: String = switch key {
        case "Bearer fixture-no": #"{"engaged":false}"#
        case "Bearer fixture-missing": #"{"cancelled_runs":[]}"#
        case "Bearer fixture-malformed": "{"
        default: #"{"engaged":true}"#
        }
        send(url, code: code, body: body)
    }

    private func send(_ url: URL, code: Int, body: String) {
        let response = HTTPURLResponse(url: url, statusCode: code, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}

@Test @MainActor func theOwnerCanStopOnceWithoutAPhoneAndSeeAnUnconfirmedStop() async throws {
    let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(at: home) }
    try "[server]\nport = 15473\n".write(to: home.appendingPathComponent("config.toml"), atomically: true, encoding: .utf8)
    let token = home.appendingPathComponent("api-token")
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [StopReply.self]
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    let model = PairModel(client: EngineClient(home: home, session: session), words: englishWords)
    StopReply.calls.withLock { $0.removeAll() }
    #expect(model.phone == nil)
    model.requestStop()
    #expect(model.stop == .confirming)
    model.cancelStop()
    await model.confirmStop()
    #expect(StopReply.requests.isEmpty)

    StopReply.whileSending = {
        #expect(model.stop == .sending)
        model.requestStop()
        model.cancelStop()
        await model.confirmStop()
        #expect(model.stop == .sending)
    }
    defer { StopReply.whileSending = nil }
    StopReply.fixtureKey.withLock { $0 = "fixture-ok" }
    try "fixture-ok".write(to: token, atomically: true, encoding: .utf8)
    model.requestStop()
    let askedAt = Date()
    await model.confirmStop()
    await model.confirmStop()
    // The receipt carries when Dot confirmed (item 3996), so it cannot read as the stop still standing.
    guard case .confirmed(let confirmedAt) = model.stop else {
        Issue.record("Expected a confirmed stop, got \(model.stop)")
        return
    }
    #expect(confirmedAt >= askedAt && confirmedAt <= Date())
    #expect(String(format: englishWords.stopConfirmed, "14:05") == "Dot confirmed the stop at 14:05.")
    #expect(StopReply.requests == ["POST http://127.0.0.1:15473/api/failsafe Bearer fixture-ok"])

    for value in ["fixture-refused", "fixture-no", "fixture-missing", "fixture-malformed", "fixture-offline"] {
        let before = StopReply.requests.count
        StopReply.fixtureKey.withLock { $0 = value }
        try value.write(to: token, atomically: true, encoding: .utf8)
        model.requestStop()
        await model.confirmStop()
        guard case .failed(let reason) = model.stop else {
            Issue.record("Expected an unconfirmed stop to display an error for \(value)")
            return
        }
        #expect(!reason.isEmpty)
        #expect(StopReply.requests.count == before + 1)
    }
    #expect(StopReply.requests.count == 6)
}

@Test func missingGrantCountTracksTheNextPane() {
    let both = GrantFacts(accessibility: false, screenRecording: false, panes: ["screen_recording", "accessibility"])
    #expect(both.missingCount == 2)
    #expect(firstMissingPane(both) == "screen_recording")
    let last = GrantFacts(accessibility: false, screenRecording: true, panes: ["accessibility"])
    #expect(last.missingCount == 1)
    #expect(firstMissingPane(last) == "accessibility")
}
