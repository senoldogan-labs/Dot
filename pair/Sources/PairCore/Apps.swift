import Foundation

// What "Connected apps" (item 3881) reads from `GET /api/mcp/servers` and what it sends. The engine gives no key back.

/// Where an app stands, as the engine says it.
public enum AppState: String, Decodable, Equatable, Sendable {
    case ready, disabled, trying
    case leftOut = "left_out"
    case signingIn = "signing_in"
}

/// Where an app is set up. Only one added here or taken from another program of the Mac can be removed here.
public enum AppOrigin: String, Decodable, Equatable, Sendable {
    case config, plugin, elsewhere, connected, builtin
}

/// One app Dot has: `address` is its URL or command with any key in it cut out, `service` the catalogue's id.
public struct ConnectedApp: Decodable, Equatable, Sendable, Identifiable {
    public let name: String
    public let origin: AppOrigin
    public let address: String
    public let service: String?
    public let state: AppState
    public let tools: [String]
    public let error: String?
    public let link: String?
    public let signsIn: Bool
    public var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name, origin, address, service, state, tools, error, link
        case signsIn = "signs_in"
    }

    public init(
        name: String, origin: AppOrigin, address: String, service: String?, state: AppState, tools: [String],
        error: String?, link: String?, signsIn: Bool
    ) {
        self.name = name
        self.origin = origin
        self.address = address
        self.service = service
        self.state = state
        self.tools = tools
        self.error = error
        self.link = link
        self.signsIn = signsIn
    }
}

/// One thing a service asks the owner for: a key, a token, an address.
public struct AppSecret: Decodable, Equatable, Sendable {
    public let name: String
    public let label: String
    public let help: String?

    public init(name: String, label: String, help: String?) {
        self.name = name
        self.label = label
        self.help = help
    }
}

/// A service of the catalogue: reached at `url` or started by `command` on this Mac. `phone` says a phone may add it.
public struct AppService: Decodable, Equatable, Sendable, Identifiable {
    public let id: String
    public let name: String
    public let does: String
    public let url: String?
    public let command: String?
    public let secrets: [AppSecret]
    public let signsIn: Bool
    public let added: Bool
    public let setup: String?
    public let phone: Bool

    enum CodingKeys: String, CodingKey {
        case id, name, does, url, command, secrets, added, setup, phone
        case signsIn = "signs_in"
    }

    public init(
        id: String, name: String, does: String, url: String?, command: String?, secrets: [AppSecret], signsIn: Bool,
        added: Bool, setup: String?, phone: Bool
    ) {
        self.id = id
        self.name = name
        self.does = does
        self.url = url
        self.command = command
        self.secrets = secrets
        self.signsIn = signsIn
        self.added = added
        self.setup = setup
        self.phone = phone
    }
}

public struct AppListing: Decodable, Equatable, Sendable {
    public let servers: [ConnectedApp]
    public let services: [AppService]

    public init(servers: [ConnectedApp], services: [AppService]) {
        self.servers = servers
        self.services = services
    }
}

/// The apps the owner has, without those that come with Dot.
public func addedApps(_ listing: AppListing) -> [ConnectedApp] {
    listing.servers.filter { $0.origin != .builtin }
}

/// Whether adding an app called `name` puts it in the place of one the owner has; the engine trims the name as here.
public func replacesAnApp(_ name: String, in listing: AppListing) -> Bool {
    let called: String = name.trimmingCharacters(in: .whitespacesAndNewlines)
    return addedApps(listing).contains { $0.name == called }
}

/// The services only this Mac can add and that are not added yet: a phone adds the others itself.
public func servicesForThisMac(_ listing: AppListing) -> [AppService] {
    listing.services.filter { !$0.phone && !$0.added }
}

/// The catalogue's service of the app called `name`: the one the engine names for an added app, and the one of that
/// name while none is added.
public func service(named name: String, in listing: AppListing) -> AppService? {
    let app: ConnectedApp? = listing.servers.first { $0.name == name }
    guard let id: String = app == nil ? name : app?.service else { return nil }
    return listing.services.first { $0.id == id }
}

public func appsState(_ listing: AppListing) -> SetupState {
    let apps: [ConnectedApp] = addedApps(listing)
    if apps.contains(where: { $0.state == .leftOut || $0.state == .signingIn }) { return .needsYou }
    return apps.contains { $0.state == .ready } ? .on : .off
}

/// Whether what was typed in the search box is in one of `texts`; an empty box finds everything.
public func found(_ search: String, in texts: [String]) -> Bool {
    let words: String = search.trimmingCharacters(in: .whitespaces)
    return words.isEmpty || texts.contains { $0.localizedStandardContains(words) }
}

public func removable(_ app: ConnectedApp) -> Bool {
    app.origin == .connected || app.origin == .elsewhere
}

/// Whether the engine tries the app again with what it keeps.
public func reconnectable(_ app: ConnectedApp) -> Bool {
    (app.origin == .connected || (app.origin == .config && app.signsIn)) && (app.state == .ready || app.state == .leftOut)
}

/// Whether `typed` is a server's web address; anything else is a command this Mac runs, as the engine reads it.
public func isWebAddress(_ typed: String) -> Bool {
    let text: String = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    return text.hasPrefix("http://") || text.hasPrefix("https://")
}

/// The sign-in page to open in the browser: https anywhere, http only on this Mac itself.
public func signInPage(_ link: String) -> URL? {
    guard let page: URL = URL(string: link), let host: String = page.host() else { return nil }
    let local: Bool = host == "127.0.0.1" || host == "localhost"
    return page.scheme == "https" || (page.scheme == "http" && local) ? page : nil
}

/// `words` with every value that was sent cut out, however the other side came to repeat it.
public func hiding(_ secrets: [String], in words: String) -> String {
    let sent: [String] = secrets.flatMap { [$0, $0.trimmingCharacters(in: .whitespacesAndNewlines)] }
    return sent.filter { !$0.allSatisfy(\.isWhitespace) }.sorted { $0.count > $1.count }
        .reduce(words) { $0.replacingOccurrences(of: $1, with: "•••") }
}

/// `POST /api/mcp/servers` for a service of the catalogue, with what it asks for.
public struct ServiceAdd: Encodable, Sendable {
    public let service: String
    public let secrets: [String: String]
    public let origin: String

    public init(service: String, secrets: [String: String], origin: String) {
        self.service = service
        self.secrets = secrets
        self.origin = origin
    }
}

/// The OAuth client the owner registered for a server added by its address.
public struct OwnClient: Encodable, Equatable, Sendable {
    public let id: String
    public let secret: String?
    public let scopes: [String]

    enum CodingKeys: String, CodingKey {
        case id = "client_id"
        case secret = "client_secret"
        case scopes
    }

    public init(id: String, secret: String?, scopes: [String]) {
        self.id = id
        self.secret = secret
        self.scopes = scopes
    }

    /// The engine asks for `client_secret` by name, `null` for a client that has none.
    public func encode(to encoder: any Encoder) throws {
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode(id, forKey: .id)
        try fields.encode(secret, forKey: .secret)
        try fields.encode(scopes, forKey: .scopes)
    }
}

/// `POST /api/mcp/servers` for a server of the owner's own: a web address or a command line.
public struct ServerAdd: Encodable, Sendable {
    public let name: String
    public let address: String
    public let client: OwnClient?
    public let origin: String

    public init(name: String, address: String, client: OwnClient?, origin: String) {
        self.name = name
        self.address = address
        self.client = client
        self.origin = origin
    }
}
