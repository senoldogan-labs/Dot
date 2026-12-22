import XCTest

@testable import DotEngine
@testable import DotNext

/// Item 3738: what the phone holds of one Mac is never shown for the next one.
@MainActor
final class PairedStateTests: XCTestCase {
    /// A Mac that proves it holds the key and answers each path with what the test set; any other path is not there.
    private final class StubMac: URLProtocol, @unchecked Sendable {
        static let key: String = "phone.0123456789ab." + String(repeating: "A", count: 43)
        private static let lock: NSLock = NSLock()
        nonisolated(unsafe) private static var bodies: [String: String] = [:]

        static func answer(_ answers: [String: String]) { lock.withLock { bodies = answers } }

        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}

        override func startLoading() {
            guard let url: URL = request.url else { return }
            let nonce: String = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "nonce" }?.value ?? ""
            let body: String? =
                url.path() == "/api/proof"
                ? #"{"proof":"\#(expectedProof(key: Self.key, nonce: nonce))"}"# : Self.lock.withLock { Self.bodies[url.path()] }
            guard let response: HTTPURLResponse = HTTPURLResponse(
                url: url, statusCode: body == nil ? 500 : 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])
            else { return }
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data((body ?? #"{"message":"not now","context":{}}"#).utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private var folder: URL = FileManager.default.temporaryDirectory

    override func setUp() async throws {
        folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString, directoryHint: .isDirectory)
        StubMac.answer([:])
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: folder) }

    private func paired() -> @Sendable () -> AppModel.LaunchResult {
        let folder: URL = folder
        return {
            let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
            configuration.protocolClasses = [StubMac.self]
            let session: URLSession = URLSession(configuration: configuration)
            let host: DaemonHost = DaemonHost(name: "other.tail0a1b2.ts.net", origin: URL(string: "https://other.tail0a1b2.ts.net")!)
            let api: DaemonAPI = DaemonAPI(host: host, key: StubMac.key, session: session, streamSession: session)
            let asks: PhoneAskLoop = PhoneAskLoop(api: api, handler: PhoneAsks(), clock: SystemClock())
            let engine: Engine = Engine(
                api: api, folder: folder, link: LinkWatcher(initial: .down), clock: SystemClock(), jitter: { 0 }, phoneAsks: asks)
            return .ready(host, engine, asks)
        }
    }

    private func decoded<Value: Decodable>(_ json: String) throws -> Value {
        try JSONDecoder().decode(Value.self, from: Data(json.utf8))
    }

    private func oldAgent() throws -> AgentSummary {
        try decoded(
            #"{"record":{"id":"agt_old","name":"Old","role":"","instructions":"","effort":null,"approvals":null,"tools":[],"created_at":1,"updated_at":1}}"#)
    }

    /// Fills every state the phone holds of its Mac.
    private func seed(_ model: AppModel) throws {
        model.agents = [try oldAgent()]
        model.teams = [TeamSummary(record: NamedRecord(id: "tm_old", name: "Old", role: nil, purpose: nil), members: nil, home: nil, main: .unread)]
        model.palette = try decoded(#"{"skills":[],"accounts":[]}"#)
        model.mentionChats = [MentionChat(id: "thr_old", title: "Old", latestAt: 1, agentId: "agt_old", teamId: nil)]
        model.models = [ProviderModels(provider: "old", models: [], error: nil, pull: nil, missing: nil)]
        model.chatDefaults = ChatDefaults(model: "old:one", approvals: "ask", goalMode: false)
        model.modelsProblem = "old"
        model.agentsProblem = .unreachable
        model.welcomeProblems = ["agt_old": .unreachable]
        model.askPhases = ["apr_old": .submitting]
        model.startingChats = ["key_old": "words"]
        model.routedSends = [RoutedSend(id: UUID(), thread: "thr_old", notice: .stoppedAll, tasks: TasksView(chatId: "thr_old", chatTitle: "", cap: 1, tasks: []))]
        model.noteHelpers(["thr_helper"], of: "thr_old")
        model.rememberLoop(AppModel.MadeLoop(run: "run_old", typed: "/loop"), in: "thr_old")
        let file: ComposerAttachment = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "note.txt", mediaType: "text/plain", data: Data([1]))))
        model.keepSentFiles("key_old", [file])
        model.phoneLease = try decoded(#"{"enabled":true,"lease":null,"asked":null}"#)
        model.phoneQuestion = try decoded(#"{"ask_id":"ask_old","run_id":"run_old","thread_id":"thr_old","chat":"Old","minutes":5,"tainted":false}"#)
        model.homeFilter = .working
        model.developerMode = true
        model.pinnedBots = ["agt_old"]
        model.mutedBots = ["agt_old"]
        model.stepsOverrides = ["thr_old": false]
        model.noteAnswered("apr_old")
        UserDefaults.standard.set(true, forKey: PrefKey.firstStepsHidden)
        model.steerQueued("msg_old", in: "thr_old") { _ in }
    }

    func testForgettingClearsEveryStateOfTheMac() async throws {
        let model: AppModel = AppModel()
        model.showSettingsFixture(.keyRefused)
        try seed(model)
        XCTAssertFalse(model.sentFiles.isEmpty)
        XCTAssertFalse(model.steeringQueued.isEmpty)

        await model.forget()

        XCTAssertEqual(model.agents, [])
        XCTAssertEqual(model.teams, [])
        XCTAssertNil(model.palette)
        XCTAssertEqual(model.mentionChats, [])
        XCTAssertEqual(model.models, [])
        XCTAssertNil(model.chatDefaults)
        XCTAssertNil(model.modelsProblem)
        XCTAssertNil(model.agentsProblem)
        XCTAssertTrue(model.welcomeProblems.isEmpty)
        XCTAssertTrue(model.askPhases.isEmpty)
        XCTAssertTrue(model.startingChats.isEmpty)
        XCTAssertTrue(model.routedSends.isEmpty)
        XCTAssertTrue(model.helperParents.isEmpty)
        XCTAssertNil(model.madeLoop(in: "thr_old"))
        XCTAssertTrue(model.sentFiles.isEmpty)
        XCTAssertTrue(model.steeringQueued.isEmpty)
        XCTAssertNil(model.phoneLease)
        XCTAssertNil(model.phoneQuestion)
        XCTAssertEqual(model.homeFilter, .all)
        XCTAssertNil(UserDefaults.standard.object(forKey: PrefKey.firstStepsHidden))
        // What is kept between launches is gone too: a model made now reads none of it.
        for kept in [model, AppModel()] {
            XCTAssertFalse(kept.developerMode)
            XCTAssertEqual(kept.pinnedBots, [])
            XCTAssertEqual(kept.mutedBots, [])
            XCTAssertEqual(kept.stepsOverrides, [:])
            XCTAssertEqual(kept.answeredHere, [])
        }
    }

    func testASecondMacWhoseAgentsReadFailsShowsNoOldBots() async throws {
        let model: AppModel = AppModel()
        model.agents = [try oldAgent()]
        model.pinnedBots = ["agt_old"]

        await model.installNewPairing(read: paired())
        XCTAssertEqual(model.phase, .ready)
        await model.loadAgents()

        XCTAssertEqual(model.agents, [])
        XCTAssertEqual(model.pinnedBots, [])
        XCTAssertNotNil(model.agentsProblem)
        await model.forget()
    }

    func testAReadAnsweredAfterTheMacWasForgottenIsDropped() async throws {
        let model: AppModel = AppModel()
        model.showSettingsFixture(.root)

        let answer: Loadable<Int> = await model.readPaired { _ throws(DaemonRequestError) -> Int in
            await model.forget()
            return 1
        }

        XCTAssertNil(answer.value)
    }

    func testModelsAreReadAgainOnAReturnToTheForeground() async throws {
        func answers(_ ref: String) -> [String: String] {
            [
                "/api/models": #"[{"provider":"\#(ref)","models":[]}]"#,
                "/api/status": #"""
                {"version":"0.2.0","uptime_s":1,"active_runs":[],"pending_approvals":0,"scheduler_running":true,"failsafe_engaged":false,
                 "approvals":"ask","goal_mode":false,"resume":{"resume":"safe","resume_within_s":3600},
                 "models":{"main":"\#(ref):one","search":"","effort":"medium","helpers":[],"standby":[],"helper_cooldown_s":60}}
                """#,
            ]
        }
        StubMac.answer(answers("first"))
        let model: AppModel = AppModel()
        await model.load(read: paired())?.value
        await model.loadModels()
        XCTAssertEqual(model.models.map(\.provider), ["first"], model.modelsProblem ?? "")

        StubMac.answer(answers("second"))
        model.scene(.background)
        model.scene(.active)
        for _ in 0..<500 where model.models.map(\.provider) != ["second"] { try await Task.sleep(for: .milliseconds(10)) }

        XCTAssertEqual(model.models.map(\.provider), ["second"])
        XCTAssertEqual(model.chatDefaults?.model, "second:one")
        await model.forget()
    }

    func testADeletedChatsStepsChoiceIsPruned() {
        let model: AppModel = AppModel()
        model.stepsOverrides = ["thr_gone": false, "thr_kept": true]
        var next: EngineSnapshot = .empty
        next.list = ListReducer.deletedHere(next.list, threads: ["thr_gone"])
        next.transport = .offline

        model.showFixture(next, mac: "MacBook Air", teams: [])

        XCTAssertEqual(model.stepsOverrides, ["thr_kept": true])
        model.stepsOverrides = [:]
    }

    func testTheAnsweredAsksKeepTheNewestOnesAcrossALaunch() {
        let model: AppModel = AppModel()
        model.resetPairedState()
        for number in 0...AppModel.answeredKept { model.noteAnswered("apr_\(number)") }

        let later: AppModel = AppModel()

        XCTAssertEqual(later.answeredHere.count, AppModel.answeredKept)
        XCTAssertFalse(later.answeredHere.contains("apr_0"), "the oldest is the one let go")
        XCTAssertTrue(later.answeredHere.contains("apr_\(AppModel.answeredKept)"))
        later.resetPairedState()
    }

    func testANewPairingDropsTheCopiesOfAnEarlierOne() throws {
        let cache: SyncCache = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil)
        cache.saveLastContact(1)

        Engine.eraseCopies(in: folder)

        XCTAssertNil(cache.loadLastContact())
    }
}
