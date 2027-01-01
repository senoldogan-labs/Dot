import Foundation
import Synchronization

/// How the link to the daemon stands, told apart from how current the data is (plan §9, R-f §3): a healthy stream
/// never says "Reconnecting", and data that is not live says so on its own line.
public enum Transport: Sendable, Equatable {
    case connecting
    case up
    case reconnecting(attempt: Int)
    /// The device has no link.
    case offline
    /// The daemon refused the phone's key (401/403): pair again.
    case keyRefused
    /// The daemon answers the sync calls 404: it is from before item 1686 ("Update Dot on your Mac").
    case daemonTooOld
    /// What answers at the saved address did not prove it holds this phone's key, so the key was not sent (item 2957).
    /// It cannot tell an address that moved from a Mac that removed this phone: the app asks the address again by itself
    /// and offers pairing again beside it.
    case notYourDot
}

/// The chats a delete in the outbox is on its way for (pure): one waiting or being sent, not one the daemon refused.
public func deletesUnderWay(_ outbox: [OutboxItem]) -> Set<String> {
    var threads: Set<String> = []
    for item in outbox where item.phase != .failed {
        switch item.action {
        case .delete(let thread): threads.insert(thread)
        case .deleteChats(let many): threads.formUnion(many)
        default: break
        }
    }
    return threads
}

/// Everything the screens draw, at one moment.
public struct EngineSnapshot: Sendable, Equatable {
    public var list: ListProjection
    public var chats: [String: ChatProjection]
    public var outbox: [OutboxItem]
    /// Messages the daemon took that the stream has not shown yet, by client key.
    public var accepted: [String: AcceptedMessage]
    public var transport: Transport
    /// The most recent confirmed contact with the Mac, in Unix seconds.
    public var lastContact: Double?
    public var online: Bool
    /// When the shown copy of a chat (or `list`) was saved, while it is the cache's.
    public var savedAt: [String: Double]
    /// When a chat's copy was saved while a run of it worked.
    public var workingAt: [String: Double]
    /// The chats this phone started, by the outbox key of their first message: the thread the daemon named for each
    /// (item 1849), kept for the session.
    public var startedChats: [String: String]
    /// The chats whose delete the daemon refused (a run or a helper of theirs at work, 409), with its words: the list
    /// says so, as the outbox drops a refused doing (item 1800).
    public var refusedDeletes: [String: String]
    /// What the owner did in a chat and the Mac did not take, until that chat has said so (item 3639).
    public var refusedDoings: [RefusedDoing]
    /// The Mac's Dot was reset and the owner was not told yet (the old chats left this phone).
    public var reset: DaemonReset?
    /// How many lifecycle events (a run queued, started or ended, an ask, a draft, a queue changed...) the list's stream
    /// told in this session: a screen that shows them reads again when it moves, instead of on a timer.
    public var heard: Int
    /// The chats of the deletes the store saw in the outbox whose outcome it has not handled yet: the outbox drops a
    /// doing on its own stream, so between the two they would show again (the review of item 1964).
    public var deletesAwaiting: Set<String>

    public static let empty: EngineSnapshot = EngineSnapshot(
        list: ListProjection(), chats: [:], outbox: [], accepted: [:], transport: .connecting, lastContact: nil, online: true, savedAt: [:],
        workingAt: [:], startedChats: [:], refusedDeletes: [:], refusedDoings: [], reset: nil, heard: 0, deletesAwaiting: [])

    /// The list as the screens draw it: the chats a delete of this phone is on its way for are hidden at once (item 1964),
    /// until the Mac's answer is handled, and come back if it refuses.
    public var shownList: ListProjection { list.hiding(deletesUnderWay(outbox).union(deletesAwaiting)) }

    /// The chats gone or going: those the list was told were deleted (here, on the Mac or on another phone) and those a
    /// delete of this phone is on its way for. A screen that holds a chat read elsewhere (a bot's home chat, read with the
    /// agents) drops it by this (item 1965).
    public var goneChats: Set<String> { Set(list.deleted.keys).union(deletesUnderWay(outbox)).union(deletesAwaiting) }

    /// The outbox's and the accepted messages of a chat, oldest first, with where each stands: the overlay of the
    /// transcript (R-b §8 #9).
    public func pending(in thread: String) -> [PendingMessage] {
        let chat: ChatProjection = chats[thread] ?? ChatProjection(threadId: thread)
        let waiting: [PendingMessage] = outbox.filter { $0.thread == thread && $0.isMessage }.map { item in
            PendingMessage(key: item.id, text: item.text ?? "", kind: item.kind ?? .queue, at: item.createdAt, delivery: delivery(of: item, online: online))
        }
        let taken: [PendingMessage] = accepted.values.filter { $0.thread == thread }.compactMap { message in
            guard let where_: Delivery = delivery(of: message, in: chat) else { return nil }
            return PendingMessage(key: message.key, text: message.text, kind: message.kind, at: message.at, delivery: where_)
        }
        return (waiting + taken + waitingForTasks(of: chat)).sorted { $0.at < $1.at }
    }

    /// The owner's words that wait in the queue of a task of `chat` and were sent from another screen (item 4045): the
    /// chat draws them, as no other place of it says that they wait.
    private func waitingForTasks(of chat: ChatProjection) -> [PendingMessage] {
        guard chat.drawsTasks else { return [] }
        let sentHere: Set<String> = Set(accepted.values.compactMap(\.queuedId))
        return (chat.view?.laneQueue ?? []).filter { !sentHere.contains($0.id) }.map { message in
            PendingMessage(
                key: message.id, text: message.text, kind: .queue, at: message.createdAt,
                delivery: queuedPlace(of: message.id, in: chat) ?? .delivered)
        }
    }

    /// New chats not yet in the list (the overlay of the list).
    public var pendingChats: [PendingMessage] {
        outbox.filter { if case .newChat = $0.action { return true } else { return false } }.map { item in
            PendingMessage(key: item.id, text: item.text ?? "", kind: .run, at: item.createdAt, delivery: delivery(of: item, online: online))
        }
    }
}

/// One owner's message as the overlay draws it.
public struct PendingMessage: Sendable, Equatable, Identifiable {
    public let key: String
    public let text: String
    public let kind: SendingKind
    public let at: Double
    public let delivery: Delivery

    public var id: String { key }
}

/// What the phone holds as a launch begins (items 4483 and 4485).
public struct Beginning: Sendable, Equatable {
    public let picture: EngineSnapshot
    /// None without a chats list they go with.
    public let bots: KeptBots
}

/// The store of one daemon (plan §5): the list's and the open chats' projections, the outbox's items and what the
/// daemon took, the link's health. It applies the reducers and returns their effects to the supervisor, which owns
/// the network; every change is published as one snapshot.
public actor SyncStore {
    private var state: EngineSnapshot
    private let cache: SyncCache
    private let clock: any EngineClock
    private var version: String?
    private var identity: DaemonIdentity?
    private var watchers: [UUID: AsyncStream<EngineSnapshot>.Continuation] = [:]
    private var runsAtSend: [String: Set<String>] = [:]
    /// The accepted queued messages a removal of this phone is on its way for, by key: their overlay goes as soon as the
    /// removal is in the outbox (the Mac's emptied queue can be read before the removal's outcome), and comes back if the
    /// Mac refuses it.
    private var removingQueued: [String: AcceptedMessage] = [:]
    private var eventsAtSend: [String: Int] = [:]
    /// How many stream connections this store has issued, the list's and the chats' together: a number is never issued
    /// again in the store's life, so a read asked on one cannot land on a later connection of the same list or chat —
    /// not after a daemon change replaced its picture with a fresh one, nor after a chat closed and reopened from the
    /// cache, nor after `clear` (item 3968). It is not reset with the state it numbers.
    private var connectionsIssued: Int = 0
    /// The copy of each chat last kept on disk, and the daemon version it was kept under (item 4305): a chat
    /// whose copy has not changed since is not written again, so leaving a chat and the app going to the
    /// background behind it write once between them, and a chat opened and left as it was writes nothing.
    /// Held here, where every save is asked for, and forgotten wherever the copy on disk is.
    private var keptChats: [String: (chat: ChatProjection, version: String, at: Double)] = [:]
    /// How long a kept copy may stand unwritten though nothing changed: a quarter of the age at which a copy is no longer
    /// shown, so that a chat the owner opens now and then keeps one.
    private static let keptFor: Double = CacheRules.maxAge / 4
    private nonisolated let beginning: Mutex<Beginning?>
    /// The bots and the groups as last read, saved with the list.
    private var bots: KeptBots = .none

    public init(cache: SyncCache, clock: any EngineClock) { self.init(cache: cache, clock: clock, opening: nil) }

    /// `opening` is the chat a launch opens at: its copy is read with the list, so that the screen is drawn once, with its
    /// rows. It counts as open from here on; where it is not shown after all, `chatClosed` lets it go.
    public init(cache: SyncCache, clock: any EngineClock, opening: String?) {
        self.cache = cache
        self.clock = clock
        var first: EngineSnapshot = .empty
        if let list: CacheEnvelope<ListProjection> = cache.loadList(now: clock.now()) {
            first.list = ListReducer.restored(list.content)
            first.savedAt["list"] = list.savedAt
        }
        first.lastContact = cache.loadLastContact()
        first.reset = cache.loadReset()
        if let opening, let copy: CacheEnvelope<ChatProjection> = cache.loadChat(opening, now: clock.now()) {
            first.chats[opening] = ChatReducer.restored(copy.content)
            first.savedAt[opening] = copy.savedAt
            first.workingAt[opening] = copy.workingAt
            keptChats[opening] = (copy.content, copy.daemonVersion, copy.savedAt)
        }
        self.state = first
        if first.list.revision != nil, let copy: CacheEnvelope<KeptBots> = cache.loadBots(now: clock.now()) { bots = copy.content }
        self.beginning = Mutex(Beginning(picture: first, bots: bots))
    }

    /// What the phone held as the store began, given once and at once: the first of `updates()` comes only after turns of its
    /// reader, and a launch's first screen is made before it has them (item 4483).
    public nonisolated func takeBeginning() -> Beginning? {
        beginning.withLock { held in
            defer { held = nil }
            return held
        }
    }

    /// The Mac told of its bots or its groups: their faces are kept for the next launch.
    public func keep(agents: [AgentSummary]) { bots = KeptBots(agents: agents, teams: bots.teams) }
    public func keep(teams: [TeamSummary]) { bots = KeptBots(agents: bots.agents, teams: teams) }

    private func saveHome(_ list: ListProjection, version: String) {
        cache.saveList(list, version: version, now: clock.now())
        cache.saveBots(bots, version: version, now: clock.now())
    }

    public var snapshot: EngineSnapshot { state }

    /// Every change, the present picture first.
    public func updates() -> AsyncStream<EngineSnapshot> {
        let (stream, continuation): (AsyncStream<EngineSnapshot>, AsyncStream<EngineSnapshot>.Continuation) = AsyncStream.makeStream(
            of: EngineSnapshot.self, bufferingPolicy: .bufferingNewest(1))
        let id: UUID = UUID()
        watchers[id] = continuation
        continuation.yield(state)
        continuation.onTermination = { [weak self] _ in Task { await self?.forget(id) } }
        return stream
    }

    private func forget(_ id: UUID) { watchers[id] = nil }

    private func publish() {
        for watcher in watchers.values { watcher.yield(state) }
    }

    // MARK: The daemon

    /// How the daemon heard now stands to the one the copies came from (`DaemonRules.change`).
    public func change(to next: DaemonIdentity) -> DaemonChange {
        DaemonRules.change(from: knownDaemon(), to: next)
    }

    /// The daemon heard at each connection: another version or another database drops the copies and their cursors (a
    /// reset daemon's revisions start again below the copies', so a copy kept would never go live); another database
    /// also drops what this phone knew it sent there.
    public func daemon(_ next: DaemonIdentity) {
        let change: DaemonChange = DaemonRules.change(from: knownDaemon(), to: next)
        if identity != next {
            if cache.loadDaemon() != next { cache.saveDaemon(next) }
            identity = next
            version = next.version
        }
        guard change != .same else { return }
        cache.dropPictures()
        keptChats = [:]
        state.savedAt = [:]
        state.workingAt = [:]
        for id in state.chats.keys { state.chats[id] = ChatProjection(threadId: id) }
        state.list = ListProjection()
        if change == .reset {
            bots = .none
            state.accepted = [:]
            state.startedChats = [:]
            runsAtSend = [:]
            eventsAtSend = [:]
        }
        publish()
    }

    private func knownDaemon() -> DaemonIdentity? {
        identity ?? cache.loadDaemon() ?? cache.loadList(now: clock.now()).map { DaemonIdentity(version: $0.daemonVersion, store: nil) }
    }

    /// The Mac's Dot was reset: the owner is told once, with the messages the reset left unsent (added to those of an
    /// earlier reset not yet told, each once).
    public func told(resetWith unsent: [UnsentWords]) {
        let next: DaemonReset = DaemonReset(at: clock.now(), unsent: DaemonRules.merged(state.reset?.unsent ?? [], unsent), taken: false)
        cache.saveReset(next)
        state.reset = next
        publish()
    }

    /// The app put the reset's words (and the old chats' drafts) in the new chat's draft: they are not handed again.
    public func resetTaken() {
        guard let reset: DaemonReset = state.reset, !reset.taken else { return }
        let next: DaemonReset = DaemonReset(at: reset.at, unsent: reset.unsent.map { UnsentWords(key: $0.key, text: "", photos: $0.photos) }, taken: true)
        cache.saveReset(next)
        state.reset = next
        publish()
    }

    /// The owner read the reset's notice.
    public func resetSeen() {
        guard state.reset != nil else { return }
        cache.saveReset(nil)
        state.reset = nil
        publish()
    }

    func reached(at: Double) {
        if let previous = state.lastContact, previous >= at { return }
        state.lastContact = at
        cache.saveLastContact(at)
        publish()
    }

    public func set(transport: Transport) {
        guard state.transport != transport else { return }
        state.transport = transport
        publish()
    }

    public func set(online: Bool) {
        guard state.online != online else { return }
        state.online = online
        publish()
    }

    // MARK: The list

    /// The number of the connection now opening: the next one, never one issued before (`connectionsIssued`).
    private func issueConnection() -> Int {
        connectionsIssued += 1
        return connectionsIssued
    }

    public func listOpening() -> (Int, [ListEffect]) {
        let (next, effects): (ListProjection, [ListEffect]) = ListReducer.opening(state.list, connection: issueConnection())
        state.list = next
        publish()
        return (next.marks.connection, effects)
    }

    public func listOpened(_ connection: Int) {
        state.list = ListReducer.opened(state.list, connection: connection)
        publish()
    }

    public func listBroke(_ connection: Int) {
        state.list = ListReducer.broke(state.list, connection: connection)
        publish()
    }

    public func listFrame(_ frame: StreamFrame, connection: Int) -> [ListEffect] {
        let (next, effects): (ListProjection, [ListEffect]) = ListReducer.frame(state.list, frame, connection: connection)
        let told: Bool = connection == state.list.marks.connection && ListReducer.isLifecycle(frame)
        if told { state.heard += 1 }
        if next != state.list || told {
            state.list = next
            publish()
        }
        if case .threadChanged(let change) = frame, change.deleted {
            cache.removeChat(change.threadId)
            keptChats[change.threadId] = nil
        }
        return effects
    }

    /// A list read goes out: the connection it belongs to.
    public func listAsked() -> Int {
        state.list = ListReducer.asked(state.list)
        return state.list.marks.connection
    }

    /// The list read asked on `connection` came back; `nil` when that connection is no longer the list's, and the
    /// answer is dropped whole — no rows, no cache write under the daemon heard since (item 3968).
    public func listLoaded(_ view: ThreadsView, connection: Int) -> [ListEffect]? {
        guard connection == state.list.marks.connection else { return nil }
        let (next, effects): (ListProjection, [ListEffect]) = ListReducer.loaded(state.list, view: view, connection: connection)
        state.list = next
        state.savedAt["list"] = nil
        if let version { saveHome(next, version: version) }
        publish()
        return effects
    }

    /// The list read asked on `connection` failed; whether that connection is still the list's, so a stale failure
    /// halts and retries nothing of the connection that replaced it (item 3968).
    public func listFailed(_ connection: Int) -> Bool {
        guard connection == state.list.marks.connection else { return false }
        state.list = ListReducer.failed(state.list, connection: connection)
        publish()
        return true
    }

    public var listIsLive: Bool { state.list.freshness == .live }

    /// Whether the outbox may send a doing now: once the daemon was heard in this session, and a new chat only on a live
    /// list (`Outbox.maySend`).
    public func maySend(_ action: OutboxItem.Action) -> Bool {
        guard identity != nil else { return false }
        if case .newChat = action { return listIsLive }
        return true
    }

    // MARK: Chats

    /// Opens a chat's picture: the cache's copy when it may be shown, else an empty one.
    public func chatOpened(_ thread: String) {
        guard state.chats[thread] == nil else { return }
        if let copy: CacheEnvelope<ChatProjection> = cache.loadChat(thread, now: clock.now()),
            version == nil || copy.daemonVersion == version
        {
            state.chats[thread] = ChatReducer.restored(copy.content)
            keptChats[thread] = (copy.content, copy.daemonVersion, copy.savedAt)
            state.savedAt[thread] = copy.savedAt
            state.workingAt[thread] = copy.workingAt
        } else {
            // A copy too old to show was deleted as it was read: the next save writes one again.
            keptChats[thread] = nil
            state.chats[thread] = ChatProjection(threadId: thread)
        }
        publish()
    }

    /// A chat left: its picture is saved and let go.
    public func chatClosed(_ thread: String) {
        guard let chat: ChatProjection = state.chats.removeValue(forKey: thread) else { return }
        keep(chat)
        state.savedAt[thread] = nil
        state.workingAt[thread] = nil
        publish()
    }

    public func chat(_ thread: String) -> ChatProjection? { state.chats[thread] }

    public func chatOpening(_ thread: String) -> (Int, String, [SyncEffect]) {
        guard let chat: ChatProjection = state.chats[thread] else { return (0, "", []) }
        let (next, effects): (ChatProjection, [SyncEffect]) = ChatReducer.opening(chat, connection: issueConnection())
        state.chats[thread] = next
        publish()
        return (next.marks.connection, next.cursorQuery, effects)
    }

    public func chatOpened(_ thread: String, connection: Int) {
        update(thread) { ChatReducer.opened($0, connection: connection) }
    }

    public func chatBroke(_ thread: String, connection: Int) {
        update(thread) { ChatReducer.broke($0, connection: connection) }
        persist(thread)
    }

    public func chatFrame(_ thread: String, _ frame: StreamFrame, connection: Int) -> [SyncEffect] {
        guard let chat: ChatProjection = state.chats[thread] else { return [] }
        let (next, effects): (ChatProjection, [SyncEffect]) = ChatReducer.frame(chat, frame, connection: connection)
        if next != chat {
            state.chats[thread] = next
            pruneAccepted()
            if ChatReducer.draws(frame, on: chat) { publish() }
        }
        if next.freshness == .deleted {
            cache.removeChat(thread)
            keptChats[thread] = nil
        }
        return effects
    }

    /// A view read goes out: the connection it belongs to; `nil` when the chat is no longer open.
    public func chatViewAsked(_ thread: String) -> Int? {
        guard let chat: ChatProjection = state.chats[thread] else { return nil }
        state.chats[thread] = ChatReducer.viewAsked(chat, connection: chat.marks.connection)
        return chat.marks.connection
    }

    /// The view read asked on `connection` came back; `nil` when the chat is no longer open or that connection is no
    /// longer its, and the answer is dropped whole — nothing persisted, no accepted message pruned (item 3968).
    public func chatViewLoaded(_ thread: String, view: ThreadView, connection: Int) -> [SyncEffect]? {
        guard let chat: ChatProjection = state.chats[thread], connection == chat.marks.connection else { return nil }
        let (next, effects): (ChatProjection, [SyncEffect]) = ChatReducer.viewLoaded(chat, view: view, connection: connection)
        state.chats[thread] = next
        state.savedAt[thread] = nil
        state.workingAt[thread] = nil
        pruneAccepted()
        persist(thread)
        publish()
        return effects
    }

    /// A page of runs before the oldest held, `before`, came for the open chat `thread` (`ChatReducer.earlierLoaded`);
    /// not saved, as the pages are never cached. `false` when what is held changed meanwhile and the page is dropped.
    public func chatEarlierLoaded(_ thread: String, runs: [RunRecord], left: Bool, before: String, connection: Int) -> Bool {
        guard let chat: ChatProjection = state.chats[thread], ChatReducer.takesEarlier(chat, before: before, connection: connection) else { return false }
        update(thread) { ChatReducer.earlierLoaded($0, runs: runs, left: left, before: before, connection: connection) }
        return true
    }

    /// The same page with the tasks of its time (item 4045).
    public func chatEarlierLoaded(_ thread: String, page: ThreadView, before: String, connection: Int) -> Bool {
        guard let chat: ChatProjection = state.chats[thread], ChatReducer.takesEarlier(chat, before: before, connection: connection) else { return false }
        update(thread) { ChatReducer.earlierLoaded($0, page: page, before: before, connection: connection) }
        return true
    }

    /// The view read asked on `connection` failed; `nil` when the chat is no longer open or that connection is no
    /// longer its, so a stale failure — its 404 included — closes and retries nothing (item 3968).
    public func chatViewFailed(_ thread: String, missing: Bool, connection: Int) -> [SyncEffect]? {
        guard let chat: ChatProjection = state.chats[thread], connection == chat.marks.connection else { return nil }
        let (next, effects): (ChatProjection, [SyncEffect]) = ChatReducer.viewFailed(chat, missing: missing, connection: connection)
        state.chats[thread] = next
        if missing {
            cache.removeChat(thread)
            keptChats[thread] = nil
        }
        publish()
        return effects
    }

    public var openChats: [String] { Array(state.chats.keys) }

    private func update(_ thread: String, _ change: (ChatProjection) -> ChatProjection) {
        guard let chat: ChatProjection = state.chats[thread] else { return }
        let next: ChatProjection = change(chat)
        guard next != chat else { return }
        state.chats[thread] = next
        publish()
    }

    /// Saves a chat's picture (a view came, the stream broke, the app went to the background).
    public func persist(_ thread: String) {
        guard let chat: ChatProjection = state.chats[thread] else { return }
        keep(chat)
    }

    /// Keeps a chat's copy, unless the copy already kept holds the same of it under the same daemon version
    /// (item 4305): the whole picture is compared (`ChatProjection.sameCachedCopy`), a few times an opening
    /// and never a frame, and what is held of the kept copy shares its storage until the chat changes. A save
    /// that did not reach the disk is not counted as kept, so the next one tries again.
    private func keep(_ chat: ChatProjection) {
        guard let version else { return }
        let now: Double = clock.now()
        if let kept = keptChats[chat.threadId], kept.version == version, now - kept.at < Self.keptFor, chat.sameCachedCopy(as: kept.chat)
        {
            return
        }
        if cache.saveChat(chat, version: version, now: now) {
            keptChats[chat.threadId] = (chat, version, now)
        }
    }

    public func persistAll() {
        for thread in state.chats.keys { persist(thread) }
        if let version { saveHome(state.list, version: version) }
    }

    // MARK: The outbox

    public func outbox(_ items: [OutboxItem]) {
        guard items != state.outbox else { return }
        // The chat's runs when a message is first seen in the outbox: a run with its words not among them is the one it
        // started (no clock of the phone is compared with the Mac's).
        for item in items where item.isMessage && runsAtSend[item.id] == nil {
            let chat: ChatProjection? = item.thread.flatMap { state.chats[$0] }
            runsAtSend[item.id] = (chat?.knownRunIds ?? []).union((chat?.taskRuns ?? []).map(\.id))
            eventsAtSend[item.id] = item.thread.flatMap { state.chats[$0]?.newestEventId } ?? 0
        }
        state.outbox = items
        state.deletesAwaiting.formUnion(deletesUnderWay(items))
        let removing: Set<String> = Set(items.compactMap { if case .removeQueued(_, let id) = $0.action { id } else { nil } })
        for (key, message) in state.accepted where message.queuedId.map(removing.contains) == true {
            removingQueued[key] = message
            state.accepted[key] = nil
        }
        publish()
    }

    public func outcome(_ outcome: OutboxOutcome) {
        if case .refused(let item, let failure) = outcome, let refused: RefusedDoing = RefusedDoing(item, failure: failure) {
            state.refusedDoings.append(refused)
            publish()
        }
        if case .refused(let item, _) = outcome, case .removeQueued(_, let queued) = item.action {
            // The Mac kept the message in its queue: its overlay comes back.
            for (key, message) in removingQueued where message.queuedId == queued {
                state.accepted[key] = message
                removingQueued[key] = nil
            }
            publish()
        }
        if case .refused(let item, let failure) = outcome, case .delete(let thread) = item.action {
            state.deletesAwaiting.remove(thread)
            state.refusedDeletes[thread] = if case .refused(_, let detail) = failure { detail } else { "" }
            publish()
            return
        }
        if case .refused(let item, let failure) = outcome, case .deleteChats(let threads) = item.action {
            // Nothing went (the daemon deletes all or none): every chat shows again, each with the daemon's words.
            state.deletesAwaiting.subtract(threads)
            for thread in threads { state.refusedDeletes[thread] = if case .refused(_, let detail) = failure { detail } else { "" } }
            publish()
            return
        }
        if case .done(let item) = outcome, case .removeQueued(_, let queued) = item.action {
            // Taken out of the queue here: it starts nothing and is steered nowhere, so its overlay goes now.
            let before: Int = state.accepted.count
            state.accepted = state.accepted.filter { $0.value.queuedId != queued }
            removingQueued = removingQueued.filter { $0.value.queuedId != queued }
            if state.accepted.count != before { publish() }
            return
        }
        if case .done(let item) = outcome {
            let went: [String] =
                switch item.action {
                case .delete(let thread): [thread]
                case .deleteChats(let threads): threads
                default: []
                }
            if !went.isEmpty {
                // The Mac deleted them: they stay out of the list from now, not only once its notice comes on the stream
                // (the review of item 1964: between the answer and the notice they came back).
                state.list = ListReducer.deletedHere(state.list, threads: went)
                state.deletesAwaiting.subtract(went)
                publish()
                return
            }
        }
        let key: String? =
            switch outcome {
            case .delivered(let item, _), .steered(let item), .started(let item, _): item.id
            case .done(let item) where item.isMessage: item.id
            default: nil
            }
        let before: Set<String> = key.flatMap { runsAtSend.removeValue(forKey: $0) } ?? []
        let newestEventBefore: Int = key.flatMap { eventsAtSend.removeValue(forKey: $0) } ?? 0
        var changed: Bool = false
        if case .started(let item, let run) = outcome {
            state.startedChats[item.id] = run.threadId
            changed = true
        }
        let drawsTasks: Bool = if case .delivered(let item, _) = outcome { item.thread.flatMap { state.chats[$0]?.drawsTasks } ?? false } else { false }
        if let message: AcceptedMessage = accepted(
            from: outcome, at: clock.now(), runsBefore: before, newestEventBefore: newestEventBefore, drawsTasks: drawsTasks)
        {
            state.accepted[message.key] = message
            pruneAccepted()
            changed = true
        }
        if changed { publish() }
    }

    /// The list told the owner of the refused deletes: they are let go.
    public func forgetRefusedDeletes() {
        guard !state.refusedDeletes.isEmpty else { return }
        state.refusedDeletes = [:]
        publish()
    }

    /// A chat told the owner of these refused doings: they are let go.
    public func forgetRefusedDoings(_ told: Set<String>) {
        guard state.refusedDoings.contains(where: { told.contains($0.id) }) else { return }
        state.refusedDoings.removeAll { told.contains($0.id) }
        publish()
    }

    /// Drops the overlay of a message the chat now shows in its own place.
    private func pruneAccepted() {
        for (key, message) in state.accepted {
            guard let thread: String = message.thread, let chat: ChatProjection = state.chats[thread] else {
                // A new chat: dropped once the list has its row, unless this phone started it (item 1849): the chat opens
                // at once and draws the owner's words from this overlay until its own picture shows them, below.
                if message.kind == .run, state.startedChats[key] == nil, let thread: String = message.thread,
                    state.list.rows.contains(where: { $0.summary.id == thread }), state.chats[thread] == nil
                {
                    state.accepted[key] = nil
                }
                continue
            }
            let current: AcceptedMessage = following(message, in: chat)
            state.accepted[key] = delivery(of: current, in: chat) == nil ? nil : current
        }
    }

    /// Forgets everything (the phone's key was forgotten).
    public func clear() {
        cache.clear()
        keptChats = [:]
        bots = .none
        state = .empty
        version = nil
        identity = nil
        publish()
    }
}
