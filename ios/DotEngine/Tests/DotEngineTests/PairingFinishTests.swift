import XCTest

@testable import DotEngine

/// A key store in memory that can refuse to save, as a Keychain can.
private final class KeysInMemory: PhoneKeyKeeping, @unchecked Sendable {
    private let lock: NSLock = NSLock()
    private var kept: String?
    private let refusesSave: Bool

    init(refusesSave: Bool) { self.refusesSave = refusesSave }

    func read() throws(KeychainError) -> String? { lock.withLock { kept } }

    func save(_ key: String) throws(KeychainError) {
        if refusesSave { throw KeychainError(operation: "add", status: errSecInteractionNotAllowed) }
        lock.withLock { kept = key }
    }

    func delete() throws(KeychainError) { lock.withLock { kept = nil } }
}

private final class HostInMemory: HostKeeping, @unchecked Sendable {
    private let lock: NSLock = NSLock()
    private var kept: DaemonHost?

    var host: DaemonHost? { lock.withLock { kept } }

    func save(_ host: DaemonHost) { lock.withLock { kept = host } }

    func forget() { lock.withLock { kept = nil } }
}

/// Pairing finishes or leaves nothing behind (item 3658).
final class PairingFinishTests: XCTestCase {
    private func paired(_ daemon: FakeDaemon, keys: KeysInMemory, hosts: HostInMemory) async -> Result<String, PairingFailure> {
        do throws(PairingFailure) {
            return .success(try await pair(host: daemon.host, typedCode: "7KQ2-M9XD", session: daemon.session(), keys: keys, hosts: hosts))
        } catch {
            return .failure(error)
        }
    }

    func testAPairingWhoseFirstReadFailsLeavesNoPhoneBehind() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1")
        let keys: KeysInMemory = KeysInMemory(refusesSave: false)
        let hosts: HostInMemory = HostInMemory()
        daemon.failNext("GET", path: "/api/threads/view", status: 500, body: "{}")

        let outcome: Result<String, PairingFailure> = await paired(daemon, keys: keys, hosts: hosts)

        guard case .failure(.daemonFault) = outcome else { return XCTFail("\(outcome)") }
        XCTAssertFalse(daemon.listsPhone)
        XCTAssertNil(try keys.read())
        XCTAssertNil(hosts.host)
    }

    func testAPairingWhoseKeyCannotBeKeptLeavesNoPhoneOnTheMac() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1")
        let hosts: HostInMemory = HostInMemory()

        let outcome: Result<String, PairingFailure> = await paired(daemon, keys: KeysInMemory(refusesSave: true), hosts: hosts)

        guard case .failure(.keychain) = outcome else { return XCTFail("\(outcome)") }
        XCTAssertEqual(daemon.count("POST", "/api/phone/pair"), 1)
        XCTAssertFalse(daemon.listsPhone)
        XCTAssertNil(hosts.host)
    }

    func testARemovalThatFailsOnceIsAskedAgain() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1")
        daemon.failNext("GET", path: "/api/threads/view", status: 500, body: "{}")
        daemon.failNext("DELETE", path: "/api/phone/self", status: 502, body: "{}")

        let outcome: Result<String, PairingFailure> = await paired(daemon, keys: KeysInMemory(refusesSave: false), hosts: HostInMemory())

        guard case .failure(.daemonFault) = outcome else { return XCTFail("\(outcome)") }
        XCTAssertEqual(daemon.count("DELETE", "/api/phone/self"), 2)
        XCTAssertFalse(daemon.listsPhone)
    }

    /// A Dot from before the sync calls has no removal route either: the app opens and says to update Dot.
    func testAPairingWithADotTooOldStandsAndIsNotAskedAgain() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1")
        daemon.old = true
        let keys: KeysInMemory = KeysInMemory(refusesSave: false)
        let hosts: HostInMemory = HostInMemory()

        let outcome: Result<String, PairingFailure> = await paired(daemon, keys: keys, hosts: hosts)

        XCTAssertEqual(outcome, .success(FakeDaemon.key))
        XCTAssertEqual(daemon.count("DELETE", "/api/phone/self"), 1)
        XCTAssertEqual(try keys.read(), FakeDaemon.key)
        XCTAssertEqual(hosts.host, daemon.host)
    }

    func testAPairingTheMacDoesNotTakeBackStands() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1")
        let keys: KeysInMemory = KeysInMemory(refusesSave: false)
        let hosts: HostInMemory = HostInMemory()
        daemon.failNext("GET", path: "/api/threads/view", status: 500, body: "{}")
        for _ in 0..<3 { daemon.failNext("DELETE", path: "/api/phone/self", status: 500, body: "{}") }

        let outcome: Result<String, PairingFailure> = await paired(daemon, keys: keys, hosts: hosts)

        XCTAssertEqual(outcome, .success(FakeDaemon.key))
        XCTAssertTrue(daemon.listsPhone, "the Mac still lists it, so the phone keeps the key that can use it")
        XCTAssertEqual(try keys.read(), FakeDaemon.key)
        XCTAssertEqual(hosts.host, daemon.host)
    }
}
