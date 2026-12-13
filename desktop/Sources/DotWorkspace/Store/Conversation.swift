import DotEngine
import Foundation
import Observation

/// An adapter for just the selected thread. The memo belongs to the stream reader,
/// so switching threads does not retain previous timelines in the UI.
@MainActor @Observable
final class Conversation {
    private(set) var view: ThreadView?
    private(set) var items: [TranscriptItem] = []
    private(set) var entries: [DockEntry] = []
    private(set) var earlier = false
    private(set) var live = false
    private(set) var unreadable = 0
    private(set) var work: WorkNow?
    private(set) var mascotCue: WorkspaceMascotCue?

    var latest: RunRecord? { view.flatMap { ownRuns(of: $0).last } }
    var running: String? {
        guard let latest, latest.isActive else { return nil }
        return latest.id
    }

    func apply(_ update: ChatUpdate) {
        if view != update.view { view = update.view }
        if items != update.items { items = update.items }
        if entries != update.entries { entries = update.entries }
        if earlier != update.earlier { earlier = update.earlier }
        if live != update.live { live = update.live }
        if unreadable != update.unreadable { unreadable = update.unreadable }
        if work != update.work { work = update.work }
        if mascotCue != update.mascotCue { mascotCue = update.mascotCue }
    }
}

struct ChatUpdate: Sendable {
    let view: ThreadView?
    let items: [TranscriptItem]
    let entries: [DockEntry]
    let earlier: Bool
    let live: Bool
    let unreadable: Int
    let work: WorkNow?
    let mascotCue: WorkspaceMascotCue?

    init(state: EngineSnapshot, chat: ChatProjection, mode: ToolCallMode, memo: TranscriptMemo) {
        view = chat.view
        earlier = chat.hasEarlier
        live = chat.freshness == .live
        unreadable = chat.unreadable
        let run = chat.view.flatMap { ownRuns(of: $0).last }
        let currentWork = run.flatMap { $0.isActive ? workNowBesideMessages(of: chat, run: $0.id, stopping: false) : nil }
        work = currentWork
        items = transcript(of: chat, pending: state.pending(in: chat.threadId), mode: mode,
                           streaming: true, context: .none, memo: memo)
        let currentEntries = dockEntries(
            asks: chat.view?.asks ?? [], chatRuns: Set(chat.heldRuns.map(\.id)), outbox: state.outbox,
            online: state.online, local: [:], shown: [], decided: [:], answeredHere: [])
        entries = currentEntries
        mascotCue = run.map { workspaceMascotCue(chat, run: $0, work: currentWork, entries: currentEntries) }
    }
}

/// All timeline shaping stays off the main actor. Only the newest snapshot needs
/// painting between frames, even if a model streams hundreds of deltas per second.
@concurrent func watchChat(_ thread: String, engine: Engine, mode: ToolCallMode, target: Conversation) async {
    guard !Task.isCancelled else { return }
    let memo = TranscriptMemo()
    await engine.supervisor.openChat(thread)
    for await state in await engine.store.updates() {
        if Task.isCancelled { break }
        guard let chat = state.chats[thread] else { continue }
        if chat.freshness == .deleted { break }
        let next = ChatUpdate(state: state, chat: chat, mode: mode, memo: memo)
        guard !Task.isCancelled else { break }
        await target.apply(next)
        do { try await Task.sleep(for: .milliseconds(33)) } catch { break }
    }
    await engine.supervisor.closeChat(thread)
}
