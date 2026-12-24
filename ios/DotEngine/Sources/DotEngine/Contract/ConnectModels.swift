import Foundation

// The routes of the web's Connect apps (items 316 and 542) as the phone's Connect apps sheet reads them (item 1861).
// Kinds, states and steps stay strings: a daemon that adds one breaks nothing, and the catalogue
// (`connectApps`) treats a word it does not know as nothing to take.

/// A way Dot reaches a service (`connections/directory.py` `PluginWayView`): `kind` is `mcp`, `mac`, `folder`, `web`
/// or `vault`, `ref` its entry in that catalogue; `how`, `data` and `does` are the catalogue's words.
public struct PluginWayView: Codable, Sendable, Hashable {
    public let kind: String
    public let ref: String
    public let how: String
    public let data: String
    public let does: String

    public init(kind: String, ref: String, how: String, data: String, does: String) {
        self.kind = kind
        self.ref = ref
        self.how = how
        self.data = data
        self.does = does
    }
}

/// A listing of `GET /api/plugins`: one service, the section it stands in, its mark (`logo`, a file of
/// the packaged logos, else `glyph`, an icon name of the daemon's) and its ways.
public struct PluginView: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let section: String
    public let does: String
    public let logo: String?
    public let glyph: String?
    public let ways: [PluginWayView]

    public init(id: String, name: String, section: String, does: String, logo: String?, glyph: String?, ways: [PluginWayView]) {
        self.id = id
        self.name = name
        self.section = section
        self.does = does
        self.logo = logo
        self.glyph = glyph
        self.ways = ways
    }
}

/// `GET /api/plugins`.
public struct PluginsView: Codable, Sendable, Hashable {
    public let plugins: [PluginView]

    public init(plugins: [PluginView]) { self.plugins = plugins }
}

/// An application of `GET /api/connections` (item 278): `state` where it stands, `step` what sets it up (`ask`,
/// `settings`, `sign_in`, `open_app`; `nil` when there is none to take), `waiting` while macOS asks on the Mac.
public struct ConnectionView: Codable, Sendable, Hashable {
    public let id: String
    public let kind: String
    public let name: String
    public let does: String
    public let state: String
    public let step: String?
    public let waiting: Bool

    public init(id: String, kind: String, name: String, does: String, state: String, step: String?, waiting: Bool) {
        self.id = id
        self.kind = kind
        self.name = name
        self.does = does
        self.state = state
        self.step = step
        self.waiting = waiting
    }
}

/// `GET /api/connections`.
public struct ConnectionsView: Codable, Sendable, Hashable {
    public let apps: [ConnectionView]
    public let browserMode: String
    public let headless: Bool

    public init(apps: [ConnectionView], browserMode: String, headless: Bool) {
        self.apps = apps
        self.browserMode = browserMode
        self.headless = headless
    }

    enum CodingKeys: String, CodingKey {
        case apps, headless
        case browserMode = "browser_mode"
    }
}

public struct McpResourceView: Codable, Sendable, Hashable {
    public let name: String
    public let uri: String
}

public struct McpPromptArgumentView: Codable, Sendable, Hashable {
    public let name: String
    public let description: String?
    public let required: Bool
}

public struct McpPromptView: Codable, Sendable, Hashable {
    public let name: String
    public let description: String?
    public let arguments: [McpPromptArgumentView]
}

public struct PalettePrompt: Codable, Sendable, Hashable {
    public let server: String
    public let prompt: McpPromptView
}

/// What a sign-in with a Google client of the owner's needs of that client (item 4135): `address`, which it has to hold
/// as an authorized redirect URI, `clientsPage`, where it is added, and `refused`: Google said it is not there yet.
public struct McpGoogleReturn: Codable, Sendable, Hashable {
    public let address: String
    public let clientsPage: String
    public let refused: Bool

    enum CodingKeys: String, CodingKey {
        case address, refused
        case clientsPage = "clients_page"
    }
}

/// An MCP server Dot has (`GET /api/mcp/servers`): `origin` where it is set up (`connected` on Connect apps,
/// `elsewhere` from another agent, `config`, `plugin`, `builtin`), `service` the catalogue's service it serves, `state`
/// `ready`, `left_out`, `disabled`, `trying` or `signing_in`. `readOnly` (item 2113): whether GitHub's server, added on
/// Connect apps, is asked for its read tools alone; `nil` for any other server (and from a daemon before it).
public struct McpServerView: Codable, Sendable, Hashable {
    public let name: String
    public let origin: String
    public let service: String?
    public let state: String
    /// Display only: the daemon has already removed keys from URLs and commands.
    public let address: String?
    public let error: String?
    public let readOnly: Bool?
    /// Whether it signs in, and the authorization server's page a sign-in under way waits on (item 2459); `nil` from a
    /// daemon before them, and `link` while no sign-in waits.
    public let signsIn: Bool?
    public let link: String?
    /// While a sign-in on Google's page waits (item 4135); `nil` otherwise, and from a daemon before it.
    public let googleReturn: McpGoogleReturn?

    public let resources: [McpResourceView]?
    public let prompts: [McpPromptView]?
    /// Whether the owner may choose which of its actions Dot is offered (item 3858).
    public let picksTools: Bool?

    public init(
        name: String, origin: String, service: String?, state: String, error: String?, readOnly: Bool?,
        signsIn: Bool? = nil, link: String? = nil, resources: [McpResourceView]? = nil, prompts: [McpPromptView]? = nil, address: String? = nil,
        picksTools: Bool? = nil, googleReturn: McpGoogleReturn? = nil
    ) {
        self.name = name
        self.origin = origin
        self.service = service
        self.state = state
        self.address = address
        self.error = error
        self.readOnly = readOnly
        self.signsIn = signsIn
        self.link = link
        self.resources = resources
        self.prompts = prompts
        self.picksTools = picksTools
        self.googleReturn = googleReturn
    }

    enum CodingKeys: String, CodingKey {
        case name, origin, service, state, address, error, resources, prompts, link
        case readOnly = "read_only"
        case signsIn = "signs_in"
        case picksTools = "picks_tools"
        case googleReturn = "google_return"
    }
}

/// `PUT /api/mcp/servers/{name}/read-only` (item 2113).
struct McpReadOnlyChange: Encodable, Sendable {
    let on: Bool
}

/// `PUT /api/mcp/servers/{name}/switch` (items 583 and 3397).
struct McpServerSwitch: Encodable, Sendable {
    let on: Bool
}

/// A secret a service of the list asks for (items 408 and 4010): what to call it, where its maker makes one, and
/// whether Dot holds a value already (`isSet`). The value is never sent to the phone.
public struct McpSecretView: Codable, Sendable, Hashable, Identifiable {
    public let name: String
    public let label: String
    public let help: String?
    public let isSet: Bool
    /// It stays on the Mac when the app is disconnected (item 4041: the Google client three apps share).
    public let stays: Bool

    public var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name, label, help, stays
        case isSet = "set"
    }

    public init(from decoder: any Decoder) throws {
        let container: KeyedDecodingContainer<CodingKeys> = try decoder.container(keyedBy: CodingKeys.self)
        name = try container.decode(String.self, forKey: .name)
        label = try container.decode(String.self, forKey: .label)
        help = try container.decodeIfPresent(String.self, forKey: .help)
        isSet = try container.decodeIfPresent(Bool.self, forKey: .isSet) ?? false
        stays = try container.decodeIfPresent(Bool.self, forKey: .stays) ?? false
    }
}

/// One step of making the OAuth client a service signs in with (item 4010): what to do, the page where it is done, and
/// whether the address a sign-in comes back to is pasted there.
public struct McpServiceStep: Codable, Sendable, Hashable {
    public let text: String
    public let link: String?
    public let redirect: Bool
}

/// A service of the MCP catalogue, the part the sheet reads: whether a server of the config or of a plugin holds its
/// name already (`added`), whether this phone adds it by its name alone (`phone`, item 2459) or with the secrets it
/// names (`phoneAdd`, item 4010), and what the phone says and asks before it does. A daemon before these items says
/// none of them.
public struct McpServiceView: Codable, Sendable, Hashable {
    public let id: String
    public let added: Bool
    public let phone: Bool
    public let phoneAdd: Bool
    /// Why the Mac alone adds it (`runs_on_mac`, `moves_money`, `signs_in_on_mac`), `nil` for one a phone adds.
    public let macOnly: String?
    public let signsIn: Bool
    public let secrets: [McpSecretView]
    public let notice: String?
    public let steps: [McpServiceStep]
    /// The address to register for a sign-in started from this phone, for a service that takes the owner's client.
    public let redirect: String?
    /// The service's page of the clients the owner already made (item 4041).
    public let ownClientPage: String?

    enum CodingKeys: String, CodingKey {
        case id, added, phone, secrets, notice, steps, redirect
        case ownClientPage = "own_client_page"
        case phoneAdd = "phone_add"
        case macOnly = "mac_only"
        case signsIn = "signs_in"
    }

    public init(from decoder: any Decoder) throws {
        let container: KeyedDecodingContainer<CodingKeys> = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        added = try container.decode(Bool.self, forKey: .added)
        phone = try container.decodeIfPresent(Bool.self, forKey: .phone) ?? false
        phoneAdd = try container.decodeIfPresent(Bool.self, forKey: .phoneAdd) ?? false
        macOnly = try container.decodeIfPresent(String.self, forKey: .macOnly)
        signsIn = try container.decodeIfPresent(Bool.self, forKey: .signsIn) ?? false
        secrets = try container.decodeIfPresent([McpSecretView].self, forKey: .secrets) ?? []
        notice = try container.decodeIfPresent(String.self, forKey: .notice)
        steps = try container.decodeIfPresent([McpServiceStep].self, forKey: .steps) ?? []
        redirect = try container.decodeIfPresent(String.self, forKey: .redirect)
        ownClientPage = try container.decodeIfPresent(String.self, forKey: .ownClientPage)
    }
}

/// One `env` or `headers` entry of a plugin's server, its value as written.
public struct McpSettingView: Codable, Sendable, Hashable {
    public let name: String
    public let value: String

    public init(name: String, value: String) {
        self.name = name
        self.value = value
    }
}

/// A plugin's MCP server that waits for the owner's approval (item 3735): the command it runs and the folder it runs
/// in, or the address it calls; what it is given; the secrets it asks for by name; and the `digest` an approval names.
public struct McpWaitingView: Codable, Sendable, Hashable, Identifiable {
    public let server: String
    public let plugin: String
    public let folder: String
    public let command: String?
    public let cwd: String?
    public let url: String?
    public let env: [McpSettingView]
    public let headers: [McpSettingView]
    public let secrets: [String]
    public let digest: String

    public var id: String { server }

    public init(
        server: String, plugin: String, folder: String, command: String?, cwd: String?, url: String?, env: [McpSettingView],
        headers: [McpSettingView], secrets: [String], digest: String
    ) {
        self.server = server
        self.plugin = plugin
        self.folder = folder
        self.command = command
        self.cwd = cwd
        self.url = url
        self.env = env
        self.headers = headers
        self.secrets = secrets
        self.digest = digest
    }
}

/// `GET /api/mcp/servers` (and the answer of `PUT /api/mcp/servers/{name}/switch`, `DELETE /api/mcp/servers/{name}` and
/// `POST /api/plugin-servers/{name}/approve`). `waiting` is empty from a daemon before item 3735.
public struct McpServersView: Codable, Sendable, Hashable {
    public let servers: [McpServerView]
    public let services: [McpServiceView]
    public let waiting: [McpWaitingView]

    public init(servers: [McpServerView], services: [McpServiceView], waiting: [McpWaitingView]) {
        self.servers = servers
        self.services = services
        self.waiting = waiting
    }

    public init(from decoder: any Decoder) throws {
        let container: KeyedDecodingContainer<CodingKeys> = try decoder.container(keyedBy: CodingKeys.self)
        servers = try container.decode([McpServerView].self, forKey: .servers)
        services = try container.decode([McpServiceView].self, forKey: .services)
        waiting = try container.decodeIfPresent([McpWaitingView].self, forKey: .waiting) ?? []
    }
}

/// A vault 1Password's service account reads.
public struct VaultSummary: Codable, Sendable, Hashable {
    public let name: String
    public let logins: Int

    public init(name: String, logins: Int) {
        self.name = name
        self.logins = logins
    }
}

/// `GET /api/vault` (item 493): whether Dot holds a 1Password service account token and what it reads.
public struct VaultStateView: Codable, Sendable, Hashable {
    public let cli: String?
    public let connected: Bool
    public let vaults: [VaultSummary]
    public let error: String?

    public init(cli: String?, connected: Bool, vaults: [VaultSummary], error: String?) {
        self.cli = cli
        self.connected = connected
        self.vaults = vaults
        self.error = error
    }
}

/// An account signed in with a provider's official sign-in (item 422).
public struct SignedInAccount: Codable, Sendable, Hashable {
    public let address: String

    public init(address: String) { self.address = address }
}

/// A provider of `GET /api/accounts` (Google, Microsoft) with its accounts.
public struct AccountProviderView: Codable, Sendable, Hashable {
    public let id: String
    public let name: String
    public let accounts: [SignedInAccount]

    public init(id: String, name: String, accounts: [SignedInAccount]) {
        self.id = id
        self.name = name
        self.accounts = accounts
    }
}

/// `DELETE /api/accounts/{provider}/{address}` (item 1312): whether the provider ended the grant, and where to end it
/// when it did not.
public struct SignedOutView: Codable, Sendable, Hashable {
    public let revoked: Bool
    public let notice: String?
    public let providers: [AccountProviderView]

    public init(revoked: Bool, notice: String?, providers: [AccountProviderView]) {
        self.revoked = revoked
        self.notice = notice
        self.providers = providers
    }
}

/// Everything the Connect apps sheet reads, in one value.
public struct ConnectSources: Sendable, Hashable {
    public let plugins: [PluginView]
    public let connections: ConnectionsView
    public let servers: McpServersView
    public let vault: VaultStateView
    public let providers: [AccountProviderView]

    public init(plugins: [PluginView], connections: ConnectionsView, servers: McpServersView, vault: VaultStateView, providers: [AccountProviderView]) {
        self.plugins = plugins
        self.connections = connections
        self.servers = servers
        self.vault = vault
        self.providers = providers
    }
}
