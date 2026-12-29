import Foundation
import os

/// The owner's doings that the daemon has not yet heard, sent when the link allows, with messages kept in order, each
/// exactly once.
///
/// - Two lanes send (item 3889): a Stop and an answer to a card have one of their own and leave at once, however long a
///   message or its files take; everything else goes in the order it was made. Nothing made after a Stop or an answer
///   goes before it, so a Stop never stops what the owner said after pressing it. A message of the same chat that was
///   made before a Stop and has not left the phone does not run after it: it stays with the owner, not sent.
/// - It lives on disk (`outbox.json` under the engine's `v2/` folder, written atomically at every change, the photos of a
///   message beside it), so a message typed in a lift and an app killed before the link came back lose nothing. A file
///   that cannot be opened (before the phone's first unlock) is never written over: it is read again at the next start
///   or write, its doings first (item 2371).
/// - A message goes with the key it was made with, under the kind of its first attempt (plan §11), so a send whose
///   answer was lost is still the daemon's one message (`send_once` keeps a key a day; older ones wait for the owner).
/// - 409 "being sent already" starts a bounded wait for a read-only receipt, which other messages wait behind. Any
///   other 409 (`RunConflict`) is a refusal, told apart by the body.
/// - Photos are uploaded once: each id the daemon gives is written into the item before the next step.
/// - The other doings say the same twice (no key): a stop, a removal, an order, an answer; "already decided" is an
///   outcome, not a failure.
/// - A refused message stays as "not sent" with the reason, for the app to put its words back in the composer.
public actor Outbox {
    private let directory: URL
    private let file: URL
    private let imageFolder: URL
    private let api: DaemonAPI
    private let link: LinkWatcher
    private let clock: any EngineClock
    private let policy: RetryPolicy
    private let jitter: @Sendable () -> Double
    /// Whether a doing may be sent now: nothing before the daemon was heard in the session (a doing for a reset daemon's
    /// old chats must never reach the new one, whichever path started the sending), and a new chat only while the list
    /// is live (R-b §8 #8), so it never lands on a stale list. A doing held is looked at again after 5 s or a nudge.
    private let maySend: @Sendable (OutboxItem.Action) async -> Bool
    private let waker: Waker = Waker()
    private var items: [OutboxItem]
    /// Why the file could not be read when the outbox started, while it still cannot be (before the phone's first unlock
    /// its data protection keeps it closed to an app iOS launched in the background): nothing is written over it until
    /// it is read, so the doings it holds are never lost (item 2371).
    private var unread: String?
    public private(set) var readNotice: OutboxReadNotice?
    private var noticeWatchers: [UUID: AsyncStream<OutboxReadNotice?>.Continuation] = [:]
    private var activeUpload: (item: String, token: UUID, task: Task<Result<String, DaemonRequestError>, Never>)?
    private static let receiptWait: Double = 120
    private static let receiptPoll: Double = 5
    /// How long a doing held for the address's proof waits before it is tried again (item 2957), unless woken sooner.
    private static let heldWait: Double = 30
    private var receiptCheck: (id: String, at: Double)?
    private enum Lane: CaseIterable {
        /// Messages with their files, and the changes of a chat.
        case ordered
        /// Stops and answers to cards.
        case urgent
    }
    /// The sending under way, lane by lane.
    private var draining: [Lane: Task<Void, Never>] = [:]
    /// Not private: the tests read it, to see that a start refused during ``quiesce()`` left it set.
    private(set) var suspended: Bool = false
    /// How many ``quiesce()`` calls wait for the sending to stop. While any does, a request cancelled is not a failure of
    /// its doing, and ``start()`` starts nothing (not private: the tests look at it to stop inside the wait).
    private(set) var quieting: Int = 0
    /// The messages Edit has claimed (``claim(_:)``): the composer is taking them, so nothing else may send or take them.
    private var claimed: Set<String> = []
    private var changeWatchers: [UUID: AsyncStream<[OutboxItem]>.Continuation] = [:]
    private var outcomeWatchers: [UUID: AsyncStream<OutboxOutcome>.Continuation] = [:]
    /// How many doings that are no message were refused: nothing of them stays in ``items`` (``finish(within:)`` asks).
    private var refusedDoings: Int = 0
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "outbox")

    /// What the disk holds is read here; an item that was being sent when the app ended is waiting again.
    public init(
        directory: URL, api: DaemonAPI, link: LinkWatcher, clock: any EngineClock, policy: RetryPolicy,
        jitter: @escaping @Sendable () -> Double, maySend: @escaping @Sendable (OutboxItem.Action) async -> Bool
    ) {
        self.directory = directory
        self.file = directory.appending(path: "outbox.json")
        self.imageFolder = directory.appending(path: "outbox-images", directoryHint: .isDirectory)
        self.api = api
        self.link = link
        self.clock = clock
        self.policy = policy
        self.jitter = jitter
        self.maySend = maySend
        do {
            self.items = Self.waitingAgain(try Self.read(file))
            self.unread = nil
            self.readNotice = OutboxReadNotice.pending(in: directory, blocked: nil)
        } catch {
            self.readNotice = OutboxReadNotice.pending(in: directory, blocked: error)
            self.items = []
            self.unread = String(describing: error)
            Self.log.error("the outbox file could not be read; it is read again before any write error=\(String(describing: error), privacy: .public)")
        }
    }

    private static let log: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "outbox")

    /// The items as a new outbox takes them: one that was being sent when the app ended is waiting again.
    private static func waitingAgain(_ items: [OutboxItem]) -> [OutboxItem] {
        items.map { item in
            var again: OutboxItem = item
            if again.phase == .sending { again.phase = .waiting }
            return again
        }
    }

    /// What the disk holds, for the first frame: nothing when there is no file. A file whose words cannot be read is kept
    /// aside, not dropped; a file that cannot be read at all (data protection before the first unlock, an I/O error)
    /// throws, as it may hold doings that must not be written over (item 2371).
    public nonisolated static func read(_ file: URL) throws -> [OutboxItem] {
        let data: Data
        do {
            data = try Data(contentsOf: file)
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            return []
        }
        struct Header: Decodable { let schema: Int }
        let decoder = JSONDecoder()
        if let header = try? decoder.decode(Header.self, from: data), header.schema > OutboxFile.schema {
            // A newer version wrote it: its items may not decode as ours, and that version can still read them.
            throw OutboxReadNotice.Blocked(data, "Unsupported outbox schema: \(header.schema)")
        }
        if let header = try? decoder.decode(Header.self, from: data), header.schema < OutboxFile.schema {
            // An older version wrote it: no version of this app reads it again, so it is kept aside as an unreadable
            // file is, and the queue goes on empty.
            try OutboxReadNotice.archive(file, bytes: data)
            return []
        }
        let stored: OutboxFile
        do { stored = try decoder.decode(OutboxFile.self, from: data) }
        catch is DecodingError {
            try OutboxReadNotice.archive(file, bytes: data)
            return []
        }
        return stored.items
    }

    /// The pairing this outbox sends under (item 3739).
    var pairing: PairingMark { PairingMark(api: api) }

    // MARK: Watching

    public var current: [OutboxItem] { items }

    public func changes() -> AsyncStream<[OutboxItem]> {
        let (stream, continuation): (AsyncStream<[OutboxItem]>, AsyncStream<[OutboxItem]>.Continuation) = AsyncStream.makeStream(
            of: [OutboxItem].self, bufferingPolicy: .bufferingNewest(1))
        let id: UUID = UUID()
        changeWatchers[id] = continuation
        continuation.yield(items)
        continuation.onTermination = { [weak self] _ in Task { await self?.forgetChanges(id) } }
        return stream
    }

    public func readNotices() -> AsyncStream<OutboxReadNotice?> {
        let (stream, continuation) = AsyncStream<OutboxReadNotice?>.makeStream(bufferingPolicy: .bufferingNewest(1))
        let id = UUID()
        noticeWatchers[id] = continuation
        continuation.yield(readNotice)
        continuation.onTermination = { [weak self] _ in Task { await self?.forgetNoticeWatcher(id) } }
        return stream
    }

    private func forgetNoticeWatcher(_ id: UUID) { noticeWatchers[id] = nil }

    public func dismissReadNotice(_ notice: OutboxReadNotice) throws {
        guard notice == readNotice else { return }
        try notice.acknowledge(in: directory)
        setReadNotice(nil)
    }

    private func setReadNotice(_ notice: OutboxReadNotice?) {
        guard notice != readNotice else { return }
        readNotice = notice
        for watcher in noticeWatchers.values { watcher.yield(notice) }
    }

    public func outcomes() -> AsyncStream<OutboxOutcome> {
        let (stream, continuation): (AsyncStream<OutboxOutcome>, AsyncStream<OutboxOutcome>.Continuation) = AsyncStream.makeStream(
            of: OutboxOutcome.self, bufferingPolicy: .unbounded)
        let id: UUID = UUID()
        outcomeWatchers[id] = continuation
        continuation.onTermination = { [weak self] _ in Task { await self?.forgetOutcomes(id) } }
        return stream
    }

    private func forgetChanges(_ id: UUID) { changeWatchers[id] = nil }
    private func forgetOutcomes(_ id: UUID) { outcomeWatchers[id] = nil }

    // MARK: Making and unmaking

    /// Keeps a doing under `id` and starts sending it. `images` are the photos of a message: written beside the file
    /// first, so that the item never names a photo the disk does not hold.
    public func enqueue(_ action: OutboxItem.Action, id: String, images: [Data]) throws {
        try takeInDisk()
        var names: [String] = []
        if !images.isEmpty {
            try FileManager.default.createDirectory(at: imageFolder, withIntermediateDirectories: true)
            for (number, data) in images.enumerated() {
                let name: String = "\(id)-\(number).jpg"
                try data.write(to: imageFolder.appending(path: name), options: [.atomic])
                names.append(name)
            }
        }
        try enqueue(action, id: id, names: names, firstAttemptAt: nil, failure: nil, spoken: nil)
    }

    /// Stores typed attachments alongside legacy JPEGs without changing the outbox's message format.
    public func enqueue(_ action: OutboxItem.Action, id: String, attachments: [OutgoingAttachment]) throws {
        try enqueue(action, id: id, attachments: attachments, firstAttemptAt: nil, failure: nil, spoken: nil)
    }

    /// Keeps a message the owner said aloud in a call (item 3952), marked as one until the Mac has it.
    func enqueueSpoken(_ action: OutboxItem.Action, id: String, attachments: [OutgoingAttachment]) throws {
        try enqueue(action, id: id, attachments: attachments, firstAttemptAt: nil, failure: nil, spoken: true)
    }

    func enqueue(_ action: OutboxItem.Action, id: String, attachments: [OutgoingAttachment], firstAttemptAt: Double?, failure: OutboxItem.Failure?, spoken: Bool?) throws {
        try takeInDisk()
        var names: [String] = []
        do {
            if !attachments.isEmpty {
                try FileManager.default.createDirectory(at: imageFolder, withIntermediateDirectories: true)
            }
            for (number, attachment) in attachments.enumerated() {
                let name: String = "\(id)-\(number).attachment"
                var stored: OutgoingAttachment = attachment
                if case .file(let source) = attachment.content {
                    // A video is kept as a file of its own beside its record (a copy on the same volume is a clone, not
                    // a second set of bytes): the record names it, and holds none of it.
                    let kept: String = Self.mediaName(of: name)
                    try FileManager.default.copyItem(at: source, to: imageFolder.appending(path: kept))
                    stored = attachment.kept(as: kept)
                }
                let data: Data = try PropertyListEncoder().encode(stored)
                try data.write(to: imageFolder.appending(path: name), options: [.atomic])
                names.append(name)
            }
            try enqueue(action, id: id, names: names, firstAttemptAt: firstAttemptAt, failure: failure, spoken: spoken)
        } catch {
            for name in names { removeImage(named: name) }
            // The copy that was being made when the failure came has no record yet.
            for number in attachments.indices { try? FileManager.default.removeItem(at: imageFolder.appending(path: Self.mediaName(of: "\(id)-\(number).attachment"))) }
            throw error
        }
    }

    private func enqueue(_ action: OutboxItem.Action, id: String, names: [String], firstAttemptAt: Double?, failure: OutboxItem.Failure?, spoken: Bool?) throws {
        let kept: OutboxItem.Action =
            switch action {
            case .message(let thread, let text, _, _, let picks): names.isEmpty ? action : .message(thread: thread, text: text, images: names, uploaded: [], picks: picks)
            case .steer(let run, let thread, let text, _, _):
                names.isEmpty ? action : .steer(run: run, thread: thread, text: text, images: names, uploaded: [])
            case .newChat(let text, _, _, let start, let agent): names.isEmpty ? action : .newChat(text: text, images: names, uploaded: [], start: start, agent: agent)
            case .answer(let approval, let run, let thread, let note, _, _):
                .answer(approval: approval, run: run, thread: thread, note: note, images: names, uploaded: [])
            default: action
            }
        let now = clock.now()
        var item = OutboxItem(id: id, action: kept, createdAt: firstAttemptAt ?? now, spoken: spoken)
        if firstAttemptAt != nil {
            item.attempts = 1
            item.keyLeft = true
        }
        if let failure {
            item.phase = .failed
            item.failure = failure
        } else {
            item.holdIfExpired(at: now)
        }
        let next: [OutboxItem] = items + [item]
        try persist(next)
        items = next
        publishChanges()
        holdBehindStop(item)
        start()
    }

    /// The Mac holds what waits in a chat when it is stopped; a message still on the phone would arrive after the Stop
    /// and start work the owner just ended, and so would a word to the queue made before it (send now, go on). One whose
    /// key may be at the Mac already is the Mac's to hold, which the Stop names to it (`onTheWay`). So would an answer
    /// with files (item 4423), also one that waits to be sent again: its card, when still open, takes another.
    private func holdBehindStop(_ stop: OutboxItem) {
        switch stop.action {
        case .stop, .stopChat: break
        default: return
        }
        let unsent: [OutboxItem] = items.filter {
            $0.thread == stop.thread && ($0.isStillHere ? $0.phase != .failed : ($0.startsQueued || $0.isAnswer) && $0.phase == .waiting)
        }
        for item in unsent {
            if activeUpload?.item == item.id { activeUpload?.task.cancel() }
            refuse(item, failure: .heldByStop)
        }
    }

    /// The messages of the stopped chat that left before the Stop and have no answer yet: the Stop goes beside them and
    /// can overtake one (item 3918).
    private func onTheWay(before stop: OutboxItem) -> [String] {
        let left: [OutboxItem] = items.prefix { $0.id != stop.id }
            .filter { $0.thread == stop.thread && $0.isMessage && !$0.isStillHere && $0.phase != .failed }
        // As many as the Mac takes with one Stop.
        return left.suffix(100).map(\.id)
    }

    /// Protected storage may have become readable since launch; deduplicate against the durable item first.
    func alreadyAdopted(_ id: String) throws -> Bool {
        try takeInDisk()
        return items.contains { $0.id == id }
    }

    /// Takes an item back (Edit on a message that was not sent): the item and its photos, for the composer.
    public func discard(_ id: String) -> (item: OutboxItem, photos: [Data])? {
        guard let at: Int = items.firstIndex(where: { $0.id == id }) else { return nil }
        let removed: OutboxItem = items.remove(at: at)
        let photos: [Data] = removed.images.filter { !$0.hasSuffix(".attachment") }.compactMap { try? Data(contentsOf: imageFolder.appending(path: $0)) }
        removePhotos(of: removed)
        save()
        return (removed, photos)
    }

    /// What Edit takes back from a message that was not sent: its words and everything typed or attached to it, read
    /// without taking anything out of the outbox. The message, its record and its files stay where they are until the
    /// composer holds them and says so with ``release(_:)``, so a hand-off that fails midway loses nothing.
    ///
    /// A photo kept by a build before typed attachments comes back as a JPEG of its own, and a kept video or sound as a
    /// file in the outbox's folder: copy it before ``release(_:)``, which removes it. A file that cannot be read any more
    /// is never dropped in silence: it is logged and named in ``RecoveredMessage/skipped``, and the message is then not
    /// ``RecoveredMessage/isComplete``.
    public func recover(_ id: String) -> RecoveredMessage? {
        guard let item: OutboxItem = items.first(where: { $0.id == id }) else { return nil }
        var found: [OutgoingAttachment] = []
        var skipped: [String] = []
        for name in item.images {
            if let file: OutgoingAttachment = recovered(name, of: id) {
                found.append(file)
            } else {
                skipped.append(name)
            }
        }
        return RecoveredMessage(item: item, attachments: found, skipped: skipped)
    }

    /// One kept file as the composer takes it, or `nil` (logged) when it cannot be read.
    private func recovered(_ name: String, of id: String) -> OutgoingAttachment? {
        guard let data: Data = try? Data(contentsOf: imageFolder.appending(path: name)) else {
            logger.warning("a kept file could not be read for Edit id=\(id, privacy: .public) name=\(name, privacy: .public)")
            return nil
        }
        guard name.hasSuffix(Self.recordSuffix) else { return OutgoingAttachment(name: "Photo.jpg", mediaType: "image/jpeg", data: data) }
        guard let stored: OutgoingAttachment = try? PropertyListDecoder().decode(OutgoingAttachment.self, from: data) else {
            logger.warning("a kept record could not be read for Edit id=\(id, privacy: .public) name=\(name, privacy: .public)")
            return nil
        }
        guard case .kept(let kept) = stored.content else { return stored }
        let media: URL = imageFolder.appending(path: kept)
        guard FileManager.default.isReadableFile(atPath: media.path) else {
            logger.warning("a kept media file could not be read for Edit id=\(id, privacy: .public) name=\(kept, privacy: .public)")
            return nil
        }
        return OutgoingAttachment(name: stored.name, mediaType: stored.mediaType, file: media, byteCount: stored.byteCount)
    }

    /// Edit's one step to take a message that was not sent: reads it (``recover(_:)``) and reserves it in the same turn of
    /// the actor, so of two taps on Edit only the first gets it and the second gets `nil`. While it is claimed, Try again
    /// and Send as a new message do nothing on it: the composer is about to hold what this returned, and a copy in the
    /// composer beside the queued original would be sent twice.
    ///
    /// The message stays in the outbox, and on disk, whole. The caller then either puts all of it in the composer and
    /// ``release(_:)``s it, or gives it up with ``unclaim(_:)``. A message with a file that could not be read comes back
    /// with it in ``RecoveredMessage/skipped`` and is *not* claimed: put none of it in the composer, say so, and leave it
    /// where it is.
    public func claim(_ id: String) -> RecoveredMessage? {
        guard !claimed.contains(id), items.contains(where: { $0.id == id && $0.phase == .failed }),
            let back: RecoveredMessage = recover(id)
        else { return nil }
        if back.isComplete { claimed.insert(id) }
        return back
    }

    /// Gives a claimed message up: the composer could not take all of it, so it is the outbox's again, whole.
    public func unclaim(_ id: String) { claimed.remove(id) }

    /// Lets a message go once the composer holds what ``claim(_:)`` gave it: the item, its records and its files. Only a
    /// message that is still not sent goes; one the owner tried again meanwhile is on its way and stays.
    @discardableResult
    public func release(_ id: String) -> Bool {
        claimed.remove(id)
        guard let at: Int = items.firstIndex(where: { $0.id == id && $0.phase == .failed }) else { return false }
        let removed: OutboxItem = items.remove(at: at)
        removePhotos(of: removed)
        save()
        return true
    }

    /// The messages a reset would leave unsent (`DaemonRules.afterReset`), read without dropping them: they are kept
    /// for the owner before the outbox lets them go.
    public func unsentForReset() -> [UnsentWords] { DaemonRules.afterReset(items).unsent }

    /// The Mac's Dot was reset (`DaemonRules.afterReset`): drops every doing for a chat or a run of the old daemon, with
    /// its photos, and the files kept aside (item 3739). An answer to one already on its way finds nothing to finish.
    public func dropForReset() {
        OutboxReadNotice.erase(in: directory)
        if unread == nil { setReadNotice(nil) }
        let (kept, dropped, _): ([OutboxItem], [OutboxItem], [UnsentWords]) = DaemonRules.afterReset(items)
        guard !dropped.isEmpty || kept != items else { return }
        if let upload = activeUpload, dropped.contains(where: { $0.id == upload.item }) { upload.task.cancel() }
        for item in dropped { removePhotos(of: item) }
        items = kept
        save()
        logger.notice("outbox dropped for a reset count=\(dropped.count) kept=\(kept.count)")
    }

    /// Cancels the transfer while it is still uploading. The message and its files stay available for Try again.
    public func cancelUpload(_ id: String) {
        guard let upload = activeUpload, upload.item == id,
            let at = items.firstIndex(where: { $0.id == id }), items[at].phase == .sending
        else { return }
        upload.task.cancel()
        refuse(items[at], failure: .uploadCancelled)
    }

    /// Tries now: the wait is cut short, and a doing that failed for good is tried again (a message too old to be sent as
    /// it was is sent as a new one with a new key: the owner chose it). The kind stays the item's own.
    public func retry(_ id: String) {
        guard !claimed.contains(id), let at: Int = items.firstIndex(where: { $0.id == id }) else { return }
        if items[at].phase == .failed {
            if items[at].isExpired(at: clock.now()) {
                items[at] = renewed(items[at], action: items[at].action)
            } else {
                items[at].phase = .waiting
                items[at].failure = nil
            }
            items[at].failures = 0
            items[at].receiptDeadline = nil
            if receiptCheck?.id == id { receiptCheck = nil }
            save()
        }
        start()
        Task { await waker.wake() }
    }

    /// A steer refused because its run ended, sent as a new message of the chat (a NEW item with a new key of kind
    /// `queue`, made only once the owner saw the refusal, plan §11). `nil` when the item is not such a steer.
    @discardableResult
    public func sendAsMessage(_ id: String) -> String? {
        guard !claimed.contains(id), let at: Int = items.firstIndex(where: { $0.id == id }), items[at].phase == .failed,
            case .steer(_, let thread, let text, let images, _) = items[at].action
        else { return nil }
        let old: OutboxItem = items.remove(at: at)
        let fresh: OutboxItem = renewed(old, action: .message(thread: thread, text: text, images: images, uploaded: [], picks: .none))
        items.insert(fresh, at: at)
        save()
        start()
        return fresh.id
    }

    /// The new message owns the same attachment files. Their names are storage handles, not sending keys.
    private func renewed(_ old: OutboxItem, action: OutboxItem.Action) -> OutboxItem {
        let key = newMessageKey()
        let next: OutboxItem.Action =
            switch action {
            case .message(let thread, let text, _, _, let picks): .message(thread: thread, text: text, images: old.images, uploaded: [], picks: picks)
            case .steer(let run, let thread, let text, _, _): .steer(run: run, thread: thread, text: text, images: old.images, uploaded: [])
            case .newChat(let text, _, _, let start, let agent): .newChat(text: text, images: old.images, uploaded: [], start: start, agent: agent)
            default: action
            }
        return OutboxItem(id: key, action: next, createdAt: clock.now(), spoken: old.spoken)
    }

    /// Starts sending, or goes on: the app is in front, the link is back.
    public func start() {
        // Not while ``quiesce()`` waits: the actor is open at that wait, and a drain started now would outlive it.
        guard quieting == 0 else {
            logger.notice("the outbox was asked to start while it is being quieted; it stays quiet")
            return
        }
        suspended = false
        do {
            try takeInDisk()
        } catch {
            logger.warning("the outbox file still cannot be read error=\(String(describing: error), privacy: .public)")
            return
        }
        if !draining.isEmpty { Task { await waker.wake() } }
        for lane in Lane.allCases where draining[lane] == nil {
            draining[lane] = Task { [weak self] in await self?.drain(lane) }
        }
    }

    /// Wakes a wait for the link or the backoff (the supervisor: the link came back, the list went live).
    public func nudge() { Task { await waker.wake() } }

    /// Stops sending while the app sleeps; what waits stays on disk and goes at the next `start`. Once it returns, the
    /// outbox neither writes its file nor starts a sending (item 2435); only a request already on the wire still records
    /// its answer.
    public func suspend() {
        suspended = true
        Task { await waker.wake() }
    }

    /// Waits until everything the owner did has left the phone, for at most `seconds`, and says whether all of it
    /// reached the Mac: nothing still here or refused meanwhile. What the Mac says it is taking already did reach it.
    /// For the time iOS grants an app that leaves the front (item 3901): a message sent just before the phone is locked
    /// would else wait on it until the app is opened again. Cancelled, it stops waiting and says what is so by then.
    public func finish(within seconds: Double) async -> Bool {
        let waiting: Set<String> = Set(items.filter { $0.phase != .failed }.map(\.id))
        guard !waiting.isEmpty else { return true }
        let refusedBefore: Int = refusedDoings
        let changes: AsyncStream<[OutboxItem]> = changes()
        let gone: Task<Void, Never> = Task {
            for await items in changes where items.allSatisfy({ $0.phase == .failed || $0.receiptDeadline != nil }) { return }
        }
        let limit: Task<Void, any Error> = Task { [clock] in
            try await clock.sleep(seconds: seconds)
            gone.cancel()
        }
        await withTaskCancellationHandler { await gone.value } onCancel: { gone.cancel() }
        limit.cancel()
        return refusedDoings == refusedBefore
            && !items.contains { waiting.contains($0.id) && ($0.phase == .failed || $0.receiptDeadline == nil) }
    }

    /// Stops sending and returns only once the outbox is quiet for good: nothing of it is on the wire, and nothing of it
    /// will write its file again until the next ``start()``. For an engine that is replaced (the key forgotten, another
    /// connection or model), whose file a new outbox reads and writes next: ``suspend()`` lets a request already on the
    /// wire record its answer, and that late write of the whole file could put an older picture over a message the new
    /// outbox kept meanwhile.
    ///
    /// What is on the wire is cancelled, and its doing goes back to waiting, whole on disk: the key it was made with
    /// makes the new owner's sending the daemon's one message (`send_once`; "being sent already" waits for the receipt).
    public func quiesce() async {
        suspended = true
        quieting += 1
        defer { quieting -= 1 }
        activeUpload?.task.cancel()
        // The actor is open at every wait, so look again after each: `start()` is refused while `quieting` is above zero,
        // and the loop leaves only when no sending is left, never on the strength of the one first seen.
        while !draining.isEmpty {
            let running: [Task<Void, Never>] = Array(draining.values)
            for lane in running { lane.cancel() }
            await waker.wake()
            for lane in running { await lane.value }
        }
    }

    public var isBusy: Bool { !draining.isEmpty }

    // MARK: Sending

    private func drain(_ lane: Lane) async {
        defer { draining[lane] = nil }
        while !suspended, !Task.isCancelled {
            let seen: Int = await waker.current
            guard !suspended, let at: Int = Self.head(of: lane, in: items) else { return }
            if Self.lane(of: items[at].action) != lane {
                // A Stop or an answer stands first: what was made after it waits until it has gone.
                await waker.wait(seconds: Self.heldWait, clock: clock, seen: seen)
                continue
            }
            if items[at].holdIfExpired(at: clock.now()) {
                save()
                continue
            }
            let candidate: OutboxItem = items[at]
            if !link.state.online {
                items[at].phase = .waiting
                save()
                await waker.wait(seconds: 30, clock: clock, seen: seen)
                continue
            }
            let allowed: Bool = await maySend(candidate.action)
            guard !suspended else { return }
            if !allowed {
                await waker.wait(seconds: 5, clock: clock, seen: seen)
                continue
            }
            guard let now: Int = items.firstIndex(where: { $0.id == candidate.id && $0.phase != .failed }) else { continue }
            // The async eligibility check may have spanned a sleep or a day boundary.
            if items[now].holdIfExpired(at: clock.now()) {
                save()
                continue
            }
            if let deadline: Double = items[now].receiptDeadline {
                let current: Double = clock.now()
                if let check = receiptCheck, check.id == candidate.id, current < min(check.at, deadline) {
                    await waker.wait(seconds: min(check.at, deadline) - current, clock: clock, seen: seen)
                } else {
                    await checkReceipt(items[now], final: current >= deadline)
                }
                continue
            }
            items[now].phase = .sending
            items[now].attempts += 1
            save()
            let item: OutboxItem = items[now]
            // A photo whose file is gone is not left out in silence (the review's pre-existing finding): the message
            // stays for the owner with the reason, never sent short of a photo.
            if let missing: String = item.images.first(where: { !FileManager.default.isReadableFile(atPath: imageFolder.appending(path: $0).path) }) {
                refuse(item, failure: missing.hasSuffix(".attachment") ? .attachmentMissing(name: missing) : .photoMissing(name: missing))
                continue
            }
            do {
                let outcome: OutboxOutcome = try await perform(item)
                if case .refused(_, let failure) = outcome { refuse(item, failure: failure) }
                else { finish(item.id, outcome) }
            } catch {
                let failure: DaemonRequestError = error
                // Held by a Stop or taken back while it was sent: how that try ended changes nothing.
                guard items.contains(where: { $0.id == item.id && $0.phase == .sending }) else { continue }
                if quieting > 0 {
                    // The wait for a quiet outbox cancelled the request: the doing waits again, uncounted, for whoever
                    // owns the file next, and nothing is written after this.
                    if let back: Int = items.firstIndex(where: { $0.id == item.id && $0.phase == .sending }) {
                        items[back].phase = .waiting
                        items[back].attachmentUpload = nil
                        save()
                    }
                    return
                }
                // A failure that will not pass by itself, or one that did not pass in a few tries, is the owner's at
                // once, under the message with Try again: never a "Pending" that waits unseen (item 2108).
                let failures: Int = (items.first(where: { $0.id == item.id })?.failures ?? item.failures) + 1
                if item.isMessage, isBeingSent(failure) {
                    if let waiting: Int = items.firstIndex(where: { $0.id == item.id && $0.phase == .sending }) {
                        let current: Double = clock.now()
                        items[waiting].phase = .waiting
                        items[waiting].attachmentUpload = nil
                        items[waiting].receiptDeadline = current + Self.receiptWait
                        receiptCheck = (item.id, current + Self.receiptPoll)
                        save()
                    }
                } else if !isBeingSent(failure), deliveryVerdict(failure, failures: failures) == .hold {
                    // The address did not prove it holds the key, so nothing went out (item 2957): the doing waits,
                    // its try uncounted (no key of it can have reached the Mac), until the address proves itself.
                    if let held: Int = items.firstIndex(where: { $0.id == item.id && $0.phase == .sending }) {
                        items[held].phase = .waiting
                        items[held].attachmentUpload = nil
                        items[held].attempts -= 1
                        items[held].keyLeft = item.keyLeft
                        save()
                    }
                    logger.warning("outbox held until the address proves itself id=\(item.id, privacy: .public) error=\(failure.description, privacy: .public)")
                    await waker.wait(seconds: Self.heldWait, clock: clock, seen: seen)
                } else if !isBeingSent(failure), deliveryVerdict(failure, failures: failures) == .again {
                    if let again: Int = items.firstIndex(where: { $0.id == item.id }) {
                        items[again].phase = .waiting
                        items[again].attachmentUpload = nil
                        items[again].failures = failures
                        save()
                    }
                    logger.warning("outbox retry id=\(item.id, privacy: .public) attempt=\(item.attempts) error=\(failure.description, privacy: .public)")
                    let pause: Duration = policy.wait(afterFailure: item.attempts, jitter: jitter())
                    let wait: Double = Double(pause.components.seconds) + Double(pause.components.attoseconds) / 1e18
                    await waker.wait(seconds: wait, clock: clock, seen: seen)
                } else if item.isMessage, mayHaveArrived(failure, attempt: item.attempts) {
                    await refuseUnlessArrived(item, failure)
                } else {
                    refuse(item, failure: classify(failure, item: item))
                }
            }
        }
    }

    private static func lane(of action: OutboxItem.Action) -> Lane {
        switch action {
        case .decision, .stop, .stopChat, .stopHelper: .urgent
        default: .ordered
        }
    }

    /// Where a lane stands (pure): the urgent lane at its first doing still to go; the ordered lane, while it has one of
    /// its own, at the first still to go of either lane. `nil` when the lane has nothing to send.
    private static func head(of lane: Lane, in items: [OutboxItem]) -> Int? {
        let waits: (OutboxItem) -> Bool = { $0.phase != .failed }
        let isOwn: (OutboxItem) -> Bool = { waits($0) && Self.lane(of: $0.action) == lane }
        switch lane {
        case .urgent: return items.firstIndex(where: isOwn)
        case .ordered: return items.contains(where: isOwn) ? items.firstIndex(where: waits) : nil
        }
    }

    /// The ordered lane waits while a Stop or an answer stands first: when such a one goes, it is woken. Not for one
    /// further back, which would cut short a wait of the message before it.
    private func wakeBehind(_ gone: OutboxItem, at: Int) {
        guard Self.lane(of: gone.action) == .urgent, items[..<at].allSatisfy({ $0.phase == .failed }) else { return }
        Task { await waker.wake() }
    }

    /// What the Mac made of the message `item`, by the receipt of its key; `nil` when it has none.
    private func arrival(of item: OutboxItem, _ kind: SendingKind) async throws(DaemonRequestError) -> OutboxOutcome? {
        let receiptKind: SendingKind = item.routesSteer == true ? .queue : kind
        let receipt: MessageReceipt = try await api.messageReceipt(kind: receiptKind, key: item.id, thread: item.thread)
        guard receipt.accepted else { return nil }
        if let run: RunRecord = receipt.run { return .started(item, run: run) }
        if kind == .steer, let into: String = receipt.steeredRunId ?? receipt.queue?.steeredRunId { return .steered(item.steering(into)) }
        if let queue: QueueView = receipt.queue { return .delivered(item, queue: queue) }
        return .done(item)
    }

    /// A message is not said to be "not sent" before its receipt was asked, when it may have arrived (item 3708). With no
    /// receipt to read, the Mac's refusal stands, and a try that ended without one is said to be unconfirmed.
    private func refuseUnlessArrived(_ item: OutboxItem, _ failure: DaemonRequestError) async {
        guard let kind: SendingKind = item.kind else { return refuse(item, failure: classify(failure, item: item)) }
        let arrived: Result<OutboxOutcome?, DaemonRequestError>
        do { arrived = .success(try await arrival(of: item, kind)) } catch { arrived = .failure(error) }
        guard !suspended, items.contains(where: { $0.id == item.id && $0.phase == .sending }) else { return }
        switch arrived {
        case .success(let outcome?): finish(item.id, outcome)
        case .success(nil): refuse(item, failure: classify(failure, item: item))
        case .failure(let unread):
            logger.warning("outbox receipt read failed id=\(item.id, privacy: .public) error=\(unread.description, privacy: .public)")
            refuse(item, failure: mayHaveArrived(failure, attempt: 1) ? .deliveryUnconfirmed : classify(failure, item: item))
        }
    }

    /// Once the Mac has the key, check its receipt without posting again. A POST can reclaim a stale claim.
    private func checkReceipt(_ item: OutboxItem, final: Bool) async {
        guard let kind: SendingKind = item.kind else { return }
        do {
            let outcome: OutboxOutcome? = try await arrival(of: item, kind)
            guard !suspended, items.contains(where: { $0.id == item.id && $0.receiptDeadline == item.receiptDeadline }) else { return }
            if let outcome {
                finish(item.id, outcome)
                return
            }
        } catch {
            logger.warning("outbox receipt read failed id=\(item.id, privacy: .public) error=\(error.description, privacy: .public)")
            if deliveryVerdict(error, failures: 1) == .hold {
                holdReceipt(item)
                return
            }
        }
        guard !suspended, items.contains(where: { $0.id == item.id && $0.receiptDeadline == item.receiptDeadline }) else { return }
        if final {
            refuse(item, failure: .deliveryUnconfirmed)
        } else {
            receiptCheck = (item.id, clock.now() + Self.receiptPoll)
        }
    }

    /// The receipt could not be asked because the address did not prove it holds the key (item 2957): the message waits,
    /// as a held sending does, and its wait for the receipt starts again, so it is never refused for a proof that failed.
    private func holdReceipt(_ item: OutboxItem) {
        guard !suspended, let at: Int = items.firstIndex(where: { $0.id == item.id && $0.receiptDeadline == item.receiptDeadline }) else { return }
        let current: Double = clock.now()
        items[at].receiptDeadline = current + Self.receiptWait
        receiptCheck = (item.id, current + Self.heldWait)
        save()
    }

    /// 409 "the message is being sent already": the same key's first sending is under way on the Mac.
    private func isBeingSent(_ failure: DaemonRequestError) -> Bool {
        guard case .status(_, 409, let body) = failure else { return false }
        return isBeingSentAlready(body)
    }

    private func classify(_ failure: DaemonRequestError, item: OutboxItem) -> OutboxItem.Failure {
        if case .undecodable = failure { return .unreadable }
        if case .transport = failure { return .noAnswer }
        let code: Int = failure.statusCode ?? 0
        if code == 507 { return .macDiskFull }
        // A steer straight to its run is refused once that run ended; a routed one (item 2441) is queued then instead.
        if case .steer = item.action, item.routesSteer != true, code == 409 || code == 404 { return .runEnded(detail: failure.detail) }
        return .refused(code: code, detail: failure.detail)
    }

    private func finish(_ id: String, _ outcome: OutboxOutcome) {
        guard let at: Int = items.firstIndex(where: { $0.id == id }) else { return }
        let done: OutboxItem = items.remove(at: at)
        removePhotos(of: done)
        save()
        wakeBehind(done, at: at)
        for watcher in outcomeWatchers.values { watcher.yield(outcome) }
    }

    private func refuse(_ item: OutboxItem, failure: OutboxItem.Failure) {
        guard let at: Int = items.firstIndex(where: { $0.id == item.id }) else { return }
        logger.error("outbox refused id=\(item.id, privacy: .public) failure=\(String(describing: failure), privacy: .public)")
        if item.isMessage {
            // A message the daemon will not take stays as "not sent", for the owner to edit or send again.
            items[at].phase = .failed
            items[at].failure = failure
            items[at].attachmentUpload = nil
        } else {
            removePhotos(of: items.remove(at: at))
            refusedDoings += 1
        }
        save()
        wakeBehind(item, at: at)
        for watcher in outcomeWatchers.values { watcher.yield(.refused(item, failure: failure)) }
    }

    /// One doing, once. A failure that may go away is thrown for the loop to wait out; the answers that say a doing is
    /// moot (a card closed, a message already gone, a run already over) are outcomes, not failures.
    private func perform(_ item: OutboxItem) async throws(DaemonRequestError) -> OutboxOutcome {
        let ids: [String] = item.images.isEmpty ? [] : try await upload(item)
        if let at: Int = items.firstIndex(where: { $0.id == item.id }), items[at].isStillHere {
            items[at].keyLeft = true
            save()
        }
        // Preparing attachments may span the cutoff. The in-flight attempt is included in attempts here.
        if item.attempts > 1, item.isExpired(at: clock.now()) { return .refused(item, failure: .tooOld) }
        switch item.action {
        case .message(let thread, let text, _, _, let picks):
            let message: QueueMessage = QueueMessage(
                text: text, key: item.id, attachments: ids, skills: picks.skills, accounts: picks.accounts, planFirst: picks.planFirst, once: picks.once,
                spoken: item.spoken)
            return .delivered(item, queue: try await api.queue(message, thread: thread))
        case .steer(let run, let thread, let text, _, _):
            guard item.routesSteer == true else {
                try await api.steer(SteerMessage(text: text, key: item.id, attachments: ids), run: run)
                return .steered(item)
            }
            // Routed first (item 2441): what the router leaves in the chat goes into its run at work; an unrelated request
            // starts a task of its own, said as a routed message is (`QueueView.routed`); with no run at work any more it is
            // queued, and starts as the chat's next run.
            let queue: QueueView = try await api.steer(RoutedSteerMessage(text: text, key: item.id, attachments: ids, spoken: item.spoken), thread: thread)
            guard let into: String = queue.steeredRunId else { return .delivered(item, queue: queue) }
            return .steered(into == run ? item : item.steering(into))
        case .newChat(let text, _, _, let start, let agent):
            return .started(
                item, run: try await api.startChat(NewChatMessage(goal: text, key: item.id, attachments: ids, start: start ?? .daemons, agentId: agent)))
        case .decision(let approval, _, _, let approve, let note, let remember):
            return try await decide(item, approval: approval, approve: approve, note: note, remember: remember, attachments: [])
        case .answer(let approval, _, _, let note, _, _):
            return try await decide(item, approval: approval, approve: true, note: note, remember: false, attachments: ids)
        case .stop(let run, _):
            do {
                try await api.stop(run: run, onTheWay: onTheWay(before: item))
            } catch where error.statusCode == 404 || error.statusCode == 409 {
                // Already over: nothing left to stop.
            }
            return .done(item)
        case .stopChat(let thread):
            do {
                try await api.stopChat(thread: thread, onTheWay: onTheWay(before: item))
            } catch where error.statusCode == 404 {
                // The chat is gone: nothing left to stop.
            }
            return .done(item)
        case .stopHelper(let path, _, _):
            do {
                try await api.stop(path: path)
            } catch where error.statusCode == 404 || error.statusCode == 409 {
                // Already over.
            }
            return .done(item)
        case .reorder(let thread, let ids):
            _ = try await api.reorderQueue(thread: thread, ids: ids)
            return .done(item)
        case .removeQueued(_, let message):
            do {
                _ = try await api.removeQueued(message)
            } catch where error.statusCode == 404 {
                // Gone already.
            }
            return .done(item)
        case .steerQueued(_, let message):
            do {
                _ = try await api.steerQueued(message)
            } catch where error.statusCode == 404 && item.attempts > 1 {
                // An earlier try took it out of the queue, and its answer was lost (item 3708).
            }
            return .done(item)
        case .sendQueuedNow(_, let message):
            do {
                _ = try await api.sendQueuedNow(message)
            } catch where error.statusCode == 404 && item.attempts > 1 {
                // As above.
            }
            return .done(item)
        case .editQueued(_, let message, let text, let attachments):
            _ = try await api.editQueued(message, text: text, attachments: attachments)
            return .done(item)
        case .resumeQueue(let thread):
            _ = try await api.resumeQueue(thread: thread)
            return .done(item)
        case .rename(let thread, let title):
            try await api.rename(thread: thread, title: title)
            return .done(item)
        case .pin(let thread, let pinned):
            try await api.pin(thread: thread, pinned: pinned)
            return .done(item)
        case .hide(let thread, let hidden):
            try await api.hide(thread: thread, hidden: hidden)
            return .done(item)
        case .delete(let thread):
            try await api.delete(threads: [thread])
            return .done(item)
        case .deleteChats(let threads):
            try await api.delete(threads: threads)
            return .done(item)
        case .react(let run, _, let message, let reaction, let on):
            do {
                if on { try await api.react(run: run, message: message, reaction: reaction) } else { try await api.unreact(run: run, message: message, reaction: reaction) }
            } catch where error.statusCode == 404 && !on {
                // Not there: nothing to take back.
            }
            return .done(item)
        case .choices(let thread, let choices):
            try await api.setChoices(thread: thread, choices: choices)
            return .done(item)
        }
    }

    private func decide(
        _ item: OutboxItem, approval: String, approve: Bool, note: String, remember: Bool, attachments: [String]
    ) async throws(DaemonRequestError) -> OutboxOutcome {
        do {
            let decided: ApprovalRecord = try await api.decide(
                approval: approval, approve: approve, note: note, remember: remember, attachments: attachments)
            return .answered(item, status: decided.status)
        } catch where error.statusCode == 409 || error.statusCode == 404 || error.statusCode == 422 {
            // The card closed while the phone was away: the card's own record says how it stands. After a try whose
            // answer was lost, a card that says what this phone asked for is that try, taken (item 4190).
            let kept: ApprovalRecord = try await api.approval(approval)
            if item.attempts > 1, holdsDecision(kept, approve: approve, note: note) { return .answered(item, status: kept.status) }
            return .expired(item, status: kept.status)
        }
    }

    /// The attachments of a message, each uploaded once: an id the daemon gave is written into the item before the next.
    private func upload(_ item: OutboxItem) async throws(DaemonRequestError) -> [String] {
        var uploaded: [String] = item.uploaded
        for (number, name) in item.images.enumerated() where number >= uploaded.count {
            // Checked readable before the sending began; read again here, a file gone meanwhile is the same refusal.
            guard let data: Data = try? Data(contentsOf: imageFolder.appending(path: name)) else {
                throw DaemonRequestError.undecodable(path: name, detail: "the attachment file could not be read")
            }
            let id: String
            if name.hasSuffix(".attachment") {
                let attachment: OutgoingAttachment
                do {
                    attachment = try PropertyListDecoder().decode(OutgoingAttachment.self, from: data)
                } catch {
                    throw .undecodable(path: name, detail: String(describing: error))
                }
                if case .kept(let kept) = attachment.content, !FileManager.default.isReadableFile(atPath: imageFolder.appending(path: kept).path) {
                    throw .undecodable(path: kept, detail: "the attachment file could not be read")
                }
                id = try await upload(attachment, item: item, number: number + 1)
            } else {
                // A photo kept by an older build: sent as the others are, so a stop ends it too.
                id = try await upload(OutgoingAttachment(name: name, mediaType: "image/jpeg", data: data), item: item, number: number + 1)
            }
            guard items.contains(where: { $0.id == item.id && $0.phase == .sending }) else {
                throw .transport(path: "/api/attachments", underlying: URLError(.cancelled))
            }
            uploaded.append(id)
            if let at: Int = items.firstIndex(where: { $0.id == item.id }) {
                items[at] = items[at].with(uploaded: uploaded)
                save()
            }
        }
        return uploaded
    }

    private func upload(_ attachment: OutgoingAttachment, item: OutboxItem, number: Int) async throws(DaemonRequestError) -> String {
        let token: UUID = UUID()
        let folder: URL = imageFolder
        let task: Task<Result<String, DaemonRequestError>, Never> = Task { [api, weak self] in
            do throws(DaemonRequestError) {
                let id: String = try await api.uploadAttachment(attachment, folder: folder) { [weak self] percent in
                    Task { [weak self] in await self?.reportUpload(item.id, token: token, number: number, count: item.images.count, percent: percent) }
                }
                return .success(id)
            } catch {
                return .failure(error)
            }
        }
        activeUpload = (item.id, token, task)
        reportUpload(item.id, token: token, number: number, count: item.images.count, percent: 0)
        defer { activeUpload = nil }
        let reply: Result<String, DaemonRequestError> = await task.value
        guard !task.isCancelled, items.contains(where: { $0.id == item.id && $0.phase == .sending }) else {
            throw .transport(path: "/api/attachments", underlying: URLError(.cancelled))
        }
        return try reply.get()
    }

    private func reportUpload(_ id: String, token: UUID, number: Int, count: Int, percent: Int) {
        guard activeUpload?.token == token, let at = items.firstIndex(where: { $0.id == id && $0.phase == .sending }),
            percent > (items[at].attachmentUpload?.percent ?? -1)
        else { return }
        items[at].attachmentUpload = AttachmentUploadProgress(number: number, count: count, percent: percent)
        publishChanges()
    }

    // MARK: Keeping

    private func save() {
        do {
            try takeInDisk()
            try persist(items)
        } catch {
            logger.error("the outbox could not be written error=\(String(describing: error), privacy: .public)")
        }
        publishChanges()
    }

    /// Reads the file that could not be read when the outbox started, before anything is written over it: the doings it
    /// holds come first, in their order, then those made since. Throws while it still cannot be read, so nothing is
    /// written (item 2371).
    private func takeInDisk() throws {
        guard unread != nil else { return }
        let held: [OutboxItem]
        do { held = Self.waitingAgain(try Self.read(file)) }
        catch {
            setReadNotice(OutboxReadNotice.pending(in: directory, blocked: error))
            throw error
        }
        setReadNotice(OutboxReadNotice.pending(in: directory, blocked: nil))
        let made: Set<String> = Set(items.map(\.id))
        items = held.filter { !made.contains($0.id) } + items
        unread = nil
        logger.notice("the outbox file was read at last count=\(held.count)")
    }

    private func persist(_ items: [OutboxItem]) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try JSONEncoder().encode(OutboxFile(items: items)).write(to: file, options: [.atomic])
    }

    private func publishChanges() {
        for watcher in changeWatchers.values { watcher.yield(items) }
    }

    private func removePhotos(of item: OutboxItem) {
        for name in item.images { removeImage(named: name) }
    }

    /// A kept image or attachment record, and the media file its record names.
    private func removeImage(named name: String) {
        let record: URL = imageFolder.appending(path: name)
        let kept: String? = name.hasSuffix(Self.recordSuffix) ? Self.keptMediaName(in: record) : nil
        try? FileManager.default.removeItem(at: record)
        if let kept { try? FileManager.default.removeItem(at: imageFolder.appending(path: kept)) }
        if name.hasSuffix(Self.recordSuffix) {
            let derived: String = Self.mediaName(of: name)
            if derived != kept { try? FileManager.default.removeItem(at: imageFolder.appending(path: derived)) }
        }
    }

    private static let recordSuffix: String = ".attachment"

    /// The media basename an attachment record names (`.kept`), or `nil` for inline bytes or an unreadable record.
    private static func keptMediaName(in record: URL) -> String? {
        guard let data: Data = try? Data(contentsOf: record),
            let stored: OutgoingAttachment = try? PropertyListDecoder().decode(OutgoingAttachment.self, from: data),
            case .kept(let kept) = stored.content,
            !kept.isEmpty, kept != ".", kept != "..", !kept.contains(where: { $0 == "/" || $0 == "\\" })
        else { return nil }
        return kept
    }

    /// The name of the media file a record ``<id>-<n>.attachment`` names.
    private static func mediaName(of record: String) -> String { String(record.dropLast(recordSuffix.count)) + ".media" }

    /// Forgets everything (the phone's key was forgotten): the whole folder, with what was kept aside (item 3739).
    public func clear() {
        activeUpload?.task.cancel()
        items = []
        claimed = []
        unread = nil
        setReadNotice(nil)
        try? FileManager.default.removeItem(at: directory)
        for watcher in changeWatchers.values { watcher.yield([]) }
    }
}

/// A message that was not sent, as Edit takes it back (``Outbox/recover(_:)``): the item, each file it holds as the
/// composer takes it again, and the files it could not read, which are never dropped in silence.
public struct RecoveredMessage: Sendable, Equatable {
    public let item: OutboxItem
    public let attachments: [OutgoingAttachment]
    /// The kept files (their names in the outbox's folder) that could not be read, so are not in ``attachments``.
    public let skipped: [String]

    public init(item: OutboxItem, attachments: [OutgoingAttachment], skipped: [String]) {
        self.item = item
        self.attachments = attachments
        self.skipped = skipped
    }

    /// Every file the message holds is in ``attachments``. Without it the message must stay where it is.
    public var isComplete: Bool { skipped.isEmpty }
}
