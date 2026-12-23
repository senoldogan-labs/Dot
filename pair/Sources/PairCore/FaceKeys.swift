import CryptoKit
import Foundation

/// One phone's Face ID key that Dot does not trust yet, as `payment_keys.json` holds it (item 3947).
public struct WaitingKey: Equatable, Sendable {
    public let phoneId: String
    public let publicKey: String
    public let addedAt: Double

    public init(phoneId: String, publicKey: String, addedAt: Double) {
        self.phoneId = phoneId
        self.publicKey = publicKey
        self.addedAt = addedAt
    }
}

/// What Dot Pair reads of `payment_keys.json`: the trusted keys by their phone's id, and the keys that wait.
public struct FaceKeys: Equatable, Sendable {
    public let trusted: [String: String]
    public let waiting: [WaitingKey]

    public init(trusted: [String: String], waiting: [WaitingKey]) {
        self.trusted = trusted
        self.waiting = waiting
    }

    /// The phones whose key is trusted.
    public var registered: Set<String> { Set(trusted.keys) }

    /// Whether `key` is trusted already under another phone's id: a phone keeps its key when it is paired again, and
    /// gets a new id, so this is that phone and no other can sign for it.
    public func trustsAlready(_ key: WaitingKey) -> Bool {
        trusted.contains { $0.key != key.phoneId && $0.value == key.publicKey }
    }
}

/// The code of the public key whose raw bytes (X9.63) are `point`: the first 16 hex digits of their SHA-256, in fours.
/// The phone shows the same code of its own key, so the owner can tell its key from one another holder of the
/// installation's token sent under a name like it. Dot Next computes it alike (`PaymentProofModels.swift`).
public func comparisonCode(point: Data) -> String {
    let digits: String = SHA256.hash(data: point).prefix(8).map { String(format: "%02X", $0) }.joined()
    return stride(from: 0, to: digits.count, by: 4)
        .map { String(digits.dropFirst($0).prefix(4)) }
        .joined(separator: " ")
}

/// The code of a key in the base64 form the keys file holds; `nil` when it is not base64 (pure).
public func comparisonCode(publicKey: String) -> String? {
    Data(base64Encoded: publicKey).map { comparisonCode(point: $0) }
}

/// A waiting key of a phone that is paired now, with the name the owner knows it by.
public struct FaceOffer: Equatable, Identifiable, Sendable {
    public let key: WaitingKey
    public let name: String

    public init(key: WaitingKey, name: String) {
        self.key = key
        self.name = name
    }

    /// The phone and its key: a press never lands on another key, nor on the same key under another phone's id.
    public var id: String { "\(key.phoneId) \(key.publicKey)" }

    /// The code of exactly the key this offer trusts.
    public var code: String? { comparisonCode(publicKey: key.publicKey) }
}

/// What the window says of the keys that wait.
public enum FaceCard: Equatable, Sendable {
    /// No phone's key is trusted, so no phone can approve, or the key is trusted already under the id the phone had
    /// before it was paired again, which no longer answers: the owner trusts it here.
    case trust([FaceOffer])
    /// Another phone's key is trusted, and none that waits is trusted under an older id: that phone approves.
    /// `approvers` are those phones' names.
    case approveOnPhone([FaceOffer], approvers: [String])
    /// The only trusted key is an older one of a phone that waits, which that phone can no longer sign with or has not
    /// yet: removing the phone and pairing it again lets the owner trust it here.
    case pairAgain([FaceOffer])
    /// The trusted keys belong to no paired phone, so none can approve and none can be removed here.
    case noApprover([FaceOffer])
}

/// The card for `keys` while `phones` are paired; `nil` when no paired phone's key waits (pure). The offers are in
/// the order of their phone ids, which a phone that sends its key again does not change, unlike the file's order.
public func faceCard(keys: FaceKeys, phones: [PairedPhone]) -> FaceCard? {
    let names: [String: String] = Dictionary(uniqueKeysWithValues: phones.map { ($0.id, $0.name) })
    let offers: [FaceOffer] = keys.waiting
        .sorted { $0.phoneId < $1.phoneId }
        .compactMap { key in names[key.phoneId].map { FaceOffer(key: key, name: $0) } }
    if offers.isEmpty { return nil }
    if keys.registered.isEmpty { return .trust(offers) }
    let pairedAgain: [FaceOffer] = offers.filter { keys.trustsAlready($0.key) }
    if !pairedAgain.isEmpty { return .trust(pairedAgain) }
    let others: Set<String> = keys.registered.subtracting(offers.map(\.key.phoneId))
    if others.isEmpty { return .pairAgain(offers) }
    let approvers: [String] = phones.filter { others.contains($0.id) }.map(\.name)
    if approvers.isEmpty { return .noApprover(offers) }
    return .approveOnPhone(offers, approvers: approvers)
}

/// Why a key was not trusted.
public enum FaceKeyError: Error, Equatable {
    /// A phone's key is trusted by now: it approves the others.
    case alreadyTrusted
    /// The key that was shown no longer waits: the phone sent another, or was removed.
    case changed
    /// What waits is not a P-256 public key.
    case notAKey
}

/// Any value of the keys file, so that a change keeps every part of it that it does not touch.
private indirect enum Kept: Codable, Equatable {
    case null
    case flag(Bool)
    case number(Double)
    case text(String)
    case list([Kept])
    case object([String: Kept])

    init(from decoder: any Decoder) throws {
        let box = try decoder.singleValueContainer()
        if box.decodeNil() {
            self = .null
        } else if let value = try? box.decode(Bool.self) {
            self = .flag(value)
        } else if let value = try? box.decode(Double.self) {
            self = .number(value)
        } else if let value = try? box.decode(String.self) {
            self = .text(value)
        } else if let value = try? box.decode([Kept].self) {
            self = .list(value)
        } else {
            self = .object(try box.decode([String: Kept].self))
        }
    }

    func encode(to encoder: any Encoder) throws {
        var box = encoder.singleValueContainer()
        switch self {
        case .null: try box.encodeNil()
        case .flag(let value): try box.encode(value)
        case .number(let value): try box.encode(value)
        case .text(let value): try box.encode(value)
        case .list(let value): try box.encode(value)
        case .object(let value): try box.encode(value)
        }
    }
}

private struct Waits: Decodable {
    let phoneId: String
    let publicKey: String
    let addedAt: Double

    enum CodingKeys: String, CodingKey {
        case phoneId = "phone_id"
        case publicKey = "public_key"
        case addedAt = "added_at"
    }
}

private struct Read: Decodable {
    let phones: [String: String]
    /// A file from before item 2342 has none.
    let pending: [Waits]?
}

/// The keys of the file's text (pure).
public func faceKeys(file: Data) throws -> FaceKeys {
    let read: Read = try JSONDecoder().decode(Read.self, from: file)
    let waiting: [WaitingKey] = (read.pending ?? []).map {
        WaitingKey(phoneId: $0.phoneId, publicKey: $0.publicKey, addedAt: $0.addedAt)
    }
    return FaceKeys(trusted: read.phones, waiting: waiting)
}

/// The file's text with `key` trusted and no longer waiting (pure). Only while no phone's key is trusted, or for a key
/// that is trusted already under the phone's id of before, and only for exactly the key that was shown: the engine's own
/// rule, that a trusted phone approves every later key, stays.
public func trusting(_ key: WaitingKey, file: Data) throws -> Data {
    let now: FaceKeys = try faceKeys(file: file)
    guard now.registered.isEmpty || now.trustsAlready(key) else { throw FaceKeyError.alreadyTrusted }
    guard now.waiting.contains(where: { $0.phoneId == key.phoneId && $0.publicKey == key.publicKey }) else {
        throw FaceKeyError.changed
    }
    guard let point = Data(base64Encoded: key.publicKey),
          (try? P256.Signing.PublicKey(x963Representation: point)) != nil
    else { throw FaceKeyError.notAKey }
    var content: [String: Kept] = try JSONDecoder().decode([String: Kept].self, from: file)
    guard case .list(let pending)? = content["pending"] else { throw FaceKeyError.changed }
    content["phones"] = .object(now.trusted.mapValues { .text($0) }.merging([key.phoneId: .text(key.publicKey)]) { $1 })
    content["pending"] = .list(pending.filter { entry in
        guard case .object(let fields) = entry else { return true }
        return fields["phone_id"] != .text(key.phoneId)
    })
    // Trust on first use stays closed, as the engine leaves it.
    content["established"] = .flag(true)
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
    return try encoder.encode(content)
}
