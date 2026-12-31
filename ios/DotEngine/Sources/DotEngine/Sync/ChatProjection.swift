import Foundation

/// How current a picture is (plan §5, §9). `live` only when the view was read after the stream opened AND the stream
/// said `synchronized`; a picture never goes back to `empty` once it holds something.
public enum Freshness: String, Codable, Sendable, Equatable {
    /// Nothing held yet.
    case empty
    /// What a cache or an earlier connection holds; not known to be current.
    case cached
    /// A stream is open and the view is being caught up.
    case syncing
    case live
    /// The chat was deleted (a `thread_changed` with `deleted`, or a 404 on its view).
    case deleted
}

/// The two facts that decide whether a live reply still belongs to an open step. Stored IDs can arrive out of order.
struct StoredReplyBounds: Sendable, Equatable {
    var finished = false
    var lastStep: Int?

    mutating func record(_ event: EventRecord) {
        switch event.kind {
        case "run_finished": finished = true
        case "assistant":
            let step = event.data["step"]?.int ?? -1
            lastStep = max(lastStep ?? step, step)
        default: break
        }
    }
}

/// A run's stored events, one per id, in id order. Ids are one order for all runs but are not told in that order (a
/// `dotx` run is relayed late, two runs stored at once may come the other way round), so a late event with a lower id
/// is still taken: dedupe by id, never `id <= cursor` (plan §9).
public struct RunTimeline: Codable, Sendable, Equatable {
    public private(set) var events: [EventRecord]
    public private(set) var ids: Set<Int>
    /// How far the stream has come while events are missing between it and the newest ones, which a view brought first
    /// (item 4248); `nil` when none is.
    private var missingAfter: Int?
    /// The first event a cut view brought of a run at rest of which nothing was held (item 4252): one the stream sends
    /// from before it says that the stream does send the run. Not kept in the copy: by then the stream has begun or not.
    private var tailFrom: Int?
    /// The newest event of the run the stream sent while it sends the older ones after the newest (item 4445), `nil` when
    /// it does not. An event then says nothing of what is missing before it: the stream says itself how far it came. Of
    /// one connection only, so never kept in the copy.
    private var fillingBelow: Int?
    /// The first event after the missing ones, of a run opened at its end with nothing held before them (item 4445).
    /// Kept in the copy: a chat opened again draws the same steps until none is missing.
    private var gapEnds: Int?
    private(set) var replyBounds = StoredReplyBounds()

    private enum CodingKeys: String, CodingKey { case events, ids, missingAfter, gapEnds }

    public init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        events = try values.decode([EventRecord].self, forKey: .events)
        ids = try values.decode(Set<Int>.self, forKey: .ids)
        missingAfter = try values.decodeIfPresent(Int.self, forKey: .missingAfter)
        gapEnds = try values.decodeIfPresent(Int.self, forKey: .gapEnds)
        // The cache keeps events and skipped IDs, not a second version of what the events say.
        for event in events { replyBounds.record(event) }
    }

    public init() {
        events = []
        ids = []
    }

    /// The newest event id held; 0 for none.
    public var newest: Int { events.last?.id ?? 0 }

    /// The run's cursor for the stream: the newest id with nothing missing before it.
    public var cursor: Int { missingAfter ?? newest }

    /// Whether the stream is asked for the run: it holds events, or lacks all that came before a view's newest ones.
    public var isFollowed: Bool { cursor > 0 || missingAfter != nil }

    /// The timeline once the stream sent `id`: nothing up to it is missing.
    public func followed(to id: Int) -> RunTimeline {
        if let below: Int = fillingBelow {
            guard id > below else { return self }
            var next: RunTimeline = self
            next.fillingBelow = id
            if missingAfter == 0, gapEnds == nil { next.gapEnds = id }
            return next
        }
        guard missingAfter.map({ id > $0 }) ?? tailFrom.map({ id < $0 }) ?? false else { return self }
        var next: RunTimeline = self
        next.missingAfter = id < newest ? id : nil
        if next.missingAfter == nil { next.gapEnds = nil }
        next.tailFrom = nil
        return next
    }

    /// Whether the stream still sends older events of the run.
    var isFilling: Bool { fillingBelow != nil }

    /// The timeline once the stream said that it sent the older events up to `id` and goes on with them; `nil` once it
    /// sent them all: then only what a view brought from past the stream's own newest event may have a gap before it.
    func filled(to id: Int?) -> RunTimeline {
        var next: RunTimeline = self
        next.tailFrom = nil
        if let id {
            next.missingAfter = id
            next.fillingBelow = fillingBelow ?? id
        } else {
            next.missingAfter = fillingBelow.flatMap { $0 < newest ? $0 : nil }
            next.fillingBelow = nil
            next.gapEnds = nil
        }
        return next
    }

    /// The timeline as a new connection finds it: what the one before was sending comes no more.
    func unfilled() -> RunTimeline {
        var next: RunTimeline = self
        next.fillingBelow = nil
        return next
    }

    /// The timeline that a view's newest events, `brought`, were added to, whose cursor was `held` before; `cut` when the
    /// view left out older ones of the run. Those that begin past `held` leave the cursor there: what lies between has yet
    /// to come. Of a run at rest of which nothing was held the stream sends nothing, so nothing is waited for, unless the
    /// run was at work when the stream opened (`tailFrom`).
    public func taking(_ brought: [EventRecord], cut: Bool, after held: Int, atWork: Bool) -> RunTimeline {
        guard let first: EventRecord = brought.first, let last: EventRecord = brought.last else { return self }
        guard cut, first.id > held else { return followed(to: last.id) }
        var next: RunTimeline = self
        if held > 0 || atWork || missingAfter != nil { next.missingAfter = held } else { next.tailFrom = first.id }
        if next.missingAfter == 0 { next.gapEnds = min(gapEnds ?? first.id, first.id) }
        return next
    }

    /// Whether the run was opened at its end and steps before the ones to be read are still missing.
    var isOpenedAtItsEnd: Bool { gapEnds != nil && missingAfter != nil }

    /// The timeline without the older events that came before all of them had.
    func afterTheGap() -> RunTimeline {
        guard isOpenedAtItsEnd, let gapEnds else { return self }
        var next: RunTimeline = self
        next.events = events.filter { $0.id >= gapEnds }
        return next
    }

    /// The received end, even before the next view arrives. A working run does not search its event history.
    public var finishedEvent: EventRecord? {
        guard replyBounds.finished else { return nil }
        return events.last { $0.kind == "run_finished" }
    }

    /// The timeline with `event` in it; `nil` when it holds that id already.
    public func adding(_ event: EventRecord) -> RunTimeline? {
        guard event.id > 0, !ids.contains(event.id) else { return nil }
        var next: RunTimeline = self
        next.ids.insert(event.id)
        next.replyBounds.record(event)
        if let last: EventRecord = events.last, last.id > event.id {
            let at: Int = next.events.firstIndex { $0.id > event.id } ?? next.events.count
            next.events.insert(event, at: at)
        } else {
            next.events.append(event)
        }
        return next
    }

    /// The event of `id`, found by a binary search of the events (they are in id order); `nil` when the timeline holds
    /// none of that id.
    public func event(id: Int) -> EventRecord? {
        guard ids.contains(id) else { return nil }
        var low: Int = 0
        var high: Int = events.count - 1
        while low <= high {
            let middle: Int = (low + high) / 2
            let found: Int = events[middle].id
            if found == id { return events[middle] }
            if found < id { low = middle + 1 } else { high = middle - 1 }
        }
        return nil
    }

    /// The timeline that has gone past an id it could not read: the cursor moves, nothing is drawn.
    public func skipping(_ id: Int) -> RunTimeline {
        var next: RunTimeline = followed(to: id)
        next.ids.insert(id)
        return next
    }
}

/// The marks of one connection of a chat's stream: which connection, whether `synchronized` came on it, and which view
/// read belongs to it.
public struct SyncMarks: Codable, Sendable, Equatable {
    /// The stream's connection, as the store issued it: a number is never issued again in the store's life, so a frame
    /// or a view of an older one is not taken as this one's, whatever picture replaced the one it was asked on (item 3968).
    public var connection: Int
    public var streamOpen: Bool
    /// The revision `synchronized` named on this connection; `nil` before it came.
    public var synchronizedRevision: Int?
    /// The connection the held view was asked on; `nil` when it came from the cache or an earlier connection.
    public var viewConnection: Int?
    /// A view read was asked for and has not ended.
    public var viewInFlight: Bool
    /// Another read is owed once the one under way ends (a `resync` or an unreadable frame came while it was out).
    public var viewOwed: Bool

    public static let none: SyncMarks = SyncMarks(
        connection: 0, streamOpen: false, synchronizedRevision: nil, viewConnection: nil, viewInFlight: false, viewOwed: false)
}

/// What a step of the reducer asks the edges to do.
public enum SyncEffect: Sendable, Equatable {
    /// Read the chat's view (one call, `GET /api/threads/{id}/view`).
    case readView(thread: String)
    /// The chat is gone: close its stream.
    case closeStream(thread: String)
}

/// Evidence from this connection only. A reset leaves a timestamp fence, not evidence that the retry is active.
struct StreamActivity: Sendable, Equatable {
    let ts: Double
    let step: Int?
    let work: WorkNow?
}

/// One open chat as the engine holds it: the view (small state at a revision), each run's events with its cursor, the
/// words being written of each run's open step, and how current it all is.
public struct ChatProjection: Codable, Sendable, Equatable {
    public let threadId: String
    public internal(set) var view: ThreadView?
    public internal(set) var runs: [String: RunTimeline]
    /// The words being written of a run's open step (id-0 deltas), by run id: shown until the step's stored event comes.
    public internal(set) var writing: [String: String]
    /// The thinking of a run's open step as the model writes it (id-0 `thinking` deltas), by run id: the step's stored
    /// `assistant` event keeps it from then on. Live only: never cached.
    public internal(set) var thinking: [String: LiveThought] = [:]
    /// The step whose model writes a tool call now, by run id (id-0 `tool_preparation` events, item 4008): a long file or
    /// command takes a minute to write, with nothing else to show. The sign's end may be lost on the way, so whatever
    /// the run does next ends it too. Live only: never cached.
    public internal(set) var preparing: [String: Int] = [:]
    /// The step whose model call waits now, and why, by run id (id-0 `model_call_wait` events, item 3892): for a free
    /// place of its provider or for its next try. Told only once the wait has lasted a few seconds; its end may be
    /// lost on the way, so whatever the run does next ends it too. Live only: never cached, and a chat opened during
    /// a wait sees nothing of it until the next sign.
    public internal(set) var callWait: [String: CallWait] = [:]
    /// The end of what each command at work printed so far (id-0 `tool_output` events, item 4021), by run id and the
    /// call's id: its stored `tool_result` has the whole. Live only: never cached.
    public internal(set) var printing: [String: [String: String]] = [:]
    /// The newest nonblank text, thinking, or reset delta from an open step. Never restored from the cache.
    var streamActivity: [String: StreamActivity] = [:]
    /// The owner's spoken line of a Talk call as the Mac writes it down (item 2886), by run id: a run no model works,
    /// whose goal the line settles into (id-0 `heard` events, the whole line so far each). The chat shows it in place of
    /// the run's goal until the run ends. Live only: never cached.
    public internal(set) var heard: [String: HeardLine] = [:]
    public internal(set) var freshness: Freshness
    public internal(set) var marks: SyncMarks
    /// How many frames could not be read (the chat says some steps could not be shown).
    public internal(set) var unreadable: Int
    /// The newest revision the stream told (`thread_changed`, `synchronized`).
    public internal(set) var toldRevision: Int?
    /// The chat's runs before the view's window that "Load earlier activity" read, oldest first (helpers' runs among
    /// them, as the view's are). Never cached: a chat opens again with its newest page.
    public internal(set) var earlier: [RunRecord] = []
    /// Whether runs are left before `earlier`; `nil` until a page was read, when the view's `older` says it.
    public internal(set) var earlierLeft: Bool?
    /// The tasks' runs of those pages and what the pages' runs showed (item 4045); never cached, as `earlier` is not.
    public internal(set) var earlierLanes: [RunRecord] = []
    public internal(set) var earlierShown: [EventRecord] = []

    /// Whether the picture is live with every step in it: a chat is live while older steps of a long task still come.
    public var isWhole: Bool { freshness == .live && !runs.values.contains(where: \.isFilling) }

    /// The run at the chat's end whose older steps still come, when the chat was opened at its newest ones (item 4445).
    public var runOpenedAtItsEnd: String? {
        view?.newest.map(\.run.id).flatMap { runs[$0]?.isOpenedAtItsEnd == true ? $0 : nil }
    }

    /// The chat as it is read while older steps still come: those that came wait until none is missing, as each would
    /// push what the owner reads down.
    public var readable: ChatProjection {
        guard let run: String = runOpenedAtItsEnd, let timeline: RunTimeline = runs[run] else { return self }
        var next: ChatProjection = self
        next.runs[run] = timeline.afterTheGap()
        return next
    }

    /// Whether a page from before the view's window is held.
    var holdsEarlier: Bool { !earlier.isEmpty || !earlierLanes.isEmpty }

    /// Whether the chat has runs before those held: the transcript offers "Load earlier activity".
    public var hasEarlier: Bool { earlierLeft ?? view?.older ?? false }

    /// Whether the chat draws its tasks itself (item 4045): the daemon tells their runs, and this is no task's own view.
    public var drawsTasks: Bool { view?.laneRuns != nil && view?.thread.laneOf == nil }

    /// The runs of the chat's tasks held, oldest first: one that is on two pages once, as the newer page tells it.
    public var taskRuns: [RunRecord] {
        guard drawsTasks else { return [] }
        let newest: [RunRecord] = view?.laneRuns ?? []
        let ids: Set<String> = Set(newest.map(\.id))
        return (earlierLanes.filter { !ids.contains($0.id) } + newest).sorted { $0.createdAt < $1.createdAt }
    }

    /// The occupied sibling tasks of this chat. Older Macs send the task summaries but no inline lane runs.
    public var taskRunIdsAtWork: [String] {
        guard let view, view.thread.laneOf == nil else { return [] }
        // The newest task summaries also cover lanes outside the loaded window. An earlier inline run's old
        // working state cannot override its task's newer summary.
        let summaries = (view.tasks?.tasks ?? []).filter { !$0.own }
        let named = Set(summaries.map(\.threadId))
        let active = summaries.filter(taskIsActive).map(\.runId)
        return active + taskRuns.filter { $0.isActive && !named.contains($0.threadId) }.map(\.id)
    }

    /// Whether going back to before the message of `run` waits for work: a run of the chat's own, or a task begun since,
    /// which would go out of the chat while it works (item 4213). The Mac refuses it then; an older task stays.
    public func rewindWaits(for run: RunRecord) -> Bool {
        let atWork = Set(taskRunIdsAtWork)
        return view?.runs.contains(where: \.isActive) ?? false
            || taskRuns.contains { atWork.contains($0.id) && $0.createdAt >= run.createdAt }
    }

    /// Whether a task of the chat works: Stop then has something to stop, though no run of the chat's own works.
    public var taskWorks: Bool { !taskRunIdsAtWork.isEmpty }

    /// The run `id` of the chat or of a task of it, as far as it is held.
    public func heldRun(_ id: String) -> RunRecord? { heldRuns.first { $0.id == id } ?? taskRuns.first { $0.id == id } }

    /// What the held runs showed in the conversation, the pages read before the window among them.
    public var shownEvents: [EventRecord] {
        let newest: [EventRecord] = view?.shownEvents ?? []
        guard !earlierShown.isEmpty else { return newest }
        let ids: Set<Int> = Set(newest.map(\.id))
        return earlierShown.filter { !ids.contains($0.id) } + newest
    }

    /// When the oldest run held began: the page before it is read from then.
    public var oldestHeld: Double? { oldestHeldRun?.createdAt }

    /// The oldest run held: the page before it is read from the token the daemon gave it, so runs begun at the
    /// same instant as it are read too (item 3636).
    public var oldestHeldRun: RunRecord? { earlier.first ?? view?.runs.first }

    /// Every run held, oldest first: the pages read before the view's window, then the window.
    public var heldRuns: [RunRecord] { earlier + (view?.runs ?? []) }

    enum CodingKeys: String, CodingKey {
        case threadId, view, runs, writing, freshness, marks, unreadable, toldRevision
    }

    public init(threadId: String) {
        self.threadId = threadId
        view = nil
        runs = [:]
        writing = [:]
        freshness = .empty
        marks = .none
        unreadable = 0
        toldRevision = nil
    }

    /// A chat drawn from a view and stored events with no stream behind it, in the given freshness: the debug build's
    /// fixtures (the screenshot harness and the UI tests), never the engine's own path.
    public static func drawn(view: ThreadView, events: [EventRecord], freshness: Freshness) -> ChatProjection {
        var chat: ChatProjection = ChatProjection(threadId: view.thread.id)
        chat.view = ChatReducer.withoutStoppedAsks(view)
        for event in events {
            let timeline: RunTimeline = chat.runs[event.runId] ?? RunTimeline()
            chat.runs[event.runId] = timeline.adding(event) ?? timeline
        }
        chat.freshness = freshness
        return chat
    }

    /// The same chat with the words being written of `run` (a fixture's streaming answer).
    public func writing(_ words: String, run: String) -> ChatProjection {
        var next: ChatProjection = self
        next.writing[run] = words
        return next
    }

    /// The same chat with the thinking being written of `run`'s `step` (a fixture's live thinking, item 2240).
    public func thinking(_ words: String, step: Int, run: String) -> ChatProjection {
        var next: ChatProjection = self
        next.thinking[run] = LiveThought(step: step, text: words)
        return next
    }

    /// The same chat with a call being written in `run`'s `step` (a fixture's live sign, item 4008).
    public func preparing(step: Int, run: String) -> ChatProjection {
        var next: ChatProjection = self
        next.preparing[run] = step
        return next
    }

    /// The same chat with `run`'s `step` waiting for its model call (a fixture's live sign, item 3892).
    public func callWait(step: Int, reason: CallWaitReason, run: String) -> ChatProjection {
        var next: ChatProjection = self
        next.callWait[run] = CallWait(step: step, reason: reason)
        return next
    }

    /// The same chat with a command of `run` having printed `text` so far (a fixture's live output, item 4021).
    public func printing(_ text: String, call: String, run: String) -> ChatProjection {
        var next: ChatProjection = self
        next.printing[run, default: [:]][call] = text
        return next
    }

    /// The cursors the stream is opened with: of each run held, the id up to which nothing is missing (the newest 20 runs
    /// that hold events).
    public var cursors: [String: Int] {
        let held: [(String, RunTimeline)] = runs.filter(\.value.isFollowed).sorted { $0.value.newest > $1.value.newest }
        return Dictionary(uniqueKeysWithValues: held.prefix(20).map { ($0.0, $0.1.cursor) })
    }

    /// The `cursors` query of the chat's stream: `run_a:120,run_b:98`, in a stable order.
    public var cursorQuery: String {
        cursors.sorted { $0.key < $1.key }.map { "\($0.key):\($0.value)" }.joined(separator: ",")
    }

    /// The runs of the chat and its helpers the store follows.
    public var knownRunIds: Set<String> {
        var ids: Set<String> = Set(runs.keys)
        for run in view?.runs ?? [] { ids.insert(run.id) }
        for helper in view?.helpers ?? [] { ids.insert(helper.runId) }
        return ids
    }

    /// The newest event id the store holds of the chat's runs, 0 for none. Event ids only grow across every run, so a
    /// steer with a higher id came after it, whatever older run's timeline is read later (item 2107).
    public var newestEventId: Int {
        runs.values.compactMap { $0.events.map(\.id).max() }.max() ?? 0
    }

    /// Whether the copy kept of this chat would hold the same as the copy kept of `other` (item 4305): the view,
    /// the runs, how much could not be read and the newest revision told — what a copy read back is restored
    /// from. The marks belong to a connection and the words being written and the rest of the live signs are
    /// cleared on the way back (`ChatReducer.restored`), and the earlier pages are never kept, so a change in
    /// those alone is no reason to write the copy again. The whole of it is compared, at a save and nowhere
    /// else: a counter standing for "changed" could miss a way of changing the picture, and the line it lost
    /// would be lost across a restart, which is worse than any write.
    public func sameCachedCopy(as other: ChatProjection) -> Bool {
        view == other.view && runs == other.runs && unreadable == other.unreadable && toldRevision == other.toldRevision
    }
}

/// The reducer of a chat: pure functions from a projection and what happened to the next projection and the effects.
public enum ChatReducer {
    /// A projection read back from the cache: what it held is shown as `cached`, its marks belong to no connection. A
    /// copy from before item 4261 loses the runs its view cannot draw here, before its cursors open a stream.
    public static func restored(_ cached: ChatProjection) -> ChatProjection {
        var next: ChatProjection = cached
        if let view: ThreadView = cached.view { next.runs = pruned(cached, view: view) }
        next.marks = .none
        next.writing = [:]
        next.thinking = [:]
        next.preparing = [:]
        next.callWait = [:]
        next.printing = [:]
        next.streamActivity = [:]
        next.heard = [:]
        next.freshness = cached.freshness == .deleted ? .deleted : (cached.view == nil ? .empty : .cached)
        return next
    }

    /// A new connection of the stream is being opened, on the number the store issued for it (`SyncStore` never issues
    /// one again, so a read asked before a reset or a closing cannot land on this connection): the view is read beside
    /// it (plan §9, R-f #4), not after.
    public static func opening(_ state: ChatProjection, connection: Int) -> (ChatProjection, [SyncEffect]) {
        guard state.freshness != .deleted else { return (state, []) }
        var next: ChatProjection = state
        next.marks.connection = connection
        next.marks.streamOpen = false
        next.marks.synchronizedRevision = nil
        next.marks.viewConnection = nil
        // A read of the connection before is not this one's: its answer is dropped (`viewLoaded`, `viewFailed`), so
        // it neither holds this connection's read back nor leaves one owed that nothing would discharge (item 3968).
        next.marks.viewInFlight = false
        next.marks.viewOwed = false
        next.writing = [:]
        next.thinking = [:]
        next.preparing = [:]
        next.callWait = [:]
        next.printing = [:]
        next.streamActivity = [:]
        next.heard = [:]
        next.runs = state.runs.mapValues { $0.isFilling ? $0.unfilled() : $0 }
        next.freshness = state.view == nil ? .empty : .syncing
        return askView(next)
    }

    /// The stream answered (its headers came).
    public static func opened(_ state: ChatProjection, connection: Int) -> ChatProjection {
        guard connection == state.marks.connection, state.freshness != .deleted else { return state }
        var next: ChatProjection = state
        next.marks.streamOpen = true
        if next.freshness == .cached || next.freshness == .empty { next.freshness = next.view == nil ? .empty : .syncing }
        return next
    }

    /// The stream broke or was closed: what is held stays, as `cached` (transport health is told apart, plan §9).
    public static func broke(_ state: ChatProjection, connection: Int) -> ChatProjection {
        guard connection == state.marks.connection, state.freshness != .deleted else { return state }
        var next: ChatProjection = state
        next.marks.streamOpen = false
        next.marks.synchronizedRevision = nil
        next.writing = [:]
        next.thinking = [:]
        next.preparing = [:]
        next.callWait = [:]
        next.printing = [:]
        next.streamActivity = [:]
        next.heard = [:]
        next.freshness = state.view == nil ? .empty : .cached
        return next
    }

    /// A view read is going out on `connection`.
    public static func viewAsked(_ state: ChatProjection, connection: Int) -> ChatProjection {
        var next: ChatProjection = state
        next.marks.viewInFlight = true
        next.marks.viewOwed = false
        next.marks.viewConnection = nil
        _ = connection
        return next
    }

    /// The view read on `connection` came back.
    public static func viewLoaded(_ state: ChatProjection, view: ThreadView, connection: Int) -> (ChatProjection, [SyncEffect]) {
        // An answer asked on an earlier connection says nothing of this one, however new its revision (item 3968).
        guard connection == state.marks.connection, state.freshness != .deleted else { return (state, []) }
        var next: ChatProjection = state
        next.marks.viewInFlight = false
        // An older answer than the one held (two reads crossed) is not taken over a newer one.
        if let held: ThreadView = state.view, held.revision > view.revision {
            return settle(next)
        }
        next.view = withoutStoppedAsks(withoutEndedAsks(view, view.newestEvents))
        next.earlier = keptEarlier(state, view: view)
        (next.earlierLanes, next.earlierShown) = keptEarlierTasks(state, earlier: next.earlier, view: view)
        // With no page held, the view says again whether older runs are left.
        if next.earlier.isEmpty, next.earlierLanes.isEmpty { next.earlierLeft = nil }
        next.marks.viewConnection = connection
        if let newest: RunDetail = view.newest {
            var timeline: RunTimeline = next.runs[newest.run.id] ?? RunTimeline()
            let held: Int = timeline.cursor
            for event in view.newestEvents {
                if let added: RunTimeline = timeline.adding(event) {
                    timeline = added
                    // A step the view brought before the stream did ends its live words and thinking as the stream's
                    // own event would (the stream's copy then adds nothing, and so ends nothing).
                    if endsPreparing(event) { next.preparing[event.runId] = nil }
                    if endsCallWait(event) { next.callWait[event.runId] = nil }
                    endPrinting(event, in: &next)
                    if endsWriting(event) {
                        next.writing[event.runId] = nil
                        next.thinking[event.runId] = nil
                        next.streamActivity[event.runId] = nil
                        if event.kind == "run_finished" { next.heard[event.runId] = nil }
                    }
                }
                next.view = withoutStoppedRun(next.view, event: event)
            }
            next.runs[newest.run.id] = timeline.taking(
                view.newestEvents, cut: view.newestEventsCut, after: held, atWork: newest.run.isActive)
        }
        next.runs = pruned(next, view: view)
        if next.freshness == .empty { next.freshness = next.marks.streamOpen ? .syncing : .cached }
        return settle(next)
    }

    /// Whether a page asked for before the run `before` on `connection` still goes before what is held: a page of an
    /// earlier connection was read from what that one held (item 3968), and once that run is no longer the oldest held,
    /// the page may tell what a rewind took out since, or lack a run that went out of the window.
    static func takesEarlier(_ state: ChatProjection, before: String, connection: Int) -> Bool {
        connection == state.marks.connection && state.oldestHeldRun?.id == before && state.freshness != .deleted
    }

    /// A page of runs before the oldest held, `before`, came (`DaemonAPI.earlierRuns`, newest first): they go before the
    /// held ones, a run held already once; `left` whether runs are left before them (the page was full). The page is
    /// turned round before the stable sort by when each run began, so runs begun at the same instant keep the order they
    /// were made in (item 3636).
    public static func earlierLoaded(_ state: ChatProjection, runs: [RunRecord], left: Bool, before: String, connection: Int) -> ChatProjection {
        guard takesEarlier(state, before: before, connection: connection) else { return state }
        var next: ChatProjection = state
        let held: Set<String> = Set(state.heldRuns.map(\.id))
        next.earlier = runs.reversed().filter { !held.contains($0.id) }.sorted { $0.createdAt < $1.createdAt } + state.earlier
        next.earlierLeft = left
        return next
    }

    /// The same page as the view of a daemon that tells the chat's tasks (`DaemonAPI.earlierView`, item 4045): with the
    /// tasks' runs at work in its time and what its runs showed.
    public static func earlierLoaded(_ state: ChatProjection, page: ThreadView, before: String, connection: Int) -> ChatProjection {
        guard takesEarlier(state, before: before, connection: connection) else { return state }
        var next: ChatProjection = earlierLoaded(
            state, runs: page.runs.reversed(), left: page.older, before: before, connection: connection)
        let held: Set<String> = Set(state.taskRuns.map(\.id))
        next.earlierLanes = (page.laneRuns ?? []).filter { !held.contains($0.id) } + state.earlierLanes
        let shown: Set<Int> = Set(state.shownEvents.map(\.id))
        next.earlierShown = (page.shownEvents ?? []).filter { !shown.contains($0.id) } + state.earlierShown
        return next
    }

    /// The tasks' runs and the shown events of the pages before the window that a new `view` keeps, beside the runs
    /// `earlier` that it keeps (`keptEarlier`): a task's run that ended before the window begins went out of it, while
    /// one that the window lacks within its own time was rewound.
    static func keptEarlierTasks(_ state: ChatProjection, earlier: [RunRecord], view: ThreadView) -> ([RunRecord], [EventRecord]) {
        guard view.older, state.holdsEarlier else { return ([], []) }
        let inWindow: Set<String> = Set((view.laneRuns ?? []).map(\.id))
        let start: Double = view.runs.first?.createdAt ?? .infinity
        let known: Set<String> = Set(state.earlierLanes.map(\.id))
        let slid: [RunRecord] = (state.view?.laneRuns ?? []).filter { !known.contains($0.id) }
        let lanes: [RunRecord] = (state.earlierLanes + slid).filter { !inWindow.contains($0.id) && ($0.finishedAt ?? .infinity) < start }
        let kept: Set<String> = Set((earlier + lanes).map(\.id))
        return (lanes, state.shownEvents.filter { kept.contains($0.runId) })
    }

    /// The runs read before the window that a new `view` keeps: a run that went out of the window as newer ones came
    /// (it is older than the new window) joins them, so no run falls between the pages and the window; a run the window
    /// now holds again leaves them, and so does one that a rewind took out: the window holds every run since its first,
    /// and the whole chat when none is older. Nothing was read before the window: nothing is kept.
    static func keptEarlier(_ state: ChatProjection, view: ThreadView) -> [RunRecord] {
        guard view.older, state.holdsEarlier else { return [] }
        let inWindow: Set<String> = Set(view.runs.map(\.id))
        let start: Double = view.runs.first?.createdAt ?? .infinity
        let known: Set<String> = Set(state.earlier.map(\.id))
        let slid: [RunRecord] = (state.view?.runs ?? []).filter { !known.contains($0.id) }
        return (state.earlier + slid)
            .filter { !inWindow.contains($0.id) && $0.createdAt <= start }
            .sorted { $0.createdAt < $1.createdAt }
    }

    /// The view read asked on `connection` failed; `missing` when the daemon said the chat is not there (404). An
    /// earlier connection's failure — its 404 included — ends nothing of this one (item 3968).
    public static func viewFailed(_ state: ChatProjection, missing: Bool, connection: Int) -> (ChatProjection, [SyncEffect]) {
        guard connection == state.marks.connection else { return (state, []) }
        var next: ChatProjection = state
        next.marks.viewInFlight = false
        if missing {
            next.freshness = .deleted
            return (next, [.closeStream(thread: state.threadId)])
        }
        return (next, [])
    }

    /// One frame of the chat's stream on `connection`.
    public static func frame(_ state: ChatProjection, _ frame: StreamFrame, connection: Int) -> (ChatProjection, [SyncEffect]) {
        guard connection == state.marks.connection, state.freshness != .deleted else { return (state, []) }
        var next: ChatProjection = state
        switch frame {
        case .event(let event):
            let timeline: RunTimeline = next.runs[event.runId] ?? RunTimeline()
            guard let added: RunTimeline = timeline.adding(event) else {
                // One a view brought first: nothing new, but the stream has come this far.
                next.runs[event.runId] = timeline.followed(to: event.id)
                return (next, [])
            }
            next.runs[event.runId] = added.followed(to: event.id)
            // An older step of a run says nothing of what it, or a helper, does now.
            if timeline.isFilling, event.id < timeline.newest { return (next, []) }
            if endsPreparing(event) { next.preparing[event.runId] = nil }
            if endsCallWait(event) { next.callWait[event.runId] = nil }
            endPrinting(event, in: &next)
            if endsWriting(event) {
                next.writing[event.runId] = nil
                next.thinking[event.runId] = nil
                next.streamActivity[event.runId] = nil
                if event.kind == "run_finished" { next.heard[event.runId] = nil }
            }
            if let view: ThreadView = next.view, let at: Int = view.helpers.firstIndex(where: { $0.runId == event.runId }) {
                // One source for a helper's state (the lead's look at N1c): its own events move its step and, at its end,
                // its status, so the capsule never counts a helper the agents sheet shows as done.
                var helpers: [HelperView] = view.helpers
                if let step: HelperStep = helperStep(of: event) {
                    helpers[at] = helpers[at].doing(step)
                } else if event.kind == "run_finished" {
                    helpers[at] = helpers[at].ended(status: event.data["status"]?.string ?? "done", at: event.ts)
                }
                next.view = view.with(helpers: helpers)
            }
            next.view = withoutStoppedRun(next.view, event: event)
            if let view: ThreadView = next.view { next.view = withoutEndedAsks(view, [event]) }
            return (next, [])
        case .delta(let event):
            applyDelta(event, to: &next)
            return (next, [])
        case .live(let event):
            if event.kind == StreamKind.preparation {
                next.preparing = preparing(next.preparing, told: event, lookup: { next.runs[$0]?.replyBounds })
                return (next, [])
            }
            if event.kind == StreamKind.callWait {
                next.callWait = callWait(next.callWait, told: event, lookup: { next.runs[$0]?.replyBounds })
                return (next, [])
            }
            if event.kind == StreamKind.output {
                guard let call: String = event.data["call_id"]?.string, let text: String = event.data["text"]?.string,
                    !hasEnded(call, in: next.runs[event.runId])
                else { return (state, []) }
                // An empty text takes back what the call showed.
                next.printing[event.runId, default: [:]][call] = text.isEmpty ? nil : text
                return (next, [])
            }
            guard event.kind == StreamKind.heard, let line: HeardLine = heardLine(event, runs: next.runs) else { return (state, []) }
            next.heard[event.runId] = line
            return (next, [])
        case .threadChanged(let change):
            guard change.threadId == state.threadId else { return (state, []) }
            if change.deleted {
                next.freshness = .deleted
                return (next, [.closeStream(thread: state.threadId)])
            }
            next.toldRevision = max(next.toldRevision ?? change.revision, change.revision)
            if next.view?.revision == change.revision { return (next, []) }
            if next.freshness == .live { next.freshness = .syncing }
            return askView(next)
        case .synchronized(let synced):
            next.marks.synchronizedRevision = synced.revision
            next.toldRevision = max(next.toldRevision ?? synced.revision, synced.revision)
            return settle(next)
        case .historySent(let sent):
            // The end of the filling of a run that a rewind took out meanwhile brings it not back.
            guard sent.sentTo != nil || next.runs[sent.runId] != nil else { return (state, []) }
            next.runs[sent.runId] = (next.runs[sent.runId] ?? RunTimeline()).filled(to: sent.sentTo)
            return (next, [])
        case .resync:
            // What was lost may be the end of a call being written, or the call itself.
            next.preparing = [:]
            next.callWait = [:]
            next.printing = [:]
            if next.freshness == .live { next.freshness = .syncing }
            return oweView(next)
        case .defect(let id, _):
            next.unreadable += 1
            next.preparing = [:]
            next.callWait = [:]
            next.printing = [:]
            if let id, id > 0, let run: String = newestFollowedRun(next) {
                next.runs[run] = (next.runs[run] ?? RunTimeline()).skipping(id)
            }
            if next.freshness == .live { next.freshness = .syncing }
            return oweView(next)
        }
    }

    /// Whether a screen of the chat may show something else once `frame` came to `state` (item 4456). An event it holds
    /// already does not, nor an older step of a run whose newest came first: those are shown together, once the stream says
    /// that none is missing. Told one by one they drew the whole chat again some thirty times for a task of 6,000 steps.
    static func draws(_ frame: StreamFrame, on state: ChatProjection) -> Bool {
        switch frame {
        case .event(let event):
            guard let timeline: RunTimeline = state.runs[event.runId] else { return true }
            return !timeline.ids.contains(event.id) && !(timeline.isFilling && event.id < timeline.newest)
        case .historySent(let sent): return sent.sentTo == nil
        case .delta, .live, .threadChanged, .synchronized, .resync, .defect: return true
        }
    }

    // MARK: Parts

    /// Whether the picture is live now, or what is owed to make it so.
    static func settle(_ state: ChatProjection) -> (ChatProjection, [SyncEffect]) {
        var next: ChatProjection = state
        guard next.freshness != .deleted else { return (next, []) }
        guard next.marks.streamOpen, let synced: Int = next.marks.synchronizedRevision else { return (next, owedRead(&next)) }
        guard let view: ThreadView = next.view else { return askView(next) }
        let told: Int = max(synced, next.toldRevision ?? synced)
        if view.revision >= told, next.marks.viewConnection == next.marks.connection {
            next.freshness = .live
            return (next, owedRead(&next))
        }
        if view.revision < told || next.marks.viewConnection != next.marks.connection {
            return askView(next)
        }
        return (next, [])
    }

    /// A read that was owed while another was out goes once that one ended.
    private static func owedRead(_ state: inout ChatProjection) -> [SyncEffect] {
        guard state.marks.viewOwed, !state.marks.viewInFlight else { return [] }
        state.marks.viewOwed = false
        state.marks.viewInFlight = true
        return [.readView(thread: state.threadId)]
    }

    /// One read at a time, for a read a revision or a connection asks for: a read already out is not asked again, as
    /// `settle` checks its answer against the revision told (`toldRevision`) and the connection, and asks once more only
    /// when the answer is older (main's red ios run 47545942425 read a view a third time after `synchronized` came while
    /// the read beside a reopened stream was out). The read counts as out from the moment it is asked for, before the
    /// edge's task tells `viewAsked`, so a frame in between does not send a second one.
    static func askView(_ state: ChatProjection) -> (ChatProjection, [SyncEffect]) {
        guard !state.marks.viewInFlight else { return (state, []) }
        var next: ChatProjection = state
        next.marks.viewInFlight = true
        return (next, [.readView(thread: state.threadId)])
    }

    /// A read a frame without a revision asks for (`resync`, an unreadable frame): a read already out may have been
    /// answered before what the frame says was lost, so another is owed once it ends.
    static func oweView(_ state: ChatProjection) -> (ChatProjection, [SyncEffect]) {
        guard state.marks.viewInFlight else { return askView(state) }
        var next: ChatProjection = state
        next.marks.viewOwed = true
        return (next, [])
    }

    /// The view without asks of runs that stopped (`cancelled`, item 3580): a stopped run waits for nobody, also when
    /// an old view still lists its cards after a relaunch.
    static func withoutStoppedAsks(_ view: ThreadView) -> ThreadView {
        let stopped: Set<String> = Set(view.runs.filter(stoppedRun).map(\.id))
        guard !stopped.isEmpty, view.asks.contains(where: { stopped.contains($0.runId) }) else { return view }
        return view.with(asks: view.asks.filter { !stopped.contains($0.runId) })
    }

    /// The view after a stopped run's `run_finished` (item 3580): the run is `cancelled` and its asks leave the dock
    /// at once, so the capsule stops saying Waiting for you when the stopped event comes, before the view is read again.
    static func withoutStoppedRun(_ view: ThreadView?, event: EventRecord) -> ThreadView? {
        guard let view, event.kind == "run_finished", event.data["status"]?.string == "cancelled" else { return view }
        let runs: [RunRecord] = view.runs.map { run in
            run.id == event.runId
                ? run.ended(
                    "cancelled", result: event.data["result"]?.string ?? run.result, at: event.ts,
                    endReason: event.data["end_reason"]?.string)
                : run
        }
        // With Dot itself a question and a secret's card stay (item 4382); an approval goes with its run's step.
        let stays: Bool = event.data["end_reason"]?.string == "daemon_shutdown"
        let asks: [ApprovalRecord] = view.asks.filter {
            $0.runId != event.runId || (stays && ["question", "secret"].contains($0.severity))
        }
        return withoutStoppedAsks(view.with(runs: runs, asks: asks))
    }

    /// The view without the question cards that ended on `events` (item 2689): the `approval_decided` of a question,
    /// whatever its status, takes it out of the dock at once, not only when a press's own answer comes back in a view.
    /// An approval or a secret keeps its card, and its row with Dismiss, until the owner lets it go.
    static func withoutEndedAsks(_ view: ThreadView, _ events: [EventRecord]) -> ThreadView {
        let ended: Set<String> = Set(
            events.filter { $0.kind == "approval_decided" }.compactMap { $0.data["approval_id"]?.string })
        guard !ended.isEmpty,
            view.asks.contains(where: { $0.severity == "question" && ended.contains($0.id) })
        else { return view }
        return view.with(asks: view.asks.filter { $0.severity != "question" || !ended.contains($0.id) })
    }

    /// How many runs that left the window the phone keeps with their steps (item 4261): two windows more.
    static let watchedKept: Int = 40

    /// The timelines the chat still draws under `view` (item 4261): those of its runs and helpers, of its tasks and the
    /// pages read before them, of a listed run's helper, and of a run begun after all of the view's, which the stream
    /// told of first. Of the runs that left the window the newest `watchedKept` stay, as the chat has shown them; an older
    /// one goes, and comes back with the page it is on as its record, as on a phone that never saw it. An event with no
    /// `parent_run_id` is no start of a run: alone, it draws none from before.
    static func pruned(_ state: ChatProjection, view: ThreadView) -> [String: RunTimeline] {
        guard let oldest: Double = view.runs.map(\.createdAt).min(), let newest: Double = view.runs.map(\.createdAt).max()
        else { return state.runs }
        let listed: Set<String> = Set(view.runs.map(\.id)).union(view.helpers.map(\.runId))
        let paged: Set<String> = Set(((view.laneRuns ?? []) + state.earlier + state.earlierLanes).map(\.id))
        let left: [(id: String, at: Double)] = state.runs.compactMap { id, timeline in
            guard !listed.contains(id), let first: EventRecord = timeline.events.first, first.ts < oldest,
                first.data["parent_run_id"].map({ $0.string == nil }) ?? false
            else { return nil }
            return (id, first.ts)
        }
        let watched: Set<String> = Set(left.sorted { ($0.at, $0.id) > ($1.at, $1.id) }.prefix(watchedKept).map(\.id))
        return state.runs.filter { id, timeline in
            if listed.contains(id) || watched.contains(id) { return true }
            guard let first: EventRecord = timeline.events.first else { return timeline.isFilling }
            guard let parent: JSONValue = first.data["parent_run_id"] else { return paged.contains(id) && first.ts < oldest }
            if paged.contains(id) || first.ts > newest { return true }
            return parent.string.map { listed.contains($0) || paged.contains($0) || watched.contains($0) } ?? false
        }
    }

    /// The run a defect is put on: the newest that is at work, else the newest held.
    private static func newestFollowedRun(_ state: ChatProjection) -> String? {
        if let working: RunRecord = state.view?.runs.last(where: \.isActive) { return working.id }
        return state.runs.max { $0.value.newest < $1.value.newest }?.key
    }

    /// The stored events that end the words being written of their step.
    static func endsWriting(_ event: EventRecord) -> Bool {
        ["assistant", "tool_call", "run_finished"].contains(event.kind)
    }

    /// The stored events that end the sign of a call being written, should its own end be lost: the call or the reply it
    /// became, a wait for the model, a message that cuts the step short, and the run's end.
    static func endsPreparing(_ event: EventRecord) -> Bool {
        endsWriting(event) || ["model_waiting", "steer", "compacting"].contains(event.kind)
    }

    /// The stored events that end the sign of a call waiting, should its own end be lost (item 3892): the reply the
    /// wait was for, a call it became, the longer wait for the model, a message that cuts the step short, a summary
    /// under way, and the run's end, its stop among them.
    static func endsCallWait(_ event: EventRecord) -> Bool {
        endsPreparing(event)
    }

    /// A command's result has all it printed, and a run that ended prints nothing.
    private static func endPrinting(_ event: EventRecord, in next: inout ChatProjection) {
        if event.kind == "run_finished" {
            next.printing[event.runId] = nil
        } else if event.kind == "tool_result", let call: String = event.data["call_id"]?.string {
            next.printing[event.runId]?[call] = nil
        }
    }

    /// Whether `call` of a run has its result, or the run its end: the chat's view may bring either before the stream's
    /// last live text, which then says nothing new.
    private static func hasEnded(_ call: String, in timeline: RunTimeline?) -> Bool {
        guard let timeline else { return false }
        if timeline.replyBounds.finished { return true }
        // The newest of the call's own events says it, and a command at work is among the run's newest.
        let newest: EventRecord? = timeline.events.last { $0.data["call_id"]?.string == call && ["tool_call", "tool_result"].contains($0.kind) }
        return newest?.kind == "tool_result"
    }

    /// The steps whose model writes a call, once `event` told: one begins only on the run's open step, and an end that
    /// comes late does not end the sign of a newer step.
    static func preparing(
        _ current: [String: Int], told event: EventRecord, lookup: (String) -> StoredReplyBounds?
    ) -> [String: Int] {
        guard let step: Int = event.data["step"]?.int, let begins: Bool = event.data["preparing"]?.bool else { return current }
        var next: [String: Int] = current
        if begins {
            if isOpen(event, lookup: lookup) { next[event.runId] = step }
        } else if let held: Int = current[event.runId], held <= step {
            next[event.runId] = nil
        }
        return next
    }

    /// The steps whose model call waits, once `event` told (item 3892): a wait begins only on the run's open step,
    /// with one of the fixed reasons, and only the end of that same step ends it — a late end of an older step, or
    /// one of a newer step whose beginning was lost, ends nothing. Whatever the run does next ends it too
    /// (`endsCallWait`, and its words in `applyDelta`), as do a disconnect and a gap.
    static func callWait(
        _ current: [String: CallWait], told event: EventRecord, lookup: (String) -> StoredReplyBounds?
    ) -> [String: CallWait] {
        guard let step: Int = event.data["step"]?.int, let waiting: JSONValue = event.data["waiting"] else { return current }
        var next: [String: CallWait] = current
        switch waiting.string {
        case "turn", "retry":
            if isOpen(event, lookup: lookup) {
                next[event.runId] = CallWait(step: step, reason: waiting.string == "turn" ? .turn : .retry)
            }
        case nil where waiting == .null:
            if current[event.runId]?.step == step { next[event.runId] = nil }
        default:
            break
        }
        return next
    }

    /// Handle live words in stream order. The daemon clock can move backwards between two frames.
    private static func applyDelta(_ event: EventRecord, to next: inout ChatProjection) {
        guard let kind = event.data["kind"]?.string,
            kind == "reset" || ((kind == "text" || kind == "thinking") && isOpen(event, lookup: { next.runs[$0]?.replyBounds }))
        else { return }
        next.writing = writing(next.writing, delta: event)
        next.thinking = thinking(next.thinking, delta: event)
        next.preparing[event.runId] = nil
        // The step's next try is under way: its wait is over (item 3892). Another step's words end nothing.
        if next.callWait[event.runId]?.step == event.data["step"]?.int { next.callWait[event.runId] = nil }
        updateStreamActivity(event, kind: kind, in: &next)
    }

    /// Time orders evidence for the wait label only, never the owner's live text or thinking.
    private static func updateStreamActivity(_ event: EventRecord, kind: String, in next: inout ChatProjection) {
        guard event.ts >= (next.streamActivity[event.runId]?.ts ?? -Double.infinity) else { return }
        let step = event.data["step"]?.int
        if kind == "reset" {
            next.streamActivity[event.runId] = StreamActivity(ts: event.ts, step: step, work: nil)
        } else if let piece = event.data["text"]?.string, !piece.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            next.streamActivity[event.runId] = StreamActivity(ts: event.ts, step: step, work: kind == "text" ? .writing : .thinking)
        }
    }

    /// The thinking being written goes only on the open step, as the words do (`writing`); a `reset` (the step is asked
    /// again) drops it, and a step after the one held starts it again.
    static func thinking(_ current: [String: LiveThought], delta: EventRecord) -> [String: LiveThought] {
        let kind: String? = delta.data["kind"]?.string
        if kind == "reset" {
            var next: [String: LiveThought] = current
            next[delta.runId] = nil
            return next
        }
        guard kind == "thinking", let piece: String = delta.data["text"]?.string else { return current }
        let step: Int = delta.data["step"]?.int ?? 0
        var next: [String: LiveThought] = current
        let held: LiveThought? = current[delta.runId]
        next[delta.runId] = LiveThought(step: step, text: held?.step == step ? held!.text + piece : piece)
        return next
    }

    /// The owner's spoken line a `heard` event tells (item 2886), `nil` for one that is no line (no text) or whose run
    /// has ended: a late event never brings back words the run's goal says.
    static func heardLine(_ event: EventRecord, runs: [String: RunTimeline]) -> HeardLine? {
        guard let text: String = event.data["text"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return nil }
        if (runs[event.runId]?.events ?? []).contains(where: { $0.kind == "run_finished" }) { return nil }
        return HeardLine(text: text, settled: event.data["final"]?.bool ?? false)
    }

    /// Whether a delta belongs to its run's open step: the run has not ended and the step's reply is not stored.
    static func isOpen(_ delta: EventRecord, lookup: (String) -> StoredReplyBounds?) -> Bool {
        guard let bounds = lookup(delta.runId) else { return true }
        if bounds.finished { return false }
        guard let step = delta.data["step"]?.int, let lastStep = bounds.lastStep else { return true }
        return step > lastStep
    }

    /// Words being written go only on the open step (plan §9): a run that has ended, or whose step was stored, takes none.
    static func writing(_ current: [String: String], delta: EventRecord) -> [String: String] {
        guard delta.data["kind"]?.string == "text", let piece: String = delta.data["text"]?.string else {
            if delta.data["kind"]?.string == "reset" {
                var next: [String: String] = current
                next[delta.runId] = nil
                return next
            }
            return current
        }
        var next: [String: String] = current
        next[delta.runId, default: ""] += piece
        return next
    }
}

/// The owner's spoken line of a Talk call as it is written down, and whether it has settled into its final words (item 2886).
public struct HeardLine: Sendable, Equatable {
    public let text: String
    public let settled: Bool

    public init(text: String, settled: Bool) {
        self.text = text
        self.settled = settled
    }
}

/// A run's open step whose model call waits, and why (item 3892): the live sign of `model_call_wait`, held only
/// while the stream that told it stands.
public struct CallWait: Sendable, Equatable {
    public let step: Int
    public let reason: CallWaitReason

    public init(step: Int, reason: CallWaitReason) {
        self.step = step
        self.reason = reason
    }
}

/// The thinking of a run's open step while the model writes it.
public struct LiveThought: Sendable, Equatable {
    public let step: Int
    public let text: String

    public init(step: Int, text: String) {
        self.step = step
        self.text = text
    }
}
