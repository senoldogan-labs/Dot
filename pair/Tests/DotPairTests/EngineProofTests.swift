import CryptoKit
import Foundation
import Synchronization
import Testing
@testable import DotPair

/// Offline issuer for a disposable installation only; separate from the client's verification.
func fixtureProofJSON(for request: URLRequest, key: String) -> String {
    let items = request.url.flatMap { URLComponents(url: $0, resolvingAgainstBaseURL: false)?.queryItems }
    let nonce = items?.first { $0.name == "nonce" }?.value ?? ""
    let answer = HMAC<SHA256>.authenticationCode(for: Data("dot daemon proof\n\(nonce)".utf8),
                                                  using: SymmetricKey(data: Data(key.utf8)))
    return #"{"proof":"\#(answer.map { String(format: "%02x", $0) }.joined())"}"#
}

private final class PairProofReply: URLProtocol, @unchecked Sendable {
    enum Reply: Sendable { case valid, wrong, malformed, missing, redirect, oversized }
    struct Seen: Sendable {
        let path: String
        let carriesKey: Bool
        let nonce: String?
    }
    static let mode = Mutex(Reply.wrong)
    static let calls = Mutex<[Seen]>([])

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        guard let url = request.url else { return }
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems
        let nonce = query?.first { $0.name == "nonce" }?.value
        Self.calls.withLock { $0.append(Seen(path: url.path, carriesKey: request.value(forHTTPHeaderField: "Authorization") != nil, nonce: nonce)) }
        let (code, body): (Int, String)
        switch url.path {
        case "/api/health": (code, body) = (200, #"{"ok":true}"#)
        case "/api/proof":
            switch Self.mode.withLock({ $0 }) {
            case .valid: (code, body) = (200, fixtureProofJSON(for: request, key: "dummy-pair-key"))
            case .wrong: (code, body) = (200, fixtureProofJSON(for: request, key: "different-dummy-key"))
            case .malformed: (code, body) = (200, "{}")
            case .missing: (code, body) = (422, "{}")
            case .redirect: (code, body) = (307, "{}")
            case .oversized: (code, body) = (200, String(repeating: " ", count: 1024) + fixtureProofJSON(for: request, key: "dummy-pair-key"))
            }
        case "/api/failsafe": (code, body) = (200, #"{"engaged":true}"#)
        default: (code, body) = (404, "{}")
        }
        let response = HTTPURLResponse(url: url, statusCode: code, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

@Test func thePairWindowDoesNotTrustHealthOrAnEarlierProof() async throws {
    let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(at: home) }
    try "dummy-pair-key".write(to: home.appendingPathComponent("api-token"), atomically: true, encoding: .utf8)
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [PairProofReply.self]
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    let engine = EngineClient(home: home, session: session)
    PairProofReply.calls.withLock { $0.removeAll() }
    PairProofReply.mode.withLock { $0 = .wrong }
    guard case .failing = await engine.health() else {
        Issue.record("A healthy-looking reply without a matching proof is not a ready Dot")
        return
    }
    for rejection: PairProofReply.Reply in [.wrong, .malformed, .missing, .redirect, .oversized] {
        PairProofReply.mode.withLock { $0 = rejection }
        do {
            _ = try await engine.codeIsHeld()
            Issue.record("An unproved address must throw, even when the proof endpoint itself returns 422")
        } catch {}
    }
    #expect(PairProofReply.calls.withLock { $0.filter(\.carriesKey).isEmpty })

    PairProofReply.mode.withLock { $0 = .valid }
    let ready = await engine.health()
    #expect(ready == .up)
    let stopped = try await engine.stopAll()
    #expect(stopped)
    PairProofReply.mode.withLock { $0 = .wrong }
    do {
        _ = try await engine.stopAll()
        Issue.record("After a restart the previous proof must not authorize another Stop")
    } catch {}
    let calls = PairProofReply.calls.withLock { $0 }
    #expect(calls.filter(\.carriesKey).map(\.path) == ["/api/failsafe"])
    #expect(calls.suffix(3).map(\.path) == ["/api/proof", "/api/failsafe", "/api/proof"])
    let nonces = calls.compactMap(\.nonce)
    #expect(nonces.count == 9)
    #expect(Set(nonces).count == nonces.count)
    #expect(nonces.allSatisfy { $0.count == 64 && $0.allSatisfy(\.isHexDigit) })
}

@Test func installationProofUsesTheDaemonContract() {
    // Same independent fixed example as tests/unit/test_server_guard.py and the desktop shell.
    let nonce = String(repeating: "0123456789abcdef", count: 4)
    let tag = "4aea8baff569980b8b9dceb16e4d02f89d6563a252c47dcf94912b82ae440020"
    #expect(acceptsInstallationProof(tag, token: "MARKER-0123456789abcdef", nonce: nonce))
    #expect(!acceptsInstallationProof(tag, token: "", nonce: nonce))
}

@Test func thePairClientRejectsTheRedirectRatherThanForwardingTheRequest() async throws {
    let source = URL(string: "http://127.0.0.1:8765/api/proof")!
    let target = URL(string: "http://127.0.0.1:9999/elsewhere")!
    let response = try #require(HTTPURLResponse(url: source, statusCode: 307, httpVersion: nil,
                                                headerFields: ["Location": target.absoluteString]))
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    // Never resume the task: exercise the exact delegate callback without opening a connection.
    let task = session.dataTask(with: source)
    let next: URLRequest? = await withCheckedContinuation { continuation in
        PairNoRedirect().urlSession(session, task: task, willPerformHTTPRedirection: response,
                                    newRequest: URLRequest(url: target)) { decision in
            continuation.resume(returning: decision)
        }
    }
    #expect(next == nil)
}
