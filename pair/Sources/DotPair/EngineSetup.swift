import Foundation
import PairCore

/// The calls of "Set up on this Mac" (item 3859): routes the engine takes with the installation's token from this Mac
/// alone. A secret is put into one request and kept nowhere.
extension EngineClient {
    private func read<T: Decodable>(_ type: T.Type, _ path: String) async throws -> T {
        try decode(type, try await send("GET", path, json: nil, wait: 30), path)
    }

    private func post<T: Decodable>(_ type: T.Type, _ path: String, json: Data?, wait: TimeInterval) async throws -> T {
        try decode(type, try await send("POST", path, json: json, wait: wait), path)
    }

    func accounts() async throws -> [MailProvider] {
        try await read([MailProvider].self, "api/accounts")
    }

    func startSignIn(provider: String) async throws -> SignInLink {
        try await post(SignInLink.self, "api/accounts/\(provider)/start", json: nil, wait: 30)
    }

    /// Signs `address` in again with the scopes that write its drafts and send them.
    func startDrafts(provider: String, address: String) async throws -> SignInLink {
        try await post(SignInLink.self, "api/accounts/\(provider)/\(address)/drafts", json: nil, wait: 30)
    }

    func vault() async throws -> VaultFacts {
        try await read(VaultFacts.self, "api/vault")
    }

    /// The 1Password app asks the owner, and the engine runs `op` a few times: minutes, not seconds.
    func connectVault() async throws -> VaultFacts {
        try await post(VaultFacts.self, "api/vault/connect", json: nil, wait: 600)
    }

    func useVaultKey(_ key: String) async throws -> VaultFacts {
        try await post(VaultFacts.self, "api/vault/token", json: try JSONEncoder().encode(["token": key]), wait: 120)
    }

    func messages() async throws -> MessagesFacts {
        try await read(ChannelsFacts.self, "api/channels").imessage
    }

    private func changeMessages(_ step: String, json: Data?, wait: TimeInterval) async throws -> MessagesFacts {
        try await post(ChannelsFacts.self, "api/channels/imessage/\(step)", json: json, wait: wait).imessage
    }

    func switchMessages(on: Bool) async throws -> MessagesFacts {
        try await changeMessages("switch", json: try JSONEncoder().encode(["on": on]), wait: 30)
    }

    /// Messages sends the code, started first when it does not run.
    func sendMessagesCode(handle: String) async throws -> MessagesFacts {
        try await changeMessages("code", json: try JSONEncoder().encode(["handle": handle]), wait: 120)
    }

    func confirmMessagesCode(_ code: String) async throws -> MessagesFacts {
        try await changeMessages("confirm", json: try JSONEncoder().encode(["code": code]), wait: 30)
    }

    func removeMessagesHandle(_ handle: String) async throws -> MessagesFacts {
        try await changeMessages("remove", json: try JSONEncoder().encode(["handle": handle]), wait: 30)
    }

    /// Shows macOS's Automation question; the engine waits a minute for the answer.
    func askAutomation() async throws -> MessagesFacts {
        try await changeMessages("check", json: nil, wait: 90)
    }

    /// Shows a pane of System Settings > Privacy & Security.
    func openPane(_ pane: String) async throws {
        _ = try await send("POST", "api/desktop/permissions/open", json: try JSONEncoder().encode(["pane": pane]), wait: 30)
    }

    func talk() async throws -> TalkFacts {
        try await read(TalkFacts.self, "api/voice/talk")
    }

    func switchTalk(live: Bool) async throws -> TalkFacts {
        let json: Data = try JSONEncoder().encode(["live": live])
        return try decode(TalkFacts.self, try await send("PUT", "api/voice/talk", json: json, wait: 30), "api/voice/talk")
    }
}
