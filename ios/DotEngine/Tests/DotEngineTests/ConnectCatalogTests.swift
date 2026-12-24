import Foundation
import XCTest

@testable import DotEngine

/// The Connect apps sheet's catalogue (item 1861): the daemon's answers, in the shapes of `server/views.py`, decoded and
/// read the way the web's `catalogue.js` reads them, with what a phone may start.
final class ConnectCatalogTests: XCTestCase {
    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    private func sources(servers: String, vault: String, accounts: String) throws -> ConnectSources {
        let way: (String, String) -> String = { kind, ref in #"{"kind":"\#(kind)","ref":"\#(ref)","how":"h","data":"d","does":"does"}"# }
        let listing: (String, String, String, [String]) -> String = { id, name, section, ways in
            #"{"id":"\#(id)","name":"\#(name)","section":"\#(section)","does":"\#(name) does things.","logo":"\#(id).svg","glyph":null,"ways":[\#(ways.joined(separator: ","))]}"#
        }
        let plugins: String =
            #"{"plugins":["#
            + [
                listing("google", "Google", "popular", [way("web", "google")]),
                listing("notion", "Notion", "popular", [way("mcp", "notion"), way("web", "notion")]),
                listing("github", "GitHub", "popular", [way("mcp", "github"), way("web", "github")]),
                listing("mail", "Mail", "popular", [way("mac", "mail")]),
                listing("microsoft-365", "Microsoft 365", "popular", [way("web", "microsoft")]),
                listing("1password", "1Password", "passwords", [way("vault", "1password")]),
                listing("sentry", "Sentry", "code", [way("mcp", "sentry")]),
                listing("things", "Things", "mac", [way("mac", "things")]),
                listing("linear", "Linear", "popular", [way("mcp", "linear")]),
                listing("microsoft-learn", "Microsoft Learn", "code", [way("mcp", "microsoft-learn")]),
            ].joined(separator: ",") + "]}"
        let app: (String, String, String?, Bool) -> String = { id, state, step, waiting in
            #"{"id":"\#(id)","kind":"mac","name":"\#(id)","does":"x","state":"\#(state)","step":\#(step.map { "\"\($0)\"" } ?? "null"),"waiting":\#(waiting)}"#
        }
        let connections: String =
            #"{"apps":["# + [app("mail", "not_asked", "ask", false), app("things", "not_installed", nil, false), app("google", "signed_out", "sign_in", false),
                app("notion", "signed_out", "sign_in", false), app("github", "signed_in", nil, false), app("microsoft", "signed_out", "sign_in", false)]
            .joined(separator: ",") + #"],"browser_mode":"own","headless":false,"runner":"Dot"}"#
        return ConnectSources(
            plugins: try decode(PluginsView.self, plugins).plugins, connections: try decode(ConnectionsView.self, connections),
            servers: try decode(McpServersView.self, servers), vault: try decode(VaultStateView.self, vault), providers: try decode([AccountProviderView].self, accounts))
    }

    private let noServers: String = #"{"servers":[],"services":[{"id":"notion","name":"Notion","added":false},{"id":"sentry","name":"Sentry","added":false},{"id":"linear","name":"Linear","added":true}]}"#
    private let noVault: String = #"{"cli":"/opt/homebrew/bin/op","app":true,"connected":false,"vaults":[],"error":null}"#
    private let noAccounts: String = #"[{"id":"google","name":"Google","configured":true,"client_names":[],"accounts":[]}]"#

    private func app(_ apps: [ConnectApp], _ id: String) throws -> ConnectApp { try XCTUnwrap(apps.first { $0.id == id }, id) }

    /// Item 3935: the Mac's sentences are said in the phone's language, on the row and for each way.
    func testTheCataloguesSentencesGoThroughThePhonesWords() throws {
        let apps: [ConnectApp] = connectApps(try sources(servers: noServers, vault: noVault, accounts: noAccounts), words: { "tr:" + $0 })
        let notion: ConnectApp = try app(apps, "notion")
        XCTAssertTrue(notion.does.hasPrefix("tr:"))
        XCTAssertTrue(!notion.ways.isEmpty && notion.ways.allSatisfy { $0.does.hasPrefix("tr:") && $0.how.hasPrefix("tr:") })
        XCTAssertFalse(notion.name.hasPrefix("tr:") || notion.ways.contains { $0.ref.hasPrefix("tr:") })
    }

    func testWhatAPhoneMayStartAndWhatFinishesOnTheMac() throws {
        let apps: [ConnectApp] = connectApps(try sources(servers: noServers, vault: noVault, accounts: noAccounts), words: { $0 })
        XCTAssertEqual(apps.map(\.id), ["google", "notion", "github", "mail", "microsoft-365", "1password", "sentry", "things", "linear", "microsoft-learn"], "the daemon's order")
        XCTAssertEqual(try app(apps, "mail").action, .stepOnMac(app: "mail"), "macOS asks on the Mac; the phone starts the question")
        XCTAssertEqual(try app(apps, "google").action, .stepOnMac(app: "google"), "the sign-in page opens in Dot's browser on the Mac")
        XCTAssertEqual(try app(apps, "notion").action, .onMacOnly, "adding a connected app is refused to a phone (item 678), before its web way")
        XCTAssertEqual(try app(apps, "sentry").action, .onMacOnly)
        XCTAssertEqual(try app(apps, "1password").action, .onMacOnly, "1Password's token is taken on the Mac alone")
        XCTAssertEqual(try app(apps, "github").action, .connected, "its web way is signed in")
        XCTAssertEqual(try app(apps, "things").action, .nothing, "not installed: no step to take")
        XCTAssertEqual(try app(apps, "linear").action, .nothing, "its name is taken by a server of the config: nothing to add")
        XCTAssertTrue(apps.allSatisfy { $0.removals.isEmpty }, "nothing connected here has a Disconnect")
    }

    /// Item 2459: a service the daemon marks `phone` is added and signed in to here; one whose server was added and is
    /// left out is signed in to again here when it signs in; one the daemon does not mark still finishes on the Mac.
    func testAServiceTheDaemonLetsAPhoneAddIsSignedInToHere() throws {
        let services: String =
            #""services":[{"id":"notion","name":"Notion","added":false,"phone":false},{"id":"sentry","name":"Sentry","added":false,"phone":true},"#
            + #"{"id":"linear","name":"Linear","added":true,"phone":true},{"id":"microsoft-learn","name":"Microsoft Learn","added":true,"phone":false}]"#
        let server: (String, String, Bool) -> String = { name, state, signsIn in
            #"{"name":"\#(name)","origin":"connected","service":"\#(name)","state":"\#(state)","error":null,"read_only":null,"signs_in":\#(signsIn),"link":null}"#
        }
        let servers: String = #"{"servers":["# + [server("linear", "left_out", true), server("microsoft-learn", "left_out", false)].joined(separator: ",") + "]," + services + "}"
        let apps: [ConnectApp] = connectApps(try sources(servers: servers, vault: noVault, accounts: noAccounts), words: { $0 })
        XCTAssertEqual(try app(apps, "sentry").action, .signInHere(service: "sentry"))
        XCTAssertEqual(try app(apps, "notion").action, .onMacOnly, "not marked: a key, a client or a sign-in that comes back to the Mac alone")
        XCTAssertEqual(try app(apps, "linear").action, .authorizeHere(server: "linear"), "its sign-in ran out: Authorize")
        XCTAssertEqual(try app(apps, "microsoft-learn").action, .onMacOnly, "left out, but it neither signs in nor is marked")
        let older: [ConnectApp] = connectApps(try sources(servers: noServers, vault: noVault, accounts: noAccounts), words: { $0 })
        XCTAssertEqual(try app(older, "sentry").action, .onMacOnly, "a daemon before item 2459 marks nothing")
    }

    /// `sources` without Dot's browser and the Mac's applications, so that a service stands by its connected app alone.
    private func withoutApplications(_ sources: ConnectSources) throws -> ConnectSources {
        ConnectSources(
            plugins: sources.plugins, connections: try decode(ConnectionsView.self, #"{"apps":[],"browser_mode":"own","headless":false,"runner":"Dot"}"#),
            servers: sources.servers, vault: sources.vault, providers: sources.providers)
    }

    /// A service of the list as a daemon since item 4010 says it, one key `GITHUB_PAT` or none.
    private func listed(_ id: String, added: Bool, signsIn: Bool, keySet: Bool?) -> String {
        let secrets: String = keySet.map { #"[{"name":"KEY","label":"Key","help":"https://example.com/keys","set":\#($0)}]"# } ?? "[]"
        return #"{"id":"\#(id)","name":"\#(id)","added":\#(added),"phone":false,"phone_add":true,"signs_in":\#(signsIn),"secrets":\#(secrets),"notice":null,"steps":[],"redirect":null}"#
    }

    private func served(_ name: String, state: String, signsIn: Bool) -> String {
        #"{"name":"\#(name)","origin":"connected","service":"\#(name)","state":"\#(state)","error":null,"read_only":null,"signs_in":\#(signsIn),"link":null}"#
    }

    private func connected(_ servers: [String], _ services: [String]) throws -> [ConnectApp] {
        let listing: String = #"{"servers":[\#(servers.joined(separator: ","))],"services":[\#(services.joined(separator: ","))]}"#
        return connectApps(try withoutApplications(sources(servers: listing, vault: noVault, accounts: noAccounts)), words: { $0 })
    }

    /// Item 4010: GitHub takes a key, so after its Disconnect the phone asks for the key again, or takes the one the
    /// Mac still holds.
    func testAfterGitHubIsDisconnectedThePhoneStillOffersToConnectIt() throws {
        let running: ConnectApp = try app(connected([served("github", state: "ready", signsIn: false)], [listed("github", added: true, signsIn: false, keySet: true)]), "github")
        XCTAssertEqual(running.action, .connected)
        XCTAssertEqual(running.removals, [.server("github")])
        XCTAssertNil(running.offer)
        let removed: ConnectApp = try app(connected([], [listed("github", added: false, signsIn: false, keySet: false)]), "github")
        XCTAssertEqual(removed.action, .keyHere(service: "github"))
        XCTAssertEqual(removed.removals, [])
        XCTAssertNil(removed.offer)
    }

    /// Item 4010: GitHub signed in to in Dot's browser is connected, and its connected app, which is not, is still
    /// offered on its page.
    func testAServiceConnectedAnotherWayStillOffersItsConnectedApp() throws {
        let listing: String = #"{"servers":[],"services":[\#(listed("github", added: false, signsIn: false, keySet: false))]}"#
        let github: ConnectApp = try app(connectApps(try sources(servers: listing, vault: noVault, accounts: noAccounts), words: { $0 }), "github")
        XCTAssertEqual(github.action, .connected, "its web way is signed in")
        XCTAssertEqual(github.offer, .keyHere(service: "github"))
    }

    /// Item 4010: what a phone does with a service of each kind, as it is not added yet or its server is left out.
    func testAServiceWithAKeyOrItsOwnClientIsAddedAndTakenUpFromThePhone() throws {
        func action(_ server: String?, _ service: String) throws -> (ConnectAction, ConnectAction?) {
            let found: ConnectApp = try app(connected(server.map { [$0] } ?? [], [service]), "notion")
            return (found.action, found.offer)
        }
        let open: (ConnectAction, ConnectAction?) = try action(nil, listed("notion", added: false, signsIn: false, keySet: nil))
        XCTAssertEqual(open.0, .signInHere(service: "notion"), "open to all: added by its name alone")
        let client: (ConnectAction, ConnectAction?) = try action(nil, listed("notion", added: false, signsIn: true, keySet: false))
        XCTAssertEqual(client.0, .keyHere(service: "notion"), "the owner's client is typed first")
        let ranOut: (ConnectAction, ConnectAction?) = try action(served("notion", state: "left_out", signsIn: true), listed("notion", added: true, signsIn: true, keySet: true))
        XCTAssertEqual(ranOut.0, .authorizeHere(server: "notion"), "the Mac holds its client: sign in again")
        XCTAssertEqual(ranOut.1, .keyHere(service: "notion"), "or type the client again")
        let refused: (ConnectAction, ConnectAction?) = try action(served("notion", state: "left_out", signsIn: false), listed("notion", added: true, signsIn: false, keySet: true))
        XCTAssertEqual(refused.0, .keyHere(service: "notion"), "a key that no longer works is typed again")
        let trying: (ConnectAction, ConnectAction?) = try action(served("notion", state: "trying", signsIn: false), listed("notion", added: true, signsIn: false, keySet: true))
        XCTAssertEqual(trying.0, .waiting)
        XCTAssertNil(trying.1)
        let failed: (ConnectAction, ConnectAction?) = try action(served("notion", state: "left_out", signsIn: false), listed("notion", added: true, signsIn: false, keySet: nil))
        XCTAssertEqual(failed.0, .signInHere(service: "notion"), "an open one that did not answer is added again")
    }

    /// Item 4010: what Connect sends for a service's secrets; nothing typed is taken only when the Mac holds them all.
    func testWhatConnectSendsForASecretTheMacHoldsOrThatIsTyped() throws {
        func secrets(_ first: Bool, _ second: Bool) throws -> [McpSecretView] {
            try decode([McpSecretView].self, #"[{"name":"A","label":"a","help":null,"set":\#(first)},{"name":"B","label":"b","help":null,"set":\#(second)}]"#)
        }
        XCTAssertEqual(connectSecrets(try secrets(true, true), typed: [:]), [:])
        XCTAssertNil(connectSecrets(try secrets(true, false), typed: [:]))
        XCTAssertNil(connectSecrets(try secrets(true, true), typed: ["A": "new"]), "one typed asks for both")
        XCTAssertEqual(connectSecrets(try secrets(false, false), typed: ["A": " key-1\n", "B": "key-2"]), ["A": "key-1", "B": "key-2"])
        XCTAssertNil(connectSecrets(try secrets(false, false), typed: ["A": "two words", "B": "key-2"]))
    }

    /// Item 2460: the search lists the installed plugins whose words it begins, not the gallery's others.
    func testTheSearchListsTheInstalledPluginsItMatchesAlone() throws {
        let gallery: String =
            #"{"plugins":[{"id":"notes","name":"Notes kit","does":"Writes notes","state":"installed","revertible":false},"#
            + #"{"id":"notary","name":"Notary","does":"Signs documents","state":"available","revertible":false},"#
            + #"{"id":"newer","name":"Newsroom","does":"Notes the news","state":"outdated","revertible":false}],"others":[]}"#
        let plugins: [GalleryPlugin] = try JSONDecoder().decode(InstalledPlugins.self, from: Data(gallery.utf8)).plugins
        XCTAssertEqual(filterPlugins(plugins, query: "no").map(\.id), ["notes", "newer"], "Notary is not installed")
        XCTAssertEqual(filterPlugins(plugins, query: "").map(\.id), [], "listed only while searching")
    }

    func testGitHubsServerThatRunsHasItsReadOnlySwitchAndNoOtherDoes() throws {
        // Item 2113: the daemon says `read_only` of GitHub's server added on Connect apps alone.
        let servers: String =
            #"{"servers":[{"name":"github","origin":"connected","address":"https://api.githubcopilot.com/mcp/","service":"github","state":"ready","tools":["get_me"],"error":null,"link":null,"signs_in":false,"mark":null,"picks_tools":true,"plugin":null,"owner_client":false,"read_only":false},"#
            + #"{"name":"notion","origin":"connected","address":"https://mcp.notion.com/mcp","service":"notion","state":"ready","tools":["search"],"error":null,"link":null,"signs_in":true,"mark":null,"picks_tools":true,"plugin":null}],"#
            + #""services":[]}"#
        let apps: [ConnectApp] = connectApps(try sources(servers: servers, vault: noVault, accounts: noAccounts), words: { $0 })
        XCTAssertEqual(try app(apps, "github").readOnly, ReadOnlySwitch(server: "github", on: false))
        XCTAssertNil(try app(apps, "notion").readOnly, "a daemon says nothing of read-only for another server")
        let leftOut: String = servers.replacingOccurrences(of: #""state":"ready","tools":["get_me"]"#, with: #""state":"left_out","tools":[]"#)
        XCTAssertNil(try app(connectApps(try sources(servers: leftOut, vault: noVault, accounts: noAccounts), words: { $0 }), "github").readOnly, "a server that does not run has no switch")
    }

    func testConnectedWaysAccountsAndWhatDisconnectTakes() throws {
        let servers: String =
            #"{"servers":[{"name":"notion","origin":"connected","address":"https://mcp.notion.com/mcp","service":"notion","state":"ready","tools":["search"],"error":null,"link":null,"signs_in":true,"mark":null,"picks_tools":true,"plugin":null},"#
            + #"{"name":"sentry","origin":"connected","address":"https://mcp.sentry.dev/mcp","service":"sentry","state":"signing_in","tools":[],"error":null,"link":"https://sentry.io/oauth","signs_in":true,"mark":null,"picks_tools":false,"plugin":null}],"#
            + #""services":[]}"#
        let vault: String = #"{"cli":"/opt/homebrew/bin/op","app":true,"connected":true,"vaults":[{"id":"v1","name":"Shared with Dot","logins":12}],"error":null}"#
        let accounts: String =
            #"[{"id":"google","name":"Google","configured":true,"client_names":[],"accounts":[{"address":"owner@example.com","connected_at":1.0}]},{"id":"microsoft","name":"Microsoft","configured":false,"client_names":[],"accounts":[]}]"#
        let apps: [ConnectApp] = connectApps(try sources(servers: servers, vault: vault, accounts: accounts), words: { $0 })
        let notion: ConnectApp = try app(apps, "notion")
        XCTAssertEqual(notion.action, .connected)
        XCTAssertEqual(notion.removals, [.server("notion")])
        XCTAssertEqual(try app(apps, "sentry").action, .waiting, "Dot waits for the sign-in")
        let password: ConnectApp = try app(apps, "1password")
        XCTAssertEqual(password.action, .connected)
        XCTAssertEqual(password.accounts, ["Shared with Dot"])
        XCTAssertEqual(password.removals, [.vault])
        let google: ConnectApp = try app(apps, "google")
        XCTAssertEqual(google.action, .connected, "an official sign-in connects it")
        XCTAssertEqual(google.accounts, ["owner@example.com"])
        XCTAssertEqual(google.removals, [.account(provider: "google", address: "owner@example.com")])
        XCTAssertEqual(try app(apps, "microsoft-365").action, .stepOnMac(app: "microsoft"), "no account: its web way's step")
    }

    func testAnAccountBelongsToTheServiceOfItsBrowserWayAlone() throws {
        let accounts: String =
            #"[{"id":"microsoft","name":"Microsoft","configured":true,"client_names":[],"accounts":[{"address":"owner@example.com","connected_at":1.0}]}]"#
        let apps: [ConnectApp] = connectApps(try sources(servers: noServers, vault: noVault, accounts: accounts), words: { $0 })
        XCTAssertEqual(try app(apps, "microsoft-365").accounts, ["owner@example.com"])
        let learn: ConnectApp = try app(apps, "microsoft-learn")
        XCTAssertEqual(learn.action, .onMacOnly, "Microsoft Learn is a docs server: the Microsoft sign-in is not its")
        XCTAssertEqual(learn.accounts, [])
        XCTAssertEqual(learn.removals, [], "its Disconnect must not sign the Microsoft account out")
    }

    func testSectionsFilterAndSearch() throws {
        let apps: [ConnectApp] = connectApps(try sources(servers: noServers, vault: noVault, accounts: noAccounts), words: { $0 })
        XCTAssertEqual(connectSections(apps), ["popular", "passwords", "code", "mac"], "in the order they first stand")
        XCTAssertEqual(filterConnectApps(apps, section: "code", onlyConnected: false, query: "").map(\.id), ["sentry", "microsoft-learn"])
        XCTAssertEqual(filterConnectApps(apps, section: nil, onlyConnected: true, query: "").map(\.id), ["github"])
        XCTAssertEqual(filterConnectApps(apps, section: nil, onlyConnected: false, query: "GIT").map(\.id), ["github"], "case is folded")
        XCTAssertEqual(filterConnectApps(apps, section: nil, onlyConnected: false, query: "microsoft 365").map(\.id), ["microsoft-365"], "every word, name or words")
        XCTAssertEqual(filterConnectApps(apps, section: "code", onlyConnected: false, query: "git"), [])
        let skills: [PaletteSkill] = try decode([PaletteSkill].self, #"[{"name":"pdf-forms","description":"Fill PDF forms."},{"name":"deploy","description":"Ship the site."}]"#)
        XCTAssertEqual(filterSkills(skills, query: "pdf").map(\.name), ["pdf-forms"])
        XCTAssertEqual(filterSkills(skills, query: "ship").map(\.name), ["deploy"])
        XCTAssertEqual(filterSkills(skills, query: " "), [], "skills are listed only while searching")
    }

    /// The one button of an action card (item 2942) follows where its app stands: Connected once it is connected (Choose,
    /// for the card that chooses what it may reach), Connecting while Dot tries it, Authorize when its sign-in ran out, the
    /// sheet's own step otherwise; a setting's card always opens, and an app the list does not hold has nothing to press.
    func testAnActionCardsButtonFollowsWhereItsAppStands() {
        func app(_ action: ConnectAction) -> ConnectApp {
            ConnectApp(id: "github", name: "GitHub", section: "popular", does: "does", logo: nil, glyph: nil, ways: [], action: action, offer: nil, accounts: [], removals: [], readOnly: nil)
        }
        let connect: ShownAction = ShownAction(kind: .connectConnector, target: "github")
        let choose: ShownAction = ShownAction(kind: .chooseScope, target: "github")
        let setting: ShownAction = ShownAction(kind: .openSetting, target: "browser")
        XCTAssertEqual(actionCardStanding(connect, app: app(.signInHere(service: "github"))), .connect)
        XCTAssertEqual(actionCardStanding(connect, app: app(.stepOnMac(app: "github"))), .connect)
        XCTAssertEqual(actionCardStanding(connect, app: app(.onMacOnly)), .connect)
        XCTAssertEqual(actionCardStanding(connect, app: app(.authorizeHere(server: "github"))), .authorize)
        XCTAssertEqual(actionCardStanding(connect, app: app(.waiting)), .connecting)
        XCTAssertEqual(actionCardStanding(connect, app: app(.connected)), .connected)
        XCTAssertEqual(actionCardStanding(connect, app: app(.nothing)), .nothing)
        XCTAssertEqual(actionCardStanding(choose, app: app(.connected)), .choose)
        XCTAssertEqual(actionCardStanding(choose, app: app(.signInHere(service: "github"))), .connect)
        XCTAssertEqual(actionCardStanding(connect, app: nil), .nothing)
        XCTAssertEqual(actionCardStanding(setting, app: nil), .open)
    }

    /// Item 3397: `builtin_mcp.web_research` is exposed when `GET /api/mcp/servers` lists `web-research` with `origin == "builtin"`,
    /// stays on while `left_out` or `trying` (`state != "disabled"`), and is absent when replaced by a `config` server.
    func testBuiltinWebResearchSwitchReadsStateAndFilters() {
        func server(origin: String = "builtin", state: String, error: String? = nil) -> McpServerView {
            McpServerView(name: "web-research", origin: origin, service: nil, state: state, error: error, readOnly: nil)
        }
        let ready: BuiltinServerSwitch? = builtinWebResearchSwitch([server(state: "ready")])
        XCTAssertEqual(ready, BuiltinServerSwitch(server: "web-research", isOn: true, isBusy: false, error: nil))
        XCTAssertEqual(
            builtinWebResearchSwitch([server(state: "disabled")]),
            BuiltinServerSwitch(server: "web-research", isOn: false, isBusy: false, error: nil))
        XCTAssertEqual(
            builtinWebResearchSwitch([server(state: "left_out", error: "Dot did not start it")]),
            BuiltinServerSwitch(server: "web-research", isOn: true, isBusy: false, error: "Dot did not start it"))
        XCTAssertEqual(
            builtinWebResearchSwitch([server(state: "trying")]),
            BuiltinServerSwitch(server: "web-research", isOn: true, isBusy: true, error: nil))
        XCTAssertNil(builtinWebResearchSwitch([server(origin: "config", state: "ready")]), "a config server of the same name replaces it")
        XCTAssertNil(builtinWebResearchSwitch([]))

        XCTAssertTrue(matchesBuiltinWebResearch(ready, section: nil, onlyConnected: false, query: ""))
        XCTAssertTrue(matchesBuiltinWebResearch(ready, section: "research", onlyConnected: false, query: ""))
        XCTAssertFalse(matchesBuiltinWebResearch(ready, section: "code", onlyConnected: false, query: ""))
        XCTAssertFalse(matchesBuiltinWebResearch(ready, section: nil, onlyConnected: true, query: ""))
        XCTAssertTrue(matchesBuiltinWebResearch(ready, section: nil, onlyConnected: false, query: "web research"))
        XCTAssertFalse(matchesBuiltinWebResearch(ready, section: nil, onlyConnected: false, query: "notion"))
    }

    /// Item 3397: `setMcpServerSwitch` sends `PUT /api/mcp/servers/web-research/switch` with `{"on": ...}` and decodes
    /// the updated `McpServersView`.
    func testBuiltinWebResearchSwitchWireReadsAndWrites() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        let api: DaemonAPI = daemon.api()
        let initial: McpServersView = try await api.mcpServers()
        XCTAssertEqual(builtinWebResearchSwitch(initial.servers)?.isOn, true)

        let turnedOff: McpServersView = try await api.setMcpServerSwitch("web-research", on: false)
        XCTAssertEqual(builtinWebResearchSwitch(turnedOff.servers)?.isOn, false)
        let offBody: [String: JSONValue] = try JSONDecoder().decode(
            [String: JSONValue].self,
            from: try XCTUnwrap(daemon.bodies("PUT", "/api/mcp/servers/web-research/switch").last))
        XCTAssertEqual(offBody["on"]?.bool, false)
        let reread: McpServersView = try await api.mcpServers()
        XCTAssertEqual(builtinWebResearchSwitch(reread.servers)?.isOn, false)

        let turnedOn: McpServersView = try await api.setMcpServerSwitch("web-research", on: true)
        XCTAssertEqual(builtinWebResearchSwitch(turnedOn.servers)?.isOn, true)
        let onBody: [String: JSONValue] = try JSONDecoder().decode(
            [String: JSONValue].self,
            from: try XCTUnwrap(daemon.bodies("PUT", "/api/mcp/servers/web-research/switch").last))
        XCTAssertEqual(onBody["on"]?.bool, true)
    }

    /// Item 3735: a plugin's server that waits is read with what it runs and asks for, and a daemon before it says
    /// none wait; the yes carries what was shown, signed over the daemon's own words.
    func testAWaitingPluginServerIsReadAndApprovedAsItWasShown() async throws {
        let listing: McpServersView = try decode(
            McpServersView.self,
            #"{"servers":[],"services":[],"waiting":[{"server":"acme-notes","plugin":"acme","folder":"/p","command":"node s.js","cwd":"/w","url":null,"env":[{"name":"KEY","value":"${TEST_SECRET}"}],"headers":[],"secrets":["TEST_SECRET"],"digest":"abc"}]}"#)
        let waiting: McpWaitingView = try XCTUnwrap(listing.waiting.first)
        XCTAssertEqual(waiting.command, "node s.js")
        XCTAssertEqual(waiting.secrets, ["TEST_SECRET"])
        XCTAssertEqual(waiting.env, [McpSettingView(name: "KEY", value: "${TEST_SECRET}")])
        XCTAssertEqual(try decode(McpServersView.self, #"{"servers":[],"services":[]}"#).waiting, [])

        XCTAssertEqual(String(decoding: pluginServerApprovalMessage(at: 1_800_000_000, digest: "abc"), as: UTF8.self), "dot-plugin-server:v1:1800000000:abc")
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        _ = try await daemon.api().approvePluginServer(waiting, at: 1_800_000_000, signature: "c2ln")
        let body: [String: JSONValue] = try JSONDecoder().decode(
            [String: JSONValue].self, from: try XCTUnwrap(daemon.bodies("POST", "/api/plugin-servers/acme-notes/approve").last))
        XCTAssertEqual(body["digest"]?.string, "abc")
        XCTAssertEqual(body["signature"]?.string, "c2ln")
    }
}
