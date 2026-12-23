import Foundation
import Synchronization
import Testing
@testable import DotPair
import PairCore

private let linear = #"""
{"name":"linear","origin":"connected","address":"https://linear.example.com/mcp","service":null,"state":"ready",
"tools":["search"],"error":null,"link":null,"signs_in":false}
"""#

private let listing = #"{"servers":[\#(linear)],"services":[]}"#

/// A stand-in engine for the apps' calls: it refuses a service's key in words that repeat it, and answers a server of
/// the owner's own with a sign-in to wait for.
private final class AppsReply: URLProtocol, @unchecked Sendable {
    struct Sent: Sendable {
        let line: String
        let body: String
    }
    static let calls = Mutex<[Sent]>([])
    static let link = Mutex("https://auth.example.com/yes")

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url else { return }
        let (code, answer): (Int, String)
        if url.path == "/api/proof" {
            (code, answer) = (200, fixtureProofJSON(for: request, key: "setup-key"))
        } else {
            let body = request.httpBodyStream.map(readAll) ?? ""
            Self.calls.withLock { $0.append(Sent(line: "\(request.httpMethod ?? "") \(url.path)", body: body)) }
            if request.httpMethod == "POST", body.contains(#""service""#) {
                (code, answer) = (422, #"{"message":"the key sk-SECRET-1 is not taken","context":{"echo":"ECHOED"}}"#)
            } else if request.httpMethod == "POST" {
                (code, answer) = (
                    200,
                    #"{"name":"own","origin":"connected","address":"https://own.example.com","service":null,"#
                        + #""state":"signing_in","tools":[],"error":null,"link":"\#(Self.link.withLock { $0 })","#
                        + #""signs_in":true}"#
                )
            } else {
                (code, answer) = (200, listing)
            }
        }
        answerWith(self, code, answer)
    }
}

func readAll(_ stream: InputStream) -> String {
    stream.open()
    defer { stream.close() }
    var data = Data()
    var buffer = [UInt8](repeating: 0, count: 1024)
    while stream.hasBytesAvailable {
        let count = stream.read(&buffer, maxLength: buffer.count)
        if count <= 0 { break }
        data.append(buffer, count: count)
    }
    return String(decoding: data, as: UTF8.self)
}

func answerWith(_ reply: URLProtocol, _ code: Int, _ body: String) {
    guard let url = reply.request.url else { return }
    let response = HTTPURLResponse(url: url, statusCode: code, httpVersion: nil, headerFields: nil)!
    reply.client?.urlProtocol(reply, didReceive: response, cacheStoragePolicy: .notAllowed)
    reply.client?.urlProtocol(reply, didLoad: Data(body.utf8))
    reply.client?.urlProtocolDidFinishLoading(reply)
}

@MainActor private func model(
    _ replies: URLProtocol.Type, open: @escaping @MainActor (URL) -> Void
) throws -> (SetupModel, URL, URLSession) {
    let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
    try "setup-key".write(to: home.appendingPathComponent("api-token"), atomically: true, encoding: .utf8)
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [replies]
    let session = URLSession(configuration: config)
    let setup = SetupModel(client: EngineClient(home: home, session: session), words: englishWords, open: open)
    return (setup, home, session)
}

@Test @MainActor func appsSendAKeyOnceAndNeverRepeatIt() async throws {
    var opened: [String] = []
    let (setup, home, session) = try model(AppsReply.self) { opened.append($0.absoluteString) }
    defer {
        session.invalidateAndCancel()
        try? FileManager.default.removeItem(at: home)
    }

    await setup.addService("github", secrets: ["TOKEN": "sk-SECRET-1"])
    let sent = AppsReply.calls.withLock { $0 }
    #expect(sent.map(\.line) == ["POST /api/mcp/servers"])
    let body = try JSONSerialization.jsonObject(with: Data(sent[0].body.utf8)) as? NSDictionary
    #expect(
        body == [
            "service": "github", "secrets": ["TOKEN": "sk-SECRET-1"], "origin": "http://127.0.0.1:8765",
        ] as NSDictionary
    )
    #expect(setup.problem == "the key ••• is not taken")

    AppsReply.calls.withLock { $0 = [] }
    setup.show(.addApp)
    await setup.addServer(
        name: "own", address: "https://own.example.com", client: OwnClient(id: "id-1", secret: nil, scopes: ["read"])
    )
    let own = AppsReply.calls.withLock { $0 }
    #expect(own.map(\.line) == ["POST /api/mcp/servers", "GET /api/mcp/servers"])
    // The engine asks for `client_secret` by name.
    #expect(own[0].body.contains(#""client_secret":null"#))
    #expect(opened == ["https://auth.example.com/yes"])
    #expect(setup.place == .app("own"))
    #expect(setup.problem == nil)

    // A sign-in page that is not https, and not on this Mac, is not opened. The app is added all the same: its own view
    // says so, and the form, which would add it again, is gone.
    AppsReply.link.withLock { $0 = "http://auth.example.com/yes" }
    AppsReply.calls.withLock { $0 = [] }
    setup.show(.addApp)
    await setup.addServer(name: "own", address: "https://own.example.com", client: nil)
    #expect(opened.count == 1)
    #expect(setup.problem != nil)
    #expect(setup.place == .app("own"))
    #expect(AppsReply.calls.withLock { $0.map(\.line) } == ["POST /api/mcp/servers", "GET /api/mcp/servers"])
}

/// A stand-in engine whose answers about the apps end only when the test lets them; a removal only when `holdsRemoval`.
private final class LateApps: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) private static var held: [LateApps] = []
    private static let lock = NSLock()
    static let holdsRemoval = Mutex(false)

    static func hold(_ reply: LateApps) { lock.withLock { held.append(reply) } }

    /// The next answer that waits.
    static func next() async throws -> LateApps {
        while true {
            if let reply: LateApps = lock.withLock({ held.popLast() }) { return reply }
            try await Task.sleep(for: .milliseconds(5))
        }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        if request.url?.path == "/api/proof" {
            answerWith(self, 200, fixtureProofJSON(for: request, key: "setup-key"))
        } else if request.httpMethod == "DELETE", !Self.holdsRemoval.withLock({ $0 }) {
            answerWith(self, 200, #"{"servers":[],"services":[]}"#)
        } else {
            Self.hold(self)
        }
    }
}

/// One at a time: they share the stand-in's waiting answers.
@Suite(.serialized) @MainActor struct LateAppsTests {
    @Test func appsReadThatEndsAfterARemoveBringsNothingBack() async throws {
        let (setup, home, session) = try model(LateApps.self) { _ in }
        defer {
            session.invalidateAndCancel()
            try? FileManager.default.removeItem(at: home)
        }
        setup.show(.app("linear"))

        let read = Task { await setup.follow(.app("linear")) }
        let late = try await LateApps.next()
        await setup.removeApp("linear")
        #expect(setup.apps?.servers.isEmpty == true)
        #expect(setup.place == .apps)
        answerWith(late, 200, listing)
        await read.value

        #expect(setup.apps?.servers.isEmpty == true)
    }

    /// The engine may start a server for a minute; the owner looks at another view meanwhile.
    @Test(arguments: [false, true]) func anAppAddedAfterItsViewWasLeftMovesNobody(leaves: Bool) async throws {
        let (setup, home, session) = try model(LateApps.self) { _ in }
        defer {
            session.invalidateAndCancel()
            try? FileManager.default.removeItem(at: home)
        }
        setup.show(.addApp)
        let press = Task { await setup.addServer(name: "linear", address: "https://linear.example.com/mcp", client: nil) }
        let added = try await LateApps.next()
        if leaves { setup.show(.passwords) }
        answerWith(added, 200, linear)
        answerWith(try await LateApps.next(), 200, listing)
        await press.value

        #expect(setup.place == (leaves ? .passwords : .app("linear")))
        #expect(setup.problem == nil)
    }

    /// A removal that failed is said on the app's view and on the list it still stands in, and moves nobody.
    @Test(arguments: [SetupPlace.app("linear"), .apps, .passwords])
    func aRemovalThatFailedIsSaidWhereTheAppStands(then place: SetupPlace) async throws {
        LateApps.holdsRemoval.withLock { $0 = true }
        defer { LateApps.holdsRemoval.withLock { $0 = false } }
        let (setup, home, session) = try model(LateApps.self) { _ in }
        defer {
            session.invalidateAndCancel()
            try? FileManager.default.removeItem(at: home)
        }
        setup.show(.app("linear"))
        let press = Task { await setup.removeApp("linear") }
        let late = try await LateApps.next()
        if place != .app("linear") { setup.show(place) }
        answerWith(late, 500, #"{"message":"linear could not be removed"}"#)
        await press.value

        #expect(setup.place == place)
        #expect(setup.problem == (place == .passwords ? nil : "linear could not be removed"))
    }
}
