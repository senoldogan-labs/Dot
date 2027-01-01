import Foundation
import os

/// What the cache keeps of a picture, saved together (plan §5, §9): the projection with its cursors, the daemon's
/// version, the schema and when it was saved, and when a run of it was still at work.
public struct CacheEnvelope<Content: Codable & Sendable>: Codable, Sendable {
    public let schema: Int
    public let daemonVersion: String
    public let savedAt: Double
    /// When the picture was saved while a run of it worked: the app says "was working at HH:MM".
    public let workingAt: Double?
    public let content: Content

    public init(schema: Int, daemonVersion: String, savedAt: Double, workingAt: Double?, content: Content) {
        self.schema = schema
        self.daemonVersion = daemonVersion
        self.savedAt = savedAt
        self.workingAt = workingAt
        self.content = content
    }
}

/// The cache's rules, pure.
public enum CacheRules {
    /// Bumped whenever what the cache holds changes shape.
    public static let schema: Int = 1
    /// A copy older than this is not shown.
    public static let maxAge: Double = 12 * 3600

    /// Whether a copy may be shown at launch, before the daemon is heard: the same schema, younger than 12 h.
    public static func showable(schema: Int, savedAt: Double, now: Double) -> Bool {
        schema == Self.schema && now - savedAt >= 0 && now - savedAt < maxAge
    }

    /// Whether a copy's cursors may be resumed from: showable, and saved from the same daemon version.
    public static func resumable(schema: Int, savedAt: Double, version: String, daemonVersion: String, now: Double) -> Bool {
        showable(schema: schema, savedAt: savedAt, now: now) && version == daemonVersion
    }
}

/// The owner's bots and groups as a start draws them before the Mac has answered (item 4485): their faces alone.
public struct KeptBots: Codable, Sendable, Equatable {
    public static let none: KeptBots = KeptBots(agents: [], teams: [])
    public let agents: [AgentSummary]
    public let teams: [TeamSummary]

    public init(agents: [AgentSummary], teams: [TeamSummary]) {
        self.agents = agents.map(\.face)
        self.teams = teams.map(\.face)
    }

    public init(from decoder: any Decoder) throws {
        let container: KeyedDecodingContainer<CodingKeys> = try decoder.container(keyedBy: CodingKeys.self)
        self.init(agents: try container.decode([AgentSummary].self, forKey: .agents), teams: try container.decode([TeamSummary].self, forKey: .teams))
    }
}

/// The cache on disk, under the engine's own `v2/` folder of DotNext's app group. One file per chat and one for the list, each written atomically.
public struct SyncCache: Sendable {
    public let folder: URL
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "cache")
    private let beforeWrite: (@Sendable (URL) -> Void)?

    public init(folder: URL, beforeWrite: (@Sendable (URL) -> Void)?) {
        self.folder = folder
        self.beforeWrite = beforeWrite
    }

    private var chats: URL { folder.appending(path: "chats", directoryHint: .isDirectory) }
    private var list: URL { folder.appending(path: "list.json") }
    private var bots: URL { folder.appending(path: "bots.json") }

    /// A chat's file name: its id when it is one of the daemon's (`thr_...`), never a path.
    private func chatFile(_ thread: String) -> URL? {
        guard thread.wholeMatch(of: /[A-Za-z0-9_-]{1,80}/) != nil else { return nil }
        return chats.appending(path: "\(thread).json")
    }

    /// Saves a chat's copy compressed (item 4305): a changed copy is still megabytes for one new line, and the JSON
    /// of it goes to a quarter. The file keeps its name, so the plain copy an older build wrote is found
    /// and replaced where it stands; `read` tells the two apart by their first bytes. Whether the copy reached
    /// the disk, so a save that failed is tried again at the next one instead of counted as kept.
    public func saveChat(_ chat: ChatProjection, version: String, now: Double) -> Bool {
        guard let file: URL = chatFile(chat.threadId), chat.view != nil, chat.freshness != .deleted else { return false }
        let working: Bool = chat.view?.runs.contains(where: \.isActive) ?? false
        let envelope: CacheEnvelope<ChatProjection> = CacheEnvelope(
            schema: CacheRules.schema, daemonVersion: version, savedAt: now, workingAt: working ? now : nil, content: chat)
        do {
            beforeWrite?(file)
            try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            let plain: Data = try JSONEncoder().encode(envelope)
            try (plain as NSData).compressed(using: .lzfse).write(to: file, options: [.atomic])
            return true
        } catch {
            logger.error("cache write failed file=\(file.lastPathComponent, privacy: .public) error=\(String(describing: error), privacy: .public)")
            return false
        }
    }

    public func loadChat(_ thread: String, now: Double) -> CacheEnvelope<ChatProjection>? {
        guard let file: URL = chatFile(thread) else { return nil }
        return read(file, now: now)
    }

    public func removeChat(_ thread: String) {
        guard let file: URL = chatFile(thread) else { return }
        try? FileManager.default.removeItem(at: file)
    }

    public func saveList(_ list: ListProjection, version: String, now: Double) {
        guard list.revision != nil else { return }
        write(CacheEnvelope(schema: CacheRules.schema, daemonVersion: version, savedAt: now, workingAt: nil, content: list), to: self.list)
    }

    public func loadList(now: Double) -> CacheEnvelope<ListProjection>? { read(list, now: now) }

    public func saveBots(_ kept: KeptBots, version: String, now: Double) {
        guard kept != .none else { return }
        write(CacheEnvelope(schema: CacheRules.schema, daemonVersion: version, savedAt: now, workingAt: nil, content: kept), to: bots)
    }

    public func loadBots(now: Double) -> CacheEnvelope<KeptBots>? { read(bots, now: now) }

    /// Forgets every copy of the chats, the list and the bots (the daemon's version changed, or it was reset); the daemon's
    /// identity and an untold reset stay.
    public func dropPictures() {
        for copy in [chats, list, bots] { try? FileManager.default.removeItem(at: copy) }
    }

    /// Forgets everything (the phone's key was forgotten).
    public func clear() {
        try? FileManager.default.removeItem(at: folder)
    }

    // MARK: The daemon the copies are of

    private var daemonFile: URL { folder.appending(path: "daemon.json") }
    private var lastContactFile: URL { folder.appending(path: "last-contact.json") }
    private var resetFile: URL { folder.appending(path: "reset.json") }

    /// The daemon the copies came from, kept apart from them so that it is known even before a list was saved.
    public func loadDaemon() -> DaemonIdentity? {
        guard let data: Data = try? Data(contentsOf: daemonFile) else { return nil }
        return try? JSONDecoder().decode(DaemonIdentity.self, from: data)
    }

    public func saveDaemon(_ identity: DaemonIdentity) { write(identity, to: daemonFile) }

    func loadLastContact() -> Double? {
        guard let data: Data = try? Data(contentsOf: lastContactFile) else { return nil }
        return try? JSONDecoder().decode(Double.self, from: data)
    }

    func saveLastContact(_ at: Double) { write(at, to: lastContactFile) }

    /// The reset the owner has not been told of yet.
    public func loadReset() -> DaemonReset? {
        guard let data: Data = try? Data(contentsOf: resetFile) else { return nil }
        return try? JSONDecoder().decode(DaemonReset.self, from: data)
    }

    public func saveReset(_ reset: DaemonReset?) {
        guard let reset else {
            try? FileManager.default.removeItem(at: resetFile)
            return
        }
        write(reset, to: resetFile)
    }

    private func write(_ value: some Encodable, to file: URL) {
        do {
            beforeWrite?(file)
            try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            try JSONEncoder().encode(value).write(to: file, options: [.atomic])
        } catch {
            logger.error("cache write failed file=\(file.lastPathComponent, privacy: .public) error=\(String(describing: error), privacy: .public)")
        }
    }

    /// A copy that may be shown; one that may not (another schema, too old, unreadable) is deleted, never kept.
    /// A chat's copy is compressed (item 4305) and the list's is plain, and a copy an older build wrote is plain:
    /// the first byte tells them apart, a plain copy's JSON opening with `{` and a compressed one never doing so.
    /// One that cannot be read either way is treated as it always was: deleted, and the chat read again.
    private func read<Content: Codable & Sendable>(_ file: URL, now: Double) -> CacheEnvelope<Content>? {
        guard let data: Data = try? Data(contentsOf: file) else { return nil }
        let plain: Data? = data.first == UInt8(ascii: "{") ? data : (try? (data as NSData).decompressed(using: .lzfse)) as Data?
        guard let plain, let envelope: CacheEnvelope<Content> = try? JSONDecoder().decode(CacheEnvelope<Content>.self, from: plain),
            CacheRules.showable(schema: envelope.schema, savedAt: envelope.savedAt, now: now)
        else {
            try? FileManager.default.removeItem(at: file)
            return nil
        }
        return envelope
    }
}
