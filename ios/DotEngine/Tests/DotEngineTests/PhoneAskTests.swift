import XCTest

@testable import DotEngine

/// Item 2051: Dot's asks to the phone as the daemon writes them, the phone's answers as the daemon reads them
/// (`dotagent.phone.asks`), the times of both, and the loop that takes an ask and answers it.
final class PhoneAskTests: XCTestCase {
    private func decoded(_ json: String) throws -> PhoneAsk { try JSONDecoder().decode(PhoneAsk.self, from: Data(json.utf8)) }

    private func encoded(_ answer: PhoneAnswer) throws -> [String: JSONValue] {
        try JSONDecoder().decode([String: JSONValue].self, from: JSONEncoder().encode(answer))
    }

    func testEveryKindOfAskReadsAsTheDaemonWritesIt() throws {
        XCTAssertEqual(
            try decoded(#"{"id":"ask_1","kind":"calendar_events","start":"2026-11-28T00:00:00+03:00","end":"2026-11-29T00:00:00+03:00","query":"","limit":50}"#),
            .calendarEvents(CalendarEventsAsk(id: "ask_1", start: "2026-11-28T00:00:00+03:00", end: "2026-11-29T00:00:00+03:00", query: "", limit: 50)))
        XCTAssertEqual(try decoded(#"{"id":"ask_4","kind":"location"}"#), .location(id: "ask_4"))
        XCTAssertEqual(try decoded(#"{"id":"ask_4","kind":"location"}"#).id, "ask_4")
        XCTAssertEqual(
            try decoded(#"{"id":"ask_6","kind":"contacts_search","query":"Ada","fields":["phones","organization"],"limit":10}"#),
            .contactsSearch(ContactsSearchAsk(id: "ask_6", query: "Ada", fields: [.phones, .organization], limit: 10)))
        XCTAssertThrowsError(try decoded(#"{"id":"ask_5","kind":"photos"}"#), "a kind this app does not know is not guessed at")
    }

    /// Item 2621: a contacts answer as `dotagent.phone.asks.ContactsAnswer` reads it, cut to the daemon's limits.
    func testAContactsAnswerIsWrittenAsTheDaemonReadsIt() throws {
        let ada: PhoneContact = PhoneContact(
            id: "C-1", name: "Ada Lovelace", organization: "", jobTitle: "",
            phones: Array(repeating: LabeledValue(label: String(repeating: "l", count: 300), value: "+44 20 7946 0000"), count: 12), emails: [], addresses: [])
        let found: [String: JSONValue] = try encoded(.contacts(Array(repeating: ada, count: 30), more: false))
        XCTAssertEqual(Set(found.keys), ["kind", "contacts", "more"])
        XCTAssertEqual(found["more"], .bool(true), "what was cut is said to be more")
        guard case .array(let listed)? = found["contacts"], case .object(let first)? = listed.first,
            case .array(let phones)? = first["phones"], case .object(let phone)? = phones.first
        else { return XCTFail("no contacts") }
        XCTAssertEqual(listed.count, PhoneAskRules.mostContacts)
        XCTAssertEqual(Set(first.keys), ["id", "name", "organization", "job_title", "phones", "emails", "addresses"])
        XCTAssertEqual(phones.count, PhoneAskRules.mostContactValues)
        XCTAssertEqual(phone["label"]?.string?.count, PhoneAskRules.labelChars)
        XCTAssertEqual(
            try encoded(.refused(.notAsked, message: "Connect it first.")),
            ["kind": .string("refused"), "reason": .string("not_asked"), "message": .string("Connect it first.")])
    }

    /// Item 2621: no query lists the address book; numbers match by their digits, names by the starts of their words.
    func testAContactsSearchMatchesExactlyOrByTheStartsOfWords() {
        XCTAssertEqual(ContactMatch.of("  Ada Lov "), .words(["ada", "lov"]))
        XCTAssertEqual(ContactMatch.of("Ada@Example.com"), .email("ada@example.com"))
        XCTAssertEqual(ContactMatch.of("+90 (532) 000-00-00"), .phone("905320000000"))
        XCTAssertNil(ContactMatch.of("05"), "a number of too few digits matches nobody")
        XCTAssertNil(ContactMatch.of(" "))
        XCTAssertNil(ContactMatch.of("a b"), "a word of one letter would match most of the address book")
        let names: [String] = ["Ada Lovelace", "Analytical Engines"]
        let emails: [String] = ["ada@example.com"]
        let phones: [String] = ["+44 20 7946 0000"]
        func finds(_ query: String) -> Bool { ContactMatch.of(query)?.matches(names: names, emails: emails, phones: phones) ?? false }
        XCTAssertTrue(finds("ada"))
        XCTAssertTrue(finds("Lov ana"), "every word starts a word of the name or the organization")
        XCTAssertFalse(finds("love ada x"))
        XCTAssertFalse(finds("ace"), "inside a word is not the start of one")
        XCTAssertTrue(finds("ADA@example.com"))
        XCTAssertFalse(finds("@example.com"), "part of an email matches nobody")
        XCTAssertFalse(finds("example.com"))
        XCTAssertTrue(finds("020 7946 0000"), "a leading 0 for the country code")
        XCTAssertTrue(finds("+442079460000"))
        XCTAssertFalse(finds("7946"), "four digits are a number, but only a whole one matches")
        XCTAssertTrue(ContactMatch.of("ışık")?.matches(names: ["Işık Çelik"], emails: [], phones: []) ?? false)
        XCTAssertTrue(ContactMatch.of("celik")?.matches(names: ["Işık Çelik"], emails: [], phones: []) ?? false)
    }

    func testEveryAnswerIsWrittenAsTheDaemonReadsIt() throws {
        let event: PhoneEvent = PhoneEvent(
            id: "E1", title: "Lunch", start: "2026-11-28T12:00:00+03:00", end: "2026-11-28T13:00:00+03:00", allDay: false,
            location: "", notes: String(repeating: "n", count: 5000), calendar: "Home", organizer: "")
        let events: [String: JSONValue] = try encoded(.events([event], more: false))
        XCTAssertEqual(Set(events.keys), ["kind", "events", "more"])
        XCTAssertEqual(events["kind"]?.string, "events")
        guard case .array(let listed)? = events["events"], case .object(let first)? = listed.first else { return XCTFail("no events") }
        XCTAssertEqual(Set(first.keys), ["id", "title", "start", "end", "all_day", "location", "notes", "calendar", "organizer"])
        XCTAssertEqual(first["notes"]?.string?.count, PhoneAskRules.textChars, "the daemon's limit is kept here")

        let many: [String: JSONValue] = try encoded(.events(Array(repeating: event, count: 120), more: false))
        guard case .array(let cut)? = many["events"] else { return XCTFail("no events") }
        XCTAssertEqual(cut.count, PhoneAskRules.mostEvents)
        XCTAssertEqual(many["more"], .bool(true), "what was cut is said to be more")

        let here: [String: JSONValue] = try encoded(.location(latitude: 41, longitude: 29, accuracyM: 12, at: "2026-11-28T11:00:00Z"))
        XCTAssertEqual(Set(here.keys), ["kind", "latitude", "longitude", "accuracy_m", "at"])
        XCTAssertEqual(try encoded(.refused(.denied, message: "No.")), ["kind": .string("refused"), "reason": .string("denied"), "message": .string("No.")])
    }

    func testTimesAreMomentsWithAnOffsetOrDays() throws {
        let moment: Date = try XCTUnwrap(PhoneTimes.moment("2026-11-28T14:00:00+03:00"))
        XCTAssertEqual(moment.timeIntervalSince1970, 1_795_863_600)
        XCTAssertNil(PhoneTimes.moment("2026-11-28"), "a day is not a moment")
        let istanbul: TimeZone = try XCTUnwrap(TimeZone(identifier: "Europe/Istanbul"))
        XCTAssertEqual(PhoneTimes.wire(moment, zone: istanbul), "2026-11-28T14:00:00+03:00")
        var calendar: Calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = istanbul
        XCTAssertEqual(PhoneTimes.wireDay(moment, calendar: calendar), "2026-11-28")
    }

    private struct Handler: PhoneAskHandler {
        func answer(_ ask: PhoneAsk) async -> PhoneAnswer {
            switch ask {
            case .location: .location(latitude: 41, longitude: 29, accuracyM: 12, at: "2026-11-28T11:00:00Z")
            default: .refused(.failed, message: "not in this test")
            }
        }
    }

    func testTheLoopTakesAnAskAndAnswersIt() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        daemon.queueAsk(#"{"id":"ask_9","kind":"location"}"#)
        let loop: PhoneAskLoop = PhoneAskLoop(api: daemon.api(), handler: Handler(), clock: SystemClock())
        await loop.start()
        let began: Date = Date()
        while daemon.phoneAnswers["ask_9"] == nil, Date().timeIntervalSince(began) < 5 { try await Task.sleep(for: .milliseconds(10)) }
        await loop.stop()
        let sent: Data = try XCTUnwrap(daemon.phoneAnswers["ask_9"])
        let body: [String: [String: JSONValue]] = try JSONDecoder().decode([String: [String: JSONValue]].self, from: sent)
        XCTAssertEqual(body["answer"]?["kind"], .string("location"))
        XCTAssertEqual(body["answer"]?["latitude"]?.double ?? Double(body["answer"]?["latitude"]?.int ?? 0), 41)
        let running: Bool = await loop.running
        XCTAssertFalse(running)
    }

    func testAListNoticeSplitAcrossChunksFetchesAnAskAndForegroundFetchesAgain() async throws {
        let daemon = FakeDaemon(version: "1.0")
        daemon.quietStreams = true
        let folder = scratchFolder()
        let clock = ManualClock(at: 1_800_000_000)
        let api = daemon.api()
        let asks = PhoneAskLoop(api: api, handler: Handler(), clock: clock)
        let engine = Engine(api: api, folder: folder, link: LinkWatcher(initial: .up), clock: clock, jitter: { 0 }, phoneAsks: asks)
        addTeardownBlock {
            await engine.supervisor.stop()
            try FileManager.default.removeItem(at: folder)
        }
        await engine.supervisor.start()
        try await daemonState(daemon, "a list stream and its initial ask fetch") {
            $0.openStreams(of: "/api/threads/stream") == 1 && $0.count("GET", "/api/phone/asks/next") == 1
        }
        daemon.queueAsk(#"{"id":"ask_live","kind":"location"}"#)
        daemon.pushRaw("event: phone_ask_", thread: nil)
        daemon.pushRaw("ready\r\ndata: {}\r", thread: nil)
        daemon.pushRaw("\n\r\n", thread: nil)
        try await daemonState(daemon, "the notice's answer") { $0.phoneAnswers["ask_live"] != nil }
        // One more fetch finds nothing and ends. Left under way it was cut off by the background, and could still be
        // handed the next ask by the fake daemon (item 3978).
        let deadline: Date = Date().addingTimeInterval(10)
        while await asks.fetching, Date() < deadline { try await Task.sleep(for: .milliseconds(5)) }
        let fetching: Bool = await asks.fetching
        XCTAssertFalse(fetching, "the fetch after the answer ends")

        await engine.supervisor.enterBackground()
        try await daemonState(daemon, "the list request is cancelled") { $0.openStreams == 0 }
        let running: Bool = await asks.running
        XCTAssertFalse(running)
        daemon.queueAsk(#"{"id":"ask_back","kind":"location"}"#)
        let fetchesBeforeForeground: Int = daemon.count("GET", "/api/phone/asks/next")
        await engine.supervisor.enterForeground()
        try await daemonState(daemon, "the foreground fetch's answer") {
            $0.phoneAnswers["ask_back"] != nil && $0.count("GET", "/api/phone/asks/next") > fetchesBeforeForeground
        }
        let requests = daemon.requests.filter { $0.path == "/api/phone/asks/next" }
        XCTAssertFalse(requests.isEmpty)
        XCTAssertTrue(requests.allSatisfy { $0.query["now"] == "1" }, "the negotiated stream never starts a long poll")
    }

    func testACompatibleDaemonWithoutTheHeartbeatHeaderStillTakesAsksByLongPoll() async throws {
        let daemon = FakeDaemon(version: "1.0")
        let folder = scratchFolder()
        let clock = ManualClock(at: 1_800_000_000)
        let api = daemon.api()
        let asks = PhoneAskLoop(api: api, handler: Handler(), clock: clock)
        let engine = Engine(api: api, folder: folder, link: LinkWatcher(initial: .up), clock: clock, jitter: { 0 }, phoneAsks: asks)
        addTeardownBlock {
            await engine.supervisor.stop()
            try FileManager.default.removeItem(at: folder)
        }
        daemon.queueAsk(#"{"id":"ask_legacy","kind":"location"}"#)
        await engine.supervisor.start()
        try await daemonState(daemon, "the old daemon received an answer") { $0.phoneAnswers["ask_legacy"] != nil }
        XCTAssertTrue(daemon.requests.contains { $0.path == "/api/phone/asks/next" && $0.query["now"] == nil })
    }

    func testAnOlderDaemonStopsTheLoop() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        daemon.old = true
        let loop: PhoneAskLoop = PhoneAskLoop(api: daemon.api(), handler: Handler(), clock: SystemClock())
        await loop.start()
        let began: Date = Date()
        while await loop.running, Date().timeIntervalSince(began) < 5 { try await Task.sleep(for: .milliseconds(10)) }
        let running: Bool = await loop.running
        XCTAssertFalse(running, "a daemon from before item 2051 answers 404, and the phone stops asking")
    }

    func testAWokenAppAnswersTheAsksThatWaitAndStopsWhenThereAreNone() async throws {
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        daemon.queueAsk(#"{"id":"ask_w1","kind":"location"}"#)
        daemon.queueAsk(#"{"id":"ask_w2","kind":"location"}"#)
        let loop: PhoneAskLoop = PhoneAskLoop(api: daemon.api(), handler: Handler(), clock: SystemClock())
        let answered: Int = await loop.answerWaiting(within: 10)
        XCTAssertEqual(answered, 2, "item 2335: every ask that waited is answered in the round a push woke")
        XCTAssertNotNil(daemon.phoneAnswers["ask_w1"])
        XCTAssertNotNil(daemon.phoneAnswers["ask_w2"])
        let running: Bool = await loop.running
        XCTAssertFalse(running, "a woken round starts no loop")
    }
}
