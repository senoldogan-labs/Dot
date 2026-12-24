import Foundation

// The Connect apps sheet's catalogue (item 1861, PLAN §27): the daemon's listings with where each stands and what the
// phone can do about it, read the way the web's `catalogue.js` reads them. What a phone may start is the daemon's to
// say: a service of the list it marks `phone` or `phone_add` is added from the phone, with its key when it takes one
// (items 2459 and 4010); adding any other connected app (item 678), an official sign-in and 1Password's token
// (`on_this_mac`) are refused to a phone's key, so those finish on the Mac; a Mac application's step (`POST /api/connections/{id}`) is taken from the phone and answered
// on the Mac, where macOS asks or Dot's browser opens.

/// What the phone can do for a service that is not connected.
public enum ConnectAction: Sendable, Hashable {
    /// One of its ways is connected.
    case connected
    /// Its step runs on the Mac and the phone may start it: `POST /api/connections/{app}`.
    case stepOnMac(app: String)
    /// The phone adds its server and signs in to it in a sheet of its own (item 2459): `POST /api/mcp/servers`.
    case signInHere(service: String)
    /// The phone asks for the key, or the OAuth client, that the service takes, and adds its server with it (item
    /// 4010): `POST /api/mcp/servers`.
    case keyHere(service: String)
    /// Its server was added and is left out, and the phone signs in to it again (item 2459):
    /// `POST /api/mcp/servers/{server}/connect`.
    case authorizeHere(server: String)
    /// The daemon takes this from the Mac alone: the owner finishes it there.
    case onMacOnly
    /// Dot tries it now, or macOS asks on the Mac.
    case waiting
    /// None of its ways has a step to take (the application is not installed, a folder does not sync).
    case nothing
}

/// What Disconnect takes away, one each.
public enum ConnectRemoval: Sendable, Hashable {
    /// `DELETE /api/mcp/servers/{name}`: a server added on Connect apps or from another agent of the Mac.
    case server(String)
    /// `DELETE /api/vault`: 1Password's service account token.
    case vault
    /// `DELETE /api/accounts/{provider}/{address}`: an official sign-in.
    case account(provider: String, address: String)
}

/// GitHub's read-only switch (item 2113): its server, and whether it is on.
public struct ReadOnlySwitch: Sendable, Hashable {
    public let server: String
    public let on: Bool

    public init(server: String, on: Bool) {
        self.server = server
        self.on = on
    }
}

/// A server that comes with Dot (`[builtin_mcp]`, items 583 and 3397): its name, whether its switch is on
/// (`state != "disabled"`), whether Dot is starting it, and why it was left out when on.
public struct BuiltinServerSwitch: Sendable, Hashable {
    public let server: String
    public let isOn: Bool
    public let isBusy: Bool
    public let error: String?

    public init(server: String, isOn: Bool, isBusy: Bool = false, error: String? = nil) {
        self.server = server
        self.isOn = isOn
        self.isBusy = isBusy
        self.error = error
    }
}

/// The switch of Dot's built-in `web-research` server (`builtin_mcp.web_research`) from `GET /api/mcp/servers`, or
/// `nil` when its package is absent or another server holds `web-research`.
public func builtinWebResearchSwitch(_ servers: [McpServerView]) -> BuiltinServerSwitch? {
    guard let found = servers.first(where: { $0.name == "web-research" && $0.origin == "builtin" }) else { return nil }
    return BuiltinServerSwitch(
        server: found.name,
        isOn: found.state != "disabled",
        isBusy: found.state == "trying" || found.state == "signing_in",
        error: found.state == "left_out" ? found.error : nil)
}

/// Whether a filtered Connect apps view includes the built-in web research switch: under All or Research when not
/// filtering to connected external apps alone, and matching every search word.
public func matchesBuiltinWebResearch(
    _ builtin: BuiltinServerSwitch?, section: String?, onlyConnected: Bool, query: String, extraWords: [String] = []
) -> Bool {
    guard let builtin, !onlyConnected else { return false }
    if let section, section != "research" { return false }
    let wanted: [String] = searchWords(query)
    guard !wanted.isEmpty else { return true }
    let words: [String] =
        searchWords(builtin.server) + searchWords("web research built in pages sites crawl") + extraWords.flatMap(searchWords)
    return covers(wanted, words)
}

/// A service as the sheet shows it.
public struct ConnectApp: Sendable, Hashable, Identifiable {
    public let id: String
    public let name: String
    public let section: String
    public let does: String
    public let logo: String?
    public let glyph: String?
    public let ways: [PluginWayView]
    public let action: ConnectAction
    /// The phone's own step for its connected app when `action` is not it: GitHub signed in to in Dot's browser is not
    /// GitHub's connected app, and a key can be typed again beside signing in again. `nil` when there is none.
    public let offer: ConnectAction?
    /// Who it is connected as: the accounts signed in, the vaults 1Password reads.
    public let accounts: [String]
    public let removals: [ConnectRemoval]
    /// The read-only switch of its server that runs, GitHub's (item 2113); `nil` for every other.
    public let readOnly: ReadOnlySwitch?

    public init(
        id: String, name: String, section: String, does: String, logo: String?, glyph: String?, ways: [PluginWayView], action: ConnectAction,
        offer: ConnectAction?, accounts: [String], removals: [ConnectRemoval], readOnly: ReadOnlySwitch?
    ) {
        self.id = id
        self.name = name
        self.section = section
        self.does = does
        self.logo = logo
        self.glyph = glyph
        self.ways = ways
        self.action = action
        self.offer = offer
        self.accounts = accounts
        self.removals = removals
        self.readOnly = readOnly
    }

    public var isConnected: Bool { action == .connected }
}

/// The section the web opens on and the sheet shows as Featured (item 1000).
public let featuredSection: String = "popular"
/// How many services Featured shows at most (PLAN §27).
public let featuredLimit: Int = 8

/// The states of an application that mean Dot reaches it (`catalogue.js` `CONNECTED_STATES`).
private let connectedStates: Set<String> = ["allowed", "signed_in", "synced", "lent"]

/// Every listing of `sources` with where it stands, in the daemon's order. `words` says one of the catalogue's
/// sentences in the phone's language.
public func connectApps(_ sources: ConnectSources, words: (String) -> String) -> [ConnectApp] {
    sources.plugins.map { plugin in connectApp(plugin, sources, words) }
}

private func connectApp(_ plugin: PluginView, _ sources: ConnectSources, _ words: (String) -> String) -> ConnectApp {
    let signedIn: [(AccountProviderView, SignedInAccount)] = sources.providers.filter { owns(plugin.ways, provider: $0.id) }
        .flatMap { provider in provider.accounts.map { (provider, $0) } }
    let vaultWay: Bool = plugin.ways.contains { $0.kind == "vault" }
    let vaultNames: [String] = vaultWay && vaultReady(sources.vault) ? sources.vault.vaults.map(\.name) : []
    let connected: Bool = !signedIn.isEmpty || plugin.ways.contains { wayConnected($0, sources) }
    let action: ConnectAction = connected ? .connected : firstAction(plugin.ways, sources)
    return ConnectApp(
        id: plugin.id, name: plugin.name, section: plugin.section, does: words(plugin.does), logo: plugin.logo, glyph: plugin.glyph,
        ways: plugin.ways.map { way in PluginWayView(kind: way.kind, ref: way.ref, how: words(way.how), data: way.data, does: words(way.does)) },
        action: action, offer: offer(plugin.ways, sources, beside: action),
        accounts: signedIn.map(\.1.address) + vaultNames,
        removals: plugin.ways.flatMap { removals($0, sources) } + signedIn.map { ConnectRemoval.account(provider: $0.0.id, address: $0.1.address) },
        readOnly: readOnlySwitch(plugin.ways, sources))
}

/// The read-only switch of the first server of `ways` that runs and has one (GitHub's, item 2113).
private func readOnlySwitch(_ ways: [PluginWayView], _ sources: ConnectSources) -> ReadOnlySwitch? {
    for way in ways where way.kind == "mcp" {
        if let found = server(way, sources), found.state == "ready", let on = found.readOnly { return ReadOnlySwitch(server: found.name, on: on) }
    }
    return nil
}

/// Whether the provider `provider` of the official sign-ins (`google`, `microsoft`) is the service of `ways`: the one
/// that reaches it in Dot's browser under the same id (Google's `web:google`, Microsoft 365's `web:microsoft`), never a
/// service whose id merely begins like it (Microsoft Learn, `mcp:microsoft-learn`).
private func owns(_ ways: [PluginWayView], provider: String) -> Bool {
    ways.contains { $0.kind == "web" && $0.ref == provider }
}

private func vaultReady(_ vault: VaultStateView) -> Bool {
    vault.connected && vault.error == nil && !vault.vaults.isEmpty
}

private func server(_ way: PluginWayView, _ sources: ConnectSources) -> McpServerView? {
    sources.servers.servers.first { $0.service == way.ref }
}

private func application(_ way: PluginWayView, _ sources: ConnectSources) -> ConnectionView? {
    sources.connections.apps.first { $0.id == way.ref }
}

private func wayConnected(_ way: PluginWayView, _ sources: ConnectSources) -> Bool {
    switch way.kind {
    case "mcp": server(way, sources)?.state == "ready"
    case "vault": vaultReady(sources.vault)
    default: application(way, sources).map { connectedStates.contains($0.state) } ?? false
    }
}

/// The first thing its ways offer, in their order (`catalogue.js` `firstStep`): a way that is under way is said as
/// waiting; a service the daemon lets a phone add, as added from here (items 2459 and 4010); a way the daemon takes from
/// the Mac alone, as finishing there.
private func firstAction(_ ways: [PluginWayView], _ sources: ConnectSources) -> ConnectAction {
    for way in ways {
        switch way.kind {
        case "vault":
            if !sources.vault.connected { return .onMacOnly }
        case "mcp":
            if let step = appStep(way, sources) { return step }
        case "mac", "folder", "web":
            guard let app = application(way, sources) else { continue }
            if app.waiting { return .waiting }
            if app.step != nil { return .stepOnMac(app: app.id) }
        default:
            continue
        }
    }
    return .nothing
}

/// What `ways` offer the phone besides `action`: a key typed again beside signing in again, else the first step the
/// phone takes itself for a connected app, when `action` is another's (a way that is connected, or a step on the Mac).
private func offer(_ ways: [PluginWayView], _ sources: ConnectSources, beside action: ConnectAction) -> ConnectAction? {
    let apps: [PluginWayView] = ways.filter { $0.kind == "mcp" }
    switch action {
    case .signInHere, .keyHere, .waiting:
        return nil
    case .authorizeHere:
        return apps.lazy.compactMap { way in
            sources.servers.services.first { $0.id == way.ref && $0.phoneAdd && !$0.secrets.isEmpty }.map { ConnectAction.keyHere(service: $0.id) }
        }.first
    case .connected, .stepOnMac, .onMacOnly, .nothing:
        return apps.lazy.compactMap { appStep($0, sources) }.first { takenHere($0) && $0 != action }
    }
}

private func takenHere(_ action: ConnectAction) -> Bool {
    switch action {
    case .signInHere, .keyHere, .authorizeHere: true
    case .connected, .stepOnMac, .onMacOnly, .waiting, .nothing: false
    }
}

/// What there is to do for the connected app of `way`: `nil` when it runs, or its name is held by a server set up
/// elsewhere, so that there is nothing to add.
private func appStep(_ way: PluginWayView, _ sources: ConnectSources) -> ConnectAction? {
    let service: McpServiceView? = sources.servers.services.first { $0.id == way.ref }
    guard let found = server(way, sources) else {
        if service?.added == true { return nil }
        return service.flatMap(addStep) ?? .onMacOnly
    }
    if found.state == "trying" || found.state == "signing_in" { return .waiting }
    if found.state == "left_out" && found.origin == "connected" { return service.flatMap { againStep(found, $0) } ?? .onMacOnly }
    return nil
}

/// How the phone adds `service`, or `nil` when the Mac alone does.
private func addStep(_ service: McpServiceView) -> ConnectAction? {
    if service.phoneAdd && !service.secrets.isEmpty { return .keyHere(service: service.id) }
    return service.phoneAdd || service.phone ? .signInHere(service: service.id) : nil
}

/// How the phone takes up `found`, a server of `service` that is left out, or `nil` when the Mac alone does: one that
/// takes a key is signed in to again when Dot holds the key and it signs in, else asked for it again.
private func againStep(_ found: McpServerView, _ service: McpServiceView) -> ConnectAction? {
    if !service.secrets.isEmpty {
        guard service.phoneAdd else { return nil }
        return service.signsIn && service.secrets.allSatisfy(\.isSet) ? .authorizeHere(server: found.name) : .keyHere(service: service.id)
    }
    if found.signsIn == true && (service.phone || service.phoneAdd) { return .authorizeHere(server: found.name) }
    return service.phoneAdd ? .signInHere(service: service.id) : nil
}

private func removals(_ way: PluginWayView, _ sources: ConnectSources) -> [ConnectRemoval] {
    switch way.kind {
    case "mcp":
        guard let found = server(way, sources), found.origin == "connected" || found.origin == "elsewhere" else { return [] }
        return [.server(found.name)]
    case "vault":
        return sources.vault.connected ? [.vault] : []
    default:
        return []
    }
}

/// What Connect sends for a service that asks for `secrets`, given what was `typed` by name: nothing when none is typed
/// and the Mac holds every one, else every one of them; `nil` while that cannot be sent.
public func connectSecrets(_ secrets: [McpSecretView], typed: [String: String]) -> [String: String]? {
    let values: [(String, String)] = secrets.map { ($0.name, trimmedKey(typed[$0.name] ?? "")) }
    if values.allSatisfy(\.1.isEmpty) { return secrets.allSatisfy(\.isSet) ? [:] : nil }
    return values.allSatisfy { isSendableKey($0.1) } ? Dictionary(uniqueKeysWithValues: values) : nil
}

/// The sections of `apps`, in the order they first stand (the daemon's), for the chips.
public func connectSections(_ apps: [ConnectApp]) -> [String] {
    var seen: [String] = []
    for app in apps where !seen.contains(app.section) { seen.append(app.section) }
    return seen
}

/// The services of `apps` the sheet lists: of `section` alone when one is chosen, connected ones alone when asked, and
/// those whose name or words begin with every word of `query`.
public func filterConnectApps(_ apps: [ConnectApp], section: String?, onlyConnected: Bool, query: String) -> [ConnectApp] {
    let wanted: [String] = searchWords(query)
    return apps.filter { app in
        if let section, app.section != section { return false }
        if onlyConnected && !app.isConnected { return false }
        return covers(wanted, searchWords(app.name) + searchWords(app.does))
    }
}

/// The installed plugins whose name or words begin with every word of `query`; none for an empty query (the sheet
/// lists them only while searching, item 2460). The gallery's plugins that are not installed are Plugins' to offer.
public func filterPlugins(_ plugins: [GalleryPlugin], query: String) -> [GalleryPlugin] {
    let wanted: [String] = searchWords(query)
    guard !wanted.isEmpty else { return [] }
    return plugins.filter { $0.installed && covers(wanted, searchWords($0.name) + searchWords($0.does)) }
}

/// The skills whose name or description begin with every word of `query`; none for an empty query (the sheet lists
/// skills only while searching).
public func filterSkills(_ skills: [PaletteSkill], query: String) -> [PaletteSkill] {
    let wanted: [String] = searchWords(query)
    guard !wanted.isEmpty else { return [] }
    return skills.filter { covers(wanted, searchWords($0.name) + searchWords($0.description)) }
}

/// The example prompt Try puts in a draft (item 2865): the skill's, trimmed, or `nil` for a skill with none.
public func skillExample(_ skill: PaletteSkill) -> String? {
    guard let words = skill.example?.trimmingCharacters(in: .whitespacesAndNewlines), !words.isEmpty else { return nil }
    return words
}

/// A chat's draft after Try on a skill (item 2865): what was typed stays, the example follows a blank line, and an example
/// already in the draft is not added again.
public func draftWithExample(_ existing: String, example: String) -> String {
    existing.contains(example) ? existing : DaemonRules.draft(keeping: existing, adding: [example])
}

private func covers(_ wanted: [String], _ words: [String]) -> Bool {
    wanted.allSatisfy { want in words.contains { $0.hasPrefix(want) } }
}
