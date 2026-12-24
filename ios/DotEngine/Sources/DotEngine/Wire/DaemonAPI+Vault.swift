import Foundation

// The vault routes Settings › Access › Passwords reads and writes (item 621's `routes_vaultitems.py`), as the web's `views/vault.js`
// calls them. The phone has no call for `…/reveal` (the Mac's own page alone), the CSV import or the card photo: those
// are the Mac's. Each call is made once; the page that made it shows the failure and its Retry.

extension DaemonAPI {
    /// Every item of the vault, by label, with how many there are of each kind: no secret among them.
    public func vaultItems() async throws(DaemonRequestError) -> VaultListing { try await get("/api/vault/items", query: []) }

    /// Keeps a new item: its secrets in the Mac's Keychain, its record in the daemon's database.
    public func addVaultItem(_ draft: VaultDraft) async throws(DaemonRequestError) -> VaultItem {
        try await send("POST", "/api/vault/items", body: Self.json(draft))
    }

    /// Changes an item: what the draft leaves out (`nil`) stays as it is.
    public func changeVaultItem(_ id: String, _ draft: VaultDraft) async throws(DaemonRequestError) -> VaultItem {
        try await send("PUT", "/api/vault/items/\(id)", body: Self.json(draft))
    }

    /// Removes an item: its Keychain item and its record.
    public func removeVaultItem(_ id: String) async throws(DaemonRequestError) -> VaultRemoved {
        try await send("DELETE", "/api/vault/items/\(id)", body: nil)
    }

    /// The keys kept from secret cards (item 4079), no value among them; none from a Mac before it, which has no such
    /// route and answers 404.
    public func savedKeys() async throws(DaemonRequestError) -> [SavedKey] {
        do throws(DaemonRequestError) {
            let list: SavedKeyList = try await get("/api/vault/keys", query: [])
            return list.keys
        } catch {
            guard error.statusCode == 404 else { throw error }
            return []
        }
    }

    /// Deletes a kept key: its value in the Keychain, its record and every chat's hold that came from it.
    public func removeSavedKey(_ id: String) async throws(DaemonRequestError) -> VaultRemoved {
        try await send("DELETE", "/api/vault/keys/\(id)", body: nil)
    }
}
