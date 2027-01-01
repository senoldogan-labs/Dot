import Foundation
import os

/// One daemon's engine, made whole: the API, the store, the outbox and the supervisor that owns them (plan §5).
public struct Engine: Sendable {
    public let api: DaemonAPI
    public let store: SyncStore
    public let outbox: Outbox
    public let supervisor: Supervisor
    public let link: LinkWatcher

    public init(api: DaemonAPI, folder: URL, link: LinkWatcher, clock: any EngineClock, jitter: @escaping @Sendable () -> Double, phoneAsks: PhoneAskLoop? = nil) {
        self.init(api: api, folder: folder, link: link, clock: clock, jitter: jitter, phoneAsks: phoneAsks, opening: nil)
    }

    /// `folder` is the engine's `v2/` folder (the app group's in the app, a scratch folder in the tests); `opening` the chat
    /// the launch opens at (`SyncStore`).
    public init(
        api: DaemonAPI, folder: URL, link: LinkWatcher, clock: any EngineClock, jitter: @escaping @Sendable () -> Double,
        phoneAsks: PhoneAskLoop?, opening: String?
    ) {
        let store: SyncStore = SyncStore(
            cache: SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil), clock: clock, opening: opening)
        let outbox: Outbox = Outbox(
            directory: folder.appending(path: "outbox", directoryHint: .isDirectory), api: api, link: link, clock: clock,
            policy: .delivery, jitter: jitter, maySend: { action in await store.maySend(action) })
        self.api = api
        self.store = store
        self.outbox = outbox
        self.link = link
        self.supervisor = Supervisor(
            api: api, store: store, outbox: outbox, shares: ShareInbox.under(folder), link: link, clock: clock, jitter: jitter,
            phoneAsks: phoneAsks)
    }

    /// The `v2/` folder of DotNext's app group; `nil` when the group is not there (a build without the entitlement).
    public static func groupFolder() -> URL? {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: nextAppGroup)?.appending(path: "v2", directoryHint: .isDirectory)
    }

    /// Removes what an earlier pairing left in `folder` (items 3738 and 3739): the copies of chats, the outbox with what
    /// it kept aside, and the share sheet's messages. The next Mac is shown and sent none of it, also when the phone lost
    /// its key without being forgotten.
    public static func eraseKept(in folder: URL) {
        for name: String in ["cache", "outbox", "share-inbox"] {
            do {
                try FileManager.default.removeItem(at: folder.appending(path: name, directoryHint: .isDirectory))
            } catch let error as CocoaError where error.code == .fileNoSuchFile {
                continue
            } catch {
                Logger(subsystem: "dev.dotagent.phone.next", category: "app").error(
                    "what a pairing left could not be removed folder=\(name, privacy: .public) error=\(String(describing: error), privacy: .public)")
            }
        }
    }

    /// The runs "Load earlier activity" reads at a time: as many as the web's page (history.js `PAGE_RUNS`).
    public static let earlierPage: Int = 30

    /// Reads the page of the open chat `thread`'s runs before those it holds and puts them in its picture; nothing when
    /// it holds none or has none left. A page dropped because what is held changed meanwhile (a run that starts moves the
    /// window on) is read once more. A failure is thrown for the pill to say.
    public func loadEarlier(_ thread: String) async throws(DaemonRequestError) {
        if try await earlierTaken(thread) { return }
        _ = try await earlierTaken(thread)
    }

    /// Whether nothing is left to read of `thread`'s earlier pages, or the one read was taken.
    private func earlierTaken(_ thread: String) async throws(DaemonRequestError) -> Bool {
        guard let chat: ChatProjection = await store.chat(thread), chat.hasEarlier, let oldest: RunRecord = chat.oldestHeldRun else { return true }
        // The page is read from what this connection holds; a reconnect meanwhile drops it (item 3968).
        let connection: Int = chat.marks.connection
        if chat.drawsTasks {
            let page: ThreadView = try await api.earlierView(thread, before: oldest.id, tail: Self.earlierPage)
            return await store.chatEarlierLoaded(thread, page: page, before: oldest.id, connection: connection)
        }
        let runs: [RunRecord] = try await api.earlierRuns(thread, before: oldest.createdAt, cursor: oldest.cursor, limit: Self.earlierPage)
        return await store.chatEarlierLoaded(
            thread, runs: runs, left: runs.count == Self.earlierPage, before: oldest.id, connection: connection)
    }

    // MARK: Doings (through the outbox)

    /// Sends the owner's words to a chat as the D10 default: queued behind the run at work, or started when none works.
    public func send(_ text: String, thread: String, photos: [Data], picks: MessagePicks) async throws -> String {
        let key: String = newMessageKey()
        try await outbox.enqueue(.message(thread: thread, text: text, images: [], uploaded: [], picks: picks), id: key, images: photos)
        return key
    }

    /// Sends the owner's words into the run at work (steer).
    public func steer(_ text: String, run: String, thread: String, photos: [Data]) async throws -> String {
        let key: String = newMessageKey()
        try await outbox.enqueue(.steer(run: run, thread: thread, text: text, images: [], uploaded: []), id: key, images: photos)
        return key
    }

    /// A new chat with Dot (`agent` `nil`) or with one of the owner's agents.
    public func startChat(_ text: String, photos: [Data], start: ChatStart, agent: String?) async throws -> String {
        let key: String = newMessageKey()
        try await outbox.enqueue(.newChat(text: text, images: [], uploaded: [], start: start, agent: agent), id: key, images: photos)
        return key
    }

    public func send(_ text: String, thread: String, attachments: [OutgoingAttachment], picks: MessagePicks) async throws -> String {
        let key: String = newMessageKey()
        try await outbox.enqueue(.message(thread: thread, text: text, images: [], uploaded: [], picks: picks), id: key, attachments: attachments)
        return key
    }

    /// Sends the owner's words into the run at work (steer).
    public func steer(_ text: String, run: String, thread: String, attachments: [OutgoingAttachment]) async throws -> String {
        let key: String = newMessageKey()
        try await outbox.enqueue(.steer(run: run, thread: thread, text: text, images: [], uploaded: []), id: key, attachments: attachments)
        return key
    }

    /// Sends what the owner said aloud in a call (item 3952), into the run at work (`run`) or as the chat's next message.
    public func say(_ text: String, into run: String?, thread: String, attachments: [OutgoingAttachment]) async throws -> String {
        let key: String = newMessageKey()
        let action: OutboxItem.Action =
            if let run {
                .steer(run: run, thread: thread, text: text, images: [], uploaded: [])
            } else {
                .message(thread: thread, text: text, images: [], uploaded: [], picks: .none)
            }
        try await outbox.enqueueSpoken(action, id: key, attachments: attachments)
        return key
    }

    /// A new chat with Dot (`agent` `nil`) or with one of the owner's agents.
    public func startChat(_ text: String, attachments: [OutgoingAttachment], start: ChatStart, agent: String?) async throws -> String {
        let key: String = newMessageKey()
        try await outbox.enqueue(.newChat(text: text, images: [], uploaded: [], start: start, agent: agent), id: key, attachments: attachments)
        return key
    }

    /// A doing that says the same twice (stop, queue change, rename, delete, an answer).
    public func perform(_ action: OutboxItem.Action) async throws {
        try await perform(action, attachments: [])
    }

    /// A doing with files of its own, the answer to a question (item 4423).
    public func perform(_ action: OutboxItem.Action, attachments: [OutgoingAttachment]) async throws {
        try await outbox.enqueue(action, id: newMessageKey(), attachments: attachments)
    }

    /// Gives a secret a card asks for: sent at once over the key, never written to the outbox's file (a secret is kept
    /// nowhere on the phone). A failure is thrown for the card to show.
    public func giveSecret(approval: String, value: String, keep: Bool) async throws(DaemonRequestError) -> SecretGiven {
        try await api.giveSecret(approval: approval, value: value, keep: keep)
    }

    /// Gives every field of a card of several secrets (item 2040), as `giveSecret`: at once, never to the outbox's file.
    public func giveSecrets(approval: String, answers: [(name: String, value: String)], keep: Bool) async throws(DaemonRequestError) -> SecretGiven {
        try await api.giveSecrets(approval: approval, answers: answers, keep: keep)
    }
}
