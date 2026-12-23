import Foundation
import Observation
import PairCore

/// The views behind "Set up on this Mac", the list first.
enum SetupPlace: Equatable {
    case list, mail, vault, messages, talk, apps, addApp, passwords
    case app(String)

    /// Where the back button leads.
    var parent: SetupPlace? {
        switch self {
        case .list: nil
        case .app, .addApp: .apps
        case .mail, .vault, .messages, .talk, .apps, .passwords: .list
        }
    }

    /// How long until the view reads again: a sign-in that waits for the browser shows up without a press.
    var pause: Duration {
        switch self {
        case .mail, .messages, .app: .seconds(3)
        case .list, .vault, .talk, .apps, .addApp, .passwords: .seconds(10)
        }
    }
}

/// What the setup views show and do (item 3859). Secrets pass through to the engine and are not kept here.
@MainActor
@Observable
final class SetupModel {
    private let client: EngineClient
    let words: Words
    private let open: @MainActor (URL) -> Void

    private(set) var place: SetupPlace?
    private(set) var mail: [MailProvider]?
    private(set) var vault: VaultFacts?
    private(set) var messages: MessagesFacts?
    private(set) var talk: TalkFacts?
    private(set) var apps: AppListing?
    /// What is typed in the apps' search box, kept while one app is looked at.
    var appSearch: String = ""
    /// Where a sign-in comes back to: what the owner registers with a client of their own.
    var redirectAddress: String { client.origin + "/oauth/callback" }
    /// While macOS's question stands on the screen.
    private(set) var askingMacOS: Bool = false
    /// The provider whose page in the browser a sign-in waits for.
    private(set) var waitingFor: String?
    /// Why the last press did not work, kept until the next press or another view.
    private(set) var problem: String?
    /// Why the last read did not work, gone when that read works again.
    var readProblem: String? { followProblem ?? vaultProblem }
    private var followProblem: String?
    /// Of its own: 1Password is not read on the timer, so the reads that are must not take its reason away.
    private var vaultProblem: String?
    private(set) var busy: Bool = false
    /// Counts presses and changes of view: a read that began before one tells of a state that is over.
    private var turn: Int = 0

    init(client: EngineClient, words: Words, open: @escaping @MainActor (URL) -> Void) {
        self.client = client
        self.words = words
        self.open = open
    }

    func show(_ place: SetupPlace?) {
        self.place = place
        turn += 1
        problem = nil
        followProblem = nil
        vaultProblem = nil
        waitingFor = nil
    }

    /// Reads what the view at `place` shows, when it opens.
    func read(_ place: SetupPlace) async {
        await follow(place)
        await readVault(place)
    }

    /// 1Password answers a limited number of requests a day, so its vaults are read when a view opens and after a
    /// press, never on a timer.
    private func readVault(_ place: SetupPlace) async {
        guard place == .list || place == .vault else { return }
        let began: Int = turn
        let failed: String? = await take({ try await client.vault() }, into: { vault = $0 })
        if began == turn { vaultProblem = failed }
    }

    /// Keeps what `read` answers, or says why it did not work: neither once a press or another view came in between.
    private func take<Facts>(_ read: () async throws -> Facts, into keep: (Facts) -> Void) async -> String? {
        let began: Int = turn
        do {
            let facts: Facts = try await read()
            if began == turn { keep(facts) }
            return nil
        } catch {
            return began == turn ? reason(error, words: words) : nil
        }
    }

    /// Reads again what may change without a press; one thing that fails leaves the others read.
    func follow(_ place: SetupPlace) async {
        guard place != .vault else { return }
        let began: Int = turn
        var failed: String?
        if place == .list || place == .mail {
            failed = await take({ try await client.accounts() }, into: { providers in
                if providers != mail { waitingFor = nil }
                mail = providers
            })
        }
        if place == .list || place == .messages {
            failed = await take({ try await client.messages() }, into: { messages = $0 }) ?? failed
        }
        if place == .list || place == .talk {
            failed = await take({ try await client.talk() }, into: { talk = $0 }) ?? failed
        }
        if showsApps(place) {
            failed = await take({ try await client.apps() }, into: { apps = $0 }) ?? failed
        }
        if began == turn { followProblem = failed }
    }

    private func showsApps(_ place: SetupPlace) -> Bool {
        switch place {
        case .list, .apps, .app: true
        case .mail, .vault, .messages, .talk, .addApp, .passwords: false
        }
    }

    /// Adds a service of the catalogue with what it asks for, or tries one that is left out with new values.
    func addService(_ id: String, secrets: [String: String]) async {
        await act(sending: Array(secrets.values)) {
            try await self.tried(try await self.client.addService(id, secrets: secrets))
        }
    }

    /// Adds a server of the owner's own, and shows it once the engine took the request.
    func addServer(name: String, address: String, client own: OwnClient?) async {
        await act(sending: [own?.id, own?.secret].compactMap(\.self)) {
            let app: ConnectedApp = try await self.client.addServer(name: name, address: address, client: own)
            self.apps = try await self.client.apps()
            // The owner may have gone to another view while the engine worked: that view stays. The app is added by now,
            // so its own view says what went wrong with its sign-in page, not the form.
            if self.place == .addApp { self.place = .app(app.name) }
            try self.openSignIn(of: app)
        }
    }

    func connectApp(_ name: String) async {
        await act { try await self.tried(try await self.client.connectApp(name)) }
    }

    func removeApp(_ name: String) async {
        var removed: Bool = false
        await act(sending: [], toldOn: [.app(name), .apps]) {
            self.apps = try await self.client.removeApp(name)
            removed = true
        }
        if removed, place == .app(name) { show(.apps) }
    }

    /// Reads how the apps stand, then opens the sign-in page the engine waits on.
    private func tried(_ app: ConnectedApp) async throws {
        apps = try await client.apps()
        try openSignIn(of: app)
    }

    private func openSignIn(of app: ConnectedApp) throws {
        if app.state == .signingIn, let link: String = app.link { try openSignIn(link) }
    }

    /// The press on "Open the sign-in page" of an app that still waits.
    func openSignInPage(_ link: String) async {
        await act { try self.openSignIn(link) }
    }

    private func openSignIn(_ link: String) throws {
        guard let page: URL = signInPage(link) else {
            throw EngineError(path: "sign-in link", status: nil, body: "the engine gave no https address")
        }
        open(page)
    }

    func signIn(_ provider: MailProvider) async {
        await act {
            try self.browse(try await self.client.startSignIn(provider: provider.id))
            self.waitingFor = provider.name
        }
    }

    func allowDrafts(_ provider: MailProvider, _ account: MailAccount) async {
        await act {
            try self.browse(try await self.client.startDrafts(provider: provider.id, address: account.address))
            self.waitingFor = provider.name
        }
    }

    /// Signs an account whose sign-in ran out in again, keeping the drafts it had: a plain sign-in would read only.
    func signInAgain(_ provider: MailProvider, _ account: MailAccount) async {
        if account.drafts {
            await allowDrafts(provider, account)
        } else {
            await signIn(provider)
        }
    }

    func connectVault() async {
        await act { self.vault = try await self.client.connectVault() }
    }

    func useVaultKey(_ key: String) async {
        await act { self.vault = try await self.client.useVaultKey(key) }
    }

    func switchMessages(on: Bool) async {
        await act { self.messages = try await self.client.switchMessages(on: on) }
    }

    func sendCode(to handle: String) async {
        await act { self.messages = try await self.client.sendMessagesCode(handle: handle) }
    }

    func confirmCode(_ code: String) async {
        await act { self.messages = try await self.client.confirmMessagesCode(code) }
    }

    func removeHandle(_ handle: String) async {
        await act { self.messages = try await self.client.removeMessagesHandle(handle) }
    }

    func askAutomation() async {
        await act {
            self.askingMacOS = true
            defer { self.askingMacOS = false }
            self.messages = try await self.client.askAutomation()
        }
    }

    func openPane(_ pane: String) async {
        await act { try await self.client.openPane(pane) }
    }

    /// The engine takes up Full Disk Access when it starts again.
    func restartEngine() async {
        await act { try await self.client.restart() }
    }

    func switchTalk(live: Bool) async {
        await act { self.talk = try await self.client.switchTalk(live: live) }
    }

    /// One press at a time: what it did not do is said in the engine's own words.
    private func act(_ work: () async throws -> Void) async {
        await act(sending: [], toldOn: [], work)
    }

    private func act(sending secrets: [String], _ work: () async throws -> Void) async {
        await act(sending: secrets, toldOn: [], work)
    }

    /// A press that sends `secrets`: the words of a refusal never hold one of them. What went wrong is said on the view
    /// it was pressed on, and on those of `places` when the owner went there meanwhile.
    private func act(sending secrets: [String], toldOn places: [SetupPlace], _ work: () async throws -> Void) async {
        guard !busy else { return }
        busy = true
        turn += 1
        problem = nil
        let began: Int = turn
        do {
            try await work()
            followProblem = nil
            vaultProblem = nil
        } catch {
            // 1Password may take minutes to answer, and the view it was pressed on may be left by then.
            if began == turn || place.map(places.contains) == true { problem = hiding(secrets, in: reason(error, words: words)) }
        }
        turn += 1
        busy = false
    }

    private func browse(_ answer: SignInLink) throws {
        guard let url: URL = URL(string: answer.link), url.scheme == "https" else {
            throw EngineError(path: "sign-in link", status: nil, body: "the engine gave no https address")
        }
        open(url)
    }
}

/// Never the body of an answer as it stands: only the engine's own sentence, which holds no value that was sent.
func reason(_ error: any Error, words: Words) -> String {
    guard let error: EngineError = error as? EngineError, let status: Int = error.status else {
        return "\(words.failed): \(error)"
    }
    return engineMessage(body: error.body) ?? "\(error.path) answered \(status)"
}
