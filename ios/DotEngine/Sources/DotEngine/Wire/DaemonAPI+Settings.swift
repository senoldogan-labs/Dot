import CryptoKit
import Foundation

// The settings routes Settings on the phone reads and writes (wave N3). Each call is made once; the page that made it
// shows the failure and its Retry (a settings write is the owner's own tap, said again by tapping again).

private struct ModelBody: Encodable { let model: String }
private struct ReactionSettingBody: Encodable {
    let key: String
    let value: JSONValue
}
private struct ProposalAtBody: Encodable { let at: Double }

extension DaemonAPI {
    public func assistant() async throws(DaemonRequestError) -> AssistantView { try await get("/api/assistant", query: []) }

    /// `GET /api/assistant/first-steps`: the first steps of a fresh Dot and which are done (item 3595).
    public func firstSteps() async throws(DaemonRequestError) -> FirstStepsView {
        try await get("/api/assistant/first-steps", query: [])
    }

    public func changeAssistant(_ change: AssistantChange) async throws(DaemonRequestError) -> AssistantView {
        try await send("PUT", "/api/assistant", body: Self.json(change))
    }

    /// `PUT /api/assistant` with developer mode alone (item 3020): the daemon keeps it for the web and the phone.
    public func setDeveloperMode(_ on: Bool) async throws(DaemonRequestError) -> AssistantView {
        try await send("PUT", "/api/assistant", body: Self.json(DeveloperModeChange(developerMode: on)))
    }

    /// `PUT /api/assistant` with a task's first line alone (item 4411).
    public func setFirstWords(_ on: Bool) async throws(DaemonRequestError) -> AssistantView {
        try await send("PUT", "/api/assistant", body: Self.json(FirstWordsChange(firstWords: on)))
    }

    /// `GET /api/health` (public; sent without the key).
    public func health() async throws(DaemonRequestError) -> HealthView {
        var built: URLRequest = request(method: "GET", path: "/api/health", query: [], body: nil)
        built.setValue(nil, forHTTPHeaderField: "Authorization")
        return try decode(try await data(built, path: "/api/health"), path: "/api/health")
    }

    public func fullStatus() async throws(DaemonRequestError) -> StatusView { try await get("/api/status", query: []) }

    public func phoneSetup() async throws(DaemonRequestError) -> PhoneSetupView { try await get("/api/phone", query: []) }

    public func pushSettings() async throws(DaemonRequestError) -> PushSettings { try await get("/api/phone/push-settings", query: []) }

    public func changePushSettings(_ settings: PushSettings) async throws(DaemonRequestError) -> PushSettings {
        try await send("PUT", "/api/phone/push-settings", body: Self.json(settings))
    }

    public func setMainModel(_ model: String) async throws(DaemonRequestError) -> ModelsConfig {
        try await send("POST", "/api/models/main", body: Self.json(ModelBody(model: model)))
    }

    public func usage(days: Int) async throws(DaemonRequestError) -> UsageView {
        try await get("/api/usage", query: [URLQueryItem(name: "days", value: String(days))])
    }

    public func schedules() async throws(DaemonRequestError) -> [ScheduleView] { try await get("/api/schedules", query: []) }

    /// One bot's schedules (Dot's by `dotAgentId`), or those of a team's chats, for the pages that show only these (item
    /// 4259). A Mac before it answers with every schedule, so the page filters what comes all the same.
    public func schedules(agent: String) async throws(DaemonRequestError) -> [ScheduleView] {
        try await get("/api/schedules", query: [URLQueryItem(name: "agent", value: agent)])
    }

    public func schedules(team: String) async throws(DaemonRequestError) -> [ScheduleView] {
        try await get("/api/schedules", query: [URLQueryItem(name: "team", value: team)])
    }

    /// What Dot keeps for the owner that no time or event starts: its list and the objectives, read-only (item 2851).
    public func unscheduled() async throws(DaemonRequestError) -> [UnscheduledItem] { try await get("/api/standing-orders/unscheduled", query: []) }

    /// What each schedule's runs of the last `days` came to beside what they cost (item 2139).
    public func scheduleResults(days: Int) async throws(DaemonRequestError) -> [RunResults] {
        try await get("/api/schedules/results", query: [URLQueryItem(name: "days", value: String(days))])
    }

    /// The schedules whose runs keep finding nothing new, each with the watched source offered (item 2362).
    public func idleSchedules() async throws(DaemonRequestError) -> [IdleSchedule] { try await get("/api/schedule-offers", query: []) }

    /// Takes the offer of item 2362: the schedule watches the source offered, everything else of it kept; 409 when
    /// there is no offer for it now.
    public func watchIdleSchedule(_ id: String) async throws(DaemonRequestError) -> ScheduleView {
        try await send("POST", "/api/schedule-offers/\(id)/watch", body: nil)
    }

    /// Dismisses the offer of item 2362 for the schedule: it is not made again.
    public func dismissIdleSchedule(_ id: String) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/schedule-offers/\(id)/dismiss", body: nil)
    }

    public func setSchedule(_ id: String, enabled: Bool) async throws(DaemonRequestError) -> ScheduleView {
        try await send("POST", "/api/schedules/\(id)/\(enabled ? "enable" : "disable")", body: nil)
    }

    public func editSchedule(_ id: String, edit: ScheduleEdit) async throws(DaemonRequestError) -> ScheduleView {
        try await send("PATCH", "/api/schedules/\(id)", body: Self.json(edit))
    }

    public func rules() async throws(DaemonRequestError) -> [RuleView] { try await get("/api/rules", query: []) }

    public func searchMemory(_ query: String, limit: Int) async throws(DaemonRequestError) -> [MemoryHit] {
        try await get("/api/memories/search", query: [URLQueryItem(name: "q", value: query), URLQueryItem(name: "limit", value: String(limit))])
    }

    /// What scheduled tasks, watchers' tasks and helpers proposed to remember and that waits for the owner.
    public func waitingNotes() async throws(DaemonRequestError) -> [WaitingNote] { try await get("/api/memories/waiting", query: []) }

    /// Saves a held note; 409 when it was decided already. Answers what still waits.
    public func saveWaitingNote(_ note: WaitingNote) async throws(DaemonRequestError) -> [WaitingNote] {
        try await send("POST", "/api/memories/waiting/\(note.runId)/\(note.index)/save", body: nil)
    }

    /// Dismisses it: it is not saved.
    public func dismissWaitingNote(_ note: WaitingNote) async throws(DaemonRequestError) -> [WaitingNote] {
        try await send("POST", "/api/memories/waiting/\(note.runId)/\(note.index)/dismiss", body: nil)
    }

    /// The notes a run proposed to rewrite and that wait for the owner (item 1711), newest first.
    public func proposedNotes() async throws(DaemonRequestError) -> [MemoryNote] { try await get("/api/memories/proposed", query: []) }

    /// Takes a run's proposed words for the note ("Use"); `at` is the proposal shown, so a newer one is not taken blind.
    public func takeProposal(note: String, at: Double) async throws(DaemonRequestError) -> MemoryNote {
        try await send("POST", "/api/memories/\(note)/proposal/take", body: Self.json(ProposalAtBody(at: at)))
    }

    /// Drops it ("Drop"): the owner's words stay.
    public func dropProposal(note: String, at: Double) async throws(DaemonRequestError) -> MemoryNote {
        try await send("POST", "/api/memories/\(note)/proposal/drop", body: Self.json(ProposalAtBody(at: at)))
    }

    public func reactionSettings() async throws(DaemonRequestError) -> ReactionsConfig { try await get("/api/reactions/settings", query: []) }

    public func setReactionsFollowUps(_ on: Bool) async throws(DaemonRequestError) -> ReactionsConfig {
        try await send("POST", "/api/reactions/settings", body: Self.json(ReactionSettingBody(key: "follow_ups", value: .bool(on))))
    }

    public func setReactionSetting(_ key: ReactionSettingsKey, value: ReactionAfterRun) async throws(DaemonRequestError) -> ReactionsConfig {
        try await send("POST", "/api/reactions/settings", body: Self.json(ReactionSettingBody(key: key.rawValue, value: .string(value.rawValue))))
    }

    /// Stops every task at work and lets none start until ``releaseFailsafe()``.
    public func engageFailsafe() async throws(DaemonRequestError) -> FailsafeState { try await send("POST", "/api/failsafe", body: nil) }

    public func releaseFailsafe() async throws(DaemonRequestError) -> FailsafeState { try await send("DELETE", "/api/failsafe", body: nil) }

    // MARK: The connection's probes (no key sent before the proof)

    /// `GET /api/health` without the key: the status, or the loading error, and how long it took.
    public func probeHealth() async -> ProbeAnswer {
        var built: URLRequest = request(method: "GET", path: "/api/health", query: [], body: nil)
        built.setValue(nil, forHTTPHeaderField: "Authorization")
        built.timeoutInterval = 8
        return await probe(built)
    }

    /// `GET /api/status` with the key, once the host has proved it holds it: `.notRun` when it did not, so the
    /// status probe never sends the key to an unproven address either.
    public func probeStatus() async -> ProbeAnswer {
        let started: Date = Date()
        do {
            try await proveDaemon()
        } catch {
            if case .transport(_, let underlying) = error {
                return .transport(code: underlying.code.rawValue, millis: Int(Date().timeIntervalSince(started) * 1000))
            }
            return .notRun
        }
        var built: URLRequest = request(method: "GET", path: "/api/status", query: [], body: nil)
        built.timeoutInterval = 8
        return await probe(built)
    }

    private func probe(_ built: URLRequest) async -> ProbeAnswer {
        let started: Date = Date()
        func millis() -> Int { Int(Date().timeIntervalSince(started) * 1000) }
        do {
            let (_, response): (Data, URLResponse) = try await session.data(for: built)
            guard let http: HTTPURLResponse = response as? HTTPURLResponse else { return .transport(code: URLError.badServerResponse.rawValue, millis: millis()) }
            return .answered(code: http.statusCode, millis: millis())
        } catch let error as URLError {
            return .transport(code: error.code.rawValue, millis: millis())
        } catch {
            return .transport(code: URLError.unknown.rawValue, millis: millis())
        }
    }

    /// Asks the daemon to prove it holds this phone's key (`GET /api/proof`, item 670) without sending the key.
    public func proveKey(nonce: String) async -> ProofOutcome {
        guard let phone: String = phoneKeyId(key) else { return .notRun }
        var built: URLRequest = request(
            method: "GET", path: "/api/proof", query: [URLQueryItem(name: "nonce", value: nonce), URLQueryItem(name: "phone", value: phone)], body: nil)
        built.setValue(nil, forHTTPHeaderField: "Authorization")
        built.timeoutInterval = 8
        let failuresBefore: Int = await proofGate.failureCount()
        do {
            let answer: ProofAnswer = try decode(try await data(built, path: "/api/proof"), path: "/api/proof")
            guard answer.proof == expectedProof(key: key, nonce: nonce) else {
                // This address just failed to prove the key: no request sends it on a proof kept from before.
                await proofGate.forget()
                return .mismatch
            }
            await proofGate.markProven(failuresBefore: failuresBefore)
            return .proven
        } catch {
            return error.statusCode == 404 ? .unsupported : .unanswered
        }
    }

    /// The gate every request with the key waits at (item 2957): the host proves it holds the key, once per
    /// connection, with a fresh nonce and no key sent, as the desktop shell asks. A phone's key names its id and
    /// the proof is keyed with the key's hash; any other key is proved as the desktop proves the installation's.
    /// - A well-formed proof of another key is `.unproven`: the key is not sent.
    /// - 404 is a daemon from before `/api/proof`: `.daemonTooOld`, never the 404 itself, which a caller would read as
    ///   its own route's "not there" and take a doing as done that was never sent.
    /// - No answer and a transient status (5xx, 408, 429) are thrown as they came, retryable.
    /// - Any other status, or a 200 whose words do not read, is `.proofUnanswered`: retryable, as it says nothing of
    ///   whose address this is (a 403 from a proxy is not this phone's key refused, which was never sent).
    public func proveDaemon() async throws(DaemonRequestError) {
        try await proofGate.prove { [self] () async throws(DaemonRequestError) -> Void in
            let nonce: String = proofNonce()
            var query: [URLQueryItem] = [URLQueryItem(name: "nonce", value: nonce)]
            if let phone: String = phoneKeyId(key) { query.append(URLQueryItem(name: "phone", value: phone)) }
            var built: URLRequest = request(method: "GET", path: "/api/proof", query: query, body: nil)
            built.setValue(nil, forHTTPHeaderField: "Authorization")
            built.timeoutInterval = 8
            let answer: ProofAnswer
            do throws(DaemonRequestError) {
                answer = try decode(try await data(built, path: "/api/proof"), path: "/api/proof")
            } catch {
                throw proofFailure(error, host: host.name)
            }
            guard answer.proof == expectedProof(key: key, nonce: nonce) else {
                throw .unproven(host: host.name)
            }
        }
    }
}

/// What a failed `GET /api/proof` request is to the request that waited on it (pure): see `proveDaemon`.
func proofFailure(_ error: DaemonRequestError, host: String) -> DaemonRequestError {
    switch error {
    case .transport, .unproven, .proofUnanswered, .daemonTooOld: error
    case .status(_, 404, _): .daemonTooOld(host: host)
    case .status where error.isRetryable: error
    case .status, .undecodable: .proofUnanswered(host: host, detail: error.description)
    }
}

/// The id of a phone's key (`phone.<12 hex>.<secret>`), or `nil` for another kind of key.
public func phoneKeyId(_ key: String) -> String? {
    let parts: [Substring] = key.split(separator: ".", omittingEmptySubsequences: false)
    guard parts.count == 3, parts[0] == "phone", parts[1].count == 12, parts[1].allSatisfy(\.isHexDigit), parts[2].count == 43 else { return nil }
    return String(parts[1])
}

/// What the daemon answers to `nonce` when it holds `key` (`server/guard.py`): HMAC-SHA256 over "dot daemon proof\n" +
/// nonce, keyed with the key itself, or for a phone's key with the hex SHA-256 of it (the daemon keeps only that hash).
public func expectedProof(key: String, nonce: String) -> String {
    let secret: String = phoneKeyId(key) == nil ? key : hex(SHA256.hash(data: Data(key.utf8)))
    let mac: HMAC<SHA256>.MAC = HMAC<SHA256>.authenticationCode(for: Data("dot daemon proof\n\(nonce)".utf8), using: SymmetricKey(data: Data(secret.utf8)))
    return hex(mac)
}

private func hex(_ bytes: some Sequence<UInt8>) -> String { bytes.map { String(format: "%02x", $0) }.joined() }

/// A fresh nonce for the proof: 32 random bytes as lowercase hex.
public func proofNonce() -> String {
    var generator: SystemRandomNumberGenerator = SystemRandomNumberGenerator()
    return (0..<32).map { _ in String(format: "%02x", UInt8.random(in: 0...255, using: &generator)) }.joined()
}
