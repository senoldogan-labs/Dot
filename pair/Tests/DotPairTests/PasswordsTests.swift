import AppKit
import Foundation
import Synchronization
import Testing
@testable import DotPair
import PairCore

private let records = #"""
{"items":[{"id":"abc","kind":"login","label":"Example","website":"example.com","username":"me","last4":null}],
"counts":{}}
"""#

private let report = #"""
{"format":"chrome","rows":3,"imported":2,"skipped":[{"reason":"no password","count":1}],"notes_left_out":0,
"stopped":null,"updated":0,"updated_logins":[]}
"""#

/// A stand-in engine for the vault's calls: it refuses a file that says BAD, in words beside a context that repeats a
/// password, and holds a reveal back when told to.
private final class VaultReply: URLProtocol, @unchecked Sendable {
    static let calls = Mutex<[(line: String, body: String)]>([])
    static let holds = Mutex(false)
    nonisolated(unsafe) private static var held: VaultReply?
    private static let lock = NSLock()

    static func takeHeld() -> VaultReply? { lock.withLock { defer { held = nil }; return held } }
    static var lines: [String] { calls.withLock { $0.map(\.line) } }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url else { return }
        if url.path == "/api/proof" {
            return answerWith(self, 200, fixtureProofJSON(for: request, key: "setup-key"))
        }
        let body = request.httpBodyStream.map(readAll) ?? ""
        Self.calls.withLock { $0.append(("\(request.httpMethod ?? "") \(url.path)", body)) }
        switch url.lastPathComponent {
        case "import" where body.contains("BAD"):
            answerWith(self, 422, #"{"message":"that is not a password export","context":{"echo":"pw-SECRET-1"}}"#)
        case "import": answerWith(self, 200, report)
        case "shown": answerWith(self, 204, "")
        case "reveal" where Self.holds.withLock({ $0 }): Self.lock.withLock { Self.held = self }
        case "reveal": answerWith(self, 200, #"{"value":"pw-SECRET-1"}"#)
        default: answerWith(self, 200, records)
        }
    }
}

/// What the owner does when macOS asks, and whether the window is back in front afterwards.
@MainActor private final class Owner {
    var unlocks = true
    var inFront = true
    var asked: [String] = []
    var whileAsked: () -> Void = {}

    var gate: OwnerGate {
        OwnerGate(
            unlock: { reason in
                self.asked.append(reason)
                self.whileAsked()
                return self.unlocks
            },
            frontmost: { self.inFront }
        )
    }
}

@Suite(.serialized) @MainActor struct PasswordsTests {
    private let home: URL
    private let session: URLSession
    private let owner = Owner()
    private let board = NSPasteboard.withUniqueName()
    private let login = VaultRecord(id: "abc", kind: "login", label: "Example", website: "example.com", username: "me")

    init() throws {
        home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
        try "setup-key".write(to: home.appendingPathComponent("api-token"), atomically: true, encoding: .utf8)
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [VaultReply.self]
        session = URLSession(configuration: config)
        VaultReply.calls.withLock { $0 = [] }
        VaultReply.holds.withLock { $0 = false }
    }

    private func model(shownFor: Duration) -> PasswordsModel {
        PasswordsModel(
            client: EngineClient(home: home, session: session), words: englishWords, gate: owner.gate,
            pasteboard: SecretPasteboard(board: board, keptFor: .seconds(60)), shownFor: shownFor
        )
    }

    private func done() {
        session.invalidateAndCancel()
        try? FileManager.default.removeItem(at: home)
        board.releaseGlobally()
    }

    @Test func aFileIsSentOnceAndARefusalRepeatsNothingOfIt() async throws {
        defer { done() }
        let passwords = model(shownFor: .seconds(30))
        let file = home.appendingPathComponent("export.csv")
        let text = "url,username,password\nhttps://example.com,me,pw-SECRET-1\n"
        try text.write(to: file, atomically: true, encoding: .utf8)

        await passwords.importFile(file)
        #expect(VaultReply.lines == ["POST /api/vault/items/import", "GET /api/vault/items"])
        let body = try JSONDecoder().decode([String: String].self, from: Data(VaultReply.calls.withLock { $0[0].body }.utf8))
        #expect(body == ["csv": text])
        #expect(passwords.imported?.report.imported == 2)
        #expect(passwords.imported?.trashed == false)
        #expect(passwords.records?.count == 1)

        try "BAD,pw-SECRET-1\n".write(to: file, atomically: true, encoding: .utf8)
        await passwords.importFile(file)
        #expect(passwords.imported == nil)
        #expect(passwords.problem == "that is not a password export")

        VaultReply.calls.withLock { $0 = [] }
        await passwords.importFile(home.appendingPathComponent("missing.csv"))
        #expect(VaultReply.lines.isEmpty)
        #expect(passwords.problem?.hasPrefix("The file could not be read") == true)
    }

    @Test func aPasswordIsReadOnlyForTheOwnerAndHidesAgain() async throws {
        defer { done() }
        let passwords = model(shownFor: .seconds(2))

        owner.unlocks = false
        await passwords.show(login)
        #expect(passwords.problem == nil)
        owner.unlocks = true
        owner.inFront = false
        await passwords.show(login)
        #expect(passwords.problem == englishWords.passwords.notInFront)
        #expect(VaultReply.lines.isEmpty)
        #expect(passwords.shown == nil)
        #expect(owner.asked == ["show a saved password", "show a saved password"])

        // macOS's question takes the focus, which is not the owner leaving.
        owner.inFront = true
        owner.whileAsked = { passwords.focusLost() }
        await passwords.show(login)
        #expect(passwords.shown == ShownPassword(id: "abc", value: "pw-SECRET-1"))
        #expect(VaultReply.calls.withLock { $0[0].body } == #"{"part":"password"}"#)
        // It hides by itself; the time is long enough for a busy Mac to tell the engine twice.
        while passwords.shown != nil { try await Task.sleep(for: .milliseconds(20)) }
        #expect(VaultReply.lines.first == "POST /api/vault/items/abc/reveal")
        // Told more than once while it was shown, so that what the engine covers outlasts it.
        let notes = VaultReply.lines.dropFirst()
        #expect(notes.count > 1 && notes.allSatisfy { $0 == "POST /api/vault/shown" })

        await passwords.show(login)
        passwords.focusLost()
        #expect(passwords.shown == nil)
    }

    @Test func aPasswordThatArrivesAfterTheWindowWasLeftIsNotShown() async throws {
        defer { done() }
        let passwords = model(shownFor: .seconds(30))
        VaultReply.holds.withLock { $0 = true }

        let asked = Task { await passwords.show(login) }
        var late: VaultReply?
        while late == nil {
            try await Task.sleep(for: .milliseconds(5))
            late = VaultReply.takeHeld()
        }
        passwords.focusLost()
        if let late { answerWith(late, 200, #"{"value":"pw-SECRET-1"}"#) }
        await asked.value

        #expect(passwords.shown == nil)
        #expect(VaultReply.lines == ["POST /api/vault/items/abc/reveal"])
    }

    @Test func aShowThatFailsAfterTheViewWasLeftIsNotSaidOnTheNextVisit() async throws {
        defer { done() }
        let passwords = model(shownFor: .seconds(30))
        VaultReply.holds.withLock { $0 = true }

        for leaves in [false, true] {
            let asked = Task { await passwords.show(login) }
            var late: VaultReply?
            while late == nil {
                try await Task.sleep(for: .milliseconds(5))
                late = VaultReply.takeHeld()
            }
            if leaves { passwords.leave() }
            if let late { answerWith(late, 500, #"{"message":"the keychain is locked"}"#) }
            await asked.value
            #expect(passwords.problem == (leaves ? nil : "the keychain is locked"))
        }
    }

    @Test func aCopyIsConcealedAndTakenBackOnlyWhileItIsStillThere() async throws {
        defer { done() }
        let pasteboard = SecretPasteboard(board: board, keptFor: .milliseconds(200))

        pasteboard.put("pw-SECRET-1")
        #expect(board.string(forType: .string) == "pw-SECRET-1")
        #expect(board.types?.contains(SecretPasteboard.concealed) == true)
        #expect(board.string(forType: NSPasteboard.PasteboardType("dev.dotagent.saved-password")) == "1", "the engine's name for it")
        try await Task.sleep(for: .milliseconds(500))
        #expect(board.string(forType: .string) == nil)

        pasteboard.put("pw-SECRET-1")
        board.clearContents()
        board.setString("something else", forType: .string)
        try await Task.sleep(for: .milliseconds(500))
        #expect(board.string(forType: .string) == "something else")
    }
}
