import Foundation
import os

/// The daemon's HTTP API as the engine uses it: JSON over HTTPS with the phone's key. A call is made once; who tries it
/// again is the caller's to decide (the supervisor for reads and streams, the outbox for the owner's doings), so that
/// one owner holds every retry (plan §5, R-f §3).
///
/// One `DaemonAPI` is one connection: before its first request that carries the key, what answers at the host must
/// prove it holds the key (`GET /api/proof`, item 2957, as the desktop shell asks), so a tailnet name that moved to
/// another device is never sent the key. The proof's success is kept for the connection; a new `DaemonAPI` (a new
/// address, a pairing, the app started again) proves again, and so does this one after a request or a stream failed at
/// the transport level (the name may have moved to another device while the app lived).
public struct DaemonAPI: Sendable {
    public let host: DaemonHost
    public let key: String
    public let session: URLSession
    public let streamSession: URLSession
    /// Whether this connection's host has proved it holds the key, shared by every copy of this value.
    let proofGate: ProofGate = ProofGate()

    public init(host: DaemonHost, key: String, session: URLSession, streamSession: URLSession) {
        self.host = host
        self.key = key
        self.session = session
        self.streamSession = streamSession
    }

    static let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "api")

    /// The most a request session keeps of the answers the Mac lets it keep, in memory. URLCache keeps one only when it is
    /// under a twentieth of this, so up to 400 KB: the largest the app reads of a big account, the schedules, is 227 KB.
    static let keptAnswersBytes: Int = 8_000_000

    /// A session for requests; a read gives up after 10 s of silence. An answer the Mac lets be kept (item 4256) stays in
    /// this session's memory, never on disk: the Mac is asked every time, and one that did not change is not sent again,
    /// while the caller is given it whole, as a 200. A stored picture is not even asked for again (item 4450); it shows
    /// the owner's screen, so it too stays off the disk. A new session, so a new pairing, starts with none.
    public static func makeSession() -> URLSession {
        let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
        configuration.urlCache = URLCache(memoryCapacity: keptAnswersBytes, diskCapacity: 0)
        configuration.timeoutIntervalForRequest = 10
        configuration.timeoutIntervalForResource = 60
        configuration.waitsForConnectivity = false
        configuration.httpMaximumConnectionsPerHost = 6
        return URLSession(configuration: configuration)
    }

    /// A session for the event streams: no limit on the whole; the supervisor's own silence rule ends a dead one.
    public static func makeStreamSession() -> URLSession {
        let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 3600
        configuration.timeoutIntervalForResource = 7 * 24 * 3600
        configuration.waitsForConnectivity = false
        return URLSession(configuration: configuration)
    }

    public func request(method: String, path: String, query: [URLQueryItem], body: Data?) -> URLRequest {
        var url: URL = host.url(path: path)
        // A query item, not part of the path: `appending(path:)` writes a `?` as `%3F`.
        if !query.isEmpty {
            url.append(queryItems: query)
            url = Self.plusEncoded(url)
        }
        var request: URLRequest = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = method == "GET" ? 10 : 30
        request.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return request
    }

    /// `url` with every `+` of its query written as `%2B`: Foundation leaves a `+` as it is, and the Mac reads one as
    /// a space, so a file named `a+b.md` was asked for as `a b.md` (item 4037).
    private static func plusEncoded(_ url: URL) -> URL {
        guard var parts: URLComponents = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            preconditionFailure("the daemon's address cannot be taken apart: \(url)")
        }
        parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        guard let encoded: URL = parts.url else { preconditionFailure("the daemon's address cannot be put together: \(url)") }
        return encoded
    }

    func data(_ request: URLRequest, path: String) async throws(DaemonRequestError) -> Data {
        try await data(request, path: path, delegate: nil)
    }

    func data(_ request: URLRequest, path: String, delegate: (any URLSessionTaskDelegate)?) async throws(DaemonRequestError) -> Data {
        try await data(request, path: path, delegate: delegate, on: session)
    }

    /// A write whose answer is a model's (item 2150): it may stay silent for up to `wait` seconds, on the stream session,
    /// which has no limit on the whole, where a request's own session gives up after 10 s of silence.
    func slowSend<T: Decodable>(_ method: String, _ path: String, body: Data?, wait: TimeInterval) async throws(DaemonRequestError) -> T {
        var built: URLRequest = request(method: method, path: path, query: [], body: body)
        built.timeoutInterval = wait
        return try decode(try await data(built, path: path, delegate: nil, on: streamSession), path: path)
    }

    private func data(_ request: URLRequest, path: String, delegate: (any URLSessionTaskDelegate)?, on carrier: URLSession) async throws(DaemonRequestError) -> Data {
        // A request with no key on it (the health check, the proof itself, pairing) needs no proof; every other
        // request waits for the host to prove it holds the key first.
        if request.value(forHTTPHeaderField: "Authorization") != nil { try await proveDaemon() }
        let data: Data
        let response: URLResponse
        Traffic.shared.requested(sending: request.httpBody?.count ?? 0)
        do {
            (data, response) = try await carrier.data(for: request, delegate: delegate)
        } catch let error as URLError {
            throw await lost(error, path: path)
        } catch {
            throw await lost(URLError(.unknown), path: path)
        }
        guard let http: HTTPURLResponse = response as? HTTPURLResponse else {
            throw .transport(path: path, underlying: URLError(.badServerResponse))
        }
        Traffic.shared.received(data.count)
        guard (200..<300).contains(http.statusCode) else {
            throw .status(path: path, code: http.statusCode, body: String(decoding: data, as: UTF8.self))
        }
        return data
    }

    /// A request that got no answer: whatever answers at the host next must prove it holds the key again, as a tailnet
    /// name may have moved to another device meanwhile (a cancel is the app's own doing and keeps the proof). Every
    /// request with the key that fails at the transport goes through here.
    func lost(_ error: URLError, path: String) async -> DaemonRequestError {
        if error.code != .cancelled { await proofGate.forget() }
        return .transport(path: path, underlying: error)
    }

    /// A stream that broke: the next request proves the host again (`lost`).
    public func connectionBroke() async { await proofGate.forget() }

    func decode<T: Decodable>(_ data: Data, path: String) throws(DaemonRequestError) -> T {
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            Self.logger.error("undecodable answer path=\(path, privacy: .public) error=\(String(describing: error), privacy: .public)")
            throw .undecodable(path: path, detail: String(describing: error))
        }
    }

    func get<T: Decodable>(_ path: String, query: [URLQueryItem]) async throws(DaemonRequestError) -> T {
        try decode(try await data(request(method: "GET", path: path, query: query, body: nil), path: path), path: path)
    }

    func send<T: Decodable>(_ method: String, _ path: String, body: Data?) async throws(DaemonRequestError) -> T {
        try decode(try await data(request(method: method, path: path, query: [], body: body), path: path), path: path)
    }

    func sendVoid(_ method: String, _ path: String, body: Data?) async throws(DaemonRequestError) {
        _ = try await data(request(method: method, path: path, query: [], body: body), path: path)
    }

    static func json(_ value: some Encodable) -> Data {
        do {
            let encoder: JSONEncoder = JSONEncoder()
            // In particular, base64 attachment bodies must fit the daemon's request limit without slash escapes.
            encoder.outputFormatting = .withoutEscapingSlashes
            return try encoder.encode(value)
        } catch {
            preconditionFailure("a request body of the engine's own types does not encode: \(error)")
        }
    }

    // MARK: Streams

    /// The chat and list streams negotiate with the response rather than assuming an older daemon accepted the query.
    /// They ask for one compressed stream (item 4255), and URLSession hands a compressed burst over in far more pieces
    /// than a plain one: the room for a reader that is behind is counted in pieces, so it is wide.
    func openStream(path: String, query: [URLQueryItem], headers: [String: String]) -> AsyncThrowingStream<ThreadWireChunk, any Error> {
        receiveChunks(
            path: path, query: query, accept: "text/event-stream",
            headers: headers.merging(["X-Dot-Heartbeat": "30", "X-Dot-Stream-Encoding": "gzip"]) { _, own in own },
            buffering: .bufferingOldest(4096), opened: { .opened(quiet: $0.value(forHTTPHeaderField: "X-Dot-Heartbeat") == "30") },
            chunk: { .data($0) }
        )
    }
}

enum ThreadWireChunk: Sendable {
    case opened(quiet: Bool)
    case data(Data)
}

// MARK: Routes

/// A message for a chat (`POST /api/threads/{id}/queue`): it starts a run when none works there and is queued behind
/// the one that does. `key` makes a second sending the same message (`send_once`, kind `queue`).
public struct QueueMessage: Codable, Sendable, Hashable {
    public let text: String
    public let key: String
    public let attachments: [String]
    /// The skills and accounts picked in the composer (PLAN §22) and "plan first" (`/plan`).
    public let skills: [String]
    public let accounts: [String]
    public let planFirst: Bool
    /// A choice for this message only (`ultrathink`, `ultracode`, item 251); `nil` is left out of the body.
    public let once: String?
    /// Said aloud in a call this iPhone hears (item 3952); `nil`, a typed message, is left out of the body.
    public let spoken: Bool?

    public init(
        text: String, key: String, attachments: [String], skills: [String], accounts: [String], planFirst: Bool, once: String?, spoken: Bool?
    ) {
        self.text = text
        self.key = key
        self.attachments = attachments
        self.skills = skills
        self.accounts = accounts
        self.planFirst = planFirst
        self.once = once
        self.spoken = spoken
    }

    enum CodingKeys: String, CodingKey {
        case text, key, attachments, skills, accounts, once, spoken
        case planFirst = "plan_first"
    }
}

/// A follow-up sent while Dot works steers it (item 2441, `POST /api/threads/{id}/queue` with
/// `steer`): routed as a queued message is, and what the router leaves in its chat goes into the run at work there
/// (`QueueView.steeredRunId`). It names no choices: an unrelated request that starts a task of its own takes the chat's.
public struct RoutedSteerMessage: Codable, Sendable, Hashable {
    public let text: String
    public let key: String
    public let attachments: [String]
    public let steer: Bool
    /// As `QueueMessage.spoken`.
    public let spoken: Bool?

    public init(text: String, key: String, attachments: [String], spoken: Bool?) {
        self.text = text
        self.key = key
        self.attachments = attachments
        self.steer = true
        self.spoken = spoken
    }
}

/// A message into the run at work (`POST /api/runs/{id}/steer`, kind `steer`).
public struct SteerMessage: Codable, Sendable, Hashable {
    public let text: String
    public let key: String
    public let attachments: [String]

    public init(text: String, key: String, attachments: [String]) {
        self.text = text
        self.key = key
        self.attachments = attachments
    }
}

/// A message that starts a chat of its own (`POST /api/runs`, kind `run`).
public struct NewChatMessage: Codable, Sendable, Hashable {
    public let goal: String
    public let key: String
    public let attachments: [String]
    public let mode: String
    /// What the owner chose in the chat's settings before the first message (PLAN §24); left out, the daemon's.
    public let model: String?
    public let effort: String?
    public let speed: String
    public let approvals: String?
    /// Goal mode as the chat's choices hold it; `nil` takes `[agent] goal_mode`.
    public let goalMode: Bool?
    public let planFirst: Bool
    /// A choice for this first message only (`ultrathink`, `ultracode`, item 251); `nil` is left out of the body.
    public let once: String?

    /// The agent the chat is with; `nil` (left out of the body) for Dot.
    public let agentId: String?
    /// The owner's team the chat is with (item 610): Dot leads its bots; `nil` (left out) for any other chat.
    public let teamId: String?
    /// The skills and accounts the first message picked (item 2431), as a chat's later messages send theirs.
    public let skills: [String]
    public let accounts: [String]

    public init(goal: String, key: String, attachments: [String], start: ChatStart, agentId: String?) {
        self.goal = goal
        self.key = key
        self.attachments = attachments
        self.mode = start.choices.mode
        self.model = start.choices.model
        self.effort = start.choices.effort
        self.speed = start.choices.speed
        self.approvals = start.choices.approvals
        self.goalMode = start.choices.goalMode
        self.planFirst = start.planFirst
        self.once = start.once
        self.agentId = agentId
        self.teamId = start.teamId
        self.skills = start.skills
        self.accounts = start.accounts
    }

    enum CodingKeys: String, CodingKey {
        case goal, key, attachments, mode, model, effort, speed, approvals, once, skills, accounts
        case agentId = "agent_id"
        case teamId = "team_id"
        case goalMode = "goal_mode"
        case planFirst = "plan_first"
    }
}

/// What a new chat starts with (PLAN §24): the choices picked before its first message, "plan first", and a choice for
/// the first message only (`once`, item 251; `nil` for none, and for a start kept by an older app); a group chat names
/// its team (`teamId`, `nil` for any other chat, and for a start kept by an older app).
public struct ChatStart: Codable, Sendable, Hashable {
    public let choices: ChatChoices
    public let planFirst: Bool
    public let once: String?
    public let teamId: String?
    /// The skills (a plugin's among them) and accounts the first message picked with `/` and `@` (item 2431); empty for
    /// none, and for a start kept by an older app.
    public let skills: [String]
    public let accounts: [String]

    public init(choices: ChatChoices, planFirst: Bool, once: String?) {
        self.choices = choices
        self.planFirst = planFirst
        self.once = once
        self.teamId = nil
        self.skills = []
        self.accounts = []
    }

    /// A new chat with the owner's team `id`, on the choices picked before its first message (item 2225).
    public init(team id: String, choices: ChatChoices, planFirst: Bool, once: String?) {
        self.choices = choices
        self.planFirst = planFirst
        self.once = once
        self.teamId = id
        self.skills = []
        self.accounts = []
    }

    private init(choices: ChatChoices, planFirst: Bool, once: String?, teamId: String?, skills: [String], accounts: [String]) {
        self.choices = choices
        self.planFirst = planFirst
        self.once = once
        self.teamId = teamId
        self.skills = skills
        self.accounts = accounts
    }

    /// The start with the skills and accounts of `picks` (what the first message's words picked).
    public func with(picks: MessagePicks) -> ChatStart {
        ChatStart(choices: choices, planFirst: planFirst, once: once, teamId: teamId, skills: picks.skills, accounts: picks.accounts)
    }

    enum CodingKeys: String, CodingKey {
        case choices, planFirst, once, teamId, skills, accounts
    }

    public init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        choices = try values.decode(ChatChoices.self, forKey: .choices)
        planFirst = try values.decode(Bool.self, forKey: .planFirst)
        once = try values.decodeIfPresent(String.self, forKey: .once)
        teamId = try values.decodeIfPresent(String.self, forKey: .teamId)
        skills = try values.decodeIfPresent([String].self, forKey: .skills) ?? []
        accounts = try values.decodeIfPresent([String].self, forKey: .accounts) ?? []
    }

    public static let daemons: ChatStart = ChatStart(choices: .daemons, planFirst: false, once: nil)
}

private struct StoredAttachmentId: Decodable { let id: String }
private struct DecisionBody: Encodable {
    let approve: Bool
    let note: String
    let remember: Bool
    // Sent only with files (item 4423): a Mac before them refuses a field it does not know.
    let attachments: [String]?
}
// A free hand on the site of the card's step (item 4371): a plain yes with `site`.
private struct SiteDecisionBody: Encodable {
    let approve: Bool = true
    let site: Bool = true
}
// `keep` (item 4079) is sent only when it is on: a Mac before it refuses a field it does not know, so nil is left out.
private struct SecretBody: Encodable {
    let value: String
    let keep: Bool?
}
private struct SecretAnswer: Encodable {
    let name: String
    let value: String
}
private struct SecretAnswersBody: Encodable {
    let answers: [SecretAnswer]
    let keep: Bool?
}
private struct ReactionBody: Encodable { let reaction: String }
private struct AsideBody: Encodable { let text: String }
private struct LoopBody: Encodable {
    let every: String
    let text: String
}
private struct ChoicesBody: Encodable { let choices: ChatChoices }
private struct QueueEditBody: Encodable {
    let text: String
    let attachments: [String]?
}
private struct OrderBody: Encodable { let ids: [String] }
/// The keys of the messages that may still be on their way to the chat that is stopped (item 3918).
struct StopBody: Encodable {
    let onTheWay: [String]

    enum CodingKeys: String, CodingKey { case onTheWay = "on_the_way" }
}
private struct IdsBody: Encodable { let ids: [String] }
private struct TitleBody: Encodable { let title: String }
private struct PinBody: Encodable { let pinned: Bool }
private struct HideBody: Encodable { let hidden: Bool }
private struct SeenBody: Encodable { let seen: Bool }
private struct CodeBody: Encodable { let code: String }

extension DaemonAPI {
    /// `GET /api/threads/view`: the list, the newest `limit` chats (the Mac's own default, 100, when `nil`; it answers at
    /// most 500). A daemon from before item 1686 answers 404 (`DaemonTooOld`).
    public func threadsView(limit: Int? = nil) async throws(DaemonRequestError) -> ThreadsView {
        try await get("/api/threads/view", query: limit.map { [URLQueryItem(name: "limit", value: String($0))] } ?? [])
    }

    /// `GET /api/threads/{id}/view`, the newest `tail` runs.
    public func threadView(_ thread: String, tail: Int) async throws(DaemonRequestError) -> ThreadView {
        try await get("/api/threads/\(thread)/view", query: [URLQueryItem(name: "tail", value: String(tail))])
    }

    /// `GET /api/threads/{id}/view?before=` (item 4045): the page of the chat's `tail` runs before the run `before`, with the
    /// tasks at work in its time and what they showed; of a daemon whose view tells the chat's tasks.
    public func earlierView(_ thread: String, before: String, tail: Int) async throws(DaemonRequestError) -> ThreadView {
        try await get(
            "/api/threads/\(thread)/view", query: [URLQueryItem(name: "tail", value: String(tail)), URLQueryItem(name: "before", value: before)])
    }

    /// `GET /api/runs?thread_id=&before=&before_cursor=&limit=` (items 1360 and 3636): the chat's newest `limit`
    /// runs before the run whose opaque token `cursor` is, in the list's order, newest first; the page "Load
    /// earlier activity" reads. The token is the daemon's, sent back as it was given, never built here; `before`
    /// is when that run began, epoch seconds, sent beside it so the daemon can fall back to the time alone, and
    /// alone when the run holds no token (a daemon from before item 3636 gave none).
    public func earlierRuns(_ thread: String, before: Double, cursor: String?, limit: Int) async throws(DaemonRequestError) -> [RunRecord] {
        var query: [URLQueryItem] = [
            URLQueryItem(name: "thread_id", value: thread), URLQueryItem(name: "before", value: String(before)),
            URLQueryItem(name: "limit", value: String(limit)),
        ]
        if let cursor {
            query.append(URLQueryItem(name: "before_cursor", value: cursor))
        }
        return try await get("/api/runs", query: query)
    }

    public func status() async throws(DaemonRequestError) -> DaemonStatus { try await get("/api/status", query: []) }

    public func uploadAttachment(name: String, jpeg: Data) async throws(DaemonRequestError) -> String {
        try await uploadAttachment(OutgoingAttachment(name: name, mediaType: "image/jpeg", data: jpeg), folder: FileManager.default.temporaryDirectory) { _ in }
    }

    /// Keeps a file for a message to come and answers its id: the raw body of `PUT /api/attachments/stream`, written to the
    /// daemon's disk as it arrives (item 1933), from memory for a photo or a document and read from the disk as it is sent
    /// for a video or a sound. ``folder`` is where a `kept` file is found. A secret is on the Mac already.
    public func uploadAttachment(_ attachment: OutgoingAttachment, folder: URL, progress: @escaping @Sendable (Int) -> Void) async throws(DaemonRequestError) -> String {
        if let id: String = attachment.secretId { return id }
        switch attachment.content {
        case .bytes(let bytes):
            return try await streamAttachment(attachment) { session, request in
                try await session.upload(for: request, from: bytes, delegate: AttachmentProgressDelegate(progress))
            }
        case .file(let url):
            return try await streamAttachment(attachment, from: url, progress: progress)
        case .kept(let name):
            return try await streamAttachment(attachment, from: folder.appending(path: name), progress: progress)
        }
    }

    /// Holds a secret for a message to come (`POST /api/attachments/secret`, item 4421): the value is sent once, now, and
    /// kept nowhere on the phone; the message carries what this answers.
    public func addSecret(name: String, value: String) async throws(DaemonRequestError) -> OutgoingAttachment {
        let stored: StoredAttachmentId = try await send("POST", "/api/attachments/secret", body: Self.json(SecretAnswer(name: name, value: value)))
        return OutgoingAttachment(secret: name, id: stored.id)
    }

    private func streamAttachment(_ attachment: OutgoingAttachment, from file: URL, progress: @escaping @Sendable (Int) -> Void) async throws(DaemonRequestError) -> String {
        try await streamAttachment(attachment) { session, request in
            try await session.upload(for: request, fromFile: file, delegate: AttachmentProgressDelegate(progress))
        }
    }

    private func streamAttachment(
        _ attachment: OutgoingAttachment, upload: @Sendable (URLSession, URLRequest) async throws -> (Data, URLResponse)
    ) async throws(DaemonRequestError) -> String {
        try await proveDaemon()
        let path: String = "/api/attachments/stream"
        var request: URLRequest = request(
            method: "PUT", path: path,
            query: [URLQueryItem(name: "name", value: attachment.name), URLQueryItem(name: "media_type", value: attachment.mediaType)], body: nil)
        request.setValue(attachment.mediaType.isEmpty ? "application/octet-stream" : attachment.mediaType, forHTTPHeaderField: "Content-Type")
        // A silence of this long ends the transfer; the whole may take as long as the link needs (the stream session has no limit on it).
        request.timeoutInterval = 120
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await upload(streamSession, request)
        } catch let error as URLError {
            throw await lost(error, path: path)
        } catch {
            throw await lost(URLError(.unknown), path: path)
        }
        guard let http: HTTPURLResponse = response as? HTTPURLResponse else {
            throw .transport(path: path, underlying: URLError(.badServerResponse))
        }
        guard (200..<300).contains(http.statusCode) else {
            throw .status(path: path, code: http.statusCode, body: String(decoding: data, as: UTF8.self))
        }
        let stored: StoredAttachmentId = try decode(data, path: path)
        return stored.id
    }

    public func queue(_ message: QueueMessage, thread: String) async throws(DaemonRequestError) -> QueueView {
        try await send("POST", "/api/threads/\(thread)/queue", body: Self.json(message))
    }

    /// A steer routed first (item 2441): the chat's queue as it stands after it, which says where the message went.
    public func steer(_ message: RoutedSteerMessage, thread: String) async throws(DaemonRequestError) -> QueueView {
        try await send("POST", "/api/threads/\(thread)/queue", body: Self.json(message))
    }

    public func steer(_ message: SteerMessage, run: String) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/runs/\(run)/steer", body: Self.json(message))
    }

    public func startChat(_ message: NewChatMessage) async throws(DaemonRequestError) -> RunRecord {
        try await send("POST", "/api/runs", body: Self.json(message))
    }

    func messageReceipt(kind: SendingKind, key: String, thread: String?) async throws(DaemonRequestError) -> MessageReceipt {
        var query: [URLQueryItem] = [URLQueryItem(name: "kind", value: kind.rawValue), URLQueryItem(name: "key", value: key)]
        if let thread { query.append(URLQueryItem(name: "thread_id", value: thread)) }
        return try await get("/api/outbox/receipt", query: query)
    }

    public func decide(approval: String, approve: Bool, note: String, remember: Bool, attachments: [String]) async throws(DaemonRequestError) -> ApprovalRecord {
        try await send(
            "POST", "/api/approvals/\(approval)/decision",
            body: Self.json(DecisionBody(approve: approve, note: note, remember: remember, attachments: attachments.isEmpty ? nil : attachments)))
    }

    /// The yes to a step on a page that gives Dot a free hand on its site (item 4371), after Face ID; the Mac shows a
    /// notification first.
    public func openSite(approval: String) async throws(DaemonRequestError) -> ApprovalRecord {
        try await send("POST", "/api/approvals/\(approval)/decision", body: Self.json(SiteDecisionBody()))
    }

    /// Puts a reaction on a message of Dot's (`POST /runs/{id}/messages/{message}/reactions`, item 586).
    public func react(run: String, message: String, reaction: String) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/runs/\(run)/messages/\(message)/reactions", body: Self.json(ReactionBody(reaction: reaction)))
    }

    public func unreact(run: String, message: String, reaction: String) async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/runs/\(run)/messages/\(message)/reactions/\(reaction)", body: nil)
    }

    /// Keeps the choices the chat's next follow-up starts with (item 199).
    public func setChoices(thread: String, choices: ChatChoices) async throws(DaemonRequestError) {
        try await sendVoid("PATCH", "/api/threads/\(thread)", body: Self.json(ChoicesBody(choices: choices)))
    }

    /// The models of every provider the daemon knows (`GET /api/models`). The daemon asks each provider afresh once its
    /// kept list is old: OpenCode and Claude Code list theirs by starting their program, which may take up to a minute
    /// (`[providers.opencode] start_timeout_s`, `claude_code/models.py` ANSWER_S), so this read waits as long as the
    /// session lets a request run instead of a read's 10 s; with 10 s the pickers said "Your Mac could not be reached"
    /// and offered no model whenever the lists were cold (measured 2026-11-29: 5 s on a throwaway home, past 10 s on a
    /// busy Mac).
    public func models() async throws(DaemonRequestError) -> [ProviderModels] {
        var listing: URLRequest = request(method: "GET", path: "/api/models", query: [], body: nil)
        listing.timeoutInterval = Self.modelsTimeout
        return try decode(try await data(listing, path: "/api/models"), path: "/api/models")
    }

    /// How long `models()` waits: the session's own limit on a whole request (`makeSession`).
    static let modelsTimeout: TimeInterval = 60

    /// Whether the Mac's emergency stop holds (`GET /api/failsafe`).
    public func failsafe() async throws(DaemonRequestError) -> FailsafeState { try await get("/api/failsafe", query: []) }

    /// A screenshot a tool returned (`GET /api/images/{name}`).
    public func image(named name: String) async throws(DaemonRequestError) -> Data {
        let path: String = "/api/images/\(name)"
        return try await data(request(method: "GET", path: path, query: [], body: nil), path: path)
    }

    /// The same picture small, for a tile of the chat (item 4450); a Mac from before sends it whole.
    public func imageThumbnail(named name: String) async throws(DaemonRequestError) -> Data {
        let path: String = "/api/images/\(name)"
        return try await data(request(method: "GET", path: path, query: [URLQueryItem(name: "small", value: "true")], body: nil), path: path)
    }

    /// The picture of an image attached to a message (`GET /api/attachments/{id}/image`).
    public func attachmentPicture(_ id: String) async throws(DaemonRequestError) -> Data {
        let path: String = "/api/attachments/\(id)/image"
        return try await boundedFileBytes(path, query: [], limit: BoundedMedia.pictureBytes, timeout: 30)
    }

    /// The same picture small, for its tile in the chat (`GET /api/attachments/{id}/thumbnail`, item 3690).
    public func attachmentThumbnail(_ id: String) async throws(DaemonRequestError) -> Data {
        try await boundedFileBytes("/api/attachments/\(id)/thumbnail", query: [], limit: BoundedMedia.pictureBytes, timeout: 30)
    }

    /// Where a video or a sound attached to a message is played from (`GET /api/attachments/{id}/media`, served in
    /// ranges, item 1992) and the header that lets a player in: AVFoundation takes both.
    public func attachmentMedia(_ id: String) async throws(DaemonRequestError) -> (url: URL, headers: [String: String]) {
        try await proveDaemon()
        let built: URLRequest = request(method: "GET", path: "/api/attachments/\(id)/media", query: [], body: nil)
        var headers: [String: String] = built.allHTTPHeaderFields ?? [:]
        headers["Accept"] = nil
        return (built.url ?? host.url(path: "/api/attachments/\(id)/media"), headers)
    }

    /// A side question the run answers without seeing it (`/btw`, item 650's aside): the answer's words.
    public func aside(run: String, question: String) async throws(DaemonRequestError) -> AsideAnswer {
        try await send("POST", "/api/runs/\(run)/btw", body: Self.json(AsideBody(text: question)))
    }

    /// A loop of the chat (`/loop 30m <message>`, item 281): the message asked again on that rhythm.
    public func loop(run: String, every: String, text: String) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/runs/\(run)/loop", body: Self.json(LoopBody(every: every, text: text)))
    }

    /// What the composer's menus offer: skills and accounts (`GET /api/palette`).
    public func palette() async throws(DaemonRequestError) -> PaletteView { try await get("/api/palette", query: []) }

    /// `GET /api/threads/mentions`: the chats the composer's `@` panel offers, the newest `limit` (item 2755).
    public func mentionChats(limit: Int) async throws(DaemonRequestError) -> [MentionChat] {
        try await get("/api/threads/mentions", query: [URLQueryItem(name: "limit", value: String(limit))])
    }

    public func agents() async throws(DaemonRequestError) -> [AgentSummary] { try await get("/api/agents", query: []) }

    public func teams() async throws(DaemonRequestError) -> [TeamSummary] { try await get("/api/teams", query: []) }

    /// What a run did that undo can or cannot take back (`GET /api/runs/{id}/actions`).
    public func runActions(run: String) async throws(DaemonRequestError) -> RunActions { try await get("/api/runs/\(run)/actions", query: []) }

    /// What a run changed (`GET /api/runs/{id}/changes`).
    public func changes(run: String) async throws(DaemonRequestError) -> RunChanges { try await get("/api/runs/\(run)/changes", query: []) }

    /// One approval as it stands now (`pending`, `approved`, `denied`, `expired`, `left`).
    public func approval(_ id: String) async throws(DaemonRequestError) -> ApprovalRecord {
        try await get("/api/approvals/\(id)", query: [])
    }

    /// Gives every field of a card of several secrets at once (item 2040), in the card's order. With `keep` the Mac also
    /// keeps them for later (item 4079); what it could not keep is in the answer.
    public func giveSecrets(approval: String, answers: [(name: String, value: String)], keep: Bool) async throws(DaemonRequestError) -> SecretGiven {
        try await send(
            "POST", "/api/approvals/\(approval)/secret",
            body: Self.json(SecretAnswersBody(answers: answers.map { SecretAnswer(name: $0.name, value: $0.value) }, keep: keep ? true : nil)))
    }

    /// Gives the secret a card asks for (item 857); the value is sent once and kept nowhere on the phone. `keep` as in
    /// `giveSecrets`.
    public func giveSecret(approval: String, value: String, keep: Bool) async throws(DaemonRequestError) -> SecretGiven {
        try await send("POST", "/api/approvals/\(approval)/secret", body: Self.json(SecretBody(value: value, keep: keep ? true : nil)))
    }

    /// Stops the run. `onTheWay` names the messages sent before this Stop that the Mac may get after it: it holds them.
    public func stop(run: String, onTheWay: [String]) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/runs/\(run)/cancel", body: Self.json(StopBody(onTheWay: onTheWay)))
    }

    /// Ends the run's `wait_until` at work (item 2754): the wait comes back as held, the run goes on. 409 when the run
    /// waits on no condition.
    public func endWait(run: String) async throws(DaemonRequestError) { try await sendVoid("POST", "/api/runs/\(run)/wait/end", body: nil) }

    /// Stops a helper by the path its view names (`stop`, `POST`).
    public func stop(path: String) async throws(DaemonRequestError) { try await sendVoid("POST", path, body: nil) }

    public func editQueued(_ message: String, text: String, attachments: [String]?) async throws(DaemonRequestError) -> QueueView {
        try await send("PATCH", "/api/queue/\(message)", body: Self.json(QueueEditBody(text: text, attachments: attachments)))
    }

    public func reorderQueue(thread: String, ids: [String]) async throws(DaemonRequestError) -> QueueView {
        try await send("PUT", "/api/threads/\(thread)/queue", body: Self.json(OrderBody(ids: ids)))
    }

    public func removeQueued(_ message: String) async throws(DaemonRequestError) -> QueueView {
        try await send("DELETE", "/api/queue/\(message)", body: nil)
    }

    public func steerQueued(_ message: String) async throws(DaemonRequestError) -> QueueView {
        try await send("POST", "/api/queue/\(message)/steer", body: nil)
    }

    /// Starts a queued message now (item 2106): the run at work on its chat stops and the message starts in its place.
    public func sendQueuedNow(_ message: String) async throws(DaemonRequestError) -> QueueView {
        try await send("POST", "/api/queue/\(message)/now", body: nil)
    }

    public func resumeQueue(thread: String) async throws(DaemonRequestError) -> QueueView {
        try await send("POST", "/api/threads/\(thread)/queue/resume", body: nil)
    }

    public func rename(thread: String, title: String) async throws(DaemonRequestError) {
        try await sendVoid("PATCH", "/api/threads/\(thread)", body: Self.json(TitleBody(title: title)))
    }

    public func pin(thread: String, pinned: Bool) async throws(DaemonRequestError) {
        try await sendVoid("PATCH", "/api/threads/\(thread)", body: Self.json(PinBody(pinned: pinned)))
    }

    /// Hides the chat from the lists, or brings it back (item 2465).
    public func hide(thread: String, hidden: Bool) async throws(DaemonRequestError) {
        try await sendVoid("PATCH", "/api/threads/\(thread)", body: Self.json(HideBody(hidden: hidden)))
    }

    public func markSeen(thread: String, seen: Bool = true) async throws(DaemonRequestError) {
        try await sendVoid("PATCH", "/api/threads/\(thread)", body: Self.json(SeenBody(seen: seen)))
    }

    public func delete(threads: [String]) async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/threads", body: Self.json(IdsBody(ids: threads)))
    }

    /// Trades the 8-character code Dot Pair shows on the Mac for a key of this phone's own (no key needed).
    public static func pair(code: String, host: DaemonHost, session: URLSession) async throws(DaemonRequestError) -> String {
        let api: DaemonAPI = DaemonAPI(host: host, key: "", session: session, streamSession: session)
        var built: URLRequest = api.request(method: "POST", path: "/api/phone/pair", query: [], body: json(CodeBody(code: code)))
        built.setValue(nil, forHTTPHeaderField: "Authorization")
        let paired: PairedKey = try api.decode(try await api.data(built, path: "/api/phone/pair"), path: "/api/phone/pair")
        return paired.token
    }

    /// Removes the phone whose key this sends (`DELETE /api/phone/self`, item 3658): a pairing that could not be kept.
    public func removeThisPhone() async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/phone/self", body: nil)
    }
}

private final class AttachmentProgressDelegate: NSObject, URLSessionTaskDelegate {
    private let report: @Sendable (Int) -> Void

    init(_ report: @escaping @Sendable (Int) -> Void) {
        self.report = report
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64,
        totalBytesSent: Int64, totalBytesExpectedToSend: Int64
    ) {
        guard totalBytesExpectedToSend > 0 else { return }
        report(min(100, Int(Double(totalBytesSent) / Double(totalBytesExpectedToSend) * 100)))
    }
}


/// A read-only receipt for a send that the Mac said was already in progress.
struct MessageReceipt: Decodable, Sendable {
    let accepted: Bool
    let queue: QueueView?
    let run: RunRecord?
    let steeredRunId: String?

    private enum CodingKeys: String, CodingKey {
        case accepted, queue, run
        case steeredRunId = "steered_run_id"
    }
}

/// One connection's proof, kept once it succeeded until the connection fails (`forget`): the first caller asks, callers
/// that come while it is being asked wait for the same answer, and a failure is not kept, so a later call asks again.
actor ProofGate {
    private var proven: Bool = false
    private var asking: Task<Result<Void, DaemonRequestError>, Never>?
    /// How many times the connection failed: a proof asked before a failure and answered after it is not kept.
    private var failures: Int = 0

    /// Proves the host once for the connection. A caller that joins a proof under way, or started it, keeps its answer
    /// only when the connection did not fail while it waited; otherwise it asks again, so no request sends the key on an
    /// answer from before a failure or a return from the background.
    func prove(_ ask: @escaping @Sendable () async throws(DaemonRequestError) -> Void) async throws(DaemonRequestError) {
        while !proven {
            let failuresBefore: Int = failures
            let task: Task<Result<Void, DaemonRequestError>, Never>
            if let asking {
                task = asking
            } else {
                task = Task {
                    do throws(DaemonRequestError) {
                        try await ask()
                        return .success(())
                    } catch {
                        return .failure(error)
                    }
                }
                asking = task
            }
            let outcome: Result<Void, DaemonRequestError> = await task.value
            if asking == task { asking = nil }
            switch outcome {
            case .success:
                if failures == failuresBefore { proven = true }
            case .failure(let error):
                throw error
            }
        }
    }

    /// How many times the connection failed so far: the Diagnose proof reads it before it asks.
    func failureCount() -> Int { failures }

    /// The diagnostic's proof (`proveKey`) proved this connection too, so its next request does not ask again; not
    /// when the connection failed while it was on its way, as `prove` keeps no such answer either.
    func markProven(failuresBefore: Int) {
        if failures == failuresBefore { proven = true }
    }

    /// The connection failed: the next request proves the host again, and a proof under way is not kept.
    func forget() {
        proven = false
        failures += 1
        asking = nil
    }
}
