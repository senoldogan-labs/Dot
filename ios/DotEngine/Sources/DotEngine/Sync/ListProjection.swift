import Foundation

/// The chat list as the engine holds it: the rows of `GET /api/threads/view`, kept current by the list's stream
/// (lifecycle kinds + `thread_changed`). The list is live once its view was read on the stream's present connection, at
/// the revision the stream's `synchronized` named or a later one (item 3709); a Mac from before that frame names none.
public struct ListProjection: Codable, Sendable, Equatable {
    public internal(set) var rows: [ThreadRow]
    public internal(set) var revision: Int?
    public internal(set) var freshness: Freshness
    public internal(set) var marks: SyncMarks
    /// Chats told deleted, at the revision they were told at: an older view read meanwhile does not bring them back.
    public internal(set) var deleted: [String: Int]

    public init() {
        rows = []
        revision = nil
        freshness = .empty
        marks = .none
        deleted = [:]
    }

    /// A list drawn from rows with no stream behind it (the debug build's fixtures).
    public static func drawn(rows: [ThreadRow]) -> ListProjection {
        var list: ListProjection = ListProjection()
        list.rows = rows
        list.freshness = .live
        return list
    }

    /// The list without the chats `gone` names (pure): what a delete on its way hides.
    public func hiding(_ gone: Set<String>) -> ListProjection {
        guard !gone.isEmpty else { return self }
        var next: ListProjection = self
        next.rows.removeAll { gone.contains($0.summary.id) }
        return next
    }

    /// The rows in the list's order: pinned first, then by the newest run.
    public var ordered: [ThreadRow] {
        rows.sorted { left, right in
            let leftPin: Double = left.summary.pinnedAt ?? 0
            let rightPin: Double = right.summary.pinnedAt ?? 0
            if (leftPin > 0) != (rightPin > 0) { return leftPin > 0 }
            if leftPin != rightPin { return leftPin > rightPin }
            return left.summary.latestCreatedAt > right.summary.latestCreatedAt
        }
    }

    /// Whether the rows are from before the stream's `synchronized` (item 3709).
    var isBehind: Bool { marks.synchronizedRevision.map { (revision ?? -1) < $0 } ?? false }

    /// How many chats wait on the owner (the Chats badge and the Needs-you section, one source, review S1): the
    /// same rule as `waitingCount` (item 3590).
    public var needsYou: Int { waitingCount(rows: rows) }
}

/// What a step of the list's reducer asks of the edges.
public enum ListEffect: Sendable, Equatable {
    case readList
    /// The read made the list live: a new chat that waited for it goes now, once (issue 1865).
    case wakeOutbox
}

public enum ListReducer {
    public static func restored(_ cached: ListProjection) -> ListProjection {
        var next: ListProjection = cached
        next.marks = .none
        next.freshness = cached.rows.isEmpty && cached.revision == nil ? .empty : .cached
        return next
    }

    /// A new connection of the stream is being opened, on the number the store issued for it (`SyncStore` never issues
    /// one again, so a read asked before a reset cannot land on this connection, item 3968).
    public static func opening(_ state: ListProjection, connection: Int) -> (ListProjection, [ListEffect]) {
        var next: ListProjection = state
        next.marks.connection = connection
        next.marks.streamOpen = false
        next.marks.viewConnection = nil
        next.marks.synchronizedRevision = nil
        // A read of the connection before is not this one's: its answer is dropped (`loaded`, `failed`), so it
        // neither holds this connection's read back nor leaves one owed that nothing would discharge (item 3968).
        next.marks.viewInFlight = false
        next.marks.viewOwed = false
        if next.freshness == .live { next.freshness = .syncing }
        return ask(next)
    }

    public static func opened(_ state: ListProjection, connection: Int) -> ListProjection {
        guard connection == state.marks.connection else { return state }
        var next: ListProjection = state
        next.marks.streamOpen = true
        if next.freshness == .cached { next.freshness = .syncing }
        return settle(next).0
    }

    public static func broke(_ state: ListProjection, connection: Int) -> ListProjection {
        guard connection == state.marks.connection else { return state }
        var next: ListProjection = state
        next.marks.streamOpen = false
        next.freshness = state.revision == nil ? .empty : .cached
        return next
    }

    public static func asked(_ state: ListProjection) -> ListProjection {
        var next: ListProjection = state
        next.marks.viewInFlight = true
        next.marks.viewOwed = false
        return next
    }

    public static func loaded(_ state: ListProjection, view: ThreadsView, connection: Int) -> (ListProjection, [ListEffect]) {
        // An answer asked on an earlier connection says nothing of this one, however new its revision (item 3968).
        guard connection == state.marks.connection else { return (state, []) }
        var next: ListProjection = state
        next.marks.viewInFlight = false
        if let held: Int = state.revision, held > view.revision {
            return woken(state, settle(next))
        }
        next.rows = view.threads.filter { row in
            guard let at: Int = next.deleted[row.summary.id] else { return true }
            return row.revision > at
        }
        next.revision = view.revision
        next.marks.viewConnection = connection
        if next.freshness == .empty { next.freshness = .cached }
        return woken(state, settle(next))
    }

    /// A read's effects, with the outbox's wake when this read is what made the list live (issue 1865): a same-connection
    /// resync can put the list into syncing while the read is on the wire, though it was live before it, so what the
    /// response did, not the list before the read, says whether a new chat may go. The read that finds the list live wakes
    /// nothing: every chat's change asks a read, and each would cut short the wait after a failed sending.
    static func woken(_ before: ListProjection, _ settled: (ListProjection, [ListEffect])) -> (ListProjection, [ListEffect]) {
        guard before.freshness != .live, settled.0.freshness == .live else { return settled }
        return (settled.0, settled.1 + [.wakeOutbox])
    }

    /// Chats this phone deleted, as the Mac answered (pure): out of the list, and kept out of a read of the list whose
    /// row is no newer than the one held, as a deletion the stream told is (item 1964).
    public static func deletedHere(_ state: ListProjection, threads: [String]) -> ListProjection {
        var next: ListProjection = state
        for thread in threads {
            let held: Int = next.rows.first { $0.summary.id == thread }?.revision ?? 0
            next.deleted[thread] = max(next.deleted[thread] ?? 0, held)
        }
        let gone: Set<String> = Set(threads)
        next.rows.removeAll { gone.contains($0.summary.id) }
        return next
    }

    /// The read asked on `connection` failed; an earlier connection's failure ends nothing of this one (item 3968).
    public static func failed(_ state: ListProjection, connection: Int) -> ListProjection {
        guard connection == state.marks.connection else { return state }
        var next: ListProjection = state
        next.marks.viewInFlight = false
        return next
    }

    public static func frame(_ state: ListProjection, _ frame: StreamFrame, connection: Int) -> (ListProjection, [ListEffect]) {
        guard connection == state.marks.connection else { return (state, []) }
        var next: ListProjection = state
        switch frame {
        case .threadChanged(let change):
            if change.deleted {
                next.rows.removeAll { $0.summary.id == change.threadId }
                next.deleted[change.threadId] = change.revision
                // The list holds the daemon's newest chats only: one that went leaves room for an older one, which a read
                // brings in (item 1965: after deleting every chat it saw, the list said "No chats yet" while the Mac held
                // older ones).
                return ask(next)
            }
            if let row: ThreadRow = next.rows.first(where: { $0.summary.id == change.threadId }), row.revision == change.revision {
                return (next, [])
            }
            // The stream's first word already covers it, and the read on its way is held to that word (item 3843).
            if next.marks.viewInFlight, next.isBehind, change.revision <= next.marks.synchronizedRevision ?? -1 {
                return (next, [])
            }
            return ask(next)
        case .resync, .defect:
            if next.freshness == .live { next.freshness = .syncing }
            return ask(next)
        case .synchronized(let synced):
            // A chat that changed between the list's read and the stream's start was told on no stream (item 3709).
            next.marks.synchronizedRevision = synced.revision
            guard next.isBehind else { return (next, []) }
            if next.freshness == .live { next.freshness = .syncing }
            // The read on its way says whether it is behind when it ends (`settle`).
            return next.marks.viewInFlight ? (next, []) : ask(next)
        case .event, .delta, .live, .historySent:
            // A run queued, started or ended moves its chat's revision too: the `thread_changed` that follows says it.
            return (state, [])
        }
    }

    /// Whether a frame of the list's stream tells a lifecycle event (a run, an ask, a draft, a queue): not a chat's
    /// change, a resync, a keepalive's defect or words. Pure.
    public static func isLifecycle(_ frame: StreamFrame) -> Bool {
        switch frame {
        case .event, .live: true
        case .threadChanged, .resync, .defect, .delta, .synchronized, .historySent: false
        }
    }

    static func settle(_ state: ListProjection) -> (ListProjection, [ListEffect]) {
        var next: ListProjection = state
        let read: Bool = next.marks.viewConnection == next.marks.connection && next.revision != nil
        if next.marks.streamOpen, read, !next.isBehind { next.freshness = .live }
        if next.marks.viewOwed || (read && next.isBehind), !next.marks.viewInFlight {
            next.marks.viewOwed = false
            return (next, [.readList])
        }
        return (next, [])
    }

    static func ask(_ state: ListProjection) -> (ListProjection, [ListEffect]) {
        var next: ListProjection = state
        if next.marks.viewInFlight {
            next.marks.viewOwed = true
            return (next, [])
        }
        return (next, [.readList])
    }
}

/// The one mark the chat menu can change. A task's unseen end contributes to its chat's dot.
public enum ChatReadMark: Equatable, Sendable {
    case read([String])
    case unread(String)
}

public func chatReadMark(_ chat: ThreadSummary) -> ChatReadMark? {
    if chat.hasUnread {
        return .read((chat.unreadTasks ?? []) + (chat.unread ? [chat.id] : []))
    }
    switch chat.latestStatus {
    case "done", "cancelled", "failed": return .unread(chat.id)
    default: return nil // The Mac only calls a chat unread when its latest run has ended.
    }
}

/// The chats to mark seen on the Mac (item 1905): those open on the phone whose row says unread, each once per revision
/// of its row (`sent` holds the revision each was last marked at), as the web's sidebar marks its open chat (pure).
public func chatsToMarkSeen(rows: [ThreadRow], open: Set<String>, sent: [String: Int]) -> [ThreadRow] {
    rows.filter { open.contains($0.summary.id) && $0.summary.unread && sent[$0.summary.id] != $0.revision }
}
