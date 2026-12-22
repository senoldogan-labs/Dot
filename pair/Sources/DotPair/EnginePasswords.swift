import Foundation
import PairCore

/// The calls of "Saved passwords" (item 3881): routes of Dot's vault the engine takes with the installation's token
/// from this Mac. A password comes back in one answer and goes nowhere but the window.
extension EngineClient {
    func savedRecords() async throws -> [VaultRecord] {
        let path: String = "api/vault/items"
        return try decode(VaultList.self, try await send("GET", path, json: nil, wait: 30), path).items
    }

    /// A long export is written to the Keychain row by row: minutes, not seconds.
    func importPasswords(csv: String) async throws -> ImportReport {
        let path: String = "api/vault/items/import"
        let json: Data = try JSONEncoder().encode(["csv": csv])
        return try decode(ImportReport.self, try await send("POST", path, json: json, wait: 600), path)
    }

    func password(of id: String) async throws -> String {
        struct Revealed: Decodable { let value: String }
        let path: String = "api/vault/items/\(id)/reveal"
        let json: Data = try JSONEncoder().encode(["part": "password"])
        return try decode(Revealed.self, try await send("POST", path, json: json, wait: 60), path).value
    }

    /// Says a password is on the screen, so that Dot's screenshots leave its own windows out for 30 seconds from now.
    func noteShown() async throws {
        let json: Data = try JSONEncoder().encode(["answer_after_s": 0])
        _ = try await send("POST", "api/vault/shown", json: json, wait: 5)
    }
}
