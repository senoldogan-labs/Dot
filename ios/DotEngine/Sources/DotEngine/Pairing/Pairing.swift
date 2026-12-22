import Foundation
import Security
import os

/// DotNext's own app group: the engine's files live under its `v2/` folder (plan §11, §12).
public let nextAppGroup: String = "group.dev.dotagent.phone.next"

/// Where the phone's key is kept: the Keychain (`PhoneKeyStore`), or a test's stand-in.
public protocol PhoneKeyKeeping: Sendable {
    /// The key kept, or `nil` when there is none; a store that cannot be read throws.
    func read() throws(KeychainError) -> String?
    func save(_ key: String) throws(KeychainError)
    func delete() throws(KeychainError)
}

/// Where pairing keeps the Mac's address: `HostStore`, or a test's stand-in.
public protocol HostKeeping: Sendable {
    func save(_ host: DaemonHost)
    func forget()
}

/// Keeps the daemon's address in DotNext's app group defaults. The address is not a secret; the key is the Keychain's.
public struct HostStore: HostKeeping {
    private static let key: String = "daemonHost"

    public init() {}

    private var defaults: UserDefaults? { UserDefaults(suiteName: nextAppGroup) }

    /// The address saved, or `nil`; a loopback address only when `loopbackAllowed` (debug builds).
    public func load(loopbackAllowed: Bool) -> DaemonHost? {
        guard let saved: String = defaults?.string(forKey: Self.key) else { return nil }
        if loopbackAllowed, let local: DaemonHost = parseLoopbackDaemonHost(saved) { return local }
        return try? parseDaemonHost(saved, buildHost: nil).get()
    }

    public func save(_ host: DaemonHost) { defaults?.set(host.origin.absoluteString, forKey: Self.key) }

    public func forget() { defaults?.removeObject(forKey: Self.key) }
}

/// A Keychain call that failed, with its `OSStatus`.
public struct KeychainError: Error, CustomStringConvertible, Equatable {
    public let operation: String
    public let status: OSStatus

    public var description: String {
        let message: String = (SecCopyErrorMessageString(status, nil) as String?) ?? "unknown"
        return "Keychain \(operation) failed: \(status) (\(message))"
    }
}

/// Keeps the phone's key in the Keychain: a generic password, service `dev.dotagent.phone.next`, account `phone-key`.
/// No access group is named, so the Keychain uses the first entry of DotNext's
/// `keychain-access-groups` entitlement (`<team>.dev.dotagent.phone.next`). Readable after the first
/// unlock, never leaves this device.
public struct PhoneKeyStore: PhoneKeyKeeping {
    private static let service: String = "dev.dotagent.phone.next"
    private static let account: String = "phone-key"

    public init() {}

    private func baseQuery() -> [CFString: Any] {
        [
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: Self.service,
            kSecAttrAccount: Self.account,
            kSecUseDataProtectionKeychain: true,
        ]
    }

    public func read() throws(KeychainError) -> String? {
        var query: [CFString: Any] = baseQuery()
        query[kSecReturnData] = true
        query[kSecMatchLimit] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status: OSStatus = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw KeychainError(operation: "read", status: status) }
        guard let data: Data = result as? Data, let key: String = String(data: data, encoding: .utf8) else {
            throw KeychainError(operation: "decode", status: errSecDecode)
        }
        return key
    }

    public func save(_ key: String) throws(KeychainError) {
        let update: [CFString: Any] = [
            kSecValueData: Data(key.utf8),
            kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let updateStatus: OSStatus = SecItemUpdate(baseQuery() as CFDictionary, update as CFDictionary)
        if updateStatus == errSecSuccess { return }
        guard updateStatus == errSecItemNotFound else { throw KeychainError(operation: "update", status: updateStatus) }
        var add: [CFString: Any] = baseQuery()
        add.merge(update) { (_: Any, new: Any) -> Any in new }
        let addStatus: OSStatus = SecItemAdd(add as CFDictionary, nil)
        guard addStatus == errSecSuccess else { throw KeychainError(operation: "add", status: addStatus) }
    }

    public func delete() throws(KeychainError) {
        let status: OSStatus = SecItemDelete(baseQuery() as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw KeychainError(operation: "delete", status: status) }
    }
}

/// Why pairing did not work, for the app to say in the owner's language.
public enum PairingFailure: Error, Equatable, Sendable {
    /// The code is not 8 letters and digits.
    case malformedCode
    /// The daemon refused the code with one uniform 403 and no `tries_left` (item 3679): it can be wrong, used or
    /// out of date, and the phone does not claim it was used up.
    case codeWrong
    /// An older daemon said the code was wrong and how many tries are left on it (403 with `tries_left` above zero).
    case codeRefused(triesLeft: Int)
    /// An older daemon said the code no longer works (403 with `tries_left` zero): used up by wrong tries, already used,
    /// or out of date.
    case codeGone
    /// A run holds the iPhone; the Mac did not check or spend the code.
    case pairingPaused
    /// The Mac holds keys for as many phones as it takes (422 from `check_room`): one is removed on the Mac first.
    case tooManyPhones
    /// Too many wrong tries for now (429): the source or the daemon is backed off for a short while, and the code stays
    /// good.
    case tooManyTries
    /// This phone has no network to try on (no connection, data not allowed, roaming off).
    case networkFailed(detail: String)
    /// Dot on the Mac answered with a fault of its own (5xx), or words the app cannot read.
    case daemonFault(detail: String)
    /// The daemon is from before the sync calls: "Update Dot on your Mac".
    case daemonTooOld
    /// What answers at the address did not prove it holds the new key, so the key was not sent to it (item 2957).
    case notYourDot
    /// The Mac could not be reached.
    case unreachable(detail: String)
    case keychain(detail: String)
}

/// The code as the daemon takes it: letters and digits only, upper case, 8 of them; `nil` otherwise. Pure.
public func normalizedPairingCode(_ typed: String) -> String? {
    let kept: String = typed.uppercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }
    return kept.count == 8 ? kept : nil
}

/// What a failed `POST /api/phone/pair` means, from what the daemon answers today (`routes_phone.py`): 403 without
/// `context.tries_left` is the one uniform refusal (wrong, used or out of date), 403 with `tries_left` is an older
/// daemon, 422 when the Mac holds as many phones as it takes (the code stays good), 423 on the pair route while a run
/// holds the iPhone, 429 when wrong tries backed off the source or the daemon, 404 from a Dot too old to have the route.
/// Anything else keeps its own sentence: a 5xx or unreadable answer a fault on the Mac, no network on this phone, and
/// the rest unreachable (the caller probes which hop failed). Pure.
public func pairingFailure(_ error: DaemonRequestError) -> PairingFailure {
    switch error {
    case .status(_, 403, _):
        if let triesLeft: Int = error.pairingTriesLeft {
            return triesLeft > 0 ? .codeRefused(triesLeft: triesLeft) : .codeGone
        }
        return .codeWrong
    case .status("/api/phone/pair", 423, _): return .pairingPaused
    case .status(_, 422, _): return .tooManyPhones
    case .status(_, 429, _): return .tooManyTries
    case .status(_, 404, _): return .daemonTooOld
    case .status(_, let code, _) where code >= 500: return .daemonFault(detail: error.description)
    case .status: return .daemonFault(detail: error.description)
    case .transport(_, let underlying):
        switch underlying.code {
        case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed, .internationalRoamingOff:
            return .networkFailed(detail: error.description)
        default: return .unreachable(detail: error.description)
        }
    case .undecodable: return .daemonFault(detail: error.description)
    case .unproven: return .notYourDot
    case .daemonTooOld: return .daemonTooOld
    case .proofUnanswered: return .unreachable(detail: error.description)
    }
}

/// Pairs with the typed 8-character code (`POST /api/phone/pair`), keeps the key and the address, then checks that the
/// daemon knows the sync calls (an older one answers `/api/threads/view` 404). It either finishes or leaves nothing
/// behind (item 3658): when the key cannot be kept or the check fails, the Mac is asked to remove the phone before the
/// failure is thrown; when the check fails and the Mac does not remove it, the pairing stands, as the key is the one
/// thing that can still use or remove that phone.
public func pair(host: DaemonHost, typedCode: String, session: URLSession, keys: some PhoneKeyKeeping, hosts: some HostKeeping) async throws(PairingFailure) -> String {
    guard let code: String = normalizedPairingCode(typedCode) else { throw .malformedCode }
    let key: String
    do {
        key = try await DaemonAPI.pair(code: code, host: host, session: session)
    } catch {
        throw pairingFailure(error)
    }
    let api: DaemonAPI = DaemonAPI(host: host, key: key, session: session, streamSession: session)
    do {
        try keys.save(key)
    } catch {
        let removed: Bool = await removedFromMac(api)
        throw .keychain(detail: removed ? error.description : "\(error.description); the Mac may still list this phone")
    }
    hosts.save(host)
    do {
        _ = try await api.threadsView()
    } catch {
        DaemonAPI.logger.warning("the check after pairing failed error=\(error.description, privacy: .public)")
        guard await removedFromMac(api) else { return key }
        do {
            try keys.delete()
        } catch {
            // The Mac refuses this key from now on, and the next pairing writes over it.
            DaemonAPI.logger.error("the removed phone's key could not be deleted error=\(error.description, privacy: .public)")
        }
        hosts.forget()
        throw pairingCheckFailure(error)
    }
    return key
}

/// What a failed first read after pairing means. Pure.
func pairingCheckFailure(_ error: DaemonRequestError) -> PairingFailure {
    if case .unproven = error { return .notYourDot }
    if case .daemonTooOld = error { return .daemonTooOld }
    if error.statusCode == 404 { return .daemonTooOld }
    switch pairingFailure(error) {
    case .networkFailed(let detail): return .networkFailed(detail: detail)
    case .daemonFault(let detail): return .daemonFault(detail: detail)
    default: return .unreachable(detail: error.description)
    }
}

/// How long the phone waits before each further time it asks the Mac to remove it.
private let removalPauses: [Duration] = [.milliseconds(500), .seconds(2)]

/// Asks the Mac to remove the phone whose key `api` sends; whether the Mac holds no such phone any more: it removed it,
/// it refuses the key (401), or it does not prove it holds it, as a daemon answers for a phone it does not list.
private func removedFromMac(_ api: DaemonAPI) async -> Bool {
    var pauses: ArraySlice<Duration> = removalPauses[...]
    while true {
        do {
            try await api.removeThisPhone()
            return true
        } catch {
            if error.statusCode == 401 { return true }
            if case .unproven = error { return true }
            // A Dot from before this route or before the proof answers the same however often it is asked.
            if case .daemonTooOld = error { return false }
            if error.statusCode == 404 { return false }
            DaemonAPI.logger.warning("the Mac did not remove this phone error=\(error.description, privacy: .public)")
            guard let pause: Duration = pauses.popFirst() else { return false }
            do {
                try await Task.sleep(for: pause)
            } catch {
                return false
            }
        }
    }
}
