import XCTest

@testable import DotEngine
@testable import DotNext

/// Item 3658: a Keychain that cannot be read for a moment is not "not paired".
@MainActor
final class LaunchKeyTests: XCTestCase {
    /// A Keychain that refuses its first read, as one does before the first unlock, and then gives the key.
    private final class LockedOnceKeys: PhoneKeyKeeping, @unchecked Sendable {
        private let lock: NSLock = NSLock()
        private var reads: Int = 0

        func read() throws(KeychainError) -> String? {
            let first: Bool = lock.withLock {
                reads += 1
                return reads == 1
            }
            if first { throw KeychainError(operation: "read", status: errSecInteractionNotAllowed) }
            return "a-phones-key"
        }

        func save(_ key: String) throws(KeychainError) {}
        func delete() throws(KeychainError) {}
    }

    override func setUp() async throws {
        XCTAssertNil(UserDefaults.standard.string(forKey: "DotNextHost"), "the debug host would start the engine instead")
        // Nobody listens there: the engine of a ready app starts and its requests fail.
        HostStore().save(try XCTUnwrap(parseLoopbackDaemonHost("http://127.0.0.1:9")))
    }

    override func tearDown() async throws {
        HostStore().forget()
    }

    private func settled(_ model: AppModel) async throws {
        for _ in 0..<500 where model.phase == .loading { try await Task.sleep(for: .milliseconds(10)) }
    }

    func testAKeyThatCannotBeReadOnceKeepsLoadingAndComingToTheFrontReadsItAgain() async throws {
        let keys: LockedOnceKeys = LockedOnceKeys()
        let model: AppModel = AppModel()
        await model.load { AppModel.readLaunch(keys: keys) }?.value
        XCTAssertEqual(model.phase, .loading, "an unreadable key is not the pairing screen")

        model.scene(.active)
        try await settled(model)

        XCTAssertEqual(model.phase, .ready)
        await model.forget()
    }

    func testAnUnlockWhileTheFirstReadIsUnderWayStillReadsAgain() async throws {
        let keys: LockedOnceKeys = LockedOnceKeys()
        let model: AppModel = AppModel()
        model.load { AppModel.readLaunch(keys: keys) }

        model.readAgain()
        try await settled(model)

        XCTAssertEqual(model.phase, .ready)
        await model.forget()
    }
}
