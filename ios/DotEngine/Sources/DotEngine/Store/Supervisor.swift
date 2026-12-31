import Foundation
import Synchronization
import os

/// The one owner of every stream of a daemon and of the outbox's pace (plan §5, R-f §4 #3). Views never start a
/// reconnect of their own.
///
/// - Each stream (the list's, each open chat's) is opened with the view read beside it, from the cursors held.
/// - A broken stream is opened again after a jittered wait from 0.5 s up to 15 s; the count starts again only after a
///   connection stayed up 30 s, so a link that passes one keepalive and dies does not hammer the Mac. While the app is
///   on the screen and tries open nothing, the wait is 2 s at most for the first two minutes of that (item 4258).
/// - A stream silent past its negotiated limit is replaced: 12 s for older daemons or 45 s for a 30 s heartbeat.
/// - In the background nothing streams: every stream is ended at once (a socket left open while iOS suspends the app
///   still wakes the phone's radio for every keepalive and word), and back in front each is opened again from its
///   cursors, which reads each open chat's view once and the list's: the picture catches up in one read, not in a
///   replay of what was missed.
/// - The link: lost, the streams are let go (the picture stays, as not live); back, every wait is cut short; a change
///   of interface (Wi-Fi to cellular) opens every stream again.
/// - A refused key or a Mac too old ends every stream (item 3640). Back in front, or back online, the Mac is asked once,
///   the list alone, and the open chats follow when its stream opens. A Mac too old is also asked every minute on the
///   screen, as it may be updating; a refused key is never asked by a clock.
public actor Supervisor {
    enum Key: Hashable, Sendable {
        case list
        case chat(String)
    }

    private enum Ending: Sendable {
        /// The connection ended; it had been up this long, `nil` when it never opened.
        case ended(upFor: Double?)
        /// The chat is gone: its stream is not opened again.
        case gone
        /// Nothing streams until the Mac is asked again (key refused, daemon too old).
        case halted
        /// The address did not prove it holds this phone's key, so nothing was sent (item 2957): asked again after a
        /// growing wait, so the app goes on by itself once the address proves itself.
        case unproven
    }

    public static let tail: Int = 20
    static let tooOldAskSeconds: Double = 60

    private let api: DaemonAPI
    private let store: SyncStore
    private let outbox: Outbox
    private let shares: ShareInbox
    private let link: LinkWatcher
    private let clock: any EngineClock
    private let phoneAsks: PhoneAskLoop?
    private let jitter: @Sendable () -> Double
    private let waker: Waker = Waker()
    private var loops: [Key: Task<Void, Never>] = [:]
    private var readers: [Key: Task<DaemonRequestError?, Never>] = [:]
    private var tasks: [UUID: Task<Void, Never>] = [:]
    private(set) var isStopped: Bool = false
    private(set) var isAwaitingTasks: Bool = false
    private var beats: [Key: Heartbeat] = [:]
    private var immediate: Set<Key> = []
    private var viewFailures: [String: Int] = [:]
    /// Whether the chats draw the words as they are written (`drawWords`).
    private var drawsWords: Bool = true
    /// The streams ended when the app went to the background, opened again when it comes back.
    private var paused: Set<Key> = []
    /// When the app left the screen (`nil` on it): an opened chat is marked seen only while the app is on the screen.
    private var backgroundAt: Double?
    /// The app left the screen but its streams stay open for what the owner just sent (item 3901): nobody reads a chat.
    private var offScreen: Bool = false
    private var lastLink: LinkState
    private var halted: Bool = false
    /// The open chats wait, after a halt, for the list's stream to open again.
    private var chatsHeld: Bool = false
    /// The next time a Mac too old is asked while the app is on the screen.
    private var laterAsk: Task<Void, Never>?
    /// The revision of each open chat's row it was last marked seen at (item 1905).
    private var seenSent: [String: Int] = [:]
    /// An explicit unread mark on a chat behind its list survives automatic reads until the owner opens it again.
    private var keptUnread: Set<String> = []
    private var automaticSeen: [String: (revision: Int, write: Task<Void, Never>)] = [:]
    /// How many screens hold each chat open (item 1913): a chat shown twice (a switch back to it before the old screen
    /// went, a chat and its helper's) stays open until the last one leaves, whichever order their calls arrive in.
    private var openCounts: [String: Int] = [:]
    /// How many reads of the list failed in a row, and the stream's connection the next try waits on (item 3709).
    private var listFailures: Int = 0
    private var listRetry: Heartbeat?
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "supervisor")

    public init(api: DaemonAPI, store: SyncStore, outbox: Outbox, shares: ShareInbox, link: LinkWatcher, clock: any EngineClock, jitter: @escaping @Sendable () -> Double, phoneAsks: PhoneAskLoop? = nil) {
        self.api = api
        self.store = store
        self.outbox = outbox
        self.shares = shares
        self.link = link
        self.clock = clock
        self.phoneAsks = phoneAsks
        self.jitter = jitter
        self.lastLink = link.state
    }

    // MARK: Life

    /// Starts the list's stream, the outbox (which sends nothing before the daemon was heard) and the watch on the link.
    public func start() async {
        guard !isStopped, loops[.list] == nil else { return }
        let outbox: Outbox = outbox
        let store: SyncStore = store
        spawn { for await items in await outbox.changes() { await store.outbox(items) } }
        spawn { for await outcome in await outbox.outcomes() { await store.outcome(outcome) } }
        spawn { [weak self, link] in
            for await state in link.updates() { await self?.linkChanged(state) }
        }
        await store.set(online: link.state.online)
        guard !isStopped else { return }
        run(.list)
        await outbox.start()
    }

    /// Ends every stream and the outbox's sending, returning once every task it started has ended and the outbox is
    /// quiet (the key was forgotten, the app is torn down, the connection or the model is replaced).
    public func stop() async {
        isStopped = true
        let runningLoops: [Task<Void, Never>] = Array(loops.values)
        let runningReaders: [Task<DaemonRequestError?, Never>] = Array(readers.values)
        let runningTasks: [Task<Void, Never>] = Array(tasks.values) + [laterAsk].compactMap { $0 }
        laterAsk = nil
        loops = [:]
        readers = [:]
        beats = [:]
        tasks = [:]
        for task in runningLoops { task.cancel() }
        for task in runningReaders { task.cancel() }
        for task in runningTasks { task.cancel() }
        await phoneAsks?.stop()
        for task in runningLoops { await task.value }
        for task in runningReaders { _ = await task.value }
        isAwaitingTasks = true
        for task in runningTasks { await task.value }
        isAwaitingTasks = false
        // Not `suspend`: the engine that replaces this one reads the outbox's file next, so what is on the wire is
        // cancelled and waited for, and no late answer writes a whole older picture of the file over a newer entry.
        await outbox.quiesce()
    }

    private func spawn(_ work: @escaping @Sendable () async -> Void) {
        guard !isStopped else { return }
        let id: UUID = UUID()
        tasks[id] = Task { [weak self] in
            await work()
            await self?.finished(id)
        }
    }

    private func finished(_ id: UUID) async { tasks[id] = nil }

    /// Opens a chat: its picture from the cache, its stream and its view.
    public func openChat(_ thread: String) async {
        keptUnread.remove(thread)
        openCounts[thread, default: 0] += 1
        await store.chatOpened(thread)
        await seeOpenChats()
        // Meanwhile the chat may have been left or the app put away, and nothing would end a stream opened now (item 3709).
        guard openCounts[thread] != nil else { return }
        if backgroundAt == nil { run(.chat(thread)) } else { paused.insert(.chat(thread)) }
    }

    /// Whether the chats draw the words as they are written (Settings › Appearance, Response streaming). A chat's
    /// stream asks the Mac for what is drawn (item 4254), so on a change the open ones are opened again.
    public func drawWords(_ draws: Bool) {
        guard draws != drawsWords else { return }
        drawsWords = draws
        for key in readers.keys where key != .list { replace(key) }
    }

    /// Leaves a chat: once no screen holds it, its stream ends and its picture is saved.
    public func closeChat(_ thread: String) async {
        let left: Int = (openCounts[thread] ?? 0) - 1
        openCounts[thread] = left > 0 ? left : nil
        guard left <= 0 else { return }
        keptUnread.remove(thread)
        end(.chat(thread))
        paused.remove(.chat(thread))
        await store.chatClosed(thread)
    }

    /// The app left the screen and goes to the background once what the owner sent is away: until then the streams stay
    /// open, and no chat is marked seen.
    public func leaveScreen() { offScreen = true }

    /// The app left the screen: every stream ends (the daemon sees its connection close), the outbox stops sending, and
    /// the address's proof is dropped, so nothing of the return, whichever request comes first, sends the key before the
    /// address proved itself again (item 2957: the name may lead elsewhere after a suspend).
    public func enterBackground() async {
        backgroundAt = clock.now()
        laterAsk?.cancel()
        laterAsk = nil
        paused.formUnion(loops.keys)
        for key in paused { end(key) }
        await phoneAsks?.stop()
        await api.connectionBroke()
        await store.persistAll()
        // Back in front already (item 3709): the outbox that was started again goes on.
        guard backgroundAt != nil else { return }
        await outbox.suspend()
    }

    /// The app is back: the streams ended in the background are opened again from their cursors.
    public func enterForeground() async {
        backgroundAt = nil
        offScreen = false
        await outbox.start()
        await seeOpenChats()
        // Away again meanwhile (item 3709): what was paused stays so until the next return.
        guard backgroundAt == nil else { return }
        let resumed: Set<Key> = paused
        paused = []
        if halted {
            await askAgain()
        } else {
            // The list's first: its status read tells a reset daemon before a chat's stream reads anything of it.
            for key in resumed.sorted(by: { first, _ in first == .list }) { run(key) }
        }
        await waker.wake()
    }

    /// Ends every stream, each giving its slot back, until `askAgain`.
    private func halt(saying transport: Transport) async {
        halted = true
        chatsHeld = true
        for key in loops.keys { end(key) }
        laterAsk?.cancel()
        laterAsk = nil
        if transport == .daemonTooOld, backgroundAt == nil {
            laterAsk = Task { [weak self, clock] in
                do {
                    try await clock.sleep(seconds: Self.tooOldAskSeconds)
                } catch {
                    return
                }
                await self?.askAgain()
            }
        }
        await store.set(transport: transport)
    }

    /// After a halt: the address proves itself again and the list asks the status. A Mac that still refuses halts again.
    private func askAgain() async {
        guard halted else { return }
        await api.connectionBroke()
        guard halted, !isStopped, backgroundAt == nil else { return }
        halted = false
        laterAsk?.cancel()
        laterAsk = nil
        run(.list)
    }

    private func replaceAll() {
        for key in loops.keys { replace(key) }
    }

    /// Ends the connection of `key` and opens it again at once, from its cursors.
    private func replace(_ key: Key) {
        immediate.insert(key)
        readers[key]?.cancel()
    }

    private func end(_ key: Key) {
        loops.removeValue(forKey: key)?.cancel()
        readers.removeValue(forKey: key)?.cancel()
        beats[key] = nil
    }

    private func linkChanged(_ state: LinkState) async {
        let was: LinkState = lastLink
        lastLink = state
        await store.set(online: state.online)
        if !state.online {
            await store.set(transport: .offline)
            for reader in readers.values { reader.cancel() }
            return
        }
        if !was.online {
            // A halted app is asked again here too: `.offline` has taken the place of what it said.
            await askAgain()
            for key in loops.keys { immediate.insert(key) }
            await waker.wake()
            await outbox.nudge()
        } else if state.interface != was.interface {
            replaceAll()
        }
    }

    // MARK: Connections

    private func run(_ key: Key) {
        guard !isStopped, !halted, loops[key] == nil else { return }
        loops[key] = Task { [weak self] in await self?.loop(key) }
    }

    private func loop(_ key: Key) async {
        var attempt: Int = 0
        // Since when no try opened a stream, `nil` after one that did (item 4258).
        var unreachedSince: Double?
        while !Task.isCancelled {
            // Save the wake generation before deciding to wait: the link can return while the offline state is published.
            let seen: Int = await waker.current
            if !link.state.online {
                await store.set(transport: .offline)
                await waker.wait(seconds: 30, clock: clock, seen: seen)
                continue
            }
            let ending: Ending = await connect(key)
            switch ending {
            case .gone, .halted:
                // A cancelled loop had its slot taken by `end`, and it may be another's by now.
                if !Task.isCancelled { loops[key] = nil }
                return
            case .unproven:
                // The transport says "did not prove" meanwhile, not "Reconnecting"; the wait grows as a broken stream's.
                if Task.isCancelled { return }
                immediate.remove(key)
                attempt += 1
                await waker.wait(seconds: reconnectWait(attempt: attempt, jitter: jitter()), clock: clock, seen: seen)
                continue
            case .ended(let upFor):
                if let upFor, upFor >= StreamRules.stableAfter { attempt = 0 }
                unreachedSince = upFor == nil ? unreachedSince ?? clock.now() : nil
            }
            if Task.isCancelled { return }
            if immediate.remove(key) != nil {
                attempt = 0
                unreachedSince = nil
                continue
            }
            attempt += 1
            if key == .list, link.state.online { await store.set(transport: .reconnecting(attempt: attempt)) }
            await waker.wait(seconds: streamWait(attempt: attempt, unreachedSince: unreachedSince), clock: clock, seen: seen)
        }
    }

    /// The wait before a stream's next try: the streams' backoff, held to `soonWait` while the app is on the screen and
    /// the Mac was lost less than `soonFor` ago (item 4258).
    private func streamWait(attempt: Int, unreachedSince: Double?) -> Double {
        let grown: Double = reconnectWait(attempt: attempt, jitter: jitter())
        guard let unreachedSince, !offScreen, clock.now() - unreachedSince < StreamRules.soonFor else { return grown }
        return min(grown, StreamRules.soonWait)
    }

    /// One connection of a stream, from opening to its end.
    private func connect(_ key: Key) async -> Ending {
        let connection: Int
        let path: String
        var query: [URLQueryItem] = []
        var headers: [String: String] = [:]
        switch key {
        case .list:
            do {
                let status: DaemonStatus = try await api.status()
                // Stopped while the status was on the wire: nothing of it is taken, no stream is opened (item 3968).
                guard !Task.isCancelled else { return .ended(upFor: 0) }
                await store.reached(at: clock.now())
                if await store.change(to: status.identity) == .reset {
                    // What the share sheet kept names the old daemon's chats too (item 3739): taken now, to go the same way.
                    _ = await outbox.adopt(from: shares)
                    // The unsent messages are kept for the owner first, then the outbox lets go of its doings for the old
                    // daemon's chats, then the new daemon is taken as the copies' (and the outbox may send): a kill at any
                    // point finds the reset again, and nothing is told twice.
                    await store.told(resetWith: await outbox.unsentForReset())
                    await outbox.dropForReset()
                }
                await store.daemon(status.identity)
                await outbox.nudge()
                // Stopped while the reset was being taken: no connection is opened and no read is spawned (item 3968).
                guard !Task.isCancelled else { return .ended(upFor: 0) }
            } catch {
                // Stopped while the status was on the wire: its failure halts nothing (item 3968).
                guard !Task.isCancelled else { return .ended(upFor: 0) }
                if let ending: Ending = await halt(on: error) { return ending }
                return .ended(upFor: nil)
            }
            let (opened, effects): (Int, [ListEffect]) = await store.listOpening()
            connection = opened
            path = "/api/threads/stream"
            // Nor is a read spawned for a connection stopped while it was opening (item 3968).
            guard !Task.isCancelled else { return .ended(upFor: 0) }
            await perform(effects)
        case .chat(let thread):
            let (opened, cursors, effects): (Int, String, [SyncEffect]) = await store.chatOpening(thread)
            connection = opened
            path = "/api/threads/\(thread)/stream"
            if !cursors.isEmpty { query = [URLQueryItem(name: "cursors", value: cursors)] }
            // A long task's newest steps first (item 4445); a Mac from before ignores it and sends each run in order.
            headers["X-Dot-Newest-First"] = "on"
            // Read after the last wait before the request: a later change finds its reader and ends it.
            if !drawsWords { headers["X-Dot-Live-Words"] = "off" }
            perform(effects)
        }
        guard !Task.isCancelled else { return .ended(upFor: 0) }
        let chunks: AsyncThrowingStream<ThreadWireChunk, any Error> = api.openStream(path: path, query: query, headers: headers)
        let beat: Heartbeat = Heartbeat(last: clock.now())
        beats[key] = beat
        let reader = Task { [weak self, clock] in
            await Self.read(chunks, beat: beat, clock: clock, path: path) { [weak self] quiet in
                await self?.opened(key, connection: connection, beat: beat, quiet: quiet)
            } message: { [weak self] message in
                await self?.receive(message, key: key, connection: connection, beat: beat)
            }
        }
        readers[key] = reader
        // The link may have gone while this was opening, when there was no reader yet for `linkChanged` to end (item 4231).
        if !link.state.online { reader.cancel() }
        let watchdog: Task<Void, Never> = Task { [clock] in
            await Self.watch(beat: beat, clock: clock, reader: reader)
        }
        // The loop's cancel also ends the reader and its URLSession data task.
        let error = await withTaskCancellationHandler {
            await reader.value
        } onCancel: {
            reader.cancel()
        }
        watchdog.cancel()
        await watchdog.value
        if readers[key] == reader { readers[key] = nil }
        if beats[key] === beat { beats[key] = nil }
        if key == .list {
            await phoneAsks?.streamClosed(connection)
            if beat.began != nil { await store.reached(at: beat.last) }
        }
        if beat.began != nil, !Task.isCancelled, immediate.contains(key) == false { Traffic.shared.streamBroke() }
        // A stream that ended may have ended because the name now leads elsewhere: the next request proves the host again.
        if !Task.isCancelled { await api.connectionBroke() }
        await broke(key, connection: connection)
        if let error, !Task.isCancelled {
            logger.warning("stream failed path=\(path, privacy: .public) error=\(error.description, privacy: .public)")
            if let ending: Ending = await halt(on: error) { return ending }
            if error.statusCode == 404, case .chat(let thread) = key {
                // A chat deleted, or a cursor of a run it no longer has (a rewind): the view says which.
                return await viewAfterMissingStream(thread)
            }
        }
        if case .chat(let thread) = key, await store.chat(thread)?.freshness == .deleted { return .gone }
        return .ended(upFor: beat.began.map { clock.now() - $0 })
    }

    private func opened(_ key: Key, connection: Int, beat: Heartbeat, quiet: Bool) async {
        guard beats[key] === beat, backgroundAt == nil, !Task.isCancelled else { return }
        Traffic.shared.streamOpened()
        switch key {
        case .list:
            await store.listOpened(connection)
            guard beats[key] === beat, !Task.isCancelled else { return }
            await store.set(transport: .up)
            await outbox.nudge()
            guard beats[key] === beat, !Task.isCancelled else { return }
            if chatsHeld {
                chatsHeld = false
                for thread in openCounts.keys { run(.chat(thread)) }
            }
            await phoneAsks?.streamOpened(connection, quiet: quiet)
        case .chat(let thread):
            await store.chatOpened(thread, connection: connection)
        }
    }

    private func receive(_ message: SSEMessage, key: Key, connection: Int, beat: Heartbeat) async {
        guard beats[key] === beat, !Task.isCancelled else { return }
        if message.event == "phone_ask_ready" {
            if key == .list { await phoneAsks?.notice() }
            return
        }
        let frame: StreamFrame = readFrame(message)
        if key == .list, frame == .resync { await phoneAsks?.notice() }
        await apply(frame, key: key, connection: connection)
    }

    private func broke(_ key: Key, connection: Int) async {
        switch key {
        case .list: await store.listBroke(connection)
        case .chat(let thread): await store.chatBroke(thread, connection: connection)
        }
    }

    /// A refused key or an old daemon (one with no `/api/proof` too) halt every stream; an address
    /// that did not prove it holds this phone's key is `.unproven`, asked again by the loop; `nil` for any other failure.
    private func halt(on error: DaemonRequestError) async -> Ending? {
        if case .unproven = error {
            await store.set(transport: .notYourDot)
            return .unproven
        }
        if case .daemonTooOld = error {
            await halt(saying: .daemonTooOld)
            return .halted
        }
        guard let code: Int = error.statusCode else { return nil }
        if code == 401 || code == 403 {
            await halt(saying: .keyRefused)
            return .halted
        }
        if code == 404, case .status(let path, _, _) = error, path == "/api/threads/stream" || path == "/api/status" {
            await halt(saying: .daemonTooOld)
            return .halted
        }
        return nil
    }

    private func viewAfterMissingStream(_ thread: String) async -> Ending {
        await readView(thread)
        return await store.chat(thread)?.freshness == .deleted ? .gone : .ended(upFor: 0)
    }

    /// Count all data, including comments and partial lines, as activity. Parse the network's chunks directly.
    private static func read(
        _ chunks: AsyncThrowingStream<ThreadWireChunk, any Error>, beat: Heartbeat, clock: any EngineClock, path: String,
        opened: @Sendable (Bool) async -> Void, message: @Sendable (SSEMessage) async -> Void
    ) async -> DaemonRequestError? {
        var parser: SSEParser = SSEParser()
        do {
            for try await chunk in chunks {
                guard !Task.isCancelled else { break }
                switch chunk {
                case .opened(let quiet):
                    beat.opened(at: clock.now(), quiet: quiet)
                    await opened(quiet)
                case .data(let data):
                    beat.touch(clock.now())
                    Traffic.shared.received(data.count)
                    for parsed in parser.feed(data) {
                        guard !Task.isCancelled else { return nil }
                        await message(parsed)
                    }
                }
            }
            return nil
        } catch let error as DaemonRequestError {
            return error
        } catch {
            return .transport(path: path, underlying: (error as? URLError) ?? URLError(.unknown))
        }
    }

    /// Ends the reader once the stream was silent for the silence limit.
    private static func watch(beat: Heartbeat, clock: any EngineClock, reader: Task<DaemonRequestError?, Never>) async {
        while !Task.isCancelled {
            let due: Double = beat.deadline - clock.now()
            if due <= 0 {
                reader.cancel()
                return
            }
            do {
                try await clock.sleep(seconds: due)
            } catch {
                return
            }
        }
    }

    // MARK: Frames and effects

    private func apply(_ frame: StreamFrame, key: Key, connection: Int) async {
        switch key {
        case .list:
            await perform(await store.listFrame(frame, connection: connection))
            await seeOpenChats()
        case .chat(let thread):
            if case .event(let event) = frame { warnAboutMalformedPage(event) }
            perform(await store.chatFrame(thread, frame, connection: connection))
        }
    }

    private func warnAboutMalformedPage(_ event: EventRecord) {
        if event.kind == "page_shown", ShownPage(event: event) == nil {
            logger.warning("Malformed shown-page reference event_id=\(event.id, privacy: .public)")
        }
    }

    private func perform(_ effects: [ListEffect]) async {
        guard !isStopped else { return }
        for effect in effects {
            switch effect {
            case .readList: spawn { [weak self] in await self?.readList() }
            // A new chat waits for a live list: it goes now rather than at its next look. Only the read that made the list
            // live asks this, once (issue 1865): a read of a list already live would cut short the wait after a failed
            // sending, and the doing would go again at once, as often as chats change.
            case .wakeOutbox: await outbox.nudge()
            }
        }
    }

    private func perform(_ effects: [SyncEffect]) {
        guard !isStopped else { return }
        for effect in effects {
            switch effect {
            case .readView(let thread): spawn { [weak self] in await self?.readView(thread) }
            case .closeStream(let thread): end(.chat(thread))
            }
        }
    }

    /// Marks seen on the Mac the chats open on the phone whose row says unread (`PATCH {seen: true}`, as the web's
    /// sidebar does), so they leave "unread" in the list, and the tasks open on it whose view says unread (item 2756: no
    /// row holds a lane, its chat's row carries it); never while the app is away from the screen. A mark that fails is
    /// tried again at the list's next look.
    private func seeOpenChats() async {
        guard !isStopped, backgroundAt == nil, !offScreen else { return }
        let picture: EngineSnapshot = await store.snapshot
        guard !isStopped else { return }
        let rows: [(String, Int)] = chatsToMarkSeen(rows: picture.list.rows, open: Set(picture.chats.keys), sent: seenSent).map {
            ($0.summary.id, $0.revision)
        }
        let lanes: [(String, Int)] = picture.chats.values.flatMap { chat in
            chat.view.map { view in lanesToMarkSeen(view).filter { seenSent[$0] != view.revision }.map { ($0, view.revision) } } ?? []
        }
        for (thread, revision) in rows + lanes {
            guard !keptUnread.contains(thread), seenSent[thread] != revision else { continue }
            seenSent[thread] = revision
            let previous = automaticSeen[thread]?.write
            let id: UUID = UUID()
            let write = Task {
                // A later revision must still be written if it arrived during the previous write.
                await previous?.value
                defer {
                    if automaticSeen[thread]?.revision == revision { automaticSeen[thread] = nil }
                    tasks[id] = nil
                }
                guard !isStopped, !Task.isCancelled else { return }
                do throws(DaemonRequestError) {
                    try await api.markSeen(thread: thread)
                } catch {
                    if !isStopped, !Task.isCancelled {
                        logger.warning("a chat could not be marked seen thread=\(thread, privacy: .public) error=\(error.description, privacy: .public)")
                    }
                    if seenSent[thread] == revision { seenSent[thread] = nil }
                }
            }
            tasks[id] = write
            automaticSeen[thread] = (revision, write)
        }
    }

    /// Picking the chat behind its own sheet is also an open, even though its view never left the screen.
    public func pickedChat(_ thread: String) async {
        if keptUnread.remove(thread) != nil { await seeOpenChats() }
    }

    /// Read the shared list after the writes, without waiting for the stream to deliver a change. If a later
    /// task refuses its mark, the list still reflects the writes the Mac accepted.
    public func applyChatReadMark(_ mark: ChatReadMark) async throws(DaemonRequestError) {
        do throws(DaemonRequestError) {
            switch mark {
            case .unread(let thread):
                if openCounts[thread] != nil { keptUnread.insert(thread) }
                await automaticSeen[thread]?.write.value
                try await api.markSeen(thread: thread, seen: false)
            case .read(let threads):
                for thread in threads {
                    try await api.markSeen(thread: thread)
                    keptUnread.remove(thread)
                }
            }
        } catch {
            if case .unread(let thread) = mark { keptUnread.remove(thread) }
            await readList()
            throw error
        }
        await readList()
    }

    /// How many of the newest chats the list asks the Mac for: its own 100 until the owner asks for more (item 2983).
    private var listLimit: Int? = nil

    /// The limit of the read the list shows now, `nil` before the first and for the Mac's own.
    private var listLimitShown: Int? = nil

    /// The list asks for the newest `limit` chats from now on, and reads again at once ("Show more" of the chats list).
    public func showMoreChats(limit: Int) {
        guard !isStopped, limit != listLimit else { return }
        listLimit = limit
        spawn { [weak self] in await self?.readList() }
    }

    private func readList() async {
        guard !isStopped, !Task.isCancelled else { return }
        let connection: Int = await store.listAsked()
        guard !isStopped, !Task.isCancelled else { return }
        do {
            let limit: Int? = listLimit
            let view: ThreadsView = try await api.threadsView(limit: limit)
            // A read stopped on the wire leaves the store and its cache as they are (item 3606).
            guard !isStopped, !Task.isCancelled else { return }
            // A read asked before "Show more" and answered after its list came would take the new chats away (item 3666).
            if limit != listLimit, listLimitShown == listLimit { return }
            // The list's end says whether this read is what made it live, and wakes the outbox then (issue 1865): a resync
            // may have put it into syncing while this read was on the wire, though the list was live before it. An
            // answer of a connection the list has left is dropped whole, its success counted for nothing (item 3968).
            guard let effects: [ListEffect] = await store.listLoaded(view, connection: connection) else { return }
            listFailures = 0
            listLimitShown = limit
            guard !isStopped, !Task.isCancelled else { return }
            await perform(effects)
            await seeOpenChats()
        } catch {
            guard !isStopped, !Task.isCancelled else { return }
            // A failure of a connection the list has left halts and retries nothing of the new one (item 3968).
            guard await store.listFailed(connection) else { return }
            logger.warning("list read failed error=\(error.description, privacy: .public)")
            // A refused key is never asked again by a clock, the one an earlier failure started included (item 3843).
            var refused: Bool = error.statusCode == 401 || error.statusCode == 403
            if case .unproven = error { refused = true }
            if refused { listFailures = 0 }
            // The list's own loop asks the address again (item 2957); this read says why the list is not live meanwhile.
            if case .unproven = error { await store.set(transport: .notYourDot) }
            if case .daemonTooOld = error { await halt(saying: .daemonTooOld) }
            if error.statusCode == 404 { await halt(saying: .daemonTooOld) }
            if !refused { readListAgain() }
        }
    }

    /// A list read that failed while the list's stream stays open is tried again with the streams' backoff (item 3709):
    /// no stream would ask for it before the next change. A stream that opens again reads the list itself.
    private func readListAgain() {
        listFailures += 1
        let failures: Int = listFailures
        guard let beat: Heartbeat = beats[.list], listRetry !== beat else { return }
        listRetry = beat
        spawn { [weak self] in await self?.retryList(after: failures, on: beat) }
    }

    private func retryList(after failures: Int, on beat: Heartbeat) async {
        let seen: Int = await waker.current
        await waker.wait(seconds: reconnectWait(attempt: failures, jitter: jitter()), clock: clock, seen: seen)
        if listRetry === beat { listRetry = nil }
        guard !isStopped, !Task.isCancelled, beats[.list] === beat, listFailures > 0 else { return }
        await readList()
    }

    /// Reads a chat's view; a read that fails while the chat is open is tried again with the streams' backoff.
    private func readView(_ thread: String) async {
        guard !isStopped, !Task.isCancelled else { return }
        guard let connection: Int = await store.chatViewAsked(thread) else { return }
        guard !isStopped, !Task.isCancelled else { return }
        do {
            let view: ThreadView = try await api.threadView(thread, tail: Self.tail)
            guard !isStopped, !Task.isCancelled else { return }
            for event in view.shownEvents ?? view.newestEvents { warnAboutMalformedPage(event) }
            // An answer of a connection the chat has left is dropped whole, its success counted for nothing (item 3968).
            guard let effects: [SyncEffect] = await store.chatViewLoaded(thread, view: view, connection: connection) else { return }
            viewFailures[thread] = nil
            guard !isStopped, !Task.isCancelled else { return }
            perform(effects)
            // A task on screen is seen once a view says that its end was not (item 2756).
            if !lanesToMarkSeen(view).isEmpty { await seeOpenChats() }
        } catch {
            guard !isStopped, !Task.isCancelled else { return }
            let missing: Bool = error.statusCode == 404
            // A failure of a connection the chat has left — its 404 included — closes and retries nothing (item 3968).
            guard let effects: [SyncEffect] = await store.chatViewFailed(thread, missing: missing, connection: connection) else { return }
            logger.warning("view read failed thread=\(thread, privacy: .public) error=\(error.description, privacy: .public)")
            guard !isStopped, !Task.isCancelled else { return }
            perform(effects)
            // The chat's stream asks the address again and reads the view once it proves itself (item 2957).
            if case .unproven = error { return }
            if case .daemonTooOld = error { return }
            if missing || error.statusCode == 401 || error.statusCode == 403 { return }
            let failures: Int = (viewFailures[thread] ?? 0) + 1
            viewFailures[thread] = failures
            let seen: Int = await waker.current
            await waker.wait(seconds: reconnectWait(attempt: failures, jitter: jitter()), clock: clock, seen: seen)
            // A stream opened since has read the view itself (`ChatReducer.opening`), so this read is not made again: the
            // tries made while the Mac was away would each read it once more after the return (item 4258).
            guard await store.chat(thread)?.marks.connection == connection else { return }
            guard !isStopped, !Task.isCancelled, loops[.chat(thread)] != nil, beats[.chat(thread)] != nil else { return }
            await readView(thread)
        }
    }
}

/// When a stream last said anything, shared by its reader and its watchdog.
final class Heartbeat: Sendable {
    private struct Held {
        var at: Double
        var openedAt: Double?
        var limit: Double = StreamRules.silenceLimit
    }

    private let held: Mutex<Held>

    init(last: Double) {
        held = Mutex(Held(at: last, openedAt: nil))
    }

    var last: Double { held.withLock { $0.at } }
    var began: Double? { held.withLock { $0.openedAt } }
    var deadline: Double { held.withLock { $0.at + $0.limit } }

    func opened(at now: Double, quiet: Bool) {
        held.withLock {
            $0.openedAt = now
            $0.at = now
            $0.limit = quiet ? StreamRules.quietSilenceLimit : StreamRules.silenceLimit
        }
    }

    func touch(_ now: Double) { held.withLock { $0.at = max($0.at, now) } }
}
