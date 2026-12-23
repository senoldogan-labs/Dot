import Foundation
import Synchronization
import Testing
@testable import DotPair
import PairCore

/// A stand-in engine for the setup calls: every URL is answered here, never by a running Dot.
private final class SetupReply: URLProtocol, @unchecked Sendable {
    struct Sent: Sendable {
        let line: String
        let body: String
    }
    static let calls = Mutex<[Sent]>([])
    static let link = Mutex("https://accounts.example.com/yes")
    static let signedInAt = Mutex(1)

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url else { return }
        let (code, answer): (Int, String)
        if url.path == "/api/proof" {
            (code, answer) = (200, fixtureProofJSON(for: request, key: "setup-key"))
        } else {
            let sent = Sent(line: "\(request.httpMethod ?? "") \(url.path)", body: Self.read(request.httpBodyStream))
            Self.calls.withLock { $0.append(sent) }
            if url.path == "/api/accounts" {
                let account = #"{"address":"reads@example.com","drafts":false,"connected_at":\#(Self.signedInAt.withLock { $0 })}"#
                (code, answer) = (
                    200, #"[{"id":"google","name":"Google","configured":true,"client_names":[],"accounts":[\#(account)]}]"#
                )
            } else if url.path == "/api/vault/token" {
                (code, answer) = (422, #"{"message":"that is not a key","context":{"echo":"ECHOED"}}"#)
            } else {
                (code, answer) = (200, #"{"link":"\#(Self.link.withLock { $0 })"}"#)
            }
        }
        let response = HTTPURLResponse(url: url, statusCode: code, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(answer.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    private static func read(_ stream: InputStream?) -> String {
        guard let stream else { return "" }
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
}

@Test @MainActor func setupSendsASecretOnceAndKeepsDraftsOnASignInAgain() async throws {
    let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(at: home) }
    try "setup-key".write(to: home.appendingPathComponent("api-token"), atomically: true, encoding: .utf8)
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [SetupReply.self]
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    var opened: [String] = []
    let setup = SetupModel(
        client: EngineClient(home: home, session: session), words: englishWords,
        open: { opened.append($0.absoluteString) }
    )
    let reads = MailAccount(address: "reads@example.com", drafts: false, connectedAt: 1)
    let writes = MailAccount(address: "writes@example.com", drafts: true, connectedAt: 1)
    let google = MailProvider(id: "google", name: "Google", configured: true, clientNames: [], accounts: [reads, writes])

    await setup.signInAgain(google, writes)
    await setup.signInAgain(google, reads)
    #expect(SetupReply.calls.withLock { $0.map(\.line) } == [
        "POST /api/accounts/google/writes@example.com/drafts",
        "POST /api/accounts/google/start",
    ])
    #expect(opened == ["https://accounts.example.com/yes", "https://accounts.example.com/yes"])
    #expect(setup.waitingFor == "Google")

    // A sign-in again changes nothing but when it was: the view stops waiting then, not before.
    await setup.follow(.mail)
    await setup.signInAgain(google, reads)
    await setup.follow(.mail)
    #expect(setup.waitingFor == "Google")
    SetupReply.signedInAt.withLock { $0 = 2 }
    await setup.follow(.mail)
    #expect(setup.waitingFor == nil)

    // 1Password's requests of a day are few: its vaults are read when a view opens, never again on a timer.
    SetupReply.calls.withLock { $0 = [] }
    await setup.read(.vault)
    // The stand-in's answer is no vault: why stays said while the timer reads the rest.
    let unread = setup.readProblem
    #expect(unread != nil)
    await setup.follow(.mail)
    #expect(setup.readProblem == unread)
    await setup.follow(.vault)
    await setup.follow(.list)
    #expect(SetupReply.calls.withLock { $0.filter { $0.line == "GET /api/vault" }.count } == 1)

    opened = []
    SetupReply.link.withLock { $0 = "file:///etc/hosts" }
    await setup.signIn(google)
    #expect(opened.isEmpty)
    #expect(setup.problem != nil)

    await setup.useVaultKey("ops_SECRET")
    #expect(SetupReply.calls.withLock { $0.last?.body } == #"{"token":"ops_SECRET"}"#)
    // The engine's own sentence, never the rest of its answer.
    #expect(setup.problem == "that is not a key")
    #expect(!setup.busy)
}

/// A stand-in engine whose read of 1Password's vaults, and whose answer to a key for it, end only when the test lets
/// them.
private final class LateReply: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) private static var held: [LateReply] = []
    private static let lock = NSLock()

    static func hold(_ reply: LateReply) { lock.withLock { held.append(reply) } }
    static func takeHeld() -> LateReply? { lock.withLock { held.popLast() } }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        switch request.url?.path {
        case "/api/proof": answer(200, fixtureProofJSON(for: request, key: "setup-key"))
        case "/api/vault", "/api/vault/token": Self.hold(self)
        default: answer(200, #"{"cli":"/op","app":true,"connected":true,"vaults":[],"error":null}"#)
        }
    }

    func answer(_ code: Int, _ body: String) {
        guard let url = request.url else { return }
        let response = HTTPURLResponse(url: url, statusCode: code, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

/// One at a time: they share the stand-in's waiting answers.
@Suite(.serialized) @MainActor struct LateVaultTests {
    @Test(arguments: [
        (200, #"{"cli":"/op","app":true,"connected":false,"vaults":[],"error":null}"#),
        (500, #"{"message":"1Password did not answer"}"#),
    ])
    func setupReadThatEndsAfterAPressChangesNothing(code: Int, body: String) async throws {
        let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: home) }
        try "setup-key".write(to: home.appendingPathComponent("api-token"), atomically: true, encoding: .utf8)
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [LateReply.self]
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let setup = SetupModel(client: EngineClient(home: home, session: session), words: englishWords, open: { _ in })
        setup.show(.vault)

        let read = Task { await setup.read(.vault) }
        var late: LateReply?
        while late == nil {
            try await Task.sleep(for: .milliseconds(5))
            late = LateReply.takeHeld()
        }
        await setup.connectVault()
        #expect(setup.vault?.connected == true)
        late?.answer(code, body)
        await read.value

        #expect(setup.vault?.connected == true)
        #expect(setup.readProblem == nil)
    }

    /// Item 3919: 1Password may take minutes to answer, and the owner has gone back to the list by then.
    @Test func aPressThatFailsAfterItsViewWasLeftSaysNothingOnAnother() async throws {
        let home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: home) }
        try "setup-key".write(to: home.appendingPathComponent("api-token"), atomically: true, encoding: .utf8)
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [LateReply.self]
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let setup = SetupModel(client: EngineClient(home: home, session: session), words: englishWords, open: { _ in })

        for leaves in [false, true] {
            setup.show(.vault)
            let press = Task { await setup.useVaultKey("ops_SECRET") }
            var late: LateReply?
            while late == nil {
                try await Task.sleep(for: .milliseconds(5))
                late = LateReply.takeHeld()
            }
            if leaves { setup.show(.list) }
            late?.answer(500, #"{"message":"1Password did not answer"}"#)
            await press.value
            #expect(setup.problem == (leaves ? nil : "1Password did not answer"))
            #expect(!setup.busy)
        }
    }
}
