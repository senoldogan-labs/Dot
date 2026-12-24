import Foundation

// Dot's own vault (item 621) as Settings › Access › Passwords on the phone reads and writes it: `GET /api/vault/items` lists every
// item with no secret, `POST`/`PUT` keep one, `DELETE` removes one. A secret goes one way, from the phone to the Mac:
// the daemon shows a saved one to the Mac's own page alone (`POST …/reveal` refuses any other), so the phone never
// reads one back.

/// What an item of the vault is.
public enum VaultKind: String, Codable, Sendable, CaseIterable {
    case login
    case card
    case contact
}

/// An item as the daemon lists it (`VaultRecord`): never a secret. A login has a website and a username, a card a brand,
/// its last four digits and a nickname (its `fields` are its billing address), a contact a label and its `fields`.
public struct VaultItem: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let kind: VaultKind
    public let label: String
    public let website: String?
    public let username: String?
    public let brand: String?
    public let last4: String?
    public let nickname: String?
    public let fields: [String: String]
    public let createdAt: Double
    public let updatedAt: Double

    public init(
        id: String, kind: VaultKind, label: String, website: String?, username: String?, brand: String?, last4: String?, nickname: String?,
        fields: [String: String], createdAt: Double, updatedAt: Double
    ) {
        self.id = id
        self.kind = kind
        self.label = label
        self.website = website
        self.username = username
        self.brand = brand
        self.last4 = last4
        self.nickname = nickname
        self.fields = fields
        self.createdAt = createdAt
        self.updatedAt = updatedAt
    }

    enum CodingKeys: String, CodingKey {
        case id, kind, label, website, username, brand, last4, nickname, fields
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

/// `GET /api/vault/items`: every item, by label, and how many there are of each kind.
public struct VaultListing: Codable, Sendable, Hashable {
    public let items: [VaultItem]
    public let counts: [String: Int]

    public init(items: [VaultItem], counts: [String: Int]) {
        self.items = items
        self.counts = counts
    }
}

/// `DELETE /api/vault/items/{id}` and `…/keys/{id}`: the id of what was removed.
public struct VaultRemoved: Codable, Sendable, Hashable {
    public let id: String
}

/// A field of a secret card that was to be kept (item 4079) and was not: `reason` is `too_short` (it could be guessed under
/// its mask), `too_long`, `taken` (a key of its name was saved since the card was opened) or `keychain`.
public struct NotKept: Codable, Sendable, Hashable {
    public let name: String
    public let reason: String
}

/// The answer to a secret card (item 4079): the fields that were to be kept and were not. A Mac before it names none.
public struct SecretGiven: Codable, Sendable, Hashable {
    public let notKept: [NotKept]?

    enum CodingKeys: String, CodingKey {
        case notKept = "not_kept"
    }
}

/// A key or password kept from a secret card (item 4079), never its value: `name` is what a command reads it as,
/// `lastUsedAt` when a chat was last given it.
public struct SavedKey: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let label: String
    public let kind: String
    public let createdAt: Double
    public let lastUsedAt: Double
    public let lastUsedThreadId: String

    public init(id: String, name: String, label: String, kind: String, createdAt: Double, lastUsedAt: Double, lastUsedThreadId: String) {
        self.id = id
        self.name = name
        self.label = label
        self.kind = kind
        self.createdAt = createdAt
        self.lastUsedAt = lastUsedAt
        self.lastUsedThreadId = lastUsedThreadId
    }

    enum CodingKeys: String, CodingKey {
        case id, name, label, kind
        case createdAt = "created_at"
        case lastUsedAt = "last_used_at"
        case lastUsedThreadId = "last_used_thread_id"
    }
}

/// `GET /api/vault/keys`: every kept key, by name.
public struct SavedKeyList: Codable, Sendable, Hashable {
    public let keys: [SavedKey]

    public init(keys: [SavedKey]) {
        self.keys = keys
    }
}

/// The details of a contact, and of a card's billing address, in the order the forms show them (the daemon's
/// `CONTACT_FIELDS` and `BILLING_FIELDS`).
public let vaultContactFields: [String] = ["name", "address", "address2", "city", "region", "postal_code", "country", "phone", "email"]
public let vaultBillingFields: [String] = ["name", "address", "address2", "city", "region", "postal_code", "country"]

/// A login as the owner wrote it on the phone. `password` and `notes` are `nil` to keep what is saved (an edit whose
/// box was left empty). Its description and mirror name no secret, so no log line or dump can show one.
public struct VaultLoginDraft: Encodable, Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public let website: String
    public let username: String
    public let password: String?
    public let notes: String?

    public init(website: String, username: String, password: String?, notes: String?) {
        self.website = website
        self.username = username
        self.password = password
        self.notes = notes
    }

    enum CodingKeys: String, CodingKey { case kind, website, username, password, notes }

    public func encode(to encoder: any Encoder) throws {
        var box: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try box.encode(VaultKind.login, forKey: .kind)
        try box.encode(website, forKey: .website)
        try box.encode(username, forKey: .username)
        try box.encodeIfPresent(password, forKey: .password)
        try box.encodeIfPresent(notes, forKey: .notes)
    }

    public var description: String { "VaultLoginDraft(website: \(website), password: \(password == nil ? "kept" : "written"))" }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(self, children: ["website": website], displayStyle: .struct) }
}

/// A card as the owner wrote it on the phone. A secret part (`number`, `expiry`, `code`, `name`) is `nil` to keep what
/// is saved; `billing` is `nil` to leave the billing address as it is, empty to take it away.
public struct VaultCardDraft: Encodable, Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public let number: String?
    public let expiry: String?
    public let code: String?
    public let name: String?
    public let nickname: String
    public let billing: [String: String]?

    public init(number: String?, expiry: String?, code: String?, name: String?, nickname: String, billing: [String: String]?) {
        self.number = number
        self.expiry = expiry
        self.code = code
        self.name = name
        self.nickname = nickname
        self.billing = billing
    }

    enum CodingKeys: String, CodingKey { case kind, number, expiry, code, name, nickname, billing }

    public func encode(to encoder: any Encoder) throws {
        var box: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try box.encode(VaultKind.card, forKey: .kind)
        try box.encodeIfPresent(number, forKey: .number)
        try box.encodeIfPresent(expiry, forKey: .expiry)
        try box.encodeIfPresent(code, forKey: .code)
        try box.encodeIfPresent(name, forKey: .name)
        try box.encode(nickname, forKey: .nickname)
        try box.encodeIfPresent(billing, forKey: .billing)
    }

    public var description: String { "VaultCardDraft(nickname: \(nickname), number: \(number == nil ? "kept" : "written"))" }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(self, children: ["nickname": nickname], displayStyle: .struct) }
}

/// A contact as the owner wrote it: a label and its details (none of them a secret).
public struct VaultContactDraft: Encodable, Sendable, Equatable {
    public let label: String
    public let fields: [String: String]

    public init(label: String, fields: [String: String]) {
        self.label = label
        self.fields = fields
    }

    enum CodingKeys: String, CodingKey { case kind, label, fields }

    public func encode(to encoder: any Encoder) throws {
        var box: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try box.encode(VaultKind.contact, forKey: .kind)
        try box.encode(label, forKey: .label)
        try box.encode(fields, forKey: .fields)
    }
}

/// What a vault form sends: the body of `POST /api/vault/items` and `PUT /api/vault/items/{id}`.
public enum VaultDraft: Encodable, Sendable, Equatable {
    case login(VaultLoginDraft)
    case card(VaultCardDraft)
    case contact(VaultContactDraft)

    public func encode(to encoder: any Encoder) throws {
        switch self {
        case .login(let draft): try draft.encode(to: encoder)
        case .card(let draft): try draft.encode(to: encoder)
        case .contact(let draft): try draft.encode(to: encoder)
        }
    }
}
