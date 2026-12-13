import DotEngine
import SwiftUI

/// The chat's queue (owner's reference shots `ref-queued-sheet.png`, `ref-editing-queued.png`, §20): each queued message
/// with a "Send now" ink pill; a tap edits it in the composer; a swipe removes it at once, as the web's × does (item
/// 2134); "Run separately" under a message the Mac says may (item 2131) starts it now as a task of its own; a drag (or
/// the VoiceOver actions Move up / Move down) reorders; a held queue offers "Resume queue".
struct QueueSheet: View {
    let thread: String
    let edit: (QueuedMessageView) -> Void
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    /// The messages taken out here (removed, or started as a task of their own), hidden until the Mac's queue no longer
    /// holds them.
    @State private var leaving: Set<String> = []
    /// The messages whose "Run separately" waits for the Mac's answer.
    @State private var parting: Set<String> = []
    @State private var toast: ToastMessage?

    private var queue: QueueView? { model.chat(thread)?.view?.queue }
    private var messages: [QueuedMessageView] { shownQueue(queue?.messages ?? [], leaving: leaving, outbox: model.outbox) }

    var body: some View {
        Group {
            if messages.isEmpty {
                EmptyState(
                    title: String(localized: "Nothing queued", comment: "Queue sheet empty state"), systemImage: "list.number",
                    detail: String(localized: "A message written while Dot works waits here and starts after the task.", comment: "Queue sheet empty state detail"),
                    actionTitle: nil, action: {})
            } else {
                List {
                    if queue?.held == true {
                        HStack(spacing: Space.s) {
                            Text(String(localized: "The queue is held: nothing starts until you resume it.", comment: "Queue sheet: the queue is held"))
                                .textRole(.footnote).foregroundStyle(Tone.secondary)
                            Spacer(minLength: 0)
                            Button(String(localized: "Resume queue", comment: "Queue sheet: lets a held queue go on")) { model.perform(.resumeQueue(thread: thread)) }
                                .buttonStyle(SecondaryButtonStyle())
                        }
                        .listRowBackground(Color.clear)
                    }
                    ForEach(messages, id: \.id) { message in
                        VStack(alignment: .leading, spacing: 0) {
                            row(message)
                            if message.separate { apartButton(message) }
                        }
                        .listRowBackground(Color.clear)
                        .listRowSeparatorTint(Tone.separator)
                        .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }
                        .listRowInsets(EdgeInsets(top: Space.xs, leading: Space.l, bottom: Space.xs, trailing: Space.l))
                        .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                            Button(role: .destructive) { remove(message) } label: { AppMenuLabel(String(localized: "Remove", comment: "Queue sheet: removes a queued message"), systemImage: "trash") }
                                .tint(Tone.failure)
                        }
                    }
                    .onMove { from, to in
                        var ids: [String] = messages.map(\.id)
                        ids.move(fromOffsets: from, toOffset: to)
                        model.perform(.reorder(thread: thread, ids: ids))
                    }
                }
                .listStyle(.plain)
            }
        }
        .toastHost($toast, seconds: 4) { _ in }
        // What the Mac's queue no longer holds needs no hiding; a refused removal shows its message again (`shownQueue`).
        .onChange(of: queue?.messages.map(\.id) ?? []) { _, ids in leaving.formIntersection(ids) }
        .inspectorSheet(title: String(localized: "Queued", comment: "Title of the queue sheet"), close: close)
    }

    private func row(_ message: QueuedMessageView) -> some View {
        let ids: [String] = messages.map(\.id)
        let at: Int = ids.firstIndex(of: message.id) ?? 0
        return HStack(spacing: Space.s) {
            Button { edit(message) } label: {
                Text(message.text).textRole(.body).foregroundStyle(Tone.text).lineLimit(2).frame(maxWidth: .infinity, alignment: .leading)
                    .frame(minHeight: Metric.hit).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("queue.row")
            .accessibilityHint(String(localized: "Edits it in the composer", comment: "VoiceOver hint of a queued message"))
            Button { model.perform(.sendQueuedNow(thread: thread, message: message.id)) } label: {
                AppLabel(String(localized: "Send now", comment: "Queue sheet: stops the running task and starts a queued message now"), systemImage: "arrow.up", textStyle: .footnote)
                    .textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.onAction)
                    .padding(.horizontal, Space.m).frame(minHeight: 34).background(Tone.action, in: Capsule())
                    .frame(minHeight: Metric.hit).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Queued \(at + 1) of \(ids.count): \(message.text)", comment: "VoiceOver: a queued message; the arguments are its place, the count and its words"))
        .accessibilityActions {
            Button(String(localized: "Send now", comment: "Queue sheet: stops the running task and starts a queued message now")) { model.perform(.sendQueuedNow(thread: thread, message: message.id)) }
            Button(String(localized: "Edit", comment: "Under a refused message: puts its words back in the composer")) { edit(message) }
            if at > 0 {
                Button(String(localized: "Move up", comment: "VoiceOver action: moves a queued message one place earlier")) {
                    model.perform(.reorder(thread: thread, ids: reordered(ids, moving: message.id, to: at - 1)))
                }
            }
            if at < ids.count - 1 {
                Button(String(localized: "Move down", comment: "VoiceOver action: moves a queued message one place later")) {
                    model.perform(.reorder(thread: thread, ids: reordered(ids, moving: message.id, to: at + 1)))
                }
            }
            Button(String(localized: "Remove", comment: "Queue sheet: removes a queued message")) { remove(message) }
        }
    }

    /// **Run separately** (item 2131): under the message's words, quiet, as a link is; the ink pill stays Send now's.
    private func apartButton(_ message: QueuedMessageView) -> some View {
        Button { runApart(message) } label: {
            AppLabel(String(localized: "Start as a separate task", comment: "Queue sheet: starts a queued message now as a task of its own, beside the one at work"), systemImage: "arrow.triangle.branch", textStyle: .footnote)
                .textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.action)
                .frame(minHeight: Metric.hit).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(parting.contains(message.id))
        .accessibilityIdentifier("queue.apart")
        .accessibilityHint(String(localized: "Starts it now as a separate task, beside the one at work", comment: "VoiceOver hint of Run separately in the queue sheet"))
    }

    /// Starts the message now as a task of its own (`POST /api/queue/{id}/move`, no task): where it went is said on the
    /// chat's screen as a routed message is; a refusal is said here, and the message stays.
    private func runApart(_ message: QueuedMessageView) {
        parting.insert(message.id)
        Task {
            let problem: String? = await model.move(message: message.id, run: nil, to: nil, from: thread)
            parting.remove(message.id)
            if let problem {
                toast = ToastMessage(
                    id: UUID(), text: String(localized: "It did not start: \(problem)", comment: "Queue sheet: Run separately was refused; the argument is the Mac's words"),
                    systemImage: "exclamationmark.triangle", actionTitle: nil)
                return
            }
            leaving.insert(message.id)
        }
    }

    /// Takes the message out of the queue now (item 2134): before, the removal waited for the Undo toast to go, and a
    /// sheet closed within its 4 seconds never sent it, so the message started after all.
    private func remove(_ message: QueuedMessageView) {
        leaving.insert(message.id)
        model.perform(.removeQueued(thread: thread, message: message.id))
        AccessibilityNotification.Announcement(String(localized: "Removed from the queue", comment: "Toast after removing a queued message")).post()
    }
}
