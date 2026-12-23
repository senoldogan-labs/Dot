import CryptoKit
import Foundation

// The owner's own proof of a payment's yes (item 2339, `docs/safety.md`): the daemon takes a payment's yes only with
// a signature of this phone's Secure Enclave key, which iOS uses after Face ID alone, over the card's own message. The
// daemon's models are `dotagent.payments` and `dotagent.server.routes_payments`.

/// The message this phone signs to approve the payment card `approval`.
public func paymentMessage(approval: String) -> Data { Data("dot-payment:\(approval)".utf8) }

/// The message this phone signs to confirm the passkey `passkey`, a page's passkey, which no page of Dot
/// makes any more (item 3926 removes it).
public func passkeyMessage(passkey: String) -> Data { Data("dot-passkey:\(passkey)".utf8) }

/// What a registered phone's Face ID signs to approve the waiting key `publicKey` (base64) of the phone `phone`.
public func keyMessage(phone: String, publicKey: String) -> Data {
    let digest: String = SHA256.hash(data: Data(publicKey.utf8)).map { String(format: "%02x", $0) }.joined()
    return Data("dot-payment-key:\(phone):\(digest)".utf8)
}

/// The code of the public key whose raw bytes (X9.63) are `point`: the first 16 hex digits of their SHA-256, in fours.
/// Dot Pair shows the same code of a key that waits for the owner's trust (item 3947, `PairCore/FaceKeys.swift`), and
/// this phone shows it of its own key, never of what the daemon says is its key.
public func comparisonCode(point: Data) -> String {
    let digits: String = SHA256.hash(data: point).prefix(8).map { String(format: "%02X", $0) }.joined()
    return stride(from: 0, to: digits.count, by: 4)
        .map { String(digits.dropFirst($0).prefix(4)) }
        .joined(separator: " ")
}

/// The code of a key in the base64 form the phone sends and the daemon keeps; `nil` when it is not base64.
public func comparisonCode(publicKey: String) -> String? {
    Data(base64Encoded: publicKey).map { comparisonCode(point: $0) }
}

/// The id of the paired phone a key of the daemon's names (`phone.<id>.<secret>`, `dotagent.server.phones`), `nil` for
/// another key: the id a phone's proof names its Face ID key by.
public func phoneId(ofKey key: String) -> String? {
    let parts: [Substring] = key.split(separator: ".", omittingEmptySubsequences: false)
    guard parts.count == 3, parts[0] == "phone", parts[1].count == 12, parts[1].allSatisfy({ $0.isHexDigit && !$0.isUppercase }) else {
        return nil
    }
    return String(parts[1])
}

/// A proof as the daemon reads it (`PaymentProof`): a phone's signature (base64 of the DER ECDSA signature).
public struct PaymentProofBody: Codable, Sendable, Equatable {
    public let kind: String
    public let keyId: String
    public let signature: String
    public let clientData: String
    public let authenticatorData: String

    public init(phone: String, signature: String) {
        kind = "phone"
        keyId = phone
        self.signature = signature
        clientData = ""
        authenticatorData = ""
    }

    enum CodingKeys: String, CodingKey {
        case kind, signature
        case keyId = "key_id"
        case clientData = "client_data"
        case authenticatorData = "authenticator_data"
    }
}

/// A passkey a page made (item 3926 removes them): confirmed by a phone (`confirmedBy`) or waiting for one.
public struct PaymentPasskey: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let label: String
    public let origin: String
    public let createdAt: Double
    public let confirmedBy: String?

    enum CodingKeys: String, CodingKey {
        case id, label, origin
        case createdAt = "created_at"
        case confirmedBy = "confirmed_by"
    }
}

/// A Face ID key a paired phone sent while another was registered: it approves nothing until a registered phone's
/// Face ID approves it (item 2342).
public struct PendingPaymentKey: Codable, Sendable, Equatable, Identifiable {
    public let phoneId: String
    public let publicKey: String
    public let addedAt: Double

    public var id: String { phoneId }

    enum CodingKeys: String, CodingKey {
        case phoneId = "phone_id"
        case publicKey = "public_key"
        case addedAt = "added_at"
    }
}

/// The phones with a Face ID key, the keys that wait, the passkeys, and what became of the key this phone just sent
/// (`trusted`, `same`, `pending`; nil for any other answer).
public struct PaymentKeysView: Codable, Sendable, Equatable {
    public let phones: [String]
    public let pending: [PendingPaymentKey]
    public let passkeys: [PaymentPasskey]
    public let sent: String?
}

struct PhoneKeyBody: Encodable { let public_key: String }
struct ConfirmBody: Encodable { let signature: String }

struct ProvenDecisionBody: Encodable {
    let approve: Bool
    let note: String
    let proof: PaymentProofBody
    /// Item 2965: "Allow Dot to do this payment" on a hand-off's card; left out for every other yes.
    var allowPayment: Bool? = nil

    enum CodingKeys: String, CodingKey {
        case approve, note, proof
        case allowPayment = "allow_payment"
    }
}

/// What a hand-off's card says Dot would pay if the owner lets it (item 2965), read from the step alone: the site, the
/// button and the amount.
public struct AllowablePayment: Sendable, Equatable {
    public let host: String
    public let button: String
    public let amount: String

    public init(host: String, button: String, amount: String) {
        self.host = host
        self.button = button
        self.amount = amount
    }
}

extension Ask {
    /// Whether a yes to this card lets Dot pay (item 2339): an approval whose step is a payment. A hand-off's yes says
    /// the owner paid themselves, so Dot pays nothing on it.
    public var isPayment: Bool { kind == .approval && flags.contains("financial") }
}
