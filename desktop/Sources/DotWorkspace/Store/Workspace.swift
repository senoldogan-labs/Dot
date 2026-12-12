import DotEngine
import Foundation
import Observation

enum Recipient: Hashable {
    case dot
    case agent(id: String, name: String)
    case team(id: String, name: String)

    var name: String {
        switch self {
        case .dot: "Dot"
        case .agent(_, let name), .team(_, let name): name
        }
    }
}

enum Destination: Hashable {
    case compose(Recipient)
    case pending(String)
    case thread(String)
    case activity
    case routines
    case agents

    var thread: String? {
        if case .thread(let id) = self { return id }
        return nil
    }
}

@MainActor @Observable
final class Draft {
    var text = ""
    var files: [URL] = []
    var mode = "auto"
    var model: String?
    var planFirst = false
    var submitting = false

    var ready: Bool {
        !submitting && (!files.isEmpty || !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
    }
}

/// The adapter for one service. The sidebar, editor and transcript subscribe to different
/// properties so that typing and the stream's word-by-word changes do not redraw each other.
@MainActor @Observable
final class Workspace {
    let engine: Engine
    var destination: Destination = .compose(.dot)
    var notice: String?
    var query = ""
    var focusRequest = 0
    var inspector = false
    var visible = true
    private(set) var rows: [ThreadRow] = []
    private(set) var transport: Transport = .connecting
    private(set) var pending: [PendingMessage] = []
    private(set) var failed: [OutboxItem] = []
    private(set) var heard = 0
    private(set) var limit = ChatListWindow.first
    private(set) var reset: DaemonReset?
    @ObservationIgnored private var drafts: [Destination: Draft] = [:]
    @ObservationIgnored private var started: [String: String] = [:]
    let present: @MainActor (String) -> Void

    init(engine: Engine, present: @escaping @MainActor (String) -> Void) {
        self.engine = engine
        self.present = present
    }

    func compose(_ recipient: Recipient) {
        query = ""
        destination = .compose(recipient)
        focusRequest += 1
    }

    func restoreEditor(from previous: Workspace) {
        drafts = previous.drafts
        destination = previous.destination
        query = previous.query
        inspector = previous.inspector
    }

    func draft(for place: Destination) -> Draft {
        if let kept = drafts[place] { return kept }
        let draft = Draft()
        drafts[place] = draft
        return draft
    }

    func listen() async {
        let updates = await engine.store.updates()
        await engine.supervisor.start()
        var lastList: ListProjection?
        for await state in updates {
            if Task.isCancelled { break }
            let shown = state.shownList
            if lastList?.rows != shown.rows {
                rows = shown.ordered.filter { $0.summary.hiddenAt == nil || needsOwner($0) }
                lastList = shown
            }
            if transport != state.transport { transport = state.transport }
            if heard != state.heard { heard = state.heard }
            let waiting = state.pendingChats
            if pending != waiting { pending = waiting }
            let failures = state.outbox.filter { $0.phase == .failed }
            if failed != failures { failed = failures }
            started = state.startedChats
            if case .pending(let key) = destination, let id = started[key] { destination = .thread(id) }
            if let thread = destination.thread, state.goneChats.contains(thread) { compose(.dot) }
            if !state.refusedDeletes.isEmpty {
                notice = state.refusedDeletes.values.joined(separator: "\n")
                await engine.store.forgetRefusedDeletes()
            }
            if state.reset != reset { reset = state.reset }
            // The store buffers only its newest snapshot. No timer runs when the stream is quiet.
            do { try await Task.sleep(for: .milliseconds(50)) } catch { break }
        }
        await engine.supervisor.stop()
        await engine.store.persistAll()
    }

    func recover(_ reset: DaemonReset) async {
        compose(.dot)
        let draft = draft(for: destination)
        draft.text = DaemonRules.draft(keeping: draft.text, adding: reset.words)
        await engine.store.resetTaken()
        await engine.store.resetSeen()
    }

    func moreChats() async {
        limit = ChatListWindow.next(after: limit)
        await engine.supervisor.showMoreChats(limit: limit)
    }

    func perform(_ action: OutboxItem.Action) async {
        do { try await engine.perform(action) }
        catch { notice = error.localizedDescription }
    }

    func send(_ draft: Draft, to target: Destination, steering run: String?) async {
        guard draft.ready else { return }
        draft.submitting = true
        defer { draft.submitting = false }
        let text = draft.text.trimmingCharacters(in: .whitespacesAndNewlines)
        let choices = ChatChoices.daemons.with(mode: draft.mode).with(model: draft.model, effort: nil)
        do {
            let files = try await attachments(at: draft.files)
            switch target {
            case .compose(let recipient):
                let key = try await start(recipient, text: text, files: files, choices: choices, plan: draft.planFirst)
                if destination == target {
                    destination = started[key].map(Destination.thread) ?? .pending(key)
                }
            case .thread(let id):
                if let run {
                    _ = try await engine.steer(text, run: run, thread: id, attachments: files)
                } else {
                    _ = try await engine.send(text, thread: id, attachments: files, picks: .none)
                }
            default: return
            }
            draft.text = ""
            draft.files = []
        } catch { notice = error.localizedDescription }
    }

    private func start(_ recipient: Recipient, text: String, files: [OutgoingAttachment], choices: ChatChoices, plan: Bool) async throws -> String {
        let start = ChatStart(choices: choices, planFirst: plan, once: nil)
        switch recipient {
        case .dot:
            return try await engine.startChat(text, attachments: files, start: start, agent: nil)
        case .agent(let id, _):
            return try await engine.startChat(text, attachments: files, start: start, agent: id)
        case .team(let id, _):
            let team = ChatStart(team: id, choices: choices, planFirst: plan, once: nil)
            return try await engine.startChat(text, attachments: files, start: team, agent: nil)
        }
    }

    func discard(_ item: OutboxItem) async {
        if destination == .pending(item.id) { compose(.dot) }
        _ = await engine.outbox.discard(item.id)
    }
}
