import Foundation
import PairCore

/// The calls of "Connected apps" (item 3881): routes the engine takes with the installation's token from this Mac. A key
/// is put into one request's body and kept nowhere.
extension EngineClient {
    func apps() async throws -> AppListing {
        try decode(AppListing.self, try await send("GET", "api/mcp/servers", json: nil, wait: 30), "api/mcp/servers")
    }

    /// The engine tries the server before it answers: at most about 20 seconds, then it goes on by itself.
    private func add(_ body: some Encodable) async throws -> ConnectedApp {
        let path: String = "api/mcp/servers"
        return try decode(
            ConnectedApp.self, try await send("POST", path, json: try JSONEncoder().encode(body), wait: 90), path
        )
    }

    func addService(_ id: String, secrets: [String: String]) async throws -> ConnectedApp {
        try await add(ServiceAdd(service: id, secrets: secrets, origin: origin))
    }

    func addServer(name: String, address: String, client: OwnClient?) async throws -> ConnectedApp {
        try await add(ServerAdd(name: name, address: address, client: client, origin: origin))
    }

    /// Tries an app again, or signs in to it again, with what the engine keeps.
    func connectApp(_ name: String) async throws -> ConnectedApp {
        let path: String = "api/mcp/servers/\(name)/connect"
        let body: Data = try JSONEncoder().encode(["origin": origin])
        return try decode(ConnectedApp.self, try await send("POST", path, json: body, wait: 90), path)
    }

    func removeApp(_ name: String) async throws -> AppListing {
        let path: String = "api/mcp/servers/\(name)"
        return try decode(AppListing.self, try await send("DELETE", path, json: nil, wait: 60), path)
    }
}
