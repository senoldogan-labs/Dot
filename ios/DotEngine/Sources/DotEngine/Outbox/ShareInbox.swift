import Foundation
import os

/// Where a message the share sheet's Dot made goes: a new chat with Dot or with one of the owner's agents, or a chat
/// that is there.
public enum ShareTarget: Codable, Sendable, Hashable {
    /// A new chat; `agent` is one of the owner's agents, `nil` for Dot.
    case newChat(agent: String?)
    case chat(thread: String)
}

/// A file the share sheet kept beside its message, in the share inbox's folder.
public struct SharedFile: Codable, Sendable, Equatable {
    public let name: String
    public let mediaType: String
    /// The file's name in the inbox's folder.
    public let stored: String
    public let byteCount: Int
}

/// The pairing a kept message was made under (item 3739): the Mac's address, and the phone id its key names. What was
/// kept under one pairing is never sent under another.
public struct PairingMark: Codable, Sendable, Equatable {
    public let host: String
    public let phone: String?

    public init(api: DaemonAPI) {
        host = api.host.name
        phone = phoneId(ofKey: api.key)
    }
}

/// A message the share sheet's Dot made (item 2143): what the owner shared from another app, with their words, for one
/// chat. `id` is the message's key, so that the daemon starts it once however often it is sent.
public struct SharedSend: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let target: ShareTarget
    public let text: String
    public let createdAt: Double
    public let files: [SharedFile]
    /// The daemon's refusal for good (item 3607), kept for the app to show as "Not sent"; `nil` while still to
    /// send, and in records older builds kept.
    public var refusal: SharedRefusal? = nil
    /// The pairing it was kept under (item 3739); `nil` in a record an earlier version kept, which goes to the Mac that
    /// is paired when it is first read.
    public var pairing: PairingMark? = nil
    // The record's name is its durable handoff state. Old .json records were kept immediately before a send.
    fileprivate var suffix: String = "ready"
    private enum CodingKeys: String, CodingKey { case id, target, text, createdAt, files, refusal, pairing }

    var firstAttemptAt: Double? {
        if suffix == "json" { return createdAt }
        for ending in [".attempt", ".refused"] where suffix.hasSuffix(ending) {
            return Double(suffix.dropLast(ending.count)) ?? createdAt
        }
        return nil
    }
}

/// Why the daemon refused a shared message for good: its status and its own words, as the outbox keeps them.
public struct SharedRefusal: Codable, Sendable, Equatable {
    public let code: Int
    public let detail: String
}

/// The share sheet's messages that the app has not yet taken into its outbox (item 2143): one JSON file each, with its
/// files beside it, under the engine's `v2/share-inbox/` folder of DotNext's app group.
///
/// The share sheet is a process of its own, and the outbox's file is the app's alone (its actor holds the items in
/// memory and writes them whole), so the sheet never writes the outbox: it keeps its message here first, then sends it
/// at once over the phone's key. Sent, or refused, the message leaves this folder; not sent (the Mac out of reach, the
/// sheet ended by the system), it stays, and the app takes it into its outbox when it opens or comes back to the front,
/// where it waits for the link as any message typed in the app. Both go with the message's key, so a message sent by
/// the sheet and taken again by the app is still the daemon's one message.
public struct ShareInbox: Sendable {
    public let folder: URL
    private static let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "share")

    public init(folder: URL) {
        self.folder = folder
    }

    /// The inbox of DotNext's app group; `nil` when the group is not there (a build without the entitlement).
    public static func inGroup() -> ShareInbox? {
        Engine.groupFolder().map(ShareInbox.under)
    }

    /// The inbox in the engine's `v2/` folder `folder`.
    public static func under(_ folder: URL) -> ShareInbox {
        ShareInbox(folder: folder.appending(path: "share-inbox", directoryHint: .isDirectory))
    }

    private func record(_ send: SharedSend) -> URL { folder.appending(path: "\(send.id).\(send.suffix)") }

    /// The app and extension race only on the rename of a ready record, never on a read followed by a write.
    /// If the app takes it first, the extension must not POST. After a crash the name alone still says who may send.
    private func move(_ send: SharedSend, to suffix: String) throws -> SharedSend {
        var next = send
        next.suffix = suffix
        try FileManager.default.moveItem(at: record(send), to: record(next))
        return next
    }

    fileprivate func take(_ send: SharedSend) throws -> SharedSend? {
        guard send.suffix == "ready" else { return send }
        do {
            return try move(send, to: "app")
        } catch let error as CocoaError where error.code == .fileNoSuchFile || error.code == .fileReadNoSuchFile {
            return nil // The sheet won the rename race; do not hide errors copying files after a successful claim.
        }
    }

    /// Keeps a message for `target`: its files first, then its record, so that a record never names a file the disk
    /// does not hold. `files` are each a name, a media type and the bytes.
    public func keep(id: String, target: ShareTarget, text: String, files: [(name: String, mediaType: String, data: Data)], now: Double, pairing: PairingMark) throws -> SharedSend {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var kept: [SharedFile] = []
        do {
            for (number, file) in files.enumerated() {
                let stored: String = "\(id)-\(number).file"
                try file.data.write(to: folder.appending(path: stored), options: [.atomic])
                kept.append(SharedFile(name: file.name, mediaType: file.mediaType, stored: stored, byteCount: file.data.count))
            }
            let send: SharedSend = SharedSend(id: id, target: target, text: text, createdAt: now, files: kept, pairing: pairing)
            try JSONEncoder().encode(send).write(to: record(send), options: [.atomic])
            return send
        } catch {
            for file in kept { try? FileManager.default.removeItem(at: folder.appending(path: file.stored)) }
            throw error
        }
    }

    /// The messages kept, the oldest first. A record that cannot be read is moved aside (`.unreadable`) and logged, not
    /// dropped and not read again.
    public func pending() -> [SharedSend] {
        guard let names: [URL] = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil) else { return [] }
        var found: [SharedSend] = []
        for file in names where ["ready", "app", "attempt", "refused", "json"].contains(file.pathExtension) {
            do {
                var send: SharedSend = try JSONDecoder().decode(SharedSend.self, from: Data(contentsOf: file))
                guard file.lastPathComponent.hasPrefix(send.id + ".") else { throw CocoaError(.fileReadInvalidFileName) }
                send.suffix = String(file.lastPathComponent.dropFirst(send.id.count + 1))
                // A record names only files `keep` wrote, `<id>-<n>.file` in this folder; any other name is not read.
                for (number, kept) in send.files.enumerated() where kept.stored != "\(send.id)-\(number).file" {
                    throw CocoaError(.fileReadInvalidFileName, userInfo: [NSFilePathErrorKey: kept.stored])
                }
                found.append(send)
            } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
                continue // The extension or app took the ready record after this directory listing.
            } catch {
                Self.logger.error("a shared message could not be read: file=\(file.lastPathComponent, privacy: .public) error=\(String(describing: error), privacy: .public)")
                try? FileManager.default.moveItem(at: file, to: file.appendingPathExtension("unreadable"))
            }
        }
        return found.sorted { $0.createdAt < $1.createdAt }
    }

    /// Marks a message refused for good and keeps it for the app (item 3607): the refusal is written into the
    /// record first, then it is renamed `.refused` (keeping an attempt's time), so a stop between the two still
    /// leaves a record adopted as refused, never resent. If the app took it meanwhile, its copy stands.
    func markRefused(_ send: SharedSend, code: Int, detail: String) {
        var next: SharedSend = send
        next.refusal = SharedRefusal(code: code, detail: detail)
        do {
            try JSONEncoder().encode(next).write(to: record(send), options: [.atomic])
            let refused: String = send.firstAttemptAt.map { "\(Int64($0.rounded(.down))).refused" } ?? "refused"
            if refused != send.suffix { _ = try move(next, to: refused) }
        } catch {
            Self.logger.error("a refused message could not be marked: id=\(send.id, privacy: .public) error=\(String(describing: error), privacy: .public)")
        }
    }

    /// Lets a message go: its record first (a file left behind is never sent), then its files.
    public func remove(_ send: SharedSend) {
        // The other process may already have taken this record and still need its files.
        do { try FileManager.default.removeItem(at: record(send)) } catch { return }
        for file in send.files { try? FileManager.default.removeItem(at: folder.appending(path: file.stored)) }
    }

    /// How long a file no message reads is left before `sweep` takes it: far longer than a share takes to be written.
    static let sweptAfter: TimeInterval = 86_400
    /// The most files one `sweep` takes.
    static let sweptAtOnce: Int = 100

    /// Removes what no message will ever read again (item 3739): records set aside as unreadable, and files that no
    /// record names. How many went.
    @discardableResult
    public func sweep(now: Date) -> Int {
        let keys: [URLResourceKey] = [.contentModificationDateKey]
        guard let found: [URL] = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: keys) else { return 0 }
        let recorded: Set<String> = Set(found.filter { !["file", "unreadable"].contains($0.pathExtension) }
            .map { String($0.lastPathComponent.prefix { $0 != "." }) })
        let cutoff: Date = now.addingTimeInterval(-Self.sweptAfter)
        let dead: [URL] = found.filter { file in
            let name: String = file.lastPathComponent
            let orphan: Bool = file.pathExtension == "file" && !recorded.contains(String(name[..<(name.lastIndex(of: "-") ?? name.endIndex)]))
            guard orphan || file.pathExtension == "unreadable" else { return false }
            guard let written: Date = try? file.resourceValues(forKeys: Set(keys)).contentModificationDate else { return false }
            return written < cutoff
        }
        var gone: Int = 0
        for file in dead.prefix(Self.sweptAtOnce) {
            do {
                try FileManager.default.removeItem(at: file)
                gone += 1
            } catch {
                Self.logger.error("an old shared file could not be removed: file=\(file.lastPathComponent, privacy: .public) error=\(String(describing: error), privacy: .public)")
            }
        }
        return gone
    }

    /// A file of a message as the outbox and the API take it: a file of the app's own, uploaded as it is.
    public func attachment(_ file: SharedFile) -> OutgoingAttachment {
        OutgoingAttachment(name: file.name, mediaType: file.mediaType, file: folder.appending(path: file.stored), byteCount: file.byteCount)
    }
}

/// The outbox's doing for a shared message (pure): a new chat started with the daemon's choices, or a message for a
/// chat, queued behind its run as any message the owner types.
public func outboxAction(of send: SharedSend) -> OutboxItem.Action {
    switch send.target {
    case .newChat(let agent): .newChat(text: send.text, images: [], uploaded: [], start: .daemons, agent: agent)
    case .chat(let thread): .message(thread: thread, text: send.text, images: [], uploaded: [], picks: .none)
    }
}

/// Why a shared message was kept for Dot Next to send rather than sent.
public enum ShareKeptReason: Sendable, Equatable {
    /// The Mac did not answer, or answered with a failure that passes.
    case noAnswer
    /// The address did not prove it holds this phone's key, so nothing was sent (item 2957): the app sends it once it does.
    case unproven
    /// The Mac's Dot has no `/api/proof`: the app sends it once Dot on the Mac is updated.
    case daemonTooOld
}

/// Whether a failed send is kept for Dot Next to send, and why (pure); `nil` for a refusal. Nothing went out when the
/// proof stopped it (item 2957), so a moved address or an old Dot keeps the copy, as no answer does.
public func keptForTheApp(_ error: DaemonRequestError) -> ShareKeptReason? {
    switch error {
    case .undecodable(let path, _) where path == "/api/runs" || path.hasSuffix("/queue"): .noAnswer
    case .unproven: .unproven
    case .daemonTooOld: .daemonTooOld
    case .status(_, 409, _) where error.detail.range(of: "being sent already", options: .caseInsensitive) != nil: .noAnswer
    default: error.isRetryable ? .noAnswer : nil
    }
}

/// Sends only while the sheet still owns the share. A failed proof or upload never marks the key attempted.
/// `keepRefused` keeps a refusal for good, marked refused, as "Not sent" (item 3607); the sheet lets it go.
public func deliver(
    _ send: SharedSend, inbox: ShareInbox, api: DaemonAPI, clock: any EngineClock, keepRefused: Bool
) async throws(DaemonRequestError) -> Bool {
    var record = send
    do throws(DaemonRequestError) {
        try await api.proveDaemon()
        var ids: [String] = []
        for file in send.files {
            ids.append(try await api.uploadAttachment(inbox.attachment(file), folder: inbox.folder) { _ in })
        }
        // Keep the correct record for cleanup; the rename records the earliest possible keyed POST.
        guard let posting = inbox.beginPost(send, at: clock.now()) else { return false }
        record = posting
        switch send.target {
        case .newChat(let agent):
            _ = try await api.startChat(NewChatMessage(goal: send.text, key: send.id, attachments: ids, start: .daemons, agentId: agent))
        case .chat(let thread):
            _ = try await api.queue(QueueMessage(text: send.text, key: send.id, attachments: ids, skills: [], accounts: [], planFirst: false, once: nil, spoken: nil), thread: thread)
        }
    } catch {
        if keptForTheApp(error) == nil {
            if keepRefused { inbox.markRefused(record, code: error.statusCode ?? 0, detail: error.detail) } else { inbox.remove(record) }
        }
        throw error
    }
    inbox.remove(record)
    return true
}

extension ShareInbox {
    fileprivate func beginPost(_ send: SharedSend, at now: Double) -> SharedSend? {
        guard send.suffix == "ready" else { return nil }
        do {
            // Whole seconds round the start down, never extending the safe retry window.
            return try move(send, to: "\(Int64(now.rounded(.down))).attempt")
        } catch {
            Self.logger.notice("share left for the app instead of sending: \(String(describing: error), privacy: .public)")
            return nil
        }
    }
}

/// The words of a shared message (pure): what the owner wrote, then the texts and the addresses shared, each on its own
/// line; "Look at this." when the owner wrote nothing. A text that only repeats an address shared (X and LinkedIn share
/// a post's address as its text too) is said once.
public func sharedWords(note: String, texts: [String], urls: [URL]) -> String {
    let asked: String = note.trimmingCharacters(in: .whitespacesAndNewlines)
    let addresses: [String] = urls.map(\.absoluteString)
    let said: [String] = texts.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty && !addresses.contains($0) }
    return ([asked.isEmpty ? "Look at this." : asked] + said + addresses).joined(separator: "\n\n")
}

extension Outbox {
    /// Takes the share sheet's messages into the outbox (item 2143), each under its own key, its files copied in; a
    /// message taken leaves the inbox. One that cannot be kept stays there for the next time, and is logged.
    public func adopt(from inbox: ShareInbox) -> Int {
        var taken: Int = 0
        for found in inbox.pending() {
            // Kept under another pairing (item 3739): it is that Mac's, and is let go rather than sent to this one.
            if let mark: PairingMark = found.pairing, mark != pairing {
                inbox.remove(found)
                Logger(subsystem: "dev.dotagent.phone.next", category: "share").notice(
                    "a shared message of another pairing was dropped: id=\(found.id, privacy: .public)")
                continue
            }
            do {
                guard let send = try inbox.take(found) else { continue }
                // Taken already (the app ended before the inbox let it go): the outbox's own item stands.
                if try !alreadyAdopted(send.id) {
                    // A refused message (item 3607) is taken as a failed item, never resent by itself.
                    try enqueue(
                        outboxAction(of: send), id: send.id, attachments: send.files.map(inbox.attachment),
                        firstAttemptAt: send.firstAttemptAt,
                        failure: send.refusal.map { OutboxItem.Failure.refused(code: $0.code, detail: $0.detail) }, spoken: nil)
                }
                inbox.remove(send)
                taken += 1
            } catch {
                Logger(subsystem: "dev.dotagent.phone.next", category: "share").error(
                    "a shared message could not be taken into the outbox: id=\(found.id, privacy: .public) error=\(String(describing: error), privacy: .public)")
            }
        }
        return taken
    }
}
