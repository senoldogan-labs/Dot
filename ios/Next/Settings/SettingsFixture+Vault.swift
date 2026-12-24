#if DEBUG
    import DotEngine
    import Foundation

    /// The vault on the fixture daemon (item 2118): the records `GET /api/vault/items` answers (never a secret), kept in
    /// memory for the life of the app so that an add, a change and a delete show in the list as they do on a Mac. A
    /// written secret is read only for whether it was sent, and dropped.
    enum VaultFixture {
        private static let lock: NSLock = NSLock()
        nonisolated(unsafe) private static var items: [VaultItem] = []
        nonisolated(unsafe) private static var serial: Int = 0
        nonisolated(unsafe) private static var keys: [SavedKey] = []

        nonisolated(unsafe) private static var reads: Int = 0
        static var listReads: Int { lock.withLock { reads } }

        /// Starts the vault with `count` items: three of each kind's look for a few, generated ones past that, and `keys`
        /// keys kept from cards (item 4079).
        static func seed(count: Int, keys kept: Int) {
            let now: Double = Date().timeIntervalSince1970
            let few: [VaultItem] = [
                VaultItem(
                    id: "vlt_github", kind: .login, label: "github.com", website: "https://github.com", username: "senol", brand: nil, last4: nil, nickname: nil, fields: [:],
                    createdAt: now, updatedAt: now),
                VaultItem(
                    id: "vlt_card", kind: .card, label: "Travel", website: nil, username: nil, brand: "visa", last4: "4242", nickname: "Travel", fields: [:], createdAt: now,
                    updatedAt: now),
                VaultItem(
                    id: "vlt_home", kind: .contact, label: "Home", website: nil, username: nil, brand: nil, last4: nil, nickname: nil,
                    fields: ["name": "Şenol Doğan", "city": "Oulu", "country": "Finland"], createdAt: now, updatedAt: now),
            ]
            let made: [VaultItem] = (0..<max(count - few.count, 0)).map { index in
                VaultItem(
                    id: "vlt_\(index)", kind: .login, label: "site\(index).example.com", website: "https://site\(index).example.com", username: "owner\(index)@example.com",
                    brand: nil, last4: nil, nickname: nil, fields: [:], createdAt: now, updatedAt: now)
            }
            let two: [SavedKey] = [
                SavedKey(
                    id: "key_cf", name: "CLOUDFLARE_API_TOKEN", label: "Cloudflare API token (DNS edit only)", kind: "secret", createdAt: now - 86400, lastUsedAt: now - 7200,
                    lastUsedThreadId: "thr_brief"),
                SavedKey(
                    id: "key_gh", name: "GITHUB_TOKEN", label: "GitHub token", kind: "secret", createdAt: now - 864000, lastUsedAt: now - 172800,
                    lastUsedThreadId: "thr_brief"),
            ]
            lock.withLock {
                keys = Array(two.prefix(kept))
                items = Array((few + made).prefix(count))
                serial = 0
                reads = 0
            }
        }

        static func answer(method: String, path: String, body: Data?) -> (Int, String)? {
            if path == "/api/vault/keys" || path.hasPrefix("/api/vault/keys/") { return keyAnswer(method: method, path: path) }
            guard path == "/api/vault/items" || path.hasPrefix("/api/vault/items/") else { return nil }
            let id: String = String(path.dropFirst("/api/vault/items/".count))
            return lock.withLock {
                switch method {
                case "GET" where id.isEmpty:
                    reads += 1
                    return (200, listing())
                case "POST" where id.isEmpty:
                    guard let made: VaultItem = item(from: body, id: nextId(), before: nil) else { return (422, #"{"message":"the request is not valid","context":{}}"#) }
                    items.append(made)
                    return (200, encoded(made))
                case "PUT":
                    guard let index: Int = items.firstIndex(where: { $0.id == id }),
                        let changed: VaultItem = item(from: body, id: id, before: items[index])
                    else { return (404, #"{"message":"no such item","context":{}}"#) }
                    items[index] = changed
                    return (200, encoded(changed))
                case "DELETE":
                    guard items.contains(where: { $0.id == id }) else { return (404, #"{"message":"no such item","context":{}}"#) }
                    items.removeAll { $0.id == id }
                    return (200, #"{"id":"\#(id)"}"#)
                default:
                    return nil
                }
            }
        }

        private static func keyAnswer(method: String, path: String) -> (Int, String)? {
            let id: String = String(path.dropFirst("/api/vault/keys/".count))
            return lock.withLock {
                switch method {
                case "GET" where id.isEmpty:
                    return (200, encoded(SavedKeyList(keys: keys)))
                case "DELETE":
                    guard keys.contains(where: { $0.id == id }) else { return (404, #"{"message":"there is no saved key with this id","context":{}}"#) }
                    keys.removeAll { $0.id == id }
                    return (200, #"{"id":"\#(id)"}"#)
                default:
                    return nil
                }
            }
        }

        private static func nextId() -> String {
            serial += 1
            return "vlt_new\(serial)"
        }

        /// The record a request's body makes: what the daemon would list for it, its secrets left out.
        private static func item(from body: Data?, id: String, before: VaultItem?) -> VaultItem? {
            guard let body, let sent = try? JSONSerialization.jsonObject(with: body) as? [String: Any], let kind = (sent["kind"] as? String).flatMap(VaultKind.init) else {
                return nil
            }
            let now: Double = Date().timeIntervalSince1970
            let created: Double = before?.createdAt ?? now
            switch kind {
            case .login:
                let website: String = sent["website"] as? String ?? before?.website ?? ""
                let host: String = URL(string: website.contains("://") ? website : "https://\(website)")?.host() ?? website
                let username: String? = (sent["username"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? before?.username
                return VaultItem(id: id, kind: .login, label: host, website: website, username: username, brand: nil, last4: nil, nickname: nil, fields: [:], createdAt: created, updatedAt: now)
            case .card:
                let digits: String = (sent["number"] as? String).flatMap(cardDigits) ?? ""
                let last4: String = digits.isEmpty ? before?.last4 ?? "" : String(digits.suffix(4))
                let brand: String = digits.isEmpty ? before?.brand ?? "other" : cardBrand(digits)
                let nickname: String = sent["nickname"] as? String ?? ""
                let fields: [String: String] = ((sent["billing"] as? [String: String]) ?? before?.fields ?? [:]).filter { !$0.value.isEmpty }
                return VaultItem(
                    id: id, kind: .card, label: nickname.isEmpty ? "\(brand) \(last4)" : nickname, website: nil, username: nil, brand: brand, last4: last4,
                    nickname: nickname.isEmpty ? nil : nickname, fields: fields, createdAt: created, updatedAt: now)
            case .contact:
                let fields: [String: String] = ((sent["fields"] as? [String: String]) ?? [:]).filter { !$0.value.isEmpty }
                return VaultItem(
                    id: id, kind: .contact, label: sent["label"] as? String ?? "", website: nil, username: nil, brand: nil, last4: nil, nickname: nil, fields: fields,
                    createdAt: created, updatedAt: now)
            }
        }

        private static func listing() -> String {
            let sorted: [VaultItem] = items.sorted { $0.label.localizedCaseInsensitiveCompare($1.label) == .orderedAscending }
            let counts: [String: Int] = Dictionary(uniqueKeysWithValues: VaultKind.allCases.map { kind in (kind.rawValue, items.filter { $0.kind == kind }.count) })
            return encoded(VaultListing(items: sorted, counts: counts))
        }

        private static func encoded(_ value: some Encodable) -> String {
            guard let data: Data = try? JSONEncoder().encode(value) else { preconditionFailure("the fixture's own vault records encode") }
            return String(decoding: data, as: UTF8.self)
        }
    }
#endif
