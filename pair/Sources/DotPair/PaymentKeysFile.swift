import Foundation
import PairCore

/// `payment_keys.json` of Dot's home (item 3947). Dot Pair changes it itself: the engine takes the installation's token
/// as proof of this Mac, not of its owner, so no route of the engine may trust a key. The change holds the lock the
/// engine holds for its own (`payments/keys.py`, `keys_lock_path`) and writes the file whole, readable by the owner
/// alone.
struct PaymentKeysFile: Sendable {
    let home: URL

    private var file: URL { home.appendingPathComponent("payment_keys.json") }
    private var lock: URL { home.appendingPathComponent("payment_keys.json.lock") }

    /// No file means no phone ever sent a key.
    func read() throws -> FaceKeys {
        guard FileManager.default.fileExists(atPath: file.path) else { return FaceKeys(registered: [], waiting: []) }
        return try faceKeys(file: Data(contentsOf: file))
    }

    /// Trusts exactly `key`, by the file as it stands once the lock is held. Waits for the lock: call it off the main
    /// actor.
    func trust(_ key: WaitingKey) throws {
        let held: Int32 = open(lock.path, O_RDWR | O_CREAT, 0o600)
        guard held >= 0 else { throw posixError() }
        defer { close(held) }
        guard flock(held, LOCK_EX) == 0 else { throw posixError() }
        try replace(with: trusting(key, file: Data(contentsOf: file)))
    }

    private func replace(with content: Data) throws {
        let temporary: URL = home.appendingPathComponent(".payment_keys.json.\(UUID().uuidString)")
        let descriptor: Int32 = open(temporary.path, O_WRONLY | O_CREAT | O_EXCL, 0o600)
        guard descriptor >= 0 else { throw posixError() }
        do {
            let handle = FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
            try handle.write(contentsOf: content)
            try handle.synchronize()
            try handle.close()
            guard rename(temporary.path, file.path) == 0 else { throw posixError() }
        } catch {
            unlink(temporary.path)
            throw error
        }
    }

    private func posixError() -> POSIXError {
        POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
}
