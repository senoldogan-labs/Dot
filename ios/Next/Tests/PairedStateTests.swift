import XCTest
import os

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
            let asks: PhoneAskLoop = PhoneAskLoop(api: api, handler: PhoneAsks(isOnScreen: PhoneAsks.appIsOnScreen), clock: SystemClock())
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
        model.routedSends = [RoutedSend(id: UUID(), thread: "thr_old", notice: .stoppedAll)]
        model.noteHelpers(["thr_helper"], of: "thr_old")
        model.rememberLoop(AppModel.MadeLoop(run: "run_old", typed: "/loop"), in: "thr_old")
        let file: ComposerAttachment = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "note.txt", mediaType: "text/plain", data: Data([1]))))
        model.keepSentFiles("key_old", [file])
        model.homeFilter = .working
        model.developerMode = true
        model.pinnedBots = ["agt_old"]
        model.mutedBots = ["agt_old"]
        model.stepsOverrides = ["thr_old": false]
        model.noteAnswered("apr_old")
        UserDefaults.standard.set(true, forKey: PrefKey.firstStepsHidden)
        let waiting: QueuedMessageView = QueuedMessageView(id: "msg_old", threadId: "thr_old", position: 1, text: "Old", createdAt: 1, source: "ui")
        model.steerQueued(waiting, listedIn: "thr_old") { _ in }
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

        let answer: Loadable<Int> = await model.readPaired(.agents) { _ throws(DaemonRequestError) -> Int in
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

    /// Item 4483: the shell's first picture is what the phone holds, with the chat last open on the screen; no turn of a busy
    /// main thread lies between. A tap that names another place meanwhile wins.
    func testALaunchOpensAtTheLastChatBeforeTheShellIsDrawnUnlessATapNamedAnotherPlace() async throws {
        var kept: ListProjection = ListProjection.drawn(rows: [
            ThreadRow(
                summary: ThreadSummary(
                    id: "thr_last", title: "Last", source: "ui", createdAt: 1, updatedAt: 1, pinnedAt: nil, runCount: 1, latestRunId: "r",
                    latestStatus: "done", latestCreatedAt: 1, unread: false, actorId: nil, lastMessage: "", lastRole: "user"),
                revision: 1, asks: 0, helpers: 0, background: [])
        ])
        kept.revision = 1
        /// The app as it starts on a phone that holds the list and the chat last open.
        func started() -> AppModel {
            SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil)
                .saveList(kept, version: "1", now: Date().timeIntervalSince1970)
            LastChatStore.save(LastChat(mac: "other.tail0a1b2.ts.net", bot: dotAgentId, thread: "thr_last"))
            let model: AppModel = AppModel()
            model.load(read: paired())
            return model
        }
        defer { LastChatStore.clear() }
        let model: AppModel = started()
        // The read goes on beside the main thread, which nothing here gives a turn.
        while model.phase == .loading { model.screenConnects() }

        XCTAssertEqual(model.list.rows.map(\.summary.id), ["thr_last"])
        XCTAssertEqual(model.opensAt, BotRoute(bot: dotAgentId, thread: "thr_last", find: nil))

        model.openNotification(route: "#/runs/run_2")
        XCTAssertNotNil(model.requestedRun)
        XCTAssertNil(model.opensAt)
        await model.forget()

        // A tap that brings the app to the screen is known before the shell is made and says only later what it names. iOS may have
        // started the app in the background long before.
        for startedBefore in [false, true] {
            let tapped: AppModel = started()
            if !startedBefore { tapped.tapComes() }
            while tapped.phase == .loading { tapped.screenConnects() }
            if startedBefore {
                XCTAssertNotNil(tapped.opensAt)
                tapped.tapComes()
            }
            XCTAssertNil(tapped.opensAt)
            XCTAssertTrue(tapped.tapIsComing)
            tapped.tapIsTold()
            XCTAssertFalse(tapped.tapIsComing)
            await tapped.forget()
        }
    }

    /// Item 4485: the chat last open was another bot's. Its bot is known from the phone's own copy, so the first picture has its head.
    func testALaunchNamesTheBotOfTheLastChatBeforeTheMacHasAnswered() async throws {
        let cache: SyncCache = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil)
        var kept: ListProjection = ListProjection.drawn(rows: [
            ThreadRow(
                summary: ThreadSummary(
                    id: "thr_kaya", title: "Garden", source: "ui", createdAt: 1, updatedAt: 1, pinnedAt: nil, runCount: 1, latestRunId: "r",
                    latestStatus: "done", latestCreatedAt: 1, unread: false, actorId: "agt_1", lastMessage: "", lastRole: "user"),
                revision: 1, asks: 0, helpers: 0, background: [])
        ])
        kept.revision = 1
        let now: Double = Date().timeIntervalSince1970
        cache.saveList(kept, version: "1", now: now)
        let bot: AgentRecord = AgentRecord(
            id: "agt_1", name: "Kaya", role: "", instructions: "Orders", effort: nil, approvals: nil, tools: [], createdAt: 1, updatedAt: 1, look: nil,
            pausedAt: nil, refuses: nil)
        cache.saveBots(KeptBots(agents: [AgentSummary(record: bot, home: nil, load: nil)], teams: []), version: "1", now: now)
        LastChatStore.save(LastChat(mac: "other.tail0a1b2.ts.net", bot: "agt_1", thread: "thr_kaya"))
        defer { LastChatStore.clear() }
        let model: AppModel = AppModel()
        model.load(read: paired())
        while model.phase == .loading { model.screenConnects() }

        XCTAssertEqual(model.bots.map(\.record.name), ["Dot", "Kaya"])
        let route: BotRoute = try XCTUnwrap(model.opensAt)
        XCTAssertEqual(headBot(of: route, in: model.bots)?.record.name, "Kaya")
        XCTAssertEqual(route.cachedRestoreThread, "thr_kaya", "whose chat it is, the Mac alone says")
        XCTAssertEqual(model.agentsReadForStart, .waiting, "the Mac is asked all the same")
        let refused: SettingsFailure? = await model.renameBot(try XCTUnwrap(model.bots.last).record, to: "Kaya the gardener")
        XCTAssertNotNil(refused, "the copy lacks the bot's instructions, and a rename sends the whole record back")

        let dot: AgentSummary = AgentSummary(record: AppModel.fallbackDot, home: nil, load: nil)
        model.keepAgentsRead(.loaded([dot, AgentSummary(record: bot, home: nil, load: nil)]))
        XCTAssertEqual(model.lastChatOwner(savedBot: "agt_1", thread: "thr_kaya"), "agt_1")
        // It was deleted meanwhile: the chat stays on the screen, and goes to Dot once no group has it either (item 3670).
        model.keepAgentsRead(.loaded([dot]))
        XCTAssertNil(model.lastChatOwner(savedBot: "agt_1", thread: "thr_kaya"))
        model.keepTeamsRead(.loaded([]))
        XCTAssertEqual(model.lastChatOwner(savedBot: "agt_1", thread: "thr_kaya"), dotAgentId)

        // A group's chat is as much the Mac's to say.
        model.teams = [TeamSummary(record: NamedRecord(id: "agt_1", name: "Garden", role: nil, purpose: nil), members: [], home: nil, main: .none)]
        XCTAssertEqual(model.lastChatOwner(savedBot: "agt_1", thread: "thr_kaya"), "agt_1")
        model.teamsAreKept = true
        XCTAssertNotEqual(model.lastChatOwner(savedBot: "agt_1", thread: "thr_kaya"), "agt_1", "the phone's own copy of a group settles nothing")
        await model.forget()
    }

    /// Item 3741: Control Center over the app is no return to it.
    func testAChatFilterStaysOverAnInactiveMomentAndGoesOnAReturn() async throws {
        let model: AppModel = AppModel()
        await model.load(read: paired())?.value
        model.scene(.active)
        model.homeFilter = .working

        model.scene(.inactive)
        model.scene(.active)
        XCTAssertEqual(model.homeFilter, .working)

        model.scene(.inactive)
        model.scene(.background)
        model.scene(.inactive)
        model.scene(.active)
        XCTAssertEqual(model.homeFilter, .all)
        await model.forget()
    }

    /// Item 3741: one failed request does not leave the Mac without the phone's Face ID key until the next start.
    func testAFaceIDKeyTheMacDidNotHearOfIsToldAgainAndThenNoMore() async {
        let sent: OSAllocatedUnfairLock<[String]> = OSAllocatedUnfairLock(initialState: [])
        let registration: PaymentFaceRegistration = PaymentFaceRegistration()
        func tell(_ key: String) async {
            await registration.tell(
                key: { () async throws(PaymentFaceError) in key },
                send: { key async throws(DaemonRequestError) in
                    let tries: Int = sent.withLock { $0.append(key); return $0.count }
                    guard tries > 1 else { throw .status(path: "/api/phone/payment-key", code: 503, body: "") }
                    return PaymentKeysView(phones: [], pending: [], passkeys: [], sent: "registered")
                })
        }

        await tell("one")
        await tell("one")
        await tell("one")
        XCTAssertEqual(sent.withLock { $0 }, ["one", "one"])

        // Another face or finger on the phone makes another key.
        await tell("two")
        XCTAssertEqual(sent.withLock { $0 }, ["one", "one", "two"])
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

    func testOrdinaryChoiceAdmissionPrecedesItsOutboxSnapshot() {
        let model = AppModel()
        model.showSettingsFixture(.keyRefused)
        model.resetPairedState()
        defer { model.resetPairedState() }
        XCTAssertTrue(model.beginChoice("apr_first"))
        XCTAssertFalse(model.beginChoice("apr_first"), "two stale callbacks cannot both be admitted")
        XCTAssertTrue(model.beginChoice("apr_other"), "one card does not hold a different card")
        XCTAssertFalse(model.answeredHere.contains("apr_first"), "a tap is not a receipt")
        let first = OutboxItem(id: "first", action: .decision(approval: "apr_first", run: "r", thread: "t", approve: true, note: "A", remember: false), createdAt: 0)
        let duplicate = OutboxItem(id: "old_duplicate", action: .decision(approval: "apr_first", run: "r", thread: "t", approve: false, note: "", remember: false), createdAt: 0)
        let other = OutboxItem(id: "other", action: .decision(approval: "apr_other", run: "r", thread: "t", approve: true, note: "B", remember: false), createdAt: 0)
        model.recordChoiceOutcome(.answered(first, status: "approved"))
        model.recordChoiceOutcome(.expired(duplicate, status: "approved"))
        XCTAssertEqual(model.choiceReply("apr_first"), .received)
        XCTAssertTrue(model.answeredHere.contains("apr_first"))
        XCTAssertFalse(model.beginChoice("apr_first"))
        model.recordChoiceOutcome(.expired(other, status: "left"))
        XCTAssertEqual(model.choiceReply("apr_other"), .retry)
        XCTAssertTrue(model.beginChoice("apr_other"))
    }

    /// A message the share sheet of an earlier version kept for an earlier Mac: it names no pairing, so only its erasing
    /// keeps it from the next one.
    private func keepShare() throws {
        let inbox: ShareInbox = try XCTUnwrap(ShareInbox.inGroup())
        let host: DaemonHost = DaemonHost(name: "first.tail0a1b2.ts.net", origin: URL(string: "https://first.tail0a1b2.ts.net")!)
        let api: DaemonAPI = DaemonAPI(host: host, key: StubMac.key, session: .shared, streamSession: .shared)
        var kept: SharedSend = try inbox.keep(
            id: newMessageKey(), target: .newChat(agent: nil), text: "For the first Mac", files: [], now: 1, pairing: PairingMark(api: api))
        kept.pairing = nil
        try JSONEncoder().encode(kept).write(to: inbox.folder.appending(path: kept.id + ".ready"))
    }

    /// What the next Mac's outbox holds once it has taken whatever the share inbox still has.
    private func takenByTheNextMac(_ model: AppModel) async throws -> [OutboxItem] {
        let engine: Engine = try XCTUnwrap(model.engine)
        _ = await engine.outbox.adopt(from: try XCTUnwrap(ShareInbox.inGroup()))
        return await engine.outbox.current
    }

    /// Item 3739: a phone that lost its key was never forgotten and still holds what it kept of the earlier Mac.
    func testANewPairingDropsWhatAnEarlierOneLeft() async throws {
        let group: URL = try XCTUnwrap(Engine.groupFolder())
        let cache: SyncCache = SyncCache(folder: group.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil)
        cache.saveLastContact(1)
        try keepShare()
        let model: AppModel = AppModel()

        await model.installNewPairing(read: paired())

        let taken: [OutboxItem] = try await takenByTheNextMac(model)
        XCTAssertEqual(taken, [])
        XCTAssertNil(cache.loadLastContact())
        await model.forget()
    }

    func testAForgottenMacsShareIsGoneBeforeTheNextMac() async throws {
        let model: AppModel = AppModel()
        try keepShare()

        await model.forget()
        XCTAssertEqual(try XCTUnwrap(ShareInbox.inGroup()).pending(), [])
        await model.installNewPairing(read: paired())

        let taken: [OutboxItem] = try await takenByTheNextMac(model)
        XCTAssertEqual(taken, [])
        await model.forget()
    }

    func testATapWhileUnpairedIsNotOpenedOnTheNextMac() async throws {
        let model: AppModel = AppModel()
        await model.forget()

        model.openNotification(route: "#/runs/run_a")
        model.open(url: try XCTUnwrap(URL(string: "https://first.tail0a1b2.ts.net/#/runs/run_b")))

        XCTAssertNil(model.runNavigation)
        XCTAssertTrue(model.tapNotOpened)
        await model.installNewPairing(read: paired())
        XCTAssertNil(model.runNavigation)
        XCTAssertFalse(model.tapNotOpened)
        await model.forget()
    }

    func testATapWaitingForTheKeyIsDroppedWhenThereIsNoPairing() async {
        let model: AppModel = AppModel()
        model.openNotification(route: "#/runs/run_a")
        XCTAssertNotNil(model.requestedRun)

        await model.load(read: { .unpaired })?.value

        XCTAssertNil(model.runNavigation)
        XCTAssertTrue(model.tapNotOpened)
    }

    func testATapWaitingForTheKeyIsKeptOnlySoLong() async {
        for (waited, opens) in [(AppModel.tapKept - 1, true), (AppModel.tapKept + 1, false)] {
            let model: AppModel = AppModel()
            var now: Date = Date(timeIntervalSince1970: 1_000)
            model.tapClock = { now }
            model.openNotification(route: "#/runs/run_a")
            now += waited

            await model.load(read: paired())?.value

            XCTAssertEqual(model.requestedRun != nil, opens, "after \(waited) s")
            await model.forget()
        }
    }
}
