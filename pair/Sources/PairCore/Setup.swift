import Foundation

// What "Set up on this Mac" (item 3859) reads from the engine. None of these holds a password, a token or a code.

/// What a thing of the list is in, said beside its row.
public enum SetupState: Equatable, Sendable {
    case signedIn, on, needsYou, off
}

/// One account of `GET /api/accounts`: its address, whether its sign-in allowed drafts and sending, and when it was
/// signed in last, which is all a sign-in again changes.
public struct MailAccount: Decodable, Equatable, Sendable, Identifiable {
    public let address: String
    public let drafts: Bool
    public let connectedAt: Double
    public var id: String { address }

    enum CodingKeys: String, CodingKey {
        case address, drafts
        case connectedAt = "connected_at"
    }

    public init(address: String, drafts: Bool, connectedAt: Double) {
        self.address = address
        self.drafts = drafts
        self.connectedAt = connectedAt
    }
}

/// Google or Microsoft: whether the owner's own sign-in client is saved, under which names, and who is signed in.
public struct MailProvider: Decodable, Equatable, Sendable, Identifiable {
    public let id: String
    public let name: String
    public let configured: Bool
    public let clientNames: [String]
    public let accounts: [MailAccount]

    enum CodingKeys: String, CodingKey {
        case id, name, configured, accounts
        case clientNames = "client_names"
    }

    public init(id: String, name: String, configured: Bool, clientNames: [String], accounts: [MailAccount]) {
        self.id = id
        self.name = name
        self.configured = configured
        self.clientNames = clientNames
        self.accounts = accounts
    }
}

/// The engine does not keep that a sign-in ran out, so mail never says it needs the owner: signed in, or off.
public func mailState(_ providers: [MailProvider]) -> SetupState {
    providers.contains { !$0.accounts.isEmpty } ? .signedIn : .off
}

/// One vault the service account reads.
public struct VaultBox: Decodable, Equatable, Sendable {
    public let name: String
    public let logins: Int

    public init(name: String, logins: Int) {
        self.name = name
        self.logins = logins
    }
}

/// `GET /api/vault`: whether `op` and 1Password's app are here, whether Dot keeps a key, and what that key reads.
public struct VaultFacts: Decodable, Equatable, Sendable {
    public let cli: String?
    public let app: Bool
    public let connected: Bool
    public let vaults: [VaultBox]
    public let error: String?

    public init(cli: String?, app: Bool, connected: Bool, vaults: [VaultBox], error: String?) {
        self.cli = cli
        self.app = app
        self.connected = connected
        self.vaults = vaults
        self.error = error
    }
}

/// A kept key that reads no vault, or that could not be read with, needs the owner.
public func vaultState(_ vault: VaultFacts) -> SetupState {
    if !vault.connected { return .off }
    return vault.error != nil || vault.vaults.isEmpty ? .needsYou : .signedIn
}

/// Whether the program that runs Dot may read Messages' database (Full Disk Access).
public enum MessagesAccess: String, Decodable, Equatable, Sendable {
    case granted, missing
    case noDatabase = "no_database"
}

/// What macOS says of that program controlling Messages (Automation).
public enum AutomationAnswer: String, Decodable, Equatable, Sendable {
    case allowed, refused, unknown
    case notAsked = "not_asked"
    case notOpen = "not_open"
}

/// A code sent to `handle`, waiting to be typed back.
public struct Verifying: Decodable, Equatable, Sendable {
    public let handle: String

    public init(handle: String) {
        self.handle = handle
    }
}

/// The iMessage channel as `GET /api/channels` says it stands.
public struct MessagesFacts: Decodable, Equatable, Sendable {
    public let on: Bool
    public let handles: [String]
    public let verifying: Verifying?
    public let database: MessagesAccess
    public let automation: AutomationAnswer
    public let problem: String?
    /// The program macOS holds responsible for Dot: what to switch on in System Settings.
    public let program: String?

    public init(
        on: Bool, handles: [String], verifying: Verifying?, database: MessagesAccess, automation: AutomationAnswer,
        problem: String?, program: String?
    ) {
        self.on = on
        self.handles = handles
        self.verifying = verifying
        self.database = database
        self.automation = automation
        self.problem = problem
        self.program = program
    }
}

/// `GET /api/channels` and what every change of a channel answers.
public struct ChannelsFacts: Decodable, Equatable, Sendable {
    public let imessage: MessagesFacts
}

/// A channel switched on needs the owner while a number, a grant or anything the engine names is missing. Messages
/// not running, or macOS not answering, is no missing grant.
public func messagesState(_ messages: MessagesFacts) -> SetupState {
    if !messages.on { return .off }
    let blocked: Bool =
        messages.handles.isEmpty || messages.database != .granted || messages.automation == .notAsked
        || messages.automation == .refused || messages.problem != nil
    return blocked ? .needsYou : .on
}

/// Why Talk to Dot cannot start (`GET /api/voice/talk`).
public enum TalkRefusal: String, Decodable, Equatable, Sendable {
    case off, unavailable, talking
    case missingKey = "missing_key"
    case unsafeEnvironment = "unsafe_environment"
}

public struct TalkFacts: Decodable, Equatable, Sendable {
    public let live: Bool
    public let refusal: TalkRefusal?

    public init(live: Bool, refusal: TalkRefusal?) {
        self.live = live
        self.refusal = refusal
    }
}

/// A call under way (`talking`) is Talk at work, not something to fix. Switched on where the voice cannot run, it asks
/// for the owner, as its switch stands on.
public func talkState(_ talk: TalkFacts) -> SetupState {
    guard talk.live else { return .off }
    return talk.refusal == nil || talk.refusal == .talking ? .on : .needsYou
}

/// The provider's page a sign-in starts on.
public struct SignInLink: Decodable, Equatable, Sendable {
    public let link: String

    public init(link: String) {
        self.link = link
    }
}

/// The engine's own sentence of a refusal (`{"message": …}`); `nil` for a body that is not the engine's.
public func engineMessage(body: String) -> String? {
    struct Said: Decodable { let message: String }
    return try? JSONDecoder().decode(Said.self, from: Data(body.utf8)).message
}

/// The page of Tailscale's own site that turns on what a step lacks, from a refusal's context (`{"context": {"link":
/// …}}`); `nil` without one, and for a page of anyone else.
public func tailscalePage(body: String) -> URL? {
    struct Refusal: Decodable {
        struct Context: Decodable { let link: String }
        let context: Context
    }
    guard let refusal: Refusal = try? JSONDecoder().decode(Refusal.self, from: Data(body.utf8)),
          let page: URL = URL(string: refusal.context.link), page.scheme == "https", let host: String = page.host(),
          host == "tailscale.com" || host.hasSuffix(".tailscale.com")
    else { return nil }
    return page
}
