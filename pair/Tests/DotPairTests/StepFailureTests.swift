import Foundation
import Synchronization
import Testing
@testable import DotPair
import PairCore

/// A stand-in engine whose Tailscale does not serve Dot yet: every URL is answered here, never by a running Dot.
private final class TailnetReply: URLProtocol, @unchecked Sendable {
    static let refusal = Mutex("")
    static let served = Mutex(false)
    static let healthy = Mutex(true)
    static let waits = Mutex<[TimeInterval]>([])

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url else { return }
        let (code, answer): (Int, String) = switch url.path {
        case "/api/proof": (200, fixtureProofJSON(for: request, key: "step-key"))
        case "/api/health": Self.healthy.withLock { $0 } ? (200, #"{"ok":true}"#) : (500, "{}")
        case "/api/phone": (200, Self.phone(served: Self.served.withLock { $0 }))
        case "/api/phone/phones": (200, #"{"phones":[],"limit":8}"#)
        case "/api/desktop/permissions": (200, #"{"accessibility":true,"screen_recording":true,"panes":[]}"#)
        case "/api/phone/tailnet": (422, Self.refusal.withLock { $0 })
        default: (404, "{}")
        }
        if url.path == "/api/phone/tailnet" { Self.waits.withLock { $0.append(request.timeoutInterval) } }
        let response = HTTPURLResponse(url: url, statusCode: code, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(answer.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    private static func phone(served: Bool) -> String {
        #"{"addresses":[],"tailnet":{"installed":true,"running":true,"name":"mac.example.ts.net","#
            + #""served":\#(served),"reached":false,"written":\#(served),"problem":null},"keep_awake":false}"#
    }
}

@Test @MainActor func aStepThatFailedSaysWhyUntilTheNextPressOrStep() async throws {
    let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(at: home) }
    try "step-key".write(to: home.appendingPathComponent("api-token"), atomically: true, encoding: .utf8)
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [TailnetReply.self]
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    let model = PairModel(client: EngineClient(home: home, session: session), words: englishWords)
    await model.refresh()
    #expect(model.step == .setUpTailscale)
    #expect(model.problem == nil)

    let page = "https://login.tailscale.com/f/serve?node=abc"
    TailnetReply.refusal.withLock {
        $0 = #"{"message":"Tailscale did not answer in 30 s: visit \#(page)","context":{"timeout_s":30,"link":"\#(page)"}}"#
    }
    await model.act { try await $0.setUpTailscale() }?.value
    // The engine waits 30 seconds for Tailscale before it can name the page.
    #expect(TailnetReply.waits.withLock { $0.allSatisfy { $0 > 30 } && !$0.isEmpty })
    let lacksHTTPS = StepFailure(step: .setUpTailscale, message: englishWords.allowTailscaleWhy, page: URL(string: page))
    #expect(model.failure == lacksHTTPS)
    await model.refresh()
    #expect(model.failure == lacksHTTPS)

    TailnetReply.refusal.withLock { $0 = #"{"message":"Tailscale said no","context":{}}"# }
    await model.act { try await $0.setUpTailscale() }?.value
    #expect(model.failure == StepFailure(step: .setUpTailscale, message: "Tailscale said no", page: nil))

    // An engine that fails puts the window at another step: what Tailscale refused is not said under it.
    TailnetReply.healthy.withLock { $0 = false }
    await model.refresh()
    #expect(model.step == .engineFailing)
    #expect(model.failure == nil)
    TailnetReply.healthy.withLock { $0 = true }

    TailnetReply.served.withLock { $0 = true }
    await model.refresh()
    #expect(model.step == .restartEngine)
    #expect(model.failure == nil)
}

@Test(arguments: [
    (#"{"context":{"link":"https://login.tailscale.com/f/serve?node=abc"}}"#, true),
    (#"{"context":{"link":"http://login.tailscale.com/f/serve"}}"#, false),
    (#"{"context":{"link":"https://nottailscale.com/f/serve"}}"#, false),
    (#"{"context":{"link":"https://login.tailscale.com.example.com/"}}"#, false),
    (#"{"message":"no","context":{}}"#, false),
    ("not JSON", false),
])
func onlyTailscalesOwnPageIsOffered(body: String, offered: Bool) {
    #expect((tailscalePage(body: body) != nil) == offered)
}
