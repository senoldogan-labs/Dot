import Foundation
import Synchronization
import Testing
@testable import DotPair
import PairCore

/// A stand-in engine that counts what the window asks: every URL is answered here, never by a running Dot.
private final class CountedReply: URLProtocol, @unchecked Sendable {
    static let asked = Mutex<[String: Int]>([:])
    /// Whether a phone reaches this Mac and macOS has granted everything.
    static let stands = Mutex(false)
    /// The question the engine answers with an error.
    static let failing = Mutex("")

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url else { return }
        Self.asked.withLock { $0[url.path, default: 0] += 1 }
        let stands: Bool = Self.stands.withLock { $0 }
        let addresses: String = stands ? #""https://mac.example.ts.net/""# : ""
        let missing: String = stands ? "" : #""accessibility""#
        let answer: String = switch url.path {
        case "/api/proof": fixtureProofJSON(for: request, key: "way-key")
        case "/api/health": #"{"ok":true}"#
        case "/api/phone":
            #"{"addresses":[\#(addresses)],"tailnet":{"installed":true,"running":true,"name":"mac.example.ts.net","#
                + #""served":true,"reached":true,"written":true,"problem":null},"keep_awake":false}"#
        case "/api/phone/phones": #"{"phones":[],"limit":8}"#
        default: #"{"accessibility":\#(stands),"screen_recording":true,"panes":[\#(missing)]}"#
        }
        let status: Int = Self.failing.withLock { $0 == url.path } ? 500 : 200
        let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(answer.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

/// Item 4449: for the phone's way to the Mac and macOS's grants the engine starts three programs, 3,176 an hour while
/// the window was open. Once the two stand only a look at everything asks for them; the phones are read at every look.
@Test @MainActor func whatStandsIsNotAskedForAtEachLook() async throws {
    let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(at: home) }
    try "way-key".write(to: home.appendingPathComponent("api-token"), atomically: true, encoding: .utf8)
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [CountedReply.self]
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    let model = PairModel(client: EngineClient(home: home, session: session), words: englishWords)
    func asked(_ path: String) -> Int { CountedReply.asked.withLock { $0[path, default: 0] } }

    let seldom: [String] = ["/api/phone", "/api/desktop/permissions"]

    for _ in 0..<3 { await model.refresh(all: false) }
    #expect(model.step == .restartEngine)
    #expect(seldom.map(asked) == [3, 3], "what the owner is at moves on as soon as it is done")

    CountedReply.stands.withLock { $0 = true }
    for _ in 0..<4 { await model.refresh(all: false) }
    #expect(model.step == .ready(host: "https://mac.example.ts.net"))
    #expect(seldom.map(asked) == [4, 4])
    #expect(asked("/api/phone/phones") == 7)

    // A read that failed is tried again at each look, and what went wrong stays until it succeeds.
    for path in seldom {
        CountedReply.failing.withLock { $0 = path }
        await model.refresh()
        for _ in 0..<2 { await model.refresh(all: false) }
        #expect(model.problem != nil, "\(path)")
        CountedReply.failing.withLock { $0 = "" }
        await model.refresh(all: false)
        #expect(model.problem == nil, "\(path)")
    }

    CountedReply.stands.withLock { $0 = false }
    await model.refresh()
    #expect(model.step == .restartEngine && model.grants?.missingCount == 1, "a look at everything sees what is gone")
}
