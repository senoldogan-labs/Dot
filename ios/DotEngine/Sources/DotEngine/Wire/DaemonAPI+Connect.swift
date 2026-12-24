import Foundation

// The Connectors routes the Connect apps sheet reads and writes (item 1861). Each call is made once; the sheet shows a
// failure with its Retry. A service of the list the daemon lets a phone add is added from here by its name, with the
// secrets it names when it takes some (items 2459 and 4010), and signed in to in the phone's sign-in sheet when it
// signs in, which comes back to the daemon at this phone's address of it; any other connected app, an official sign-in
// and 1Password's token are added on the Mac alone (the daemon refuses a phone's key there). A secret typed here is
// sent in that one request and kept nowhere on the phone.

/// `POST /api/mcp/servers` for a service of the list (items 2459 and 4010): its name, the secrets typed for it, the origin the sign-in comes back to
/// (this phone's address of the daemon) and Dot Next's own address after it (`back`). The daemon's model names every
/// field, so the absent ones are sent as `null`.
private struct McpServiceAdd: Encodable {
    let service: String
    let secrets: [String: String]
    let origin: String

    enum CodingKeys: String, CodingKey {
        case service, name, address, origin, back, secrets
    }

    func encode(to encoder: any Encoder) throws {
        var container: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(service, forKey: .service)
        try container.encodeNil(forKey: .name)
        try container.encodeNil(forKey: .address)
        try container.encode(origin, forKey: .origin)
        try container.encode(McpBack.app, forKey: .back)
        try container.encode(secrets, forKey: .secrets)
    }
}

/// `POST /api/mcp/servers/challenge` (item 3511): the one-use challenge this phone signs with Face ID.
private struct McpAddChallengeBody: Encodable { let name: String; let address: String }

public struct McpAddChallenge: Decodable, Sendable {
    public let nonce: String
    public let expiresAt: Int
    public let message: String

    enum CodingKeys: String, CodingKey { case nonce, message; case expiresAt = "expires_at" }
}
/// `POST /api/mcp/servers` by address (item 3511): the name and https address, the challenge answered and its
/// Face ID signature; no service, key or client.
private struct McpAddressAdd: Encodable {
    let name: String; let address: String; let origin: String; let back: McpBack = .app
    let nonce: String; let expiresAt: Int; let signature: String
    enum CodingKeys: String, CodingKey { case name, address, origin, back, nonce, signature; case expiresAt = "expires_at" }
}

/// `POST /api/plugin-servers/{name}/approve` (item 3735): the digest of what was shown, the second it was signed and
/// this phone's Face ID signature over both.
private struct McpPluginApproval: Encodable {
    let digest: String
    let at: Int
    let signature: String
}

/// What this phone signs with Face ID to approve a plugin's server: the daemon's `plugin_server_message`.
public func pluginServerApprovalMessage(at: Int, digest: String) -> Data {
    Data("dot-plugin-server:v1:\(at):\(digest)".utf8)
}

/// `POST /api/mcp/servers/{name}/connect` (item 2459).
private struct McpServerReconnect: Encodable {
    let origin: String
    let back: McpBack
}

/// Where the daemon sends the sign-in sheet once the code is back: Dot Next's own address (`dotnext://`), which ends it.
private enum McpBack: String, Encodable {
    case app
}

/// The scheme of the address a sign-in started here comes back to (`APP_RETURN` of the daemon's `routes_mcp.py`).
public let signInReturnScheme: String = "dotnext"

private struct McpPromptRequest: Encodable {
    let server: String
    let name: String
    let arguments: [String: String]
}

private struct McpPromptDraft: Decodable {
    let text: String
}

extension DaemonAPI {
    public func expandPrompt(_ starter: PalettePrompt, arguments: [String: String]) async throws(DaemonRequestError) -> String {
        let request: McpPromptRequest = McpPromptRequest(server: starter.server, name: starter.prompt.name, arguments: arguments)
        let draft: McpPromptDraft = try await send("POST", "/api/mcp/prompts/expand", body: Self.json(request))
        return draft.text
    }

    /// `GET /api/connections`: where each Mac application, synced folder and application of the web stands (the
    /// welcome of an empty Dot reads Google's, item 2185).
    public func connections() async throws(DaemonRequestError) -> ConnectionsView { try await get("/api/connections", query: []) }

    /// Everything the sheet reads, asked together.
    public func connectSources() async throws(DaemonRequestError) -> ConnectSources {
        async let plugins: Result<PluginsView, DaemonRequestError> = result { () throws(DaemonRequestError) in try await get("/api/plugins", query: []) }
        async let connections: Result<ConnectionsView, DaemonRequestError> = result { () throws(DaemonRequestError) in try await get("/api/connections", query: []) }
        async let servers: Result<McpServersView, DaemonRequestError> = result { () throws(DaemonRequestError) in try await mcpServers() }
        async let vault: Result<VaultStateView, DaemonRequestError> = result { () throws(DaemonRequestError) in try await get("/api/vault", query: []) }
        async let providers: Result<[AccountProviderView], DaemonRequestError> = result { () throws(DaemonRequestError) in try await get("/api/accounts", query: []) }
        return ConnectSources(
            plugins: try await plugins.get().plugins, connections: try await connections.get(), servers: try await servers.get(), vault: try await vault.get(),
            providers: try await providers.get())
    }

    /// `POST /api/connections/{app}`: the step of a Mac application, a synced folder or an application of the web,
    /// taken on the Mac (macOS asks there, or the sign-in page opens in Dot's browser there).
    public func takeConnectionStep(app: String) async throws(DaemonRequestError) -> ConnectionView {
        try await send("POST", "/api/connections/\(app)", body: nil)
    }

    /// `POST /api/mcp/servers` (items 2459 and 4010): adds the service `id` of the list with the `secrets` typed for it
    /// (none when it takes none, or the Mac holds them already), which the daemon tries at once; the answer's `link` is
    /// the authorization server's page once its server asks for a sign-in.
    public func addMcpService(_ id: String, secrets: [String: String]) async throws(DaemonRequestError) -> McpServerView {
        try await send("POST", "/api/mcp/servers", body: Self.json(McpServiceAdd(service: id, secrets: secrets, origin: originWord)))
    }

    /// `POST /api/mcp/servers/challenge` (item 3511): the challenge to sign to add `name` at `address`.
    public func mcpAddChallenge(name: String, address: String) async throws(DaemonRequestError) -> McpAddChallenge {
        try await send("POST", "/api/mcp/servers/challenge", body: Self.json(McpAddChallengeBody(name: name, address: address)))
    }

    /// `POST /api/mcp/servers` (item 3511): adds `name` at the https `address`, answering `challenge` signed.
    public func addMcpServer(name: String, address: String, challenge: McpAddChallenge, signature: String) async throws(DaemonRequestError) -> McpServerView {
        let body: McpAddressAdd = McpAddressAdd(
            name: name, address: address, origin: originWord, nonce: challenge.nonce, expiresAt: challenge.expiresAt, signature: signature)
        return try await send("POST", "/api/mcp/servers", body: Self.json(body))
    }

    /// `POST /api/mcp/servers/{name}/connect` (item 2459): tries the server `name` again, signing in to it once more
    /// when it asks.
    public func connectMcpServerAgain(_ name: String) async throws(DaemonRequestError) -> McpServerView {
        try await send("POST", "/api/mcp/servers/\(name)/connect", body: Self.json(McpServerReconnect(origin: originWord, back: .app)))
    }

    /// `GET /api/mcp/servers`.
    public func mcpServers() async throws(DaemonRequestError) -> McpServersView {
        // With this phone's address: the daemon then says which address to register for a sign-in started here.
        try await get("/api/mcp/servers", query: [URLQueryItem(name: "origin", value: originWord)])
    }

    /// `POST /api/plugin-servers/{name}/approve`: the owner's yes to the waiting server as it was shown, which the
    /// daemon starts at once; answers with the listing.
    public func approvePluginServer(_ waiting: McpWaitingView, at: Int, signature: String) async throws(DaemonRequestError) -> McpServersView {
        let approval: McpPluginApproval = McpPluginApproval(digest: waiting.digest, at: at, signature: signature)
        return try await send("POST", "/api/plugin-servers/\(waiting.server)/approve", body: Self.json(approval))
    }

    /// This phone's address of the daemon as a page's origin (`https://<name>`, no slash after it), which the daemon
    /// checks against its `[server] reach`.
    private var originWord: String {
        let word: String = host.origin.absoluteString
        return word.hasSuffix("/") ? String(word.dropLast()) : word
    }

    /// `DELETE /api/mcp/servers/{name}`: its tools leave the runs that start after, and Dot forgets its sign-in.
    public func removeMcpServer(_ name: String) async throws(DaemonRequestError) -> McpServersView {
        try await send("DELETE", "/api/mcp/servers/\(name)", body: nil)
    }

    /// Every action of a connected app, and those Dot is offered (item 3858); the Mac asks the app itself.
    public func offeredActions(of server: String) async throws(DaemonRequestError) -> OfferedActions {
        try await get("/api/mcp/servers/\(server)/offered", query: [])
    }

    /// Offers Dot the actions `names` of the app alone and connects it again with them; none is refused.
    public func chooseActions(_ names: [String], of server: String) async throws(DaemonRequestError) -> McpServerView {
        try await send("PUT", "/api/mcp/servers/\(server)/allow", body: Self.json(ActionChoice(tools: names)))
    }

    /// `PUT /api/mcp/servers/{name}/read-only` (item 2113): GitHub's server offers its read tools alone (`on`), or all of
    /// them again, to the runs that start after. The daemon lets a phone switch it on, and not off (item 678).
    public func setMcpReadOnly(_ name: String, on: Bool) async throws(DaemonRequestError) -> McpServerView {
        try await send("PUT", "/api/mcp/servers/\(name)/read-only", body: Self.json(McpReadOnlyChange(on: on)))
    }

    /// `PUT /api/mcp/servers/{name}/switch` (items 583 and 3397): switches a server that comes with Dot on or off,
    /// writes `[builtin_mcp]`, and answers with the updated listing.
    public func setMcpServerSwitch(_ name: String, on: Bool) async throws(DaemonRequestError) -> McpServersView {
        try await send("PUT", "/api/mcp/servers/\(name)/switch", body: Self.json(McpServerSwitch(on: on)))
    }

    /// `DELETE /api/vault`: Dot forgets 1Password's service account token.
    public func disconnectVault() async throws(DaemonRequestError) -> VaultStateView { try await send("DELETE", "/api/vault", body: nil) }

    /// `DELETE /api/accounts/{provider}/{address}`: the account is signed out.
    public func signOut(provider: String, address: String) async throws(DaemonRequestError) -> SignedOutView {
        try await send("DELETE", "/api/accounts/\(provider)/\(address)", body: nil)
    }
}

/// The outcome of `work` as a value, so that several calls can be asked at once and their first failure thrown.
private func result<Value: Sendable>(_ work: () async throws(DaemonRequestError) -> Value) async -> Result<Value, DaemonRequestError> {
    do throws(DaemonRequestError) {
        return .success(try await work())
    } catch {
        return .failure(error)
    }
}
