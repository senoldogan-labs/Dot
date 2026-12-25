import Foundation
import XCTest

@testable import DotEngine

/// The Activity tab's calls (item 1826): each reaches its route with its method and body, and decodes what the daemon
/// answered (the answers below were read from a real daemon, `ios/Next/scripts/e2e_daemon.py --seed-activity`).
final class ActivityTests: XCTestCase {
    private static let host: String = "activity.test"

    override func setUp() {
        super.setUp()
        ActivityDaemon.reset()
    }

    private func api() -> DaemonAPI {
        let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ActivityDaemon.self]
        let session: URLSession = URLSession(configuration: configuration)
        return DaemonAPI(host: DaemonHost(name: Self.host, origin: URL(string: "https://\(Self.host)")!), key: "k", session: session, streamSession: session)
    }

    func testTheActivityAndTheAwayViewDecodeAsTheDaemonSendsThem() async throws {
        ActivityDaemon.answer("GET /api/activity", 200, Answers.activity)
        ActivityDaemon.answer("GET /api/away", 200, Answers.away)
        let activity: ActivityView = try await api().activity()
        XCTAssertEqual(activity.recent.map(\.status), ["failed", "done"])
        XCTAssertEqual(activity.due.first?.kind, "schedule")
        XCTAssertNil(activity.due.first?.runId)
        XCTAssertEqual(activity.due.first?.actorId, "sch_mwvofvpd_52ba77", "the face a row wears, for an agent's profile")
        XCTAssertNil(activity.recent.first?.actorId)
        XCTAssertFalse(activity.isEmpty)
        let away: AwayView = try await api().away(since: 1000)
        XCTAssertEqual([away.done, away.failed, away.drafts], [1, 1, 1])
        XCTAssertEqual(away.decisions.yoloApproved, 2)
        XCTAssertEqual(away.decisionRuns.first?.reviewer, 1)
        XCTAssertEqual(away.runs.first?.title, "Nightly backup")
        XCTAssertNil(away.runs.first?.agentId)
        XCTAssertEqual(ActivityDaemon.seen.last?.query, "since=1000.0")
    }

    func testPushRegistersEachTokenOnItsOwnPairedRoute() async throws {
        let device: PhonePushToken = try XCTUnwrap(PhonePushToken(Data(repeating: 0xab, count: 32)))
        let activity: PhonePushToken = try XCTUnwrap(PhonePushToken(Data(repeating: 0x0f, count: 40)))
        let routes: [String] = [
            "POST /api/phone/apns", "POST /api/phone/live-start-token", "POST /api/phone/apns/activity",
            "DELETE /api/phone/apns/activity", "DELETE /api/phone/live-start-token",
            "DELETE /api/phone/apns",
        ]
        for route in routes { ActivityDaemon.answer(route, 204, "") }
        let daemon: DaemonAPI = api()
        try await daemon.registerDevicePush(device, environment: .sandbox, previewKey: nil, order: 7)
        try await daemon.registerLiveStart(activity)
        try await daemon.registerFleetPush(activity)
        try await daemon.forgetFleetPush(activity)
        try await daemon.forgetLiveStart()
        try await daemon.forgetDevicePush(order: 8)
        let requests: [ActivityDaemon.Seen] = ActivityDaemon.seen
        XCTAssertEqual(requests.map(\.line), routes)
        XCTAssertEqual(requests.map(\.postOrder), ["7", nil, nil, nil, nil, "8"])
        let deviceBody: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: XCTUnwrap(requests.first?.body))
        XCTAssertEqual(deviceBody, ["device_token": .string(String(repeating: "ab", count: 32)), "start_token": .null, "environment": .string("sandbox")])
        let fleetBody: [String: String] = try JSONDecoder().decode([String: String].self, from: XCTUnwrap(requests.dropFirst(2).first?.body))
        XCTAssertEqual(fleetBody, ["run_id": "fleet", "token": String(repeating: "0f", count: 40)])
        XCTAssertEqual(requests.dropFirst(3).first?.query, "token=" + String(repeating: "0f", count: 40))
        XCTAssertNil(PhonePushToken(Data(repeating: 0, count: 31)))
        XCTAssertNil(PhonePushToken(Data(repeating: 0, count: 257)))
        XCTAssertEqual(PhonePushEnvironment(entitlement: "production"), .production)
        XCTAssertEqual(PhonePushEnvironment(entitlement: "development"), .sandbox)
        XCTAssertNil(PhonePushEnvironment(entitlement: ""))
    }

    func testAppleAndWidgetLinksAcceptOnlyAnExactRunRoute() throws {
        let run: String = "run_a9_2"
        XCTAssertEqual(PhoneRunLink.run(inRoute: "#/runs/" + run), run)
        XCTAssertEqual(PhoneRunLink.run(inURL: try XCTUnwrap(PhoneRunLink.url(forRun: run))), run)
        XCTAssertNil(PhoneRunLink.run(inRoute: "#/runs/" + run + "/anything"))
        XCTAssertNil(PhoneRunLink.run(inRoute: "#/runs/" + run + "?x=1"))
        XCTAssertNil(PhoneRunLink.run(inURL: try XCTUnwrap(URL(string: "dotnext://run/" + run + "#elsewhere"))))
        XCTAssertNil(PhoneRunLink.run(inURL: try XCTUnwrap(URL(string: "dotagent://run/" + run))))
    }

    func testMarkingReadSendsTheMomentShown() async throws {
        ActivityDaemon.answer("POST /api/away/read", 200, #"{"read_at":1795584148.06}"#)
        let read: AwayRead = try await api().markAwayRead(until: 1_795_584_148.06)
        XCTAssertEqual(read.readAt, 1_795_584_148.06)
        let body: [String: Double] = try JSONDecoder().decode([String: Double].self, from: XCTUnwrap(ActivityDaemon.seen.last?.body))
        XCTAssertEqual(body, ["until": 1_795_584_148.06])
    }

    func testTheBriefAndTheCheckinAreReadAndSetWhole() async throws {
        ActivityDaemon.answer("PUT /api/brief", 200, Answers.brief)
        ActivityDaemon.answer("GET /api/checkin", 200, Answers.checkin)
        let brief: BriefView = try await api().changeBrief(BriefChange(enabled: true, time: "07:30", days: "weekdays", lines: ["The roof repair"]))
        XCTAssertEqual(brief.scheduleId, "sch_mwvofvpd_52ba77")
        XCTAssertEqual(brief.lines, ["The roof repair"])
        let sent: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: XCTUnwrap(ActivityDaemon.seen.last?.body))
        XCTAssertEqual(Set(sent.keys), ["enabled", "time", "days", "lines"])
        let checkin: CheckinView = try await api().checkin()
        XCTAssertFalse(checkin.enabled)
        XCTAssertEqual([checkin.time, checkin.days], ["18:00", "every"])
        XCTAssertFalse(checkin.custom)
        XCTAssertNil(checkin.cron)
        XCTAssertNil(checkin.scheduleId)
    }

    /// Item 4202: a History says what the schedule says now, not what it said when the page was opened.
    func testAScheduleHistoryReadsTheScheduleWithItsRuns() async throws {
        let line: String = "GET /api/schedules/sch_mwvofvpd_52ba77"
        ActivityDaemon.answer(line, 200, Answers.schedule.replacingOccurrences(of: #""last_status":"""#, with: #""last_status":"failed: no model""#))
        ActivityDaemon.answer("\(line)/firings", 200, "[]")
        let first: ScheduleHistory = try await api().scheduleHistory("sch_mwvofvpd_52ba77", limit: 20)
        XCTAssertEqual(first.schedule.record.lastStatus, "failed: no model")
        ActivityDaemon.answer(line, 200, Answers.schedule)
        let pulled: ScheduleHistory = try await api().scheduleHistory("sch_mwvofvpd_52ba77", limit: 20)
        XCTAssertEqual(pulled.schedule.record.lastStatus, "")
        XCTAssertEqual(pulled.firings, [])
    }

    /// Item 3662: a switch says nothing of the time, the days or the lines, which may have changed on the Mac since.
    func testTheBriefAndTheCheckinAreSwitchedAlone() async throws {
        ActivityDaemon.answer("POST /api/schedules/sch_mwvofvpd_52ba77/disable", 200, Answers.schedule)
        ActivityDaemon.answer("GET /api/brief", 200, Answers.brief)
        ActivityDaemon.answer("PUT /api/checkin", 200, Answers.checkin)
        let brief: BriefView = try JSONDecoder().decode(BriefView.self, from: Data(Answers.brief.utf8))
        _ = try await api().switchBrief(brief, on: false)
        XCTAssertEqual(ActivityDaemon.seen.map(\.line), ["POST /api/schedules/sch_mwvofvpd_52ba77/disable", "GET /api/brief"])
        let checkin: CheckinView = try JSONDecoder().decode(CheckinView.self, from: Data(Answers.checkin.utf8))
        _ = try await api().switchCheckin(checkin, on: true)
        XCTAssertEqual(ActivityDaemon.seen.last?.line, "PUT /api/checkin", "one never made has no schedule to switch")
    }

    /// Item 3857: a new time leaves the brief and the check-in on or off as the Mac has them now.
    func testANewTimeKeepsWhetherTheBriefAndTheCheckinAreOn() async throws {
        ActivityDaemon.answer("GET /api/brief", 200, Answers.brief)
        ActivityDaemon.answer("PUT /api/brief", 200, Answers.brief)
        ActivityDaemon.answer("GET /api/checkin", 200, Answers.checkin)
        ActivityDaemon.answer("PUT /api/checkin", 200, Answers.checkin)
        let brief: BriefView = try JSONDecoder().decode(BriefView.self, from: Data(Answers.brief.utf8))
        _ = try await api().retimeBrief(time: "06:15", days: "every", lines: ["The visa office"])
        XCTAssertEqual(
            try JSONDecoder().decode(BriefChange.self, from: XCTUnwrap(ActivityDaemon.seen.last?.body)),
            BriefChange(enabled: brief.enabled, time: "06:15", days: "every", lines: ["The visa office"]))
        _ = try await api().retimeCheckin(time: "21:30", days: "weekdays")
        XCTAssertEqual(
            try JSONDecoder().decode(CheckinChange.self, from: XCTUnwrap(ActivityDaemon.seen.last?.body)),
            CheckinChange(enabled: false, time: "21:30", days: "weekdays"))
        XCTAssertEqual(ActivityDaemon.seen.map(\.line), ["GET /api/brief", "PUT /api/brief", "GET /api/checkin", "PUT /api/checkin"])
    }

    /// Item 3858: each write of a learned skill and of an app's actions, as the daemon's routes take it.
    func testLearnedSkillsAndAnAppsActionsAreWritten() async throws {
        let list: String = #"{"items":[{"name":"learned-invoices","description":"d","kind":"k","retired":false,"agent_id":"ag_1","shared":true,"resting":false}],"rest_days":60}"#
        for line in ["GET /api/skills/learned", "PUT /api/skills/learned/learned-invoices", "POST /api/skills/learned/learned-invoices/wake", "DELETE /api/skills/learned/learned-invoices", "DELETE /api/skills/learned/learned-invoices/retired"] {
            ActivityDaemon.answer(line, 200, list)
        }
        let read: LearnedSkills = try await api().learnedSkills()
        XCTAssertEqual(read.items.map(\.agentId), ["ag_1"])
        _ = try await api().shareLearnedSkill("learned-invoices", shared: true)
        XCTAssertEqual(try JSONDecoder().decode([String: Bool].self, from: XCTUnwrap(ActivityDaemon.seen.last?.body)), ["shared": true])
        _ = try await api().wakeLearnedSkill("learned-invoices")
        _ = try await api().deleteLearnedSkill("learned-invoices")
        XCTAssertEqual(ActivityDaemon.seen.last?.line, "DELETE /api/skills/learned/learned-invoices")
        _ = try await api().deleteRetiredSkill("learned-invoices")
        XCTAssertEqual(ActivityDaemon.seen.last?.line, "DELETE /api/skills/learned/learned-invoices/retired")

        ActivityDaemon.answer("GET /api/mcp/servers/notion/offered", 200, #"{"server":"notion","tools":[{"name":"search","description":"s"},{"name":"fetch","description":"f"},{"name":"write","description":"w"}],"allow":["fetch","gone"]}"#)
        ActivityDaemon.answer("PUT /api/mcp/servers/notion/allow", 200, #"{"name":"notion","origin":"connected","service":"notion","state":"ready","error":null,"read_only":null,"signs_in":true,"link":null,"picks_tools":true}"#)
        var pick: ActionPick = ActionPick(try await api().offeredActions(of: "notion"))
        XCTAssertEqual(pick.chosen, ["fetch"], "an action the app no longer has is passed over")
        XCTAssertFalse(pick.canSave, "nothing changed")
        pick.set("fetch", false)
        XCTAssertFalse(pick.canSave, "none is no choice")
        pick.set("write", true)
        pick.set("search", true)
        let saved: McpServerView = try await api().chooseActions(pick.chosen, of: "notion")
        XCTAssertEqual(saved.picksTools, true)
        XCTAssertEqual(try JSONDecoder().decode([String: [String]].self, from: XCTUnwrap(ActivityDaemon.seen.last?.body)), ["tools": ["search", "write"]])
        let every: OfferedActions = try JSONDecoder().decode(OfferedActions.self, from: Data(#"{"server":"n","tools":[{"name":"a","description":""}],"allow":[]}"#.utf8))
        XCTAssertTrue(ActionPick(every).all, "no list means all")
    }

    func testTheInitiativeListAndItsActions() async throws {
        ActivityDaemon.answer("GET /api/initiative", 200, Answers.initiative)
        ActivityDaemon.answer("POST /api/initiative/todos/todo_1/drop", 200, Answers.initiative)
        ActivityDaemon.answer("POST /api/initiative/todos", 201, Answers.initiative)
        let view: InitiativeView = try await api().initiative()
        XCTAssertEqual(view.todos.map(\.status), ["open", "open", "dropped"])
        XCTAssertEqual(view.waiting, 2)
        XCTAssertEqual(view.approvals, "yolo")
        _ = try await api().dropTodo("todo_1")
        XCTAssertEqual(ActivityDaemon.seen.last?.line, "POST /api/initiative/todos/todo_1/drop")
        _ = try await api().addTodo(title: "Renew the domain")
        let body: [String: String] = try JSONDecoder().decode([String: String].self, from: XCTUnwrap(ActivityDaemon.seen.last?.body))
        XCTAssertEqual(body, ["title": "Renew the domain", "why": ""])
    }

    func testAWatcherSwitchSendsOnlyEnabledAndTheFormSendsItsOpenedRevision() async throws {
        ActivityDaemon.answer("GET /api/watchers", 200, Answers.watchers)
        let watchers: [WatcherView] = try await api().watchers()
        XCTAssertEqual(watchers.map(\.kind), ["github", "mail"])
        XCTAssertNil(watchers[0].lookedAt)
        let landlord: WatcherView = watchers[1]
        let reply = #"{"id":"wch_mwvofvol_a4cc58","revision":"after","name":"New name","kind":"mail","enabled":false,"account":"new@example.com","words":"new","minutes":15,"action":"tell","goal":"","last":"","told":0}"#
        ActivityDaemon.answer("PATCH /api/watchers/\(landlord.id)", 200, reply)
        let off = try await api().setWatcherEnabled(landlord.id, enabled: false)
        XCTAssertEqual(off.id, landlord.id)
        XCTAssertEqual(off.name, "New name")
        XCTAssertEqual(off.account, "new@example.com")
        XCTAssertEqual(off.minutes, 15)
        XCTAssertFalse(off.enabled)
        XCTAssertEqual(try JSONDecoder().decode([String: Bool].self, from: XCTUnwrap(ActivityDaemon.seen.last?.body)), ["enabled": false])

        let revision = try XCTUnwrap(landlord.revision)
        _ = try await api().changeWatcher(landlord.id, revision: revision, choices: landlord.choices)
        let body = try JSONDecoder().decode([String: JSONValue].self, from: XCTUnwrap(ActivityDaemon.seen.last?.body))
        XCTAssertEqual(Set(body.keys), ["revision", "choices"])
        XCTAssertEqual(body["revision"], .string("before"))
        XCTAssertEqual(body["choices"], .object([
            "name": .string("Landlord"), "kind": .string("mail"), "enabled": .bool(true),
            "account": .string("me@example.com"), "words": .string("my landlord"), "minutes": .int(5),
            "action": .string("tell"), "goal": .string(""), "check": .string(""),
        ]), "the edit sends every original form field, never the switch receipt's choices")
        XCTAssertEqual(landlord.choices, WatcherRequest(name: "Landlord", kind: "mail", enabled: true, account: "me@example.com", words: "my landlord", minutes: 5, action: "tell", goal: "", check: ""))
    }

    func testAWatcherIsMadeFromItsOptionsAndDeleted() async throws {
        ActivityDaemon.answer("GET /api/watchers/options", 200, Answers.watcherOptions)
        let options: WatcherOptions = try await api().watcherOptions()
        XCTAssertEqual(options.accounts, [WatcherAccountChoice(provider: "google", address: "me@example.com")])
        XCTAssertTrue(options.github)
        XCTAssertEqual(options.minutes, ["mail": 5, "github": 5, "calendar": 15, "check": 15])
        XCTAssertEqual(options.tellsPerHour, 6)
        XCTAssertEqual(options.runsPerHour, 2)
        XCTAssertTrue(options.looking)
        let watcher: String = String(Answers.watchers.dropFirst().dropLast()).components(separatedBy: "},{")[1]
        ActivityDaemon.answer("POST /api/watchers", 201, "{" + watcher)
        let made: WatcherView = try await api().createWatcher(
            WatcherRequest(name: "Landlord", kind: "mail", enabled: true, account: "me@example.com", words: "my landlord", minutes: 5, action: "tell", goal: "", check: ""))
        XCTAssertEqual(made.id, "wch_mwvofvol_a4cc58")
        XCTAssertEqual(made.createdAt, 1795584148.005696)
        XCTAssertEqual(made.primed, false)
        XCTAssertNil(made.errorAt)
        let sent: WatcherRequest = try JSONDecoder().decode(WatcherRequest.self, from: XCTUnwrap(ActivityDaemon.seen.last?.body))
        XCTAssertEqual(sent.name, "Landlord")
        XCTAssertEqual(ActivityDaemon.seen.last?.line, "POST /api/watchers")
        ActivityDaemon.answer("DELETE /api/watchers/\(made.id)", 200, "{" + watcher)
        let deleted: WatcherView = try await api().deleteWatcher(made.id)
        XCTAssertEqual(deleted.id, made.id)
        XCTAssertEqual(ActivityDaemon.seen.last?.line, "DELETE /api/watchers/\(made.id)")
    }

    func testACheckWatcherFormKeepsItsCheckAndAnOldMacHasNoRevision() async throws {
        let json: String = #"{"id":"w_c","revision":"before","name":"Disk","kind":"check","enabled":true,"account":"","words":"","minutes":15,"action":"tell","goal":"","check":"disk.sh","looked_at":null,"next_look_at":null,"error":null,"last":"","told":0}"#
        let watcher: WatcherView = try JSONDecoder().decode(WatcherView.self, from: Data(json.utf8))
        XCTAssertEqual(watcher.choices.check, "disk.sh", "the route refuses a check edit without its check")
        let switched = #"{"id":"w_c","revision":"after","name":"Disk","kind":"check","enabled":false,"account":"","words":"","minutes":15,"action":"tell","goal":"","check":"new.sh","last":"","told":0}"#
        ActivityDaemon.answer("PATCH /api/watchers/w_c", 200, switched)
        let off = try await api().setWatcherEnabled(watcher.id, enabled: false)
        XCTAssertEqual(try JSONDecoder().decode([String: Bool].self, from: XCTUnwrap(ActivityDaemon.seen.last?.body)), ["enabled": false])
        XCTAssertEqual(off.check, "new.sh", "the switch displays the Mac's current check, never the older form's")
        XCTAssertFalse(off.enabled)
        let older: String = #"{"id":"w_m","name":"Mail","kind":"mail","enabled":true,"account":"a@b.c","words":"x","minutes":5,"action":"tell","goal":"","looked_at":null,"next_look_at":null,"error":null,"last":"","told":0}"#
        let mail: WatcherView = try JSONDecoder().decode(WatcherView.self, from: Data(older.utf8))
        XCTAssertNil(mail.revision)
        XCTAssertEqual(mail.choices.check, "", "a view without the field (an older daemon) sends none")
    }

    func testTheDraftsThatWaitAndASendWithTheCardsWords() async throws {
        ActivityDaemon.answer("GET /api/drafts", 200, Answers.drafts)
        let drafts: [DraftView] = try await api().waitingDrafts(limit: 50)
        XCTAssertEqual(drafts.map(\.status), ["failed", "waiting"])
        XCTAssertTrue(drafts.allSatisfy(\.isOpen), "a failed send still waits for the owner")
        let sent: DraftView = DraftView(id: "d", runId: "r", channel: "mail", to: [], cc: [], subject: "", body: "", status: "sent", createdAt: 0, error: nil, mailbox: nil)
        XCTAssertFalse(sent.isOpen)
        XCTAssertEqual(drafts[0].error, "Messages could not reach the number.")
        XCTAssertTrue(drafts[1].body.contains("\n\n"), "the body keeps its lines")
        XCTAssertEqual(ActivityDaemon.seen.last?.query, "limit=50")
        ActivityDaemon.answer("POST /api/drafts/d/send", 409, #"{"message":"the draft no longer waits","context":{}}"#)
        do {
            _ = try await api().sendDraft("d", words: DraftWords(to: ["a@b.c"], cc: [], subject: "S", body: "B"))
            XCTFail("a draft answered elsewhere is refused")
        } catch {
            XCTAssertEqual(error.statusCode, 409)
        }
        let words: DraftWords = try JSONDecoder().decode(DraftWords.self, from: XCTUnwrap(ActivityDaemon.seen.last?.body))
        XCTAssertEqual(words, DraftWords(to: ["a@b.c"], cc: [], subject: "S", body: "B"))
    }
}

/// The daemon of these tests: canned answers by "METHOD /path", and every request it was sent.
final class ActivityDaemon: URLProtocol, @unchecked Sendable {
    struct Seen: Sendable {
        let line: String
        let query: String?
        let body: Data?
        /// The place a device registration carries (item 3725).
        let postOrder: String?
    }

    private static let lock: NSLock = NSLock()
    nonisolated(unsafe) private static var answers: [String: (Int, String)] = [:]
    nonisolated(unsafe) private static var log: [Seen] = []

    static func reset() { lock.withLock { answers = [:]; log = [] } }
    static func answer(_ line: String, _ code: Int, _ body: String) { lock.withLock { answers[line] = (code, body) } }
    static var seen: [Seen] { lock.withLock { log } }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let url: URL = request.url!
        // The proof gate's ask (item 2957) is answered as the daemon answers it and is not one of the calls a
        // test counts: the key these tests send is "k".
        if url.path() == "/api/proof" {
            let nonce: String = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "nonce" }?.value ?? ""
            let body: Data = Data("{\"proof\":\"\(expectedProof(key: "k", nonce: nonce))\"}".utf8)
            client?.urlProtocol(self, didReceive: HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: body)
            client?.urlProtocolDidFinishLoading(self)
            return
        }
        let line: String = "\(request.httpMethod ?? "GET") \(url.path())"
        let body: Data? = request.httpBody ?? request.httpBodyStream.map(Self.read)
        let (code, text): (Int, String) = Self.lock.withLock {
            Self.log.append(Seen(line: line, query: url.query(), body: body, postOrder: request.value(forHTTPHeaderField: "X-Dot-Post-Order")))
            return Self.answers[line] ?? (404, #"{"detail":"Not Found"}"#)
        }
        let response: HTTPURLResponse = HTTPURLResponse(url: url, statusCode: code, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(text.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    private static func read(_ stream: InputStream) -> Data {
        stream.open()
        defer { stream.close() }
        var data: Data = Data()
        var buffer: [UInt8] = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable {
            let count: Int = stream.read(&buffer, maxLength: buffer.count)
            if count <= 0 { break }
            data.append(buffer, count: count)
        }
        return data
    }
}

/// What a daemon seeded by `e2e_daemon.py --seed-activity` answered (2026-11-25).
private enum Answers {
    static let activity: String = #"""
{"waiting":[],"working":[],"ended_delegated":[],"recent":[{"id":"run_mwvofpd4_ffa37c","section":"recent","kind":"run","title":"Back up the projects folder.","detail":"","channel":"","since":1795584139.817495,"href":"#/runs/run_mwvofpd4_ffa37c","run_id":"run_mwvofpd4_ffa37c","status":"failed","minutes":0.000012032190958658855,"tokens":0,"steps":0,"parent_run_id":null,"actor_id":null,"root_thread_id":null},{"id":"run_mwvofpd1_6c5f10","section":"recent","kind":"run","title":"Read new client mail and draft replies.","detail":"","channel":"","since":1795584139.814574,"href":"#/runs/run_mwvofpd1_6c5f10","run_id":"run_mwvofpd1_6c5f10","status":"done","minutes":0.000015882651011149087,"tokens":0,"steps":0,"parent_run_id":null,"actor_id":null,"root_thread_id":null}],"due":[{"id":"due-sch_mwvofvpd_52ba77","section":"due","kind":"schedule","title":"Morning brief","detail":"fires at 07:30","channel":"","since":1795584600.0,"href":"#/settings/schedules","run_id":null,"status":"scheduled","minutes":null,"tokens":null,"steps":null,"parent_run_id":null,"actor_id":"sch_mwvofvpd_52ba77","root_thread_id":null}],"generated_at":1795584148.045768}
"""#
    static let away: String = #"""
{"since":1794979348.064328,"until":1795584148.064328,"done":1,"failed":1,"cancelled":0,"working":0,"runs":[{"run_id":"run_mwvofpd4_ffa37c","title":"Nightly backup","source":"schedule","agent_id":null,"status":"failed","steps":0,"created_at":1795584139.8167732,"finished_at":1795584139.817495,"answer":"The backup disk was not mounted."},{"run_id":"run_mwvofpd1_6c5f10","title":"Client mail check","source":"schedule","agent_id":null,"status":"done","steps":0,"created_at":1795584139.813621,"finished_at":1795584139.814574,"answer":"Two clients wrote; both replies are drafted for you."}],"decisions":{"reviewer_approved":1,"reviewer_denied":0,"yolo_approved":2,"yolo_denied":0},"decision_runs":[{"run_id":"run_mwvofpd1_6c5f10","title":"Client mail check","reviewer":1,"yolo":2,"denied":0}],"drafts":1}
"""#
    static let brief: String = #"""
{"enabled":true,"time":"07:30","days":"weekdays","custom":false,"cron":"30 7 * * 1-5","lines":["The roof repair"],"zone":"Europe/Helsinki","schedule_id":"sch_mwvofvpd_52ba77","next_local":"Wed 2026-11-25 07:30","last_local":null,"last_status":"","last_run_id":null,"accounts":0}
"""#
    static let schedule: String = #"""
{"record":{"id":"sch_mwvofvpd_52ba77","name":"Morning brief","cron":"30 7 * * 1-5","run_at":null,"goal":"g","mode":"research","enabled":false,"last_run_at":null,"next_run_at":null,"last_status":"","options":{},"runs_failed_in_row":0,"thread_id":null},"when":"cron 30 7 * * 1-5","next_local":null,"last_local":null,"run_at_input":null,"zone":"Europe/Helsinki","agent":null,"revision":"0f3a"}
"""#
    static let checkin: String = #"""
{"enabled":false,"time":"18:00","days":"every","custom":false,"cron":null,"zone":"Europe/Helsinki","schedule_id":null,"next_local":null,"last_local":null,"last_run_id":null}
"""#
    static let initiative: String = #"""
{"enabled":false,"looked_at":null,"todos":[{"id":"todo_mwvofpdc_4a2052","title":"Tidy the Downloads folder","why":"It holds 2,000 files from the last year.","source":"run","status":"open","attempts":0,"run_id":null,"note":"","updated_at":1795584139.8244},{"id":"todo_mwvofvme_f9b319","title":"Renew the domain before December","why":"","source":"owner","status":"open","attempts":0,"run_id":null,"note":"","updated_at":1795584147.926933},{"id":"todo_mwvofvmp_68e79e","title":"Sort the photo library","why":"","source":"owner","status":"dropped","attempts":0,"run_id":null,"note":"You took it off the list.","updated_at":1795584147.986083}],"idle_readable":true,"approvals":"yolo","peak_hours_utc":[],"costly_tokens":5000000}
"""#
    static let watchers: String = #"""
[{"id":"wch_mwvofvob_dd0d32","name":"Reviews asked of me","kind":"github","enabled":true,"account":"","words":"","minutes":10,"action":"tell","goal":"","created_at":1795584147.9958038,"primed":false,"looked_at":null,"next_look_at":0.0,"error":null,"error_at":null,"last":"","told":0},{"id":"wch_mwvofvol_a4cc58","revision":"before","name":"Landlord","kind":"mail","enabled":true,"account":"me@example.com","words":"my landlord","minutes":5,"action":"tell","goal":"","created_at":1795584148.005696,"primed":false,"looked_at":null,"next_look_at":0.0,"error":null,"error_at":null,"last":"","told":0}]
"""#
    static let watcherOptions: String = #"""
{"accounts":[{"provider":"google","address":"me@example.com"}],"github":true,"minutes":{"mail":5,"github":5,"calendar":15,"check":15},"tells_per_hour":6,"runs_per_hour":2,"looking":true}
"""#
    static let drafts: String = #"""
[{"id":"drf_mwvofpda_c099d0","run_id":"run_mwvofpd1_6c5f10","channel":"message","to":["+90 555 111 22 33"],"cc":[],"subject":"","body":"Running ten minutes late, see you at the café.","status":"failed","created_at":1795584139.822308,"decided_at":1795584139.8236501,"error":"Messages could not reach the number."},{"id":"drf_mwvofpd9_fb8b74","run_id":"run_mwvofpd1_6c5f10","channel":"mail","to":["ayse@example.com"],"cc":[],"subject":"Re: The March invoice","body":"Hi Ayşe,\n\nThanks, the invoice is paid; the receipt is attached.\n\nŞenol","status":"waiting","created_at":1795584139.821794,"decided_at":null,"error":null}]
"""#
}
